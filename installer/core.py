"""Shared GUI/CLI stages; unfinished conversion never reports completion."""
from dataclasses import dataclass, field, replace
from enum import Enum
from threading import Event
from typing import Tuple
import hashlib
import json
from . import inputs, cache, world, visibility, collision, placements, materials, bitmaps, sandbox, models
from .layouts import LayoutCatalog, LOCK_SHA256

class Status(str, Enum):
    OK = "OK"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    CANCELLED = "CANCELLED"
    INPUT_ERROR = "INPUT_ERROR"
    IO_ERROR = "IO_ERROR"

@dataclass(frozen=True)
class Result:
    status: Status
    stage: str
    detail: str
    payload: dict | None = None

@dataclass(frozen=True)
class Plan:
    xbox_input: str
    pc_input: str
    output_root: str
    maps: Tuple[int, ...] = tuple(range(19))
    diagnostic_subset: bool = False
    physical_cd: bool = False
    title_badge: str | None = None
    banshee_bake: str | None = None
    pc_vehicle_bake: str | None = None
    startup_binary: str | None = None

@dataclass(frozen=True)
class StageContext:
    plan: Plan
    source_manifest_digest: str = ""
    tool_lock_digest: str = ""
    recipe_digest: str = ""
    state: dict = field(default_factory=dict, compare=False, repr=False)
    progress: object = field(default=None, compare=False, repr=False)

class Cancellation:
    def __init__(self):
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


MATERIAL_STATE = ("world_shaders", "world_bitmap_records", "world_bitmap_planes", "world_image_pool",
                  "world_material_unsupported", "material_recipe")
SANDBOX_STATE = ("sandbox_rules", "sandbox_bindings", "sandbox_recipe")
MODEL_STATE = ("source_models", "source_mesh_pool", "model_recipe")

def validate_plan(plan: Plan) -> Result:
    """Only shape/scope validation; never containment, rights or parser approval."""
    if not isinstance(plan, Plan):
        return Result(Status.INVALID_ARGUMENT, "plan", "Plan required")
    if type(plan.diagnostic_subset) is not bool or type(plan.physical_cd) is not bool:
        return Result(Status.INVALID_ARGUMENT, "plan", "Boolean scope flags required")
    if plan.title_badge is not None and (not isinstance(plan.title_badge, str) or not plan.title_badge.strip()):
        return Result(Status.INVALID_ARGUMENT, "plan", "Title badge requires a PNG path")
    if plan.banshee_bake is not None and (not isinstance(plan.banshee_bake, str) or not plan.banshee_bake.strip()):
        return Result(Status.INVALID_ARGUMENT, "plan", "Banshee bake requires a folder")
    if plan.pc_vehicle_bake is not None and (not isinstance(plan.pc_vehicle_bake, str) or not plan.pc_vehicle_bake.strip()):
        return Result(Status.INVALID_ARGUMENT, "plan", "PC vehicle bake requires a folder")
    if plan.startup_binary is not None and (not isinstance(plan.startup_binary, str) or not plan.startup_binary.strip()):
        return Result(Status.INVALID_ARGUMENT, "plan", "32X startup binary requires a file path")
    if any(not isinstance(p, str) or not p.strip() for p in
           (plan.xbox_input, plan.pc_input, plan.output_root)):
        return Result(Status.INVALID_ARGUMENT, "plan", "Explicit owned inputs and output required")
    if (not isinstance(plan.maps, tuple) or not plan.maps or
        any(type(m) is not int or m < 0 or m >= 19 for m in plan.maps) or
        len(set(plan.maps)) != len(plan.maps)):
        return Result(Status.INVALID_ARGUMENT, "plan", "Unique map indices 0..18 required")
    if not plan.diagnostic_subset and set(plan.maps) != set(range(19)):
        return Result(Status.INVALID_ARGUMENT, "plan", "Full installation requires all 19 maps")
    if plan.physical_cd:
        return Result(Status.NOT_IMPLEMENTED, "plan", "Physical CD enhancement deferred")
    return Result(Status.OK, "plan", "Shape only; inputs and containment unverified")

def dag_key(source_digests: Tuple[str, ...], tool_digest: str,
            recipe_digest: str, parameters: dict) -> str:
    """Pure stable digest helper, not source hashing or a verified cache stamp."""
    digests = tuple(source_digests) + (tool_digest, recipe_digest)
    if any(not isinstance(d, str) or len(d) != 64 or
           any(c not in "0123456789abcdef" for c in d) for d in digests):
        raise ValueError("Lowercase SHA-256 digests required")
    payload = dict(schema=1, sources=source_digests, tool=tool_digest,
                   recipe=recipe_digest, parameters=parameters)
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode("utf-8")).hexdigest()

def _unsupported(stage: str, cancellation: Cancellation) -> Result:
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, stage, "Cancelled; no output or completion stamp")
    return Result(Status.NOT_IMPLEMENTED, stage, "Stage unsupported; no files written")

def preflight(context: StageContext, cancellation: Cancellation) -> Result:
    """Inspect supported owned-folder cache headers; not full payload decoding."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "preflight", "Cancelled before input inspection")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "preflight", "Stage context required")
    for key in ("observations", "disc_inventory", "disc_lineage", "input_manifest", "source_manifest_digest",
                "cache_indexes", "resource_indexes", "direct_pc_v7_reader", "world_geometry", "world_visibility",
                "world_collision", "world_placements", "world_recipe") + MATERIAL_STATE + SANDBOX_STATE + MODEL_STATE:
        context.state.pop(key, None)
    shape = validate_plan(context.plan)
    if shape.status != Status.OK:
        return shape
    try:
        observations, disc = inputs._discover_with_disc(context.plan, cancellation.is_cancelled)
        context.state["observations"] = observations
        if disc is not None:
            context.state["disc_inventory"] = disc
        return Result(Status.OK, "preflight", "Supported input headers inspected; payloads unverified",
                      {"input_files": len(observations), "maps": len(context.plan.maps)})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "preflight", "Cancelled; no output written")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "preflight", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "preflight", "Unable to read the selected source folders")

def validate_containment(context: StageContext, cancellation: Cancellation) -> Result:
    """I0 source/output/sibling overlap and reparse escape."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "validate_containment", "Cancelled; no output written")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "validate_containment", "Stage context required")
    shape = validate_plan(context.plan)
    if shape.status != Status.OK:
        return shape
    try:
        inputs._paths(context.plan)
        return Result(Status.OK, "validate_containment", "Selected paths pass containment checks")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "validate_containment", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "validate_containment", "Unable to inspect selected paths")

def validate_archive_names(context: StageContext, cancellation: Cancellation) -> Result:
    """I1 absolute/traversal/reserved/case-collision names."""
    return _unsupported("validate_archive_names", cancellation)

def validate_parser_bounds(context: StageContext, cancellation: Cancellation) -> Result:
    """I1 offsets counts truncation integer overflow and expansion limits."""
    return _unsupported("validate_parser_bounds", cancellation)

def lock_tools(context: StageContext, cancellation: Cancellation) -> Result:
    """I0 pinned executable definitions compiler codec identities."""
    return _unsupported("lock_tools", cancellation)

def hash_inputs(context: StageContext, cancellation: Cancellation) -> Result:
    """I0 immutable source size SHA and original identity."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "hash_inputs", "Cancelled; no output written")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "hash_inputs", "Stage context required")
    for key in ("input_manifest", "source_manifest_digest", "cache_indexes", "resource_indexes",
                "direct_pc_v7_reader", "world_geometry", "world_visibility", "world_collision",
                "world_placements", "world_recipe") + MATERIAL_STATE + SANDBOX_STATE + MODEL_STATE:
        context.state.pop(key, None)
    if "observations" not in context.state:
        result = preflight(context, cancellation)
        if result.status != Status.OK:
            return result
    try:
        progress = context.progress or (lambda alias, completed, total: None)
        manifest, digest = inputs._manifest(context.state["observations"], context.plan.maps,
                                            cancellation.is_cancelled, progress)
        disc = context.state.get("disc_inventory")
        if disc is not None:
            from . import xiso
            xbe_sha = xiso.hash_entry(disc, disc.executable, cancellation.is_cancelled, progress)
            lineage = {"format": disc.format_name, "partition_offset": disc.partition_offset,
                       "default_xbe": {"alias": "xbox/default.xbe", "bytes": disc.executable.size,
                                       "sha256": xbe_sha}}
            context.state["disc_lineage"] = lineage
            manifest = {**manifest, "disc_lineage": lineage}
            encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            digest = hashlib.sha256(encoded).hexdigest()
        context.state["input_manifest"] = manifest
        context.state["source_manifest_digest"] = digest
        return Result(Status.OK, "hash_inputs", "Immutable input identities recorded in memory",
                      {"source_manifest_digest": digest, "input_files": len(manifest["files"]),
                       "maps": len(manifest["maps"])})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "hash_inputs", "Cancelled; no manifest or output committed")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "hash_inputs", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "hash_inputs", "Unable to hash a selected source")

def snapshot_inputs(context: StageContext, cancellation: Cancellation) -> Result:
    """I0 detect source mutation before/after consumption."""
    return _unsupported("snapshot_inputs", cancellation)

def extract_disc(context: StageContext, cancellation: Cancellation) -> Result:
    """I1 original disc to cache lineage (zero-copy verified XDVDFS reader)."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "extract_disc", "Cancelled; no output written")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "extract_disc", "Stage context required")
    if "observations" not in context.state:
        result = preflight(context, cancellation)
        if result.status != Status.OK:
            return result
    disc = context.state.get("disc_inventory")
    if disc is None:
        context.state["disc_lineage"] = {"format": "extracted_folder"}
        return Result(Status.OK, "extract_disc", "Extracted folder inputs require no disc extraction",
                      {"format": "extracted_folder"})
    try:
        from . import xiso
        progress = context.progress or (lambda alias, completed, total: None)
        xbe_sha = xiso.hash_entry(disc, disc.executable, cancellation.is_cancelled, progress)
        lineage = {"format": disc.format_name, "partition_offset": disc.partition_offset,
                   "default_xbe": {"alias": "xbox/default.xbe", "bytes": disc.executable.size,
                                   "sha256": xbe_sha}}
        context.state["disc_lineage"] = lineage
        return Result(Status.OK, "extract_disc", "Verified Xbox ISO XDVDFS extents and default.xbe", lineage)
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "extract_disc", "Cancelled; no output written")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "extract_disc", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "extract_disc", "Unable to read the selected Xbox ISO")

def extract_cache(context: StageContext, cancellation: Cancellation) -> Result:
    """Validate compressed/raw envelopes and tag/resource indexes only."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "extract_cache", "Cancelled; no output committed")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "extract_cache", "Stage context required")
    for key in ("cache_indexes", "resource_indexes", "direct_pc_v7_reader", "world_geometry",
                "world_visibility", "world_collision", "world_placements", "world_recipe") + MATERIAL_STATE + SANDBOX_STATE + MODEL_STATE:
        context.state.pop(key, None)
    if "input_manifest" not in context.state:
        result = hash_inputs(context, cancellation)
        if result.status != Status.OK:
            return result
    expected = {item["alias"]: item["sha256"] for item in context.state["input_manifest"]["files"]}
    progress = context.progress or (lambda alias, completed, total: None)
    indexes, resources = [], []
    try:
        for observation in context.state["observations"]:
            inputs._check_cancel(cancellation.is_cancelled)
            if observation.file.resource_type:
                resources.append(cache.read_resource_index(observation, expected[observation.file.alias],
                                                           cancellation.is_cancelled, progress))
            else:
                document = cache.read_cache(observation, expected[observation.file.alias],
                                            cancellation.is_cancelled, progress)
                indexes.append(document.summary())
                del document
        context.state["cache_indexes"] = indexes
        context.state["resource_indexes"] = resources
        context.state["direct_pc_v7_reader"] = all(
            item["version"] == 7 for item in indexes if item["alias"].startswith("pc/"))
        return Result(Status.OK, "extract_cache", "Source envelopes and indexes checked; asset decoding incomplete",
                      {"cache_count": len(indexes), "resource_count": len(resources),
                       "tag_count": sum(item["tag_count"] for item in indexes),
                       "conversion_complete": False})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "extract_cache", "Cancelled; no output or index committed")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "extract_cache", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "extract_cache", "Unable to read a source payload")

def normalize_pc(context: StageContext, cancellation: Cancellation) -> Result:
    """I2 PC v7 shared resources to explicitly named intermediate."""
    return _unsupported("normalize_pc", cancellation)

def canonical_models(context: StageContext, cancellation: Cancellation) -> Result:
    """Decode all source LOD streams and joint/region/shader metadata without reduction."""
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "canonical_models", "Stage context required")
    for key in MODEL_STATE:
        context.state.pop(key, None)
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "canonical_models", "Cancelled; no model state committed")
    if "cache_indexes" not in context.state:
        result = extract_cache(context, cancellation)
        if result.status != Status.OK:
            return result
    expected = {item["alias"]: item["sha256"] for item in context.state["input_manifest"]["files"]}
    progress = context.progress or (lambda alias, completed, total: None)
    scenes, mesh_pool, vertices = {}, {}, 0
    try:
        schemas = LayoutCatalog()
        for observation in context.state["observations"]:
            if observation.file.resource_type:
                continue
            inputs._check_cancel(cancellation.is_cancelled)
            document = cache.read_cache(observation, expected[observation.file.alias],
                                        cancellation.is_cancelled, progress)
            records = []
            for tag in document.tags:
                inputs._check_cancel(cancellation.is_cancelled)
                if tag.group not in ("mode", "mod2"):
                    continue
                model = models.decode_model(document, tag.datum, schemas, cancellation.is_cancelled)
                shared = []
                for part in model.parts:
                    key = (hashlib.sha256(part.source_vertex_bytes).hexdigest(),
                           hashlib.sha256(part.source_index_bytes).hexdigest(), part.vertex_encoding, part.local_nodes)
                    if key not in mesh_pool:
                        vertices += len(part.positions)
                        if vertices > 1 << 20:
                            raise inputs.InputError("Canonical source mesh pool exceeds its offline vertex bound")
                        mesh_pool[key] = part
                    stored = mesh_pool[key]
                    shared.append(replace(stored, geometry=part.geometry, part=part.part, shader=part.shader))
                records.append(replace(model, parts=tuple(shared)))
            scenes[observation.file.alias] = tuple(records)
            del document
        inputs._check_cancel(cancellation.is_cancelled)
        context.state.update(source_models=scenes, source_mesh_pool=mesh_pool,
                             model_recipe={"layout_lock_sha256": LOCK_SHA256,
                                           "source_manifest_digest": context.state["source_manifest_digest"],
                                           "geometry_policy": "all source LODs/indices/raw channels retained; no reduction or normal normalization"})
        return Result(Status.OK, "canonical_models", "Source model streams decoded; animation/sprite/target baking separate",
                      {"source_caches": len(scenes), "models": sum(map(len, scenes.values())),
                       "source_parts": sum(len(m.parts) for scene in scenes.values() for m in scene),
                       "unique_mesh_streams": len(mesh_pool), "unique_vertices": vertices,
                       "conversion_complete": False})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "canonical_models", "Cancelled; no partial model state committed")
    except models.ModelUnsupported as error:
        return Result(Status.NOT_IMPLEMENTED, "canonical_models", str(error))
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "canonical_models", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "canonical_models", "Unable to read source model data")

def canonical_animation(context: StageContext, cancellation: Cancellation) -> Result:
    """I3 source timing axis scale and animation events."""
    return _unsupported("canonical_animation", cancellation)

def canonical_materials(context: StageContext, cancellation: Cancellation) -> Result:
    """Read complete bound shader records and supported ungraded 2D base planes."""
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "canonical_materials", "Stage context required")
    for key in MATERIAL_STATE:
        context.state.pop(key, None)
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "canonical_materials", "Cancelled; no material state committed")
    if "world_geometry" not in context.state:
        result = canonical_world(context, cancellation)
        if not (result.payload or {}).get("geometry_decoded"):
            return result
    expected = {item["alias"]: item["sha256"] for item in context.state["input_manifest"]["files"]}
    progress = context.progress or (lambda alias, completed, total: None)
    shaders, bitmap_records, planes, images, unsupported = {}, {}, {}, {}, []
    try:
        schemas = LayoutCatalog()
        codec = bitmaps.codec_identity()
        resource = next(o for o in context.state["observations"] if o.file.resource_type == 1)
        with bitmaps.ResourceSession(resource, expected[resource.file.alias], cancellation.is_cancelled) as external:
            for observation in context.state["observations"]:
                if observation.file.kind != 1:
                    continue
                inputs._check_cancel(cancellation.is_cancelled)
                alias = observation.file.alias
                document = cache.read_cache(observation, expected[alias], cancellation.is_cancelled, progress)
                geometry = context.state["world_geometry"][alias]
                shader_ids = {m.shader_datum for b in geometry for m in b.materials if m.shader_datum != 0xFFFFFFFF}
                shaders[alias] = tuple(materials.read_shader(document, datum, schemas, cancellation.is_cancelled)
                                       for datum in sorted(shader_ids))
                bitmap_ids = {datum for shader in shaders[alias] for datum in shader.bitmap_datums}
                bitmap_ids.update(b.lightmap_bitmap_datum for b in geometry if b.lightmap_bitmap_datum != 0xFFFFFFFF)
                bitmap_records[alias] = {}
                for datum in sorted(bitmap_ids):
                    source_records = bitmaps.records(document, datum, schemas, cancellation.is_cancelled)
                    bitmap_records[alias][datum] = source_records
                    for record in source_records:
                        try:
                            decoded = bitmaps.decode_plane(document, record, external=external,
                                                           cancelled=cancellation.is_cancelled)
                            rgba = decoded.pop("rgba")
                            image_key = (decoded["rgba_sha256"], decoded["width"], decoded["height"])
                            images.setdefault(image_key, rgba)
                            planes[(alias, datum, record.index, 0)] = {**decoded, "image_key": image_key}
                        except bitmaps.BitmapUnsupported as error:
                            unsupported.append({"alias": alias, "datum": datum, "index": record.index,
                                                "format": record.format, "type": record.type, "reason": str(error)})
                del document
        inputs._check_cancel(cancellation.is_cancelled)
        if bitmaps.codec_identity() != codec:
            raise inputs.InputError("Bitmap codec files changed during conversion")
        context.state.update(world_shaders=shaders, world_bitmap_records=bitmap_records,
                             world_bitmap_planes=planes, world_image_pool=images,
                             world_material_unsupported=unsupported,
                             material_recipe={"layout_lock_sha256": LOCK_SHA256,
                                              "bitmap_codec": codec,
                                              "source_manifest_digest": context.state["source_manifest_digest"],
                                              "scope": "original shader records and supported 2D base planes; no color grading"})
        return Result(Status.NOT_IMPLEMENTED, "canonical_materials",
                      "Shader records and supported base planes decoded; remaining formats, mips and target shading unfinished",
                      {"maps": len(shaders), "shaders": sum(map(len, shaders.values())),
                       "decoded_base_planes": len(planes), "unique_rgba_bytes": sum(map(len, images.values())),
                       "unsupported_planes": len(unsupported), "conversion_complete": False})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "canonical_materials", "Cancelled; no partial material state committed")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "canonical_materials", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "canonical_materials", "Unable to read source material data")

def canonical_audio(context: StageContext, cancellation: Cancellation) -> Result:
    """I3 original decode binding and explicit source absences."""
    return _unsupported("canonical_audio", cancellation)

def canonical_world(context: StageContext, cancellation: Cancellation) -> Result:
    """Decode source world records; keep texture conversion explicitly unfinished."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "canonical_world", "Cancelled; no output committed")
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "canonical_world", "Stage context required")
    for key in ("world_geometry", "world_visibility", "world_collision", "world_placements", "world_recipe") + MATERIAL_STATE:
        context.state.pop(key, None)
    if "cache_indexes" not in context.state:
        result = extract_cache(context, cancellation)
        if result.status != Status.OK:
            return result
    expected = {item["alias"]: item["sha256"] for item in context.state["input_manifest"]["files"]}
    progress = context.progress or (lambda alias, completed, total: None)
    geometries, visibilities, collisions, locations = {}, {}, {}, {}
    try:
        schemas = LayoutCatalog()
        for observation in context.state["observations"]:
            if observation.file.kind != 1:
                continue
            inputs._check_cancel(cancellation.is_cancelled)
            alias = observation.file.alias
            document = cache.read_cache(observation, expected[alias], cancellation.is_cancelled, progress)
            geometries[alias] = world.decode_geometry(document, schemas, cancellation.is_cancelled)
            visibilities[alias] = visibility.decode_visibility(document, schemas, cancellation.is_cancelled)
            collisions[alias] = collision.decode_collision(document, schemas, cancellation.is_cancelled)
            locations[alias] = placements.decode_placements(document, schemas, cancellation.is_cancelled)
            del document
        context.state["world_geometry"] = geometries
        context.state["world_visibility"] = visibilities
        context.state["world_collision"] = collisions
        context.state["world_placements"] = locations
        context.state["world_recipe"] = {"layout_lock_sha256": LOCK_SHA256,
                                         "source_manifest_digest": context.state["source_manifest_digest"],
                                         "position_space": "original source XYZ; unchanged",
                                         "vertex_channels": "original source encodings; unchanged"}
        summary = {"maps": len(geometries),
                   "surfaces": sum(len(b.surfaces) for scene in geometries.values() for b in scene),
                   "geometry_decoded": True, "source_visibility_decoded": True,
                   "textures_decoded": False, "collision_topology_decoded": True,
                   "scenario_placements_decoded": True, "conversion_complete": False}
        return Result(Status.NOT_IMPLEMENTED, "canonical_world",
                      "Geometry, visibility, collision and placements decoded; textures and runtime packs unfinished", summary)
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "canonical_world", "Cancelled; no partial world committed")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "canonical_world", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "canonical_world", "Unable to read source world data")

def bake_palette(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 deterministic source color mask quantization."""
    return _unsupported("bake_palette", cancellation)

def bake_players(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 character armor weapon state shield camouflage sprites."""
    return _unsupported("bake_players", cancellation)

def bake_first_person(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 ten weapons source animations HUD and ammo states."""
    return _unsupported("bake_first_person", cancellation)

def bake_vehicle_sprites(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 all variants near bank pitch roll turret tyre occupants no mesh fallback."""
    return _unsupported("bake_vehicle_sprites", cancellation)

def validate_sprite_coverage(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 source-supported pose scale pivot and occlusion coverage."""
    return _unsupported("validate_sprite_coverage", cancellation)

def bake_ui(context: StageContext, cancellation: Cancellation) -> Result:
    """I4 source lobby font HUD map cards title results."""
    return _unsupported("bake_ui", cancellation)

def bake_world(context: StageContext, cancellation: Cancellation) -> Result:
    """I5 full19 BSP visibility collision navigation spawns interactions."""
    return _unsupported("bake_world", cancellation)

def bake_sandbox(context: StageContext, cancellation: Cancellation) -> Result:
    """Retain source compiled rules and registry bindings; target baking unfinished."""
    if not isinstance(context, StageContext):
        return Result(Status.INVALID_ARGUMENT, "bake_sandbox", "Stage context required")
    for key in SANDBOX_STATE:
        context.state.pop(key, None)
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "bake_sandbox", "Cancelled; no sandbox state committed")
    if "cache_indexes" not in context.state:
        result = extract_cache(context, cancellation)
        if result.status != Status.OK:
            return result
    expected = {item["alias"]: item["sha256"] for item in context.state["input_manifest"]["files"]}
    progress = context.progress or (lambda alias, completed, total: None)
    scenes = {}
    try:
        schemas = LayoutCatalog()
        for observation in context.state["observations"]:
            if observation.file.kind not in (0, 1):
                continue
            inputs._check_cancel(cancellation.is_cancelled)
            document = cache.read_cache(observation, expected[observation.file.alias],
                                        cancellation.is_cancelled, progress)
            scene = sandbox.decode_rules(document, schemas, cancellation.is_cancelled)
            scenes[scene.alias] = scene
            del document
        bindings = sandbox.bind_registry(scenes)
        inputs._check_cancel(cancellation.is_cancelled)
        context.state.update(sandbox_rules=scenes, sandbox_bindings=bindings,
                             sandbox_recipe={"layout_lock_sha256": LOCK_SHA256,
                                             "source_manifest_digest": context.state["source_manifest_digest"],
                                             "value_policy": "original compiled cache values; units and runtime baking unqualified"})
        return Result(Status.NOT_IMPLEMENTED, "bake_sandbox",
                      "Source rules and all weapon/vehicle identities retained; target baking and simulation unfinished",
                      {"source_caches": len(scenes), "source_records": sum(len(s.records) for s in scenes.values()),
                       "weapons_bound": len(bindings["weapons"]), "vehicles_bound": len(bindings["vehicles"]),
                       "conversion_complete": False})
    except inputs.InputCancelled:
        return Result(Status.CANCELLED, "bake_sandbox", "Cancelled; no partial sandbox state committed")
    except inputs.InputError as error:
        return Result(Status.INPUT_ERROR, "bake_sandbox", str(error))
    except OSError:
        return Result(Status.IO_ERROR, "bake_sandbox", "Unable to read source sandbox data")

def cook_audio(context: StageContext, cancellation: Cancellation) -> Result:
    """I6 source samples event loops pitch gain cancellation PWM banks."""
    return _unsupported("cook_audio", cancellation)

def cook_physical_cd(context: StageContext, cancellation: Cancellation) -> Result:
    """I6 deferred physical PCM CDDA separate CUE timing hashes."""
    return _unsupported("cook_physical_cd", cancellation)

def pack_banks(context: StageContext, cancellation: Cancellation) -> Result:
    """I7 fixed endian alignment bounded arithmetic bank residency."""
    return _unsupported("pack_banks", cancellation)

def link_candidate(context: StageContext, cancellation: Cancellation) -> Result:
    """I7 pinned code dependency linker flags private candidate."""
    return _unsupported("link_candidate", cancellation)

def verify_outputs(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 output upstream SHA and final candidate verification."""
    return _unsupported("verify_outputs", cancellation)

def cache_lookup(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 reject incomplete tampered stale completion stamps."""
    return _unsupported("cache_lookup", cancellation)

def cache_atomic_commit(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 validate then atomic publish with disk failure safety."""
    return _unsupported("cache_atomic_commit", cancellation)

def verify_parity(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 clean clean incremental canonical and final byte equality."""
    return _unsupported("verify_parity", cancellation)

def write_private_receipt(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 external machine-local provenance and exclusions."""
    return _unsupported("write_private_receipt", cancellation)

def cancel_children(context: StageContext, cancellation: Cancellation) -> Result:
    """I8 cancellation process cleanup no valid stamp."""
    return _unsupported("cancel_children", cancellation)

def export_source_review(context: StageContext, cancellation: Cancellation) -> Result:
    """P11 no media secrets identities history bypass publication hold."""
    return _unsupported("export_source_review", cancellation)

PIPELINE = (
    preflight,
    hash_inputs,
    extract_disc,
    extract_cache,
    normalize_pc,
    canonical_world,
    bake_vehicle_sprites,
    bake_world,
    cook_audio,
    pack_banks,
    link_candidate,
    verify_outputs,
    cache_atomic_commit,
)

def inspect_owned_inputs(plan: Plan, cancellation: Cancellation, progress=None) -> Result:
    """Inspect/hash sources without claiming conversion or creating output."""
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "inspect_inputs", "Cancelled; no output written")
    shape = validate_plan(plan)
    if shape.status != Status.OK:
        return shape
    context = StageContext(plan, progress=progress)
    result = preflight(context, cancellation)
    if result.status != Status.OK:
        return result
    result = hash_inputs(context, cancellation)
    if result.status != Status.OK:
        return result
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "inspect_inputs", "Cancelled; no output written")
    return Result(Status.OK, "inspect_inputs", "Input headers and hashes verified; conversion not complete",
                  {**result.payload, "input_manifest": context.state["input_manifest"],
                   "conversion_complete": False})


def run_pipeline(plan: Plan, cancellation: Cancellation, progress=None) -> Result:
    if cancellation.is_cancelled():
        return Result(Status.CANCELLED, "plan", "Cancelled; no files written")
    result = validate_plan(plan)
    if result.status != Status.OK:
        return result
    context = StageContext(plan, progress=progress)
    for stage in PIPELINE:
        if stage is extract_disc and "observations" in context.state:
            continue  # Extracted-folder inputs do not request disc extraction.
        if stage is normalize_pc and context.state.get("direct_pc_v7_reader"):
            continue  # The current canonical reader consumes original PC v7 directly.
        result = stage(context, cancellation)
        if result.status != Status.OK:
            return Result(result.status, result.stage, result.detail,
                          {**(result.payload or {}),
                           "source_manifest_digest": context.state.get("source_manifest_digest"),
                           "conversion_complete": False})
    return Result(Status.NOT_IMPLEMENTED, "completion", "No completion implementation")
