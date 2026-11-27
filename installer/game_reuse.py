"""Verify completed installer products before reusing a private output."""

import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

from . import bitmaps, game_cartridge, inputs, stagecache, title_badge
from .layouts import LayoutCatalog, LOCK_SHA256


def _file_record(path, cancelled):
    inputs._reject_reparse(path)
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise inputs.InputError("Build product is not a regular file")
    state = inputs._state(before)
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while True:
            inputs._check_cancel(cancelled)
            block = stream.read(1 << 20)
            if not block:
                break
            size += len(block)
            if size > before.st_size:
                raise inputs.InputError("Build product grew during verification")
            digest.update(block)
        if inputs._state(os.fstat(stream.fileno())) != state:
            raise inputs.InputError("Build product changed during verification")
    if size != before.st_size or inputs._state(path.stat()) != state:
        raise inputs.InputError("Build product changed during verification")
    return {"sha256": digest.hexdigest(), "bytes": size}


def recipe_key(context, link, cancelled, *, stream=False):
    root = game_cartridge.ROOT
    LayoutCatalog()
    files = list((root / "installer").glob("*.py"))
    if link:
        files.extend(game_cartridge.native_source_files())
        files.extend(root / "diagnostic" / name for name in ("build.py", "master.s", "host.s", "sh2.ld", "toolchain-lock.json"))
        tool_lock = root / "diagnostic-c/toolchain-lock.json"
        files.append(tool_lock)
        compiler = root / "tools-local/sh2-c/install"
        inputs._reject_reparse(tool_lock)
        for name in json.loads(tool_lock.read_bytes())["compiler_files"]:
            tool = compiler / name
            if not tool.resolve().is_relative_to(compiler):
                raise inputs.InputError("Compiler lock entry escapes its tool directory")
            files.append(tool)
        sh = root / "tools-local/sh-elf/bin"
        md = root / "tools-local/sgdk/bin"
        files.extend(sh / name for name in ("sh-elf-as.exe", "sh-elf-ld.exe", "sh-elf-objcopy.exe"))
        files.extend(md / name for name in ("as.exe", "ld.exe"))
        files.extend(sh.glob("*.dll"))
        files.extend(md.glob("*.dll"))
    recipe = {p.relative_to(root).as_posix(): _file_record(p, cancelled) for p in sorted(set(files))}
    if link:
        game_cartridge.startup_input(context.plan.startup_binary)
        recipe["assets-local/32x-startup.bin"] = {
            "bytes": game_cartridge.STARTUP_BYTES, "sha256": game_cartridge.STARTUP_SHA256,
        }
    return hashlib.sha256(stagecache.canonical({
        "schema": 1,
        "sources": context.state["source_manifest_digest"],
        "maps": sorted(context.plan.maps),
        "link": link,
        "stream": stream,
        "badge": title_badge.bake(context.plan.title_badge)[1],
        "banshee_bake": context.state.get("banshee_bake_receipt"),
        "pc_vehicle_bakes": context.state.get("pc_vehicle_bake_receipts"),
        "layout": LOCK_SHA256,
        "codec": bitmaps.codec_identity(),
        "python": [sys.version, sys.platform, sys.byteorder],
        "recipe": recipe,
    })).hexdigest()


def check_sources(context, cancelled):
    for observation in context.state["observations"]:
        inputs._check_cancel(cancelled)
        source = observation.file
        inputs._reject_reparse(source.path)
        if inputs._state(source.path.stat()) != observation.state:
            raise inputs.InputError("Source changed after hashing: " + source.alias)
    inputs._check_cancel(cancelled)


def _inventory(folder, cancelled):
    inputs._reject_reparse(folder)
    records = {}

    def record(path):
        records[path.relative_to(folder).as_posix()] = _file_record(path, cancelled)

    def walk(directory):
        inputs._reject_reparse(directory)
        for path in directory.iterdir():
            inputs._reject_reparse(path)
            if path.is_dir():
                walk(path)
            else:
                record(path)

    for path in folder.iterdir():
        inputs._check_cancel(cancelled)
        inputs._reject_reparse(path)
        if path.name.startswith(".reuse-"):
            continue
        if path.name == "cartridges":
            # Linker scratch files can embed staging paths. The products are
            # each ROM and its content and toolchain receipt.
            for cartridge in path.iterdir():
                inputs._reject_reparse(cartridge)
                for name in ("game.32x", "candidate-receipt.json"):
                    record(cartridge / name)
        elif path.name == "Streamed":
            # Streamed launcher directories also contain linker scratch files (e.g. target.map)
            # that embed staging paths. Track only the deterministic streamed products.
            if (path / "MAPS.HXP").is_file():
                record(path / "MAPS.HXP")
            for sub in ("launcher", "pocket-launcher"):
                subdir = path / sub
                if subdir.is_dir():
                    inputs._reject_reparse(subdir)
                    for name in ("game.32x", "candidate-receipt.json"):
                        if (subdir / name).is_file():
                            record(subdir / name)
        elif path.is_dir():
            walk(path)
        else:
            record(path)
    return records


def _read_verified(folder, key, cancelled):
    stamp = folder / f".reuse-{key}.json"
    inputs._reject_reparse(stamp)
    try:
        with stamp.open("rb") as stream:
            raw = stream.read(stagecache.MAX_MANIFEST + 1)
        if len(raw) > stagecache.MAX_MANIFEST:
            raise ValueError("oversize build receipt")
        inventory = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise inputs.InputError("Existing build verification receipt is invalid") from error
    if not isinstance(inventory, dict) or inventory != _inventory(folder, cancelled):
        raise inputs.InputError("Existing build files differ from their verification receipt")
    index_path = folder / "installation.json"
    with index_path.open("rb") as stream:
        encoded = stream.read(stagecache.MAX_MANIFEST + 1)
    digest = game_cartridge.sha(encoded)
    if (len(encoded) > stagecache.MAX_MANIFEST or "installation.json" not in inventory or
            folder.name != "source-build-" + digest[:16] or digest != inventory["installation.json"]["sha256"]):
        raise inputs.InputError("Existing build manifest changed during verification")
    try:
        index = json.loads(encoded)
        for cartridge in index["cartridges"]:
            name = f"cartridges/{cartridge['map']}/game.32x"
            if cartridge["file"] != name or inventory[name] != {
                "bytes": cartridge["bytes"], "sha256": cartridge["sha256"]
            }:
                raise ValueError("cartridge receipt mismatch")
        streamed = index.get("streamed")
        if streamed is not None:
            checks = [("rom", "Streamed/launcher/game.32x"), ("pack", "Streamed/MAPS.HXP")]
            if "pocket_rom" in streamed:
                checks.append(("pocket_rom", "Streamed/pocket-launcher/game.32x"))
            for kind, name in checks:
                if streamed[kind] != name or inventory[name] != {
                    "bytes": streamed[kind + "_bytes"], "sha256": streamed[kind + "_sha256"]
                }:
                    raise ValueError("streamed cartridge receipt mismatch")
        return index
    except (KeyError, TypeError, ValueError) as error:
        raise inputs.InputError("Existing cartridge manifest differs from its products") from error


def find(output, key, cancelled):
    for folder in sorted(output.glob("source-build-*")):
        inputs._check_cancel(cancelled)
        inputs._reject_reparse(folder)
        stamp = folder / f".reuse-{key}.json"
        inputs._reject_reparse(stamp)
        if stamp.is_file():
            return folder, _read_verified(folder, key, cancelled)
    return None


def _stamp(folder, key, records, cancelled):
    stamp = folder / f".reuse-{key}.json"
    inputs._reject_reparse(stamp)
    raw = stagecache.canonical(records)
    if len(raw) > stagecache.MAX_MANIFEST:
        raise inputs.InputError("Build product inventory exceeds its receipt bound")
    with tempfile.NamedTemporaryFile(prefix=".reuse-pending-", dir=folder, delete=False) as temp:
        pending = Path(temp.name)
    try:
        pending.write_bytes(raw)
        inputs._check_cancel(cancelled)
        pending.replace(stamp)
    finally:
        pending.unlink(missing_ok=True)


def publish(staging, destination, key, cancelled):
    records = _inventory(staging, cancelled)
    _stamp(staging, key, records, cancelled)
    inputs._check_cancel(cancelled)
    inputs._reject_reparse(destination)
    if not destination.exists():
        try:
            staging.rename(destination)
            return False
        except FileExistsError:
            pass
    if _inventory(destination, cancelled) != records:
        raise inputs.InputError("Existing build differs from the rebuilt products. Choose a fresh output folder.")
    _stamp(destination, key, records, cancelled)
    return True
