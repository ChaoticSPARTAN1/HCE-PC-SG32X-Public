"""Link one map's owned-input packets and the native runtime into a 32X cartridge."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import struct
import subprocess
import sys

from . import game_banks, game_maps_packets, inputs, motion_tracker, muzzle_fx, spatial, world_fx


ROOT = Path(__file__).resolve().parents[1]
DIRECTORY_OFFSET = 0x1F000
COLD_CODE_OFFSET = 0x1F200
DATA_OFFSET = 0x35000
PROGRAM_OFFSET = 0x1000
ROM_LIMIT = 0x400000
STARTUP_BYTES = 0x410
STARTUP_SHA256 = "1560453ebb511bfbec67be147c0c067f926c4012659bf8bf65d9478ae2ac7103"
BUILD_VERSION = 98
ASSETS = {name: i for i, name in enumerate(("world", "textures", "hierarchy", "collision",
                                           "spawns", "rules", "ui", "audio", "sprites", "profile", "pickups",
                                           "sprite_dimensions", "first_person", "pose_schedule",
                                           "vehicle_rules", "vehicle_placements", "actor_sprites",
                                           "actor_dimensions", "actor_schedule", "sky", "menu_ring", "grenade_fx",
                                           "muzzle_fx", "title_badge", "held_weapons", "objectives", "map_preview",
                                           "teleporters", "ladders"), 1)}
REQUIRED = frozenset(("world", "hierarchy", "collision", "spawns"))


class CartridgeLimit(inputs.InputError):
    """The complete supplied asset set exceeds a verified target bound."""


@dataclass(frozen=True)
class Packet:
    path: Path
    sha256: str


def sha(data):
    return hashlib.sha256(data).hexdigest()


def startup_input(selected=None):
    path = Path(selected).absolute() if selected is not None else ROOT / "assets-local/32x-startup.bin"
    try:
        inputs._reject_reparse(path)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != STARTUP_BYTES:
            raise inputs.InputError(f"The 32X startup binary must be a {STARTUP_BYTES}-byte regular file")
        with path.open("rb") as stream:
            data = stream.read(STARTUP_BYTES + 1)
    except OSError as error:
        raise inputs.InputError("Select a readable, user-supplied 32X startup binary") from error
    if len(data) != STARTUP_BYTES or sha(data) != STARTUP_SHA256:
        raise inputs.InputError("The 32X startup binary does not match the required SHA-256")
    return path


def _bvh_face_order(hierarchy_packet):
    """Extract BVH leaf face order for BVH1, BVH2, or BVH3 without modifying game_banks."""
    if isinstance(hierarchy_packet, (bytes, bytearray)) and len(hierarchy_packet) >= 64 and hierarchy_packet[:4] == b"BVH3":
        faces, nodes = struct.unpack_from(">2I", hierarchy_packet, 12)
        index_offset = 64 + nodes * 28
        if faces and index_offset + faces * 2 <= len(hierarchy_packet):
            return struct.unpack_from(f">{faces}H", hierarchy_packet, index_offset)
        return None
    return game_banks.bvh_face_order(hierarchy_packet)


def prepare(map_id, packets, cancelled=lambda: False, *, force_banked=False, stream_end_page=None):
    """Return an aligned ROM image, verified inputs and runtime dimensions."""
    if type(map_id) is not int or not 0 <= map_id < 19:
        raise inputs.InputError("Map ID must be within the source registry")
    if not REQUIRED <= packets.keys() or not packets.keys() <= ASSETS.keys():
        raise inputs.InputError("Cartridge packet list is missing required or has unknown entries")

    payloads = {}
    for name in ASSETS:
        if name not in packets:
            continue
        inputs._check_cancel(cancelled)
        packet = packets[name]
        length = packet.path.stat().st_size
        if length < 4 or length > game_banks.ROM_BYTES:
            raise CartridgeLimit(f"Map {map_id} {name} exceeds the cartridge storage bound")
        payload = packet.path.read_bytes()
        if len(payload) != length or sha(payload) != packet.sha256:
            raise inputs.InputError(f"Map {map_id} {name} packet hash differs from its conversion receipt")
        payloads[name] = payload
    face_order = game_banks.bvh_face_order(payloads.get("hierarchy"))
    payloads["world"] = game_maps_packets.compact_world_wld9(
        payloads["world"], payloads.get("textures"), cancelled=cancelled, face_order=face_order)
    if payloads["hierarchy"][:4] == b"BVH3":
        payloads["hierarchy"] = spatial.compact_bvh(payloads["hierarchy"], cancelled)
    else:
        payloads["hierarchy"] = spatial.attach_bvh3_culling(
            payloads["hierarchy"], payloads["world"],
            texture_packet=payloads.get("textures"), cancelled=cancelled)
    ui = payloads.get("ui")
    first_person = payloads.get("first_person", b"")
    sprite_bytes = struct.unpack_from(">I", first_person, 8)[0] if first_person.startswith(b"GSP") and len(first_person) >= 12 else 0
    pink = sprite_bytes >= 12 and first_person[sprite_bytes:sprite_bytes + 4] == b"NLR2"
    if ui and ui[:4] in (b"GUI3", b"GUI4"):
        payloads["ui"] = motion_tracker.bind_palette(ui, payloads.get("textures"), payloads.get("sky"), pink=pink)
    if "muzzle_fx" in payloads:
        payloads["muzzle_fx"] = muzzle_fx.bind_palette(payloads["muzzle_fx"], payloads.get("textures"),
                                                       payloads.get("sky"), pink=pink, cancelled=cancelled)
    if "grenade_fx" in payloads:
        payloads["grenade_fx"] = world_fx.bind_palette(payloads["grenade_fx"], payloads.get("textures"),
                                                     payloads.get("sky"), pink=pink, cancelled=cancelled)
    flat_end = DATA_OFFSET
    for payload in payloads.values():
        flat_end = ((flat_end + 3) & ~3) + len(payload)
    banked = force_banked or stream_end_page is not None or flat_end > ROM_LIMIT
    far_packets = ()
    far_names = ()
    if banked:
        if "textures" not in payloads:
            raise CartridgeLimit("Banked maps require a complete texture packet")
        face_order = game_banks.bvh_face_order(payloads.get("hierarchy"))
        texture_banks = game_banks.bank_textures(
            payloads["textures"], cancelled, face_order=face_order, uniform_spread=2)
        payloads["textures"] = texture_banks.directory
        far_names = tuple(name for name in ("sprites", "first_person", "menu_ring", "muzzle_fx") if name in payloads)
        fixed_size = DATA_OFFSET
        for name, payload in payloads.items():
            if name not in far_names:
                fixed_size = ((fixed_size + 3) & ~3) + len(payload)
        if fixed_size > game_banks.FIXED_BYTES and "actor_sprites" in payloads:
            far_names = tuple(name for name in ("actor_sprites", "sprites", "first_person", "muzzle_fx", "menu_ring")
                              if name in payloads)
        far_packets = tuple(payloads.pop(name) for name in far_names)
    world = payloads["world"]
    grouped = game_maps_packets.group_world(world, cancelled)
    if grouped is not world:
        resident_end = DATA_OFFSET
        for payload in payloads.values():
            resident_end = ((resident_end + 3) & ~3) + len(payload)
        limit = game_banks.FIXED_BYTES if banked else ROM_LIMIT
        group_budget = ((len(world) + 3) & ~3) + limit - resident_end
        if len(grouped) > group_budget:
            grouped = game_maps_packets.pack_world_groups(grouped, cancelled)
        if len(grouped) <= group_budget:
            payloads["world"] = grouped
    image = bytearray(DATA_OFFSET)
    directory = []
    verified = {}
    for name, payload in payloads.items():
        offset = (len(image) + 3) & ~3
        length = len(payload)
        limit = game_banks.FIXED_BYTES if banked else ROM_LIMIT
        if length > limit - offset:
            raise CartridgeLimit(f"Map {map_id} {name} exceeds the fixed cartridge slots")
        image.extend(bytes(offset - len(image)))
        image.extend(payload)
        directory.append((ASSETS[name], offset, length))
        verified[name] = {"sha256": packets[name].sha256, "bytes": length, "offset": offset}
        if (name in ("hierarchy", "muzzle_fx", "grenade_fx") or
                (name == "world" and payload[:4] in (b"WLD6", b"WLD7", b"WLD8", b"WLD9")) or
                (name == "ui" and ui != payload)):
            verified[name]["source_sha256"] = packets[name].sha256
            verified[name]["sha256"] = sha(payload)

    if banked:
        try:
            sizes = tuple(map(len, far_packets))
            end_page = game_banks.PAGE_COUNT if stream_end_page is None else stream_end_page
            offsets = game_banks.packed_far_asset_offsets(texture_banks, sizes, end_page)
            image = game_banks.assemble_banked_rom(image, texture_banks, far_packets, offsets=offsets)
        except inputs.InputError as error:
            raise CartridgeLimit(f"Map {map_id} exceeds the SSF profile: {error}") from error
        for name, offset, payload in sorted(zip(far_names, offsets, far_packets), key=lambda row: row[1]):
            directory.append((ASSETS[name] | 0x80000000, offset, len(payload)))
            verified[name] = {"sha256": packets[name].sha256, "bytes": len(payload), "offset": offset,
                              "page": offset // game_banks.PAGE_BYTES}
            if name == "muzzle_fx":
                verified[name]["source_sha256"] = packets[name].sha256
                verified[name]["sha256"] = sha(payload)
        verified["textures"]["directory_sha256"] = sha(texture_banks.directory)
        verified["textures"]["charts_sha256"] = sha(texture_banks.charts)
        verified["textures"]["charts_bytes"] = len(texture_banks.charts)
    else:
        image.extend(bytes((-len(image)) % 0x20000))
    if DIRECTORY_OFFSET + 20 + 12 * len(directory) > COLD_CODE_OFFSET:
        raise CartridgeLimit("Asset directory overlaps fixed parser code")
    struct.pack_into(">4s4I", image, DIRECTORY_OFFSET, b"GCP1", 2 if banked else 1, len(image), map_id, len(directory))
    for i, entry in enumerate(directory):
        struct.pack_into(">3I", image, DIRECTORY_OFFSET + 20 + i * 12, *entry)

    scene = verified["world"]
    hierarchy = verified["hierarchy"]
    spawn = verified["spawns"]
    for packet, minimum, magics in ((scene, 64, (b"WLD5", b"WLD6", b"WLD7", b"WLD8", b"WLD9")),
                                    (hierarchy, 64, (b"BVH1", b"BVH2", b"BVH3")),
                                    (spawn, 16, (b"SPN1",))):
        if packet["bytes"] < minimum or image[packet["offset"]:packet["offset"] + 4] not in magics:
            raise inputs.InputError("World, hierarchy or spawn packet envelope is invalid")
    vertices, faces = struct.unpack_from(">2I", image, scene["offset"] + 12)
    world_tag = image[scene["offset"] + 3]
    compact_world = world_tag in b"6789"
    per_vertex = 12 if world_tag == ord("9") else (16 if compact_world else 28)
    bvh_faces, nodes = struct.unpack_from(">2I", image, hierarchy["offset"] + 12)
    depth, = struct.unpack_from(">I", image, hierarchy["offset"] + 32)
    spawns, = struct.unpack_from(">I", image, spawn["offset"] + 12)
    if not 0 < vertices <= (scene["bytes"] - 64) // per_vertex or not 0 < faces <= (scene["bytes"] - 64) // 16:
        raise inputs.InputError("World packet counts exceed its storage")
    bvh_tag = image[hierarchy["offset"] + 3]
    compact = bvh_tag in (ord("2"), ord("3"))
    bvh_core = 64 + nodes * (28 if compact else 32) + faces * (2 if compact else 4)
    if bvh_tag == ord("3"):
        bvh_ver, = struct.unpack_from(">I", image, hierarchy["offset"] + 4)
        if bvh_ver not in (2, 3):
            raise inputs.InputError("Hierarchy BVH3 version is invalid")
        cone_off, node_pvs_off, cluster_pvs_off, cluster_count = struct.unpack_from(
            ">4I", image, hierarchy["offset"] + 36)
        bvh_size = (bvh_core + 3) & ~3
        if cone_off:
            if cone_off != bvh_size:
                raise inputs.InputError("Hierarchy BVH3 cone offset is invalid")
            bvh_size = cone_off + nodes * 4
        if cluster_count:
            if node_pvs_off != bvh_size or cluster_pvs_off != node_pvs_off + nodes * 8:
                raise inputs.InputError("Hierarchy BVH3 PVS offsets are invalid")
            bvh_size = cluster_pvs_off + cluster_count * 8
        elif node_pvs_off or cluster_pvs_off:
            raise inputs.InputError("Hierarchy BVH3 PVS offsets must be zero when cluster_count is zero")
        meta_off, = struct.unpack_from(">I", image, hierarchy["offset"] + 56)
        if meta_off:
            if meta_off != bvh_size:
                raise inputs.InputError("Hierarchy BVH3 meta offset is invalid")
            bvh_size = (meta_off + nodes * 2 + 3) & ~3
    else:
        bvh_size = bvh_core
    if bvh_faces != faces or not nodes or hierarchy["bytes"] != bvh_size or not 1 <= depth <= 32:
        raise inputs.InputError("Hierarchy packet dimensions are invalid")
    if not 1 <= spawns <= 256 or spawn["bytes"] != 16 + 32 * spawns:
        raise CartridgeLimit(f"Map {map_id} spawn table exceeds the match profile")
    dimensions = {"WORLD_VERTEX_COUNT": vertices, "WORLD_TRIANGLE_COUNT": faces,
                  "WORLD_BVH_NODE_COUNT": nodes, "WORLD_BVH_DEPTH": depth,
                  "GAME_BVH_COMPACT": int(compact),
                  "GAME_WORLD_COMPACT": int(compact_world), "GAME_WORLD_GROUP_FACES": game_maps_packets.WORLD_GROUP_FACES,
                  "GAME_SPAWN_CAPACITY": spawns, "GAME_ROM_BYTES": len(image), "GAME_BANKED": int(banked)}
    return image, verified, dimensions


def _source_sets():
    baseline = ROOT / "diagnostic-navigation-timer/baseline"
    runtime = ROOT / "runtime"
    return [ROOT / "game32x", baseline, runtime / "game_session", runtime / "game_ui",
            runtime / "gameplay", runtime / "viewer_camera", runtime / "navigation_collision",
            runtime / "game_banks", runtime / "divide"]


def native_source_files():
    runtime = ROOT / "runtime"
    source_files = [p for directory in _source_sets() for p in directory.glob("*")
                    if p.suffix in (".c", ".h", ".s", ".ld") and not p.name.startswith("test_")]
    source_files.extend([runtime / "src/registry.c", *(runtime / "include/port").glob("*.h")])
    render = runtime / "game_render"
    source_files.extend([render / "integrate.py", *(render / name for name in
                         ("vertex_cache.h", "gradient_divide.h", "projection_cache.h",
                          "frame_cache.h", "frame_cache.c", "frustum_support.h", "group_depth.h",
                          "ordering.h", "near_bvh.h", "depth_quantization.h", "depth_tiles.h",
                          "recip_lut.h"))])
    return sorted(source_files)


def link(map_id, packets, work, cancelled=lambda: False, *, force_banked=False,
         stream_capacities=None, startup_binary=None):
    """Use the locally pinned SH-2 toolchain and private bootstrap input."""
    bootstrap = startup_input(startup_binary)
    streaming = stream_capacities is not None
    image, verified, dimensions = prepare(map_id, packets, cancelled, force_banked=force_banked,
                                          stream_end_page=30 if streaming else None)
    if streaming:
        if len(image) > 0xe00000 or stream_capacities.keys() != dimensions.keys():
            raise CartridgeLimit("Streamed launcher exceeds the qualified boot profile")
        dimensions = {name: max(value, stream_capacities[name]) for name, value in dimensions.items()}
        dimensions["GAME_STREAM"] = 1
    banked = bool(dimensions["GAME_BANKED"])
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    compiler_root = ROOT / "tools-local/sh2-c/install"
    compiler = compiler_root / "bin/sh-elf-gcc.exe"
    sh = ROOT / "tools-local/sh-elf/bin"
    md = ROOT / "tools-local/sgdk/bin"
    lock_path = ROOT / "diagnostic-c/toolchain-lock.json"
    lock = json.loads(lock_path.read_text())
    for relative, expected in lock["compiler_files"].items():
        path = (compiler_root / relative).resolve()
        if not path.is_relative_to(compiler_root) or not path.is_file() or sha(path.read_bytes()) != expected:
            raise inputs.InputError("Pinned native compiler is missing or differs from its lock")

    baseline = ROOT / "diagnostic-navigation-timer/baseline"
    runtime = ROOT / "runtime"
    render = runtime / "game_render"
    source_sets = _source_sets()
    source_files = native_source_files()
    snapshot = work / "source"
    sources = {}
    for path in source_files:
        relative = path.relative_to(ROOT)
        target = snapshot / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes()
        target.write_bytes(data)
        sources[relative.as_posix()] = sha(data)
    config = work / "scene-config.h"
    config.write_text("".join(f"#define {key} {value}\n" for key, value in dimensions.items()), encoding="ascii")
    env = dict(os.environ)
    env["PATH"] = str(compiler_root / "bin") + os.pathsep + env.get("PATH", "")
    saved_baseline = snapshot / baseline.relative_to(ROOT)
    renderer_output = work / "renderer"
    renderer_features = ("cache", "gradient", "projection-cache", "small-spans", "row-hooks", "exact-fractions", "clip-reuse",
                         "unclipped-projection", "depth-rejection", "cached-outcodes", "device-divide",
                         "edge-walk", "fast-gradient", "fast-span-div", "fast-clamp", "frustum-support", "inherited-frustum",
                         "compact-bvh", "gameplay-render", "cached-depth-rejection", "near-first", "near-first-high",
                         "depth-tiles", "guard-band-clip", "backface-cull", "exact-depth-quantization", "reject-before-texture",
                         "batch-world-hooks", "packed-clear", "multiply-expand4", "dual-core-bands")
    if banked:
        renderer_features += ("deferred-banks",)
    if dimensions["GAME_WORLD_COMPACT"]:
        renderer_features += ("shared-world-positions", "grouped-depth-rejection", "shared-group-depth")
    renderer = runpy.run_path(str(snapshot / "runtime/game_render/integrate.py"))
    replacements = {path.name: path for path in renderer["integrate"](
        saved_baseline, renderer_output, renderer_features)}
    if streaming:
        bounds = {
            "scene.c": ("s.vertices!=WORLD_VERTEX_COUNT || s.triangles!=WORLD_TRIANGLE_COUNT",
                        "!s.vertices || s.vertices>WORLD_VERTEX_COUNT || !s.triangles || s.triangles>WORLD_TRIANGLE_COUNT"),
            "bvh.c": ("b.nodes!=WORLD_BVH_NODE_COUNT || b.depth!=WORLD_BVH_DEPTH",
                      "!b.nodes || b.nodes>WORLD_BVH_NODE_COUNT || !b.depth || b.depth>WORLD_BVH_DEPTH"),
        }
        for filename, (old, new) in bounds.items():
            path = replacements.get(filename, saved_baseline / filename)
            source = path.read_text(encoding="utf-8")
            if source.count(old) != 1:
                raise inputs.InputError("Streamed renderer bounds need review")
            replacement = renderer_output / filename
            replacement.write_text(source.replace(old, new), encoding="utf-8")
            replacements[filename] = replacement

    def run(*args):
        inputs._check_cancel(cancelled)
        result = subprocess.run([str(arg) for arg in args], cwd=work, env=env,
                                capture_output=True, text=True)
        if result.returncode:
            (work / "build-failure.log").write_text(result.stdout + result.stderr, encoding="utf-8")
            raise inputs.InputError(f"Native build failed in {Path(args[0]).name}")
        return result.stdout

    run(sys.executable, "-B", ROOT / "diagnostic/build.py", "--sh-tools", sh,
        "--md-tools", md, "--bootstrap", bootstrap, "--bootstrap-sha256", STARTUP_SHA256,
        "--output", work / "bootstrap")
    inc = [snapshot / path.relative_to(ROOT) for path in source_sets + [runtime / "include", render]]
    flags = ["-m2", "-mb", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
             "-ffreestanding", "-fno-builtin", "-fno-common", "-fno-stack-protector",
             "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-fdata-sections",
             "-fstack-usage", "-I", work, "-I", renderer_output]
    if streaming:
        flags.append("-DGAME_STREAM=1")
    for folder in inc:
        flags.extend(["-I", folder])
    objects = []
    for relative in sources:
        if not relative.endswith(".c"):
            continue
        obj = work / f"unit-{len(objects):03}.o"
        unit = snapshot / relative
        if banked and unit == saved_baseline / "textures.c":
            continue
        if unit.parent == saved_baseline:
            unit = replacements.get(unit.name, unit)
        size_flags = ["-Os"] if (relative in ("runtime/viewer_camera/viewer_camera.c",
                                              "runtime/game_banks/banks.c", "runtime/src/registry.c",
                                              "runtime/game_render/frame_cache.c",
                                              "runtime/navigation_collision/navigation_collision.c",
                                              "diagnostic-navigation-timer/baseline/culling.c",
                                              "diagnostic-navigation-timer/baseline/input.c",
                                              "diagnostic-navigation-timer/baseline/memory.c",
                                              "diagnostic-navigation-timer/baseline/timer.c",
                                              "runtime/divide/divide.c",
                                              "game32x/main.c") or
                                (relative.startswith("runtime/game_ui/") and relative != "runtime/game_ui/sprites.c") or
                                relative.startswith("runtime/gameplay/") or
                                (relative.startswith("runtime/game_session/") and relative != "runtime/game_session/sky.c")) else []
        run(compiler, *flags, *size_flags, "-c", unit, "-o", obj)
        objects.append(obj)
    start = work / "start.o"
    entry = (saved_baseline / "start.s").read_text(encoding="utf-8")
    slave_branch = "slave_entry:\n        bra halt\n        nop\n"
    if entry.count(slave_branch) != 1 or entry.count("halt:\n") != 1 or entry.count("0x0603f000") != 3:
        raise inputs.InputError("Native startup template changed before slave audio integration")
    # Reserve 14 KiB for Master (0x0603a800..0x0603e000, preserving 2 KiB guard above 0x0603a000)
    # and 8 KiB for Slave (0x0603e000..0x06040000).
    entry = entry.replace("0x0603f000", "0x0603e000")
    entry = entry.replace("0x0603b000", "0x0603a800")
    slave_vec_src = (
        "        .long slave_entry,0x06040000,slave_entry,0x06040000\n"
        "        .rept 68\n"
        "        .long halt\n"
        "        .endr\n"
    )
    if entry.count(slave_vec_src) != 1:
        raise inputs.InputError("Native startup template slave vector table changed before PWM IRQ integration")
    # Vector 67 (IRL 6) handles the 32X Slave hardware PWM timer interrupt.
    # Unused external IRL vectors (64..66, 68..71) route to slave_spurious_irq so an IRL
    # skew/glitch on real 32X silicon never strands Slave in halt:.
    entry = entry.replace(slave_vec_src, """slave_vectors:
        .long slave_entry,0x06040000,slave_entry,0x06040000
        .rept 60
        .long halt
        .endr
        .rept 3
        .long slave_spurious_irq
        .endr
        .long _game_audio_pwm_isr
        .rept 4
        .long slave_spurious_irq
        .endr
""")
    entry = entry.replace(slave_branch, "slave_entry:\n        bra slave_audio\n        nop\n")
    # Each SH-2 uses its own stack and VBR. Slave waits for 68k COMM0==0 (warm-reset sync)
    # and enables cache from cache-through SDRAM (0x26xxxxxx) per SH7604 manual section 8.5.
    entry = entry.replace("halt:\n", """slave_audio:
        mov #0xf0,r0
        ldc r0,sr
        mov.l slave_vbr,r0
        ldc r0,vbr
        mov.l slave_stack,r15
        mov.l comm,r1
wait_slave_host:
        mov.l @r1,r0
        tst r0,r0
        bf wait_slave_host
        mov.l slave_ccr_uncached,r0
        jmp @r0
        nop
slave_ccr_setup:
        mov.l ccr,r1
        mov #0x00,r0
        mov.b r0,@r1
        mov #0x10,r0
        mov.b r0,@r1
        mov #0x11,r0
        mov.b r0,@r1
        nop
        nop
        mov.l slave_c,r0
        jmp @r0
        nop
slave_spurious_irq:
        mov.l r0,@-r15
        mov.l r1,@-r15
        mov.l slave_tocr,r1
        mov.b @r1,r0
        xor #2,r0
        mov.b r0,@r1
        mov.l @r15+,r1
        mov.l @r15+,r0
        rte
        nop
halt:
""")
    entry += (
        "\n        .align 2\n"
        "slave_vbr: .long slave_vectors\n"
        "slave_stack: .long 0x06040000\n"
        "slave_c: .long _game_audio_slave_entry\n"
        "slave_ccr_uncached: .long slave_ccr_setup + 0x20000000\n"
        "slave_tocr: .long 0xfffffe17\n"
    )
    startup_source = work / "startup.s"
    startup_source.write_text(entry, encoding="ascii")
    run(sh / "sh-elf-as.exe", "--big", "--isa=sh2", "--small", startup_source, "-o", start)
    target = work / "target.elf"
    libgcc = compiler_root / "lib/gcc/sh-elf/15.2.0/libgcc.a"
    run(sh / "sh-elf-ld.exe", "-EB", "--gc-sections", "-T", snapshot / "game32x/cartridge.ld",
        start, *objects, libgcc, "-Map", work / "target.map", "-o", target)
    nm = compiler_root / "bin/sh-elf-nm.exe"
    if run(nm, "-u", target).strip():
        raise inputs.InputError("Native game has unresolved symbols")
    symbols = {parts[2]: int(parts[0], 16) for line in run(nm, "-n", target).splitlines()
               if len(parts := line.split()) == 3}
    run(sh / "sh-elf-objcopy.exe", "-O", "binary", "--only-section=.text", target, work / "target.bin")
    run(sh / "sh-elf-objcopy.exe", "-O", "binary", "--only-section=.romtext", target, work / "cold.bin")
    cold = (work / "cold.bin").read_bytes()
    if not cold or len(cold) > DATA_OFFSET - COLD_CODE_OFFSET or any(image[COLD_CODE_OFFSET:DATA_OFFSET]):
        raise CartridgeLimit("Invalid fixed parser slot")
    image[COLD_CODE_OFFSET:COLD_CODE_OFFSET + len(cold)] = cold
    host_source = saved_baseline / "host.s"
    bank_host = snapshot / "runtime/game_banks"
    if banked:
        host_source = work / "banked-host.s"
        host_source.write_text(game_banks.adapt_pad_host((saved_baseline / "host.s").read_text(), stream=streaming),
                               encoding="ascii")
    run(md / "as.exe", "-m68000", "--register-prefix-optional", "-I", saved_baseline, "-I", bank_host,
        host_source, "-o", work / "host.o")
    run(md / "ld.exe", "-e", "entry", "-Ttext=0x800", "--oformat=binary", work / "host.o", "-o", work / "host.bin")
    program = (work / "target.bin").read_bytes()
    program += bytes((-len(program)) & 3)
    host = (work / "host.bin").read_bytes()
    program_limit = min((packet["offset"] for packet in verified.values() if packet["offset"] < DIRECTORY_OFFSET),
                        default=DIRECTORY_OFFSET)
    if len(program) > program_limit - PROGRAM_OFFSET or len(host) > 0x800:
        raise CartridgeLimit("Native executable overlaps the asset directory")
    seed = (work / "bootstrap/32x-framebuffer-diagnostic.32x").read_bytes()
    image[:0x800] = seed[:0x800]
    if banked:
        image[0x100:0x110] = b"SEGA SSF".ljust(16, b" ")
    image[0x800:0x800 + len(host)] = host
    image[PROGRAM_OFFSET:PROGRAM_OFFSET + len(program)] = program
    struct.pack_into(">I", image, 0x3DC, len(program))
    struct.pack_into(">I", image, 0x1A4, len(image) - 1)
    for offset, size, value in ((0x120, 48, b"HCE+PC-SG32X DEVELOPMENT"),
                                (0x150, 48, b"HCE+PC-SG32X DEVELOPMENT"),
                                (0x180, 14, f"GM GAME-{BUILD_VERSION:04d}".encode("ascii")), (0x3C0, 16, b"HCE32X GAME")):
        image[offset:offset + size] = value.ljust(size, b" ")
    checksum = sum(struct.unpack_from(f">{(len(image) - 512) // 2}H", image, 512)) & 65535
    struct.pack_into(">H", image, 0x18E, checksum)
    inputs._check_cancel(cancelled)
    for relative, expected in sources.items():
        if sha((ROOT / relative).read_bytes()) != expected:
            raise inputs.InputError("Native sources changed while the game was building")
    candidate = work / "game.32x"
    candidate.write_bytes(image)
    receipt = {"rom": candidate.name, "sha256": sha(image), "bytes": len(image),
               "map_id": map_id, "assets": verified, "sources": sources,
               "bootstrap_sha256": STARTUP_SHA256, "tool_lock_sha256": sha(lock_path.read_bytes()),
               "renderer_features": renderer_features,
               "runtime_startup_sha256": sha(startup_source.read_bytes()),
               "renderer_files": {path.name: sha(path.read_bytes()) for path in sorted(renderer_output.iterdir())},
               "cold_code_offset": COLD_CODE_OFFSET, "cold_code_bytes": len(cold), "cold_code_sha256": sha(cold),
               "program_bytes": len(program), "static_ram_end": symbols["__bss_end"] - 0x06000000,
               "mapper": "SSF" if banked else "unbanked", "host_source_sha256": sha(host_source.read_bytes()),
               "scope": ("All-map EverDrive launcher candidate. Runtime validation is separate." if streaming else
                         "Per-map native candidate. Runtime validation is separate.")}
    (work / "candidate-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return candidate, receipt
