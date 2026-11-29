"""Convert owned map sources into private target packets in transaction staging."""

from collections import Counter
from dataclasses import fields, is_dataclass, replace
import hashlib
import json
import math
from pathlib import Path

from . import bitmaps, cache, collision, core, game_collision_certs, game_maps_packets as packets, game_sky, inputs
from . import ladder_geometry, materials, objective_modes, placements, spatial, teleporter_materials, teleporter_surfaces
from . import texturebake, visibility, world
from .layouts import LayoutCatalog, LOCK_SHA256


STAGE = 'bake_map_packs'


def _render_geometry(key, geometry):
    if key != 'deathisland':
        return geometry

    near_water = r'levels\b30\shaders\water'
    offshore = {r'levels\b30\shaders\underwater', r'levels\test\deathisland\shaders\distant water'}
    shoreline = [point for material in geometry.materials if material.shader_path == near_water
                 for point in material.positions]
    if not shoreline:
        return geometry
    cx, cy = ((min(p[axis] for p in shoreline) + max(p[axis] for p in shoreline)) / 2 for axis in range(2))
    # Keep the near-water band and the adjoining submerged shoreline faces.
    limit = math.ceil(max(math.hypot(x - cx, y - cy) for x, y, _ in shoreline)) + 64
    # Keep shared vertices fixed wherever an offshore batch meets other geometry.
    fixed = {point for material in geometry.materials if material.shader_path not in offshore
             for point in material.positions}

    def compress(point):
        x, y, z = point
        dx, dy = x - cx, y - cy
        radius = math.hypot(dx, dy)
        if radius <= limit or point in fixed:
            return point
        scale = (limit + (radius - limit) / 8) / radius
        return cx + dx * scale, cy + dy * scale, z

    materials = tuple(replace(material, positions=tuple(map(compress, material.positions)))
                      if material.shader_path in offshore else material for material in geometry.materials)
    return replace(geometry, materials=materials)


def _file_sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _encode_record(value):
    if is_dataclass(value):
        return {field.name: getattr(value, field.name) for field in fields(value)}
    raise TypeError(f'Unexpected map record type: {type(value).__name__}')


def _write_json(path, value, cancelled):
    encoder = json.JSONEncoder(default=_encode_record, ensure_ascii=True, allow_nan=False,
                               sort_keys=True, separators=(',', ':'))
    with path.open('x', encoding='ascii', newline='\n') as out:
        chunks = []
        for part in encoder.iterencode(value):
            chunks.append(part)
            if len(chunks) == 8192:
                inputs._check_cancel(cancelled)
                out.write(''.join(chunks))
                chunks.clear()
        inputs._check_cancel(cancelled)
        out.write(''.join(chunks) + '\n')


def _write_packet(path, data, cancelled):
    with path.open('xb') as out:
        for offset in range(0, len(data), 1 << 20):
            inputs._check_cancel(cancelled)
            out.write(data[offset:offset + (1 << 20)])


def _staging_root(context):
    xbox, pc, destination = inputs._paths(context.plan)
    raw = context.state.get('game_output')
    if not isinstance(raw, (str, Path)):
        raise inputs.InputError('An explicit game transaction staging directory is required')
    path = Path(raw).absolute()
    inputs._reject_reparse(path)
    stage = path.resolve(strict=True)
    if (not stage.is_dir() or stage == destination or stage.is_relative_to(destination) or
            destination.is_relative_to(stage) or any(stage.is_relative_to(source) or
            source.is_relative_to(stage) for source in (xbox, pc))):
        raise inputs.InputError('Game staging must be separate from final output and owned inputs')
    inputs._protect_project_roots((xbox, pc), stage)
    return stage


def _material_records(document, geometry, schemas, cancelled):
    datums = {material.shader_datum for material in geometry.materials if material.shader_datum != 0xFFFFFFFF}
    shaders = tuple(materials.read_shader(document, datum, schemas, cancelled) for datum in sorted(datums))
    bitmaps_by_datum = {datum for shader in shaders for datum in shader.bitmap_datums}
    if geometry.lightmap_bitmap_datum != 0xFFFFFFFF:
        bitmaps_by_datum.add(geometry.lightmap_bitmap_datum)
    records = {datum: bitmaps.records(document, datum, schemas, cancelled) for datum in sorted(bitmaps_by_datum)}
    return shaders, records


def _measure_legacy_layout(files):
    # Current diagnostic builder reserves 128 KiB then aligns packet starts to 64 KiB.
    end = 0x20000
    for name in ('world.bin', 'textures.bin', 'world.bvh', 'navigation.ncb', 'spawns.bin'):
        if name in files:
            end = ((end + 0xFFFF) & ~0xFFFF) + files[name]['bytes']
    return {'diagnostic_rom_bytes': (end + 0x1FFFF) & ~0x1FFFF,
            'diagnostic_unbanked_fits': end <= 0x400000,
            'unbanked_limit_bytes': 0x400000,
            'scope': 'Current packet alignment with diagnostic code reserve, before game sprites, audio or other maps'}


def _bake_one(folder, map_id, observation, expected, external, schemas, cancelled, progress, *, textures):
    key, label, edition = inputs.MAPS[map_id]
    alias = observation.file.alias
    folder.mkdir()
    document = cache.read_cache(observation, expected, cancelled, progress)
    source_geometry = world.decode_geometry(document, schemas, cancelled)
    source_regions = world._regions(document, schemas)
    source_visibility = visibility.decode_visibility(document, schemas, cancelled)
    source_collision = collision.decode_collision(document, schemas, cancelled)
    source_placements = placements.decode_placements(document, schemas, cancelled)
    if not len(source_geometry) == len(source_regions) == len(source_visibility) == len(source_collision) == 1:
        raise inputs.InputError('The native map format currently requires one source BSP')
    geometry, region, visible, solid = (values[0] for values in
                                       (source_geometry, source_regions, source_visibility, source_collision))
    if (geometry.datum != region.datum or geometry.datum != visible.datum or geometry.datum != solid.datum or
            len(geometry.surfaces) != len(visible.surface_owners) or len(solid.trees) != 1):
        raise inputs.InputError('Source geometry, visibility and collision record identities disagree')
    biped = packets.biped_camera(document, schemas)
    shaders, bitmap_records = _material_records(document, geometry, schemas, cancelled)
    teleporter_visuals = teleporter_surfaces.read_surfaces(document, geometry, schemas, cancelled)
    teleporter_texture_sources, neutral_faces = teleporter_materials.prepare_chicago(
        document, teleporter_visuals, schemas, external, cancelled) if textures else ([], frozenset())
    neutral_world_sources, neutral_world_faces = teleporter_materials.find_neutral_world_faces(
        document, geometry, schemas, external, cancelled) if textures else ([], frozenset())
    neutral_faces = neutral_faces | neutral_world_faces
    render_geometry = _render_geometry(key, geometry)
    world_blob, flat_words, raw_materials, geometry_meta = packets.world_packet(
        render_geometry, region, schemas, source_placements.players, biped,
        battle_creek=key == 'beavercreek', cancelled=cancelled, neutral_faces=neutral_faces)
    # Use coarser leaves on heavy maps (>6,000 triangles) to cut BVH node traversal overhead.
    bvh_leaf_size = 16 if len(render_geometry.surfaces) > 6000 else 8
    hierarchy = spatial.build_world_bvh(world_blob, cancelled=cancelled, leaf_size=bvh_leaf_size)
    navigation, nodes, planes = packets.navigation_packet(
        solid.trees[0], cancelled, solid.materials, leaf_clusters=solid.render_leaf_clusters)
    navigation, certificates, certificate_receipt = game_collision_certs.build(
        solid.trees[0], navigation, nodes, planes, source_placements.players, biped, cancelled)
    grounded_starts = []
    spawns, accepted, rejected = packets.spawn_packet(
        source_placements.players, biped, nodes, planes, cancelled, certificates, solid.trees[0], grounded_starts)
    slayer = [i for i in accepted if packets.SLAYER_TYPES.intersection(source_placements.players[i]['game_types'])]
    if len(slayer) < 4:
        raise inputs.InputError('Fewer than four source Slayer starts pass the standing collision guard')
    assets = {'world.bin': world_blob, 'world.bvh': hierarchy.binary(),
              'navigation.ncb': navigation, 'spawns.bin': spawns}
    assets['objectives.ctf'] = objective_modes.objectives_packet(
        source_placements.objectives, [source_placements.players[i] for i in accepted], document, schemas, cancelled)
    teleports, teleport_records = packets.teleporter_packet(source_placements.objectives, biped, nodes, planes)
    if teleports:
        assets['teleporters.tlp'] = teleports
    ladders, ladder_records = ladder_geometry.ladder_packet(solid.trees[0], cancelled)
    if ladders:
        assets['ladders.ldr'] = ladders
    face_records = None
    masked_faces = frozenset()
    sky_meta = {'included': False, 'reason': 'Sky atlas requires a shared texture palette'}
    texture_meta = {'included': False, 'reason': 'Texture charts omitted by explicit diagnostic selection'}
    if textures:
        progress(alias + ' source charts', 0, len(geometry.surfaces))
        baked = texturebake.bake_world_patches(document, geometry, schemas, flat_words, 16,
                                               palette_budget=241,
                                               external=external, cancelled=cancelled,
                                               neutral_faces=neutral_faces)
        assets['textures.bin'] = packets.texture_packet(baked)
        face_records = baked.face_records
        masked_faces = frozenset(
            row['source_face'] for row in face_records
            if (row['flags'] & 1) or row['base_offset'] == texturebake.MISSING or row['baked_offset'] == texturebake.MISSING
        )
        texture_meta = {**baked.quality, 'included': True, 'palette_rgb555': baked.palette_rgb555,
                        'unsupported_reasons': dict(Counter(row['unsupported_reason'] for row in face_records
                                                            if row['unsupported_reason']))}
        progress(alias + ' source charts', len(geometry.surfaces), len(geometry.surfaces))
        progress(alias + ' source sky', 0, 1)
        sky, sky_meta = game_sky.bake_sky(document, schemas, external, baked.palette_rgb555, cancelled)
        if sky is not None:
            assets['sky.bin'] = sky
        progress(alias + ' source sky', 1, 1)
    assets['world.bvh'] = spatial.attach_bvh3_culling(
        assets['world.bvh'],
        world_blob,
        vis_pvs_rows=visible.pvs_rows,
        face_clusters=visible.surface_owners,
        masked_faces=masked_faces,
        texture_packet=assets.get('textures.bin'),
        cancelled=cancelled,
    )
    for name, data in assets.items():
        _write_packet(folder / name, data, cancelled)
    raw_bsp = memoryview(document.data)[region.file_offset:region.file_offset + region.bytes]
    if hashlib.sha256(raw_bsp).hexdigest() != geometry.source_sha256:
        raise inputs.InputError('Source BSP bytes changed during map conversion')
    _write_packet(folder / 'bsp-source.bin', raw_bsp, cancelled)
    _write_json(folder / 'source-records.json', {'geometry': geometry, 'raw_material_records_hex': raw_materials,
                'shaders': shaders, 'bitmap_records': bitmap_records, 'visibility': visible, 'collision': solid,
                'placements': source_placements, 'texture_faces': face_records,
                'ladders': ladder_records,
                'teleporter_visuals': teleporter_visuals,
                'teleporter_texture_sources': teleporter_texture_sources,
                'neutral_world_shaders': neutral_world_sources}, cancelled)
    files = {path.name: {'bytes': path.stat().st_size, 'sha256': _file_sha256(path)}
             for path in sorted(folder.iterdir())}
    receipt = {
        'schema': 1, 'id': map_id, 'key': key, 'label': label, 'edition': edition,
        'source_alias': alias, 'source_sha256': expected, 'source_bsp_datum': geometry.datum,
        'source_bsp_sha256': geometry.source_sha256, 'layout_lock_sha256': LOCK_SHA256,
        'geometry': geometry_meta, 'visibility': visible.summary(), 'collision': solid.summary(),
        'capsule_certificates': certificate_receipt,
        'placements': source_placements.summary(), 'biped': biped, 'teleporters': teleport_records,
        'ladders': {'contours': len(ladder_records),
                    'source_faces': sum(len(row['surface_ids']) for row in ladder_records)},
        'teleporter_visuals': {
            'embedded_faces': sum(len(row['faces']) for row in teleporter_visuals['embedded']),
            'scenery_instances': len(teleporter_visuals['instances']),
            'source_materials': len(teleporter_visuals['transparent_shaders']),
            'neutral_additive_faces': sorted(neutral_faces),
            'runtime_included': False,
        },
        'spawns': {'source_count': len(source_placements.players), 'eligible_indices': accepted,
                   'eligible_slayer_indices': slayer, 'rejected': rejected, 'grounded': grounded_starts, 'record_bytes': 32,
                   'position': 'Original XY and facing with standing camera height. Grounded rows rest the capsule on their original walkable face.',
                   'heading': 'uint32 full-turn yaw. Forward cos,sin,0 and right sin,-cos,0',
                   'mode_policy': 'Unchanged source enums. Slayer accepts 2, 12, 13 or 14. NONE alone excludes.'},
        'bvh': {'nodes': len(hierarchy.nodes), 'depth': hierarchy.max_depth, 'leaf_size': hierarchy.leaf_size},
        'textures': texture_meta, 'sky': sky_meta, 'files': files, 'legacy_layout': _measure_legacy_layout(files),
        'runtime': {'validated': False, 'kind': 'Map packets for candidate linking'},
    }
    _write_json(folder / 'map-receipt.json', receipt, cancelled)
    return receipt


def bake_map_packs(context, cancellation):
    """Write one set of per-map packets to the caller-owned staging transaction."""
    if not isinstance(context, core.StageContext):
        return core.Result(core.Status.INVALID_ARGUMENT, STAGE, 'Game stage context required')
    context.state.pop('game_map_packs', None)
    cancelled = cancellation.is_cancelled
    alias = 'input inventory'
    try:
        inputs._check_cancel(cancelled)
        stage = _staging_root(context)
        textures = context.state.get('game_map_textures', True)
        if type(textures) is not bool or (not textures and not context.plan.diagnostic_subset):
            raise inputs.InputError('Only an explicit diagnostic subset may omit source texture charts')
        if 'input_manifest' not in context.state or 'observations' not in context.state:
            result = core.hash_inputs(context, cancellation)
            if result.status != core.Status.OK:
                return result
        hashes = {entry['alias']: entry['sha256'] for entry in context.state['input_manifest']['files']}
        observations = {obs.file.alias: obs for obs in context.state['observations']}
        maps = [(map_id, f'{inputs.MAPS[map_id][2]}/{inputs.MAPS[map_id][0]}.map')
                for map_id in sorted(context.plan.maps)]
        if any(name not in observations or name not in hashes for _, name in maps):
            raise inputs.InputError('Map selection lacks its pinned source identity')
        resource = observations.get('pc/bitmaps.map')
        if resource is None or resource.file.alias not in hashes:
            raise inputs.InputError('A verified source PC bitmap resource is required')
        progress = context.progress or (lambda name, completed, total: None)
        schemas = LayoutCatalog()
        codec = bitmaps.codec_identity() if textures else None
        map_folder = stage / 'maps'
        inputs._reject_reparse(map_folder)
        map_folder.mkdir()
        receipts = []
        with bitmaps.ResourceSession(resource, hashes[resource.file.alias], cancelled) as external:
            for map_id, alias in maps:
                progress('Map packet conversion', len(receipts), len(maps))
                receipts.append(_bake_one(map_folder / inputs.MAPS[map_id][0], map_id, observations[alias],
                                          hashes[alias], external, schemas, cancelled, progress, textures=textures))
        inputs._check_cancel(cancelled)
        if textures and bitmaps.codec_identity() != codec:
            raise inputs.InputError('Bitmap codec changed during map conversion')
        aggregate = {'schema': 1, 'source_manifest_digest': context.state.get('source_manifest_digest'),
                     'layout_lock_sha256': LOCK_SHA256, 'bitmap_codec': codec,
                     'maps': [{'id': r['id'], 'key': r['key'], 'label': r['label'], 'edition': r['edition'],
                               'receipt_sha256': _file_sha256(map_folder / r['key'] / 'map-receipt.json'),
                               'files': r['files'], 'geometry': r['geometry'], 'bvh': r['bvh'],
                               'source_sky_baked': r['sky']['included'],
                               'legacy_layout': r['legacy_layout']} for r in receipts],
                     'render_faces': sum(r['geometry']['triangles'] for r in receipts),
                     'all_19_maps': len(receipts) == len(inputs.MAPS),
                     'texture_charts_included': textures, 'playable_roms': 0}
        _write_json(map_folder / 'map-packs.json', aggregate, cancelled)
        context.state['game_map_packs'] = aggregate
        progress('Map packet conversion', len(receipts), len(maps))
        return core.Result(core.Status.OK, STAGE, f'Converted {len(receipts)} owned map packet sets', aggregate)
    except inputs.InputCancelled:
        return core.Result(core.Status.CANCELLED, STAGE, 'Map conversion cancelled before transaction commit')
    except (inputs.InputError, bitmaps.BitmapUnsupported) as error:
        return core.Result(core.Status.INPUT_ERROR, STAGE, f'{alias}: {error}')
    except OSError:
        return core.Result(core.Status.IO_ERROR, STAGE, f'{alias}: map staging read/write failed')
