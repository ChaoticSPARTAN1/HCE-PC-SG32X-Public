"""Cook source effect dependencies and sampled RGBA sprite sequences."""

from contextlib import ExitStack
import hashlib
import json
from pathlib import Path

from . import bitmaps, cache, inputs, layouts, sandbox, tagrecords
from .gameplay import _fields, _global_records, _one, _record, _source


GROUPS = frozenset(('effe', 'proj', 'part', 'pctl', 'cont', 'ligh', 'deca'))
MAX_TEXTURE = 48
MAX_ATLAS = 4 << 20
SHIELD_NOISE_PATH = 'characters\\elite\\bitmaps\\plasma shield noise'
SHIELD_NOISE_SIDE = 16
SHIELD_NOISE_CHUNK_BYTES = 12 + SHIELD_NOISE_SIDE * SHIELD_NOISE_SIDE


def _links(fields):
    for field in fields:
        reference = field.get('dependency')
        if reference and reference['group']:
            yield field['name'], reference
        for record in field.get('records', ()):
            yield from _links(record)


def _text(fields, name):
    value = next(field['text_bytes_hex'] for field in fields if field['name'] == name)
    return bytes.fromhex(value).decode('ascii')


def _actor_bindings(document, schemas, cancelled):
    _, _, biped, fields, _ = _global_records(document, schemas, cancelled)
    graph = tagrecords.read_tag(document, fields['animation graph']['datum'], schemas, cancelled)
    data = _fields(graph.fields)
    clips = [{'id': index, 'name': _text(row, 'name'), 'frames': _one(_fields(row), 'frame count')}
             for index, row in enumerate(data['animations'])]

    def animations(rows):
        result = [_one(_fields(row), 'animation') for row in rows]
        if any(not -1 <= index < len(clips) for index in result):
            raise inputs.InputError('Actor animation slot refers outside the source graph')
        return result

    units = []
    for unit in data['units']:
        classes = []
        for row in _fields(unit)['weapons']:
            fields = _fields(row)
            classes.append({'name': _text(row, 'name'), 'hand_marker': _text(row, 'hand marker'),
                            'grip_marker': _text(row, 'grip marker'), 'animations': animations(fields['animations']),
                            'types': [{'label': _text(kind, 'label'),
                                       'animations': animations(_fields(kind)['animations'])}
                                      for kind in fields['weapon types']]})
        units.append({'label': _text(unit, 'label'), 'weapon_classes': classes})
    return {'biped': _source(biped), 'graph': _source(graph), 'clips': clips, 'units': units}


def _sprite_sequences(record):
    fields = _fields(record.fields)
    if record.group in ('part', 'cont'):
        count = (sum(_one(fields, name) for name in ('initial sequence count', 'looping sequence count',
                                                    'final sequence count')) if record.group == 'part' else
                 _one(fields, 'sequence count'))
        yield fields['bitmap'], _one(fields, 'first sequence index'), count, {
            name: fields[name] for name in ('animation rate', 'orientation', 'framebuffer blend function',
                                             'lifespan', 'minimum size', 'initial sequence count',
                                             'looping sequence count', 'final sequence count', 'flags',
                                             'radius animation', 'shader flags') if name in fields}
    elif record.group == 'pctl':
        for particle in fields['particle types']:
            for row in _fields(particle)['particle states']:
                state = _fields(row)
                yield state['bitmaps'], _one(state, 'sequence index'), 1, {
                    name: state[name] for name in ('duration bounds', 'transition time bounds', 'scale',
                                                  'animation rate', 'color 1', 'color 2', 'framebuffer blend function')}


def _emission_settings(record, *, ignore_bad_locations=False):
    fields = _fields(record.fields)
    if record.group == 'cont':
        return {'point_generation_rate': _one(fields, 'point generation rate'),
                'render_type': _one(fields, 'render type'),
                'texture_repeats': [_one(fields, name) for name in ('texture repeats u', 'texture repeats v')],
                'point_states': [_fields(row) for row in fields['point states']]}
    if record.group == 'proj':
        return {'attachments': [{**_fields(row), 'marker': _text(row, 'marker')}
                                for row in fields['attachments']]}
    if record.group != 'effe':
        return None

    locations = [_text(row, 'marker name') for row in fields['locations']]
    events = []
    for row in fields['events']:
        event = _fields(row)
        for key in ('parts', 'particles'):
            entries = []
            for item in event[key]:
                entry = _fields(item)
                location = _one(entry, 'location')
                if not -1 <= location < len(locations):
                    if ignore_bad_locations:
                        continue
                    raise inputs.InputError('FX event location is outside its source marker table')
                entries.append(entry)
            event[key] = entries
        events.append(event)
    return {'locations': locations, 'events': events, 'flags': fields['flags'],
            'loop_start_event': _one(fields, 'loop start event'), 'loop_stop_event': _one(fields, 'loop stop event')}


class SpriteCook:
    def __init__(self, schemas, external, cancelled):
        self.schemas, self.external, self.cancelled = schemas, external, cancelled
        self.atlas = bytearray()
        self.sequences = []
        self.sequence_ids = {}
        self.planes = {}

    def sequence(self, document, reference, index, *, early_frames=0):
        key = (document.observation.file.alias, reference['datum'], index)
        if key in self.sequence_ids:
            slot = self.sequence_ids[key]
            result = self.sequences[slot]
            present = {row['source_frame'] for row in result['frames'] + result.get('early_frames', [])}
            if all(i in present for i in range(min(early_frames, result.get('source_frame_count', 0)))):
                return slot
        else:
            result = {'alias': key[0], 'source': None, 'sequence': index, 'frames': []}
            slot = len(self.sequences)
            self.sequences.append(result)
            self.sequence_ids[key] = slot
        tag = tagrecords.read_tag(document, reference['datum'], self.schemas, self.cancelled)
        rows = _fields(tag.fields)['bitmap group sequence']
        result['source'] = _source(tag)
        if not 0 <= index < len(rows):
            result['unsupported'] = 'Original bitmap sequence is absent'
            return slot
        row = _fields(rows[index])
        frames = []
        for sprite in row['sprites']:
            item = _fields(sprite)
            frames.append((_one(item, 'bitmap index'), tuple(_one(item, side) for side in
                                                             ('left', 'top', 'right', 'bottom')),
                           tuple(item['registration point'])))
        if not frames:
            first, count = _one(row, 'first bitmap index'), _one(row, 'bitmap count')
            frames = [(first + i, None, None) for i in range(count)]
        result['source_frame_count'] = len(frames)
        if not frames:
            result['unsupported'] = 'Original sequence contains no 2D frames'
            return slot
        records = bitmaps.records(document, tag.datum, self.schemas, self.cancelled)
        samples = range(len(frames)) if len(frames) <= 4 else (0, len(frames) // 3, len(frames) * 2 // 3, len(frames) - 1)
        present = {row['source_frame'] for row in result['frames'] + result.get('early_frames', [])}
        # Preserve the existing sparse samples for long-lived effect consumers.
        # Tick-animated muzzle consumers also need their exact initial updates.
        pending = [(sample, result['frames']) for sample in samples if sample not in present]
        if early_frames:
            extra = result.setdefault('early_frames', [])
            pending += [(sample, extra) for sample in range(min(early_frames, len(frames)))
                        if sample not in present and sample not in samples]
        for sample, destination in pending:
            inputs._check_cancel(self.cancelled)
            number, uv, registration = frames[sample]
            frame = {'source_frame': sample, 'bitmap_index': number, 'source_uv': uv,
                     'source_registration_point': registration}
            destination.append(frame)
            if not 0 <= number < len(records):
                frame['unsupported'] = 'Original bitmap index is invalid'
                continue
            try:
                frame.update(self.frame(document, records[number], uv))
            except bitmaps.BitmapUnsupported as error:
                frame['unsupported'] = str(error)
        return slot

    def frame(self, document, record, uv):
        from PIL import Image

        key = (document.observation.file.alias, record.datum, record.index)
        if key not in self.planes:
            # Bound decoded plane retention independently of the output atlas.
            if len(self.planes) == 16:
                self.planes.clear()
            self.planes[key] = bitmaps.decode_plane(document, record, external=self.external, cancelled=self.cancelled)
        plane = self.planes[key]
        width, height = plane['width'], plane['height']
        image = Image.frombytes('RGBA', (width, height), plane['rgba'])
        bounds = (0, 0, width, height)
        if uv is not None:
            if not (0 <= uv[0] < uv[2] <= 1 and 0 <= uv[1] < uv[3] <= 1):
                raise bitmaps.BitmapUnsupported('Original sprite UV is outside the source plane')
            bounds = tuple(round(value * axis) for value, axis in zip(uv, (width, height) * 2, strict=True))
            if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                raise bitmaps.BitmapUnsupported('Original sprite UV resolves to an empty rectangle')
            image = image.crop(bounds)
        # Texture filtering samples RGB and alpha independently before blending.
        # RGBA resizing premultiplies alpha and would discard additive RGB.
        rgb = image.convert('RGB')
        rgb.thumbnail((MAX_TEXTURE, MAX_TEXTURE), Image.Resampling.LANCZOS)
        alpha = image.getchannel('A').resize(rgb.size, Image.Resampling.LANCZOS)
        image = rgb.convert('RGBA')
        image.putalpha(alpha)
        rgba = image.tobytes()
        if len(rgba) > MAX_ATLAS - len(self.atlas):
            raise inputs.InputError('Sampled FX atlas exceeds its conversion budget')
        offset = len(self.atlas)
        self.atlas.extend(rgba)
        return {'width': image.width, 'height': image.height, 'rgba_offset': offset, 'rgba_bytes': len(rgba),
                'source_rectangle': bounds, 'source_bytes_sha256': plane['source_sha256'],
                'source_rgba_sha256': plane['rgba_sha256'], 'rgba_sha256': hashlib.sha256(rgba).hexdigest()}


def _visit(document, roots, cook, nodes):
    pending = list(reversed(roots))
    alias = document.observation.file.alias
    while pending:
        inputs._check_cancel(cook.cancelled)
        reference = pending.pop()
        key = (alias, reference['datum'])
        if key in nodes or reference['group'] not in GROUPS:
            continue
        if len(nodes) >= 512:
            raise inputs.InputError('Weapon FX graph exceeds its dependency bound')
        record = tagrecords.read_tag(document, reference['datum'], cook.schemas, cook.cancelled)
        links = tuple(_links(record.fields))
        frames = []
        for bitmap, first, count, settings in _sprite_sequences(record):
            if bitmap['group'] != 'bitm' or count <= 0 or count > 64:
                frames.append({'binding': bitmap, 'first': first, 'count': count, 'source_settings': settings,
                               'unsupported': 'Original sequence binding has no bounded sprite range'})
                continue
            early = 3 if settings.get('flags', (0,))[0] & 8 else 0
            sequences = [cook.sequence(document, bitmap, index, early_frames=early)
                         for index in range(first, first + count)]
            frames.append({'sequences': sequences, 'source_settings': settings})
        node = {'alias': alias, 'record': _source(record), 'group': record.group,
                'links': [{'field': field, **dep} for field, dep in links], 'sprite_bindings': frames}
        emission = _emission_settings(record)
        if emission is not None:
            node['source_emission'] = emission
        nodes[key] = node
        pending.extend(dep for _, dep in reversed(links) if dep['group'] in GROUPS)


def _morton3d(x, y, z, bits):
    address = 0
    for bit in range(bits):
        address |= ((x >> bit) & 1) << (3 * bit)
        address |= ((y >> bit) & 1) << (3 * bit + 1)
        address |= ((z >> bit) & 1) << (3 * bit + 2)
    return address


def extract_shield_noise(document, schemas, external=None, cancelled=lambda: False):
    """Extract a deterministic 16x16 (0..15) tile from the owned 3D plasma shield noise bitmap."""
    tag = next((row for row in document.tags if row.group == 'bitm' and row.path == SHIELD_NOISE_PATH), None)
    if tag is None:
        raise inputs.InputError('Owned plasma shield noise bitmap is missing from source cache')
    records = bitmaps.records(document, tag.datum, schemas, cancelled)
    if not records:
        raise inputs.InputError('Owned plasma shield noise bitmap has no image record')
    record = records[0]
    if record.type != 1 or record.width != 32 or record.height != 32 or record.depth != 32:
        raise inputs.InputError('Owned plasma shield noise bitmap differs from the verified 32x32x32 volume')
    size = record.level_bytes(0)
    if size > record.bytes:
        raise inputs.InputError('Owned plasma shield noise payload exceeds its source record')
    if record.flags & 256:
        if external is None:
            raise inputs.InputError('External plasma shield noise bitmap requires its verified resource file')
        raw = external.read(record.offset, size)
    else:
        if record.offset < 2048 or record.offset + size > len(document.data):
            raise inputs.InputError('Owned plasma shield noise payload exceeds its source cache')
        raw = document.data[record.offset:record.offset + size]
    inputs._check_cancel(cancelled)
    if record.format == 3 and (record.flags & 8):
        # Xbox A8Y8 3D Morton-swizzled volume: Y luminance byte at even offsets.
        slice0 = [raw[_morton3d(x, y, 0, 5) * 2] for y in range(32) for x in range(32)]
    elif record.format == 11 and not (record.flags & 8):
        # PC linear A8R8G8B8 volume: R luminance byte at offset +2.
        slice0 = [raw[(y * 32 + x) * 4 + 2] for y in range(32) for x in range(32)]
    else:
        raise inputs.InputError('Owned plasma shield noise bitmap uses an unsupported source encoding')
    down = []
    for y in range(SHIELD_NOISE_SIDE):
        row0 = (2 * y) * 32
        row1 = (2 * y + 1) * 32
        for x in range(SHIELD_NOISE_SIDE):
            total = slice0[row0 + 2 * x] + slice0[row0 + 2 * x + 1] + slice0[row1 + 2 * x] + slice0[row1 + 2 * x + 1]
            down.append((total + 2) // 4)
    lo, hi = min(down), max(down)
    span = hi - lo
    if span <= 0:
        raise inputs.InputError('Owned plasma shield noise tile has zero dynamic range')
    tile = bytes(((value - lo) * 15 + span // 2) // span for value in down)
    return tile, {
        'source': {'datum': tag.datum, 'group': tag.group, 'path': tag.path},
        'cache_alias': document.observation.file.alias,
        'source_shape': [record.width, record.height, record.depth],
        'source_format': record.format,
        'source_bytes_sha256': hashlib.sha256(raw).hexdigest(),
        'width': SHIELD_NOISE_SIDE, 'height': SHIELD_NOISE_SIDE, 'max_level': 15,
        'min_source': lo, 'max_source': hi,
        'tile_sha256': hashlib.sha256(tile).hexdigest(),
        'tile_hex': tile.hex(),
    }


def pack_shield_noise(tile):
    import struct

    if not isinstance(tile, (bytes, bytearray)) or len(tile) != SHIELD_NOISE_SIDE * SHIELD_NOISE_SIDE:
        raise inputs.InputError('Shield noise tile must contain exactly 256 samples')
    if any(value > 15 for value in tile):
        raise inputs.InputError('Shield noise sample exceeds 4-bit range')
    return struct.pack('>4sI4B', b'SHN1', SHIELD_NOISE_CHUNK_BYTES,
                       SHIELD_NOISE_SIDE, SHIELD_NOISE_SIDE, 15, 0) + bytes(tile)


def bake_fx(observations, expected, schemas=None, cancelled=lambda: False):
    # A missing or mismatched decoder is not an unsupported source format.
    bitmaps.pillow_image()
    schemas = schemas or layouts.LayoutCatalog()
    selected = {row.file.alias: row for row in observations}
    aliases = tuple(dict.fromkeys(alias for alias, _ in sandbox.WEAPONS))
    documents = {alias: cache.read_cache(selected[alias], expected[alias], cancelled) for alias in aliases}
    bitmap = next(row for row in observations if row.file.resource_type == 1)
    nodes, weapons, grenades = {}, [], []
    with ExitStack() as stack:
        external = stack.enter_context(bitmaps.ResourceSession(bitmap, expected[bitmap.file.alias], cancelled))
        cook = SpriteCook(schemas, external, cancelled)
        for weapon_id, (alias, path) in enumerate(sandbox.WEAPONS):
            document = documents[alias]
            weapon = _record(document, path, 'weap', schemas, cancelled)
            fields = _fields(weapon.fields)
            triggers = []
            for trigger in fields['triggers']:
                row = _fields(trigger)
                bindings = [{'field': field, **dep} for field, dep in _links(trigger) if dep['group'] in GROUPS]
                _visit(document, bindings, cook, nodes)
                triggers.append({'projectile': row['projectile'], 'bindings': bindings})
            weapons.append({'id': weapon_id, 'alias': alias, 'weapon': _source(weapon), 'triggers': triggers,
                            'animation_weapon_label': _text(weapon.fields, 'label'), 'held_model': fields['model']})
        document = documents[aliases[0]]
        globals_record, fields, _, _, _ = _global_records(document, schemas, cancelled)
        for grenade_id, row in enumerate(fields['grenades']):
            projectile = _fields(row)['projectile']
            _visit(document, [projectile], cook, nodes)
            grenades.append({'id': grenade_id, 'projectile': projectile})
        _, shield_noise = extract_shield_noise(document, schemas, external, cancelled)
        actors = {alias: _actor_bindings(doc, schemas, cancelled) for alias, doc in documents.items()}
    atlas = bytes(cook.atlas)
    return atlas, {'schema': 2, 'source_cache_sha256': {alias: expected[alias] for alias in aliases},
                   'bitmap_resource_sha256': expected[bitmap.file.alias], 'globals': _source(globals_record),
                   'weapons': weapons, 'grenades': grenades, 'records': list(nodes.values()),
                   'sequences': cook.sequences, 'atlas_bytes': len(atlas), 'atlas_sha256': hashlib.sha256(atlas).hexdigest(),
                   'shield_noise': shield_noise,
                   'third_person': actors,
                   'scope': 'Source FX event, particle and trail settings with sampled RGBA frames, owned plasma '
                            'shield noise tile and third-person animation bindings. The native grenade subset is recorded separately.'}


def write_fx(bake, output, *, mounted=None):
    from .game_fx_packet import pack_grenade_fx

    atlas, receipt = bake
    output = Path(output)
    native, bindings = pack_grenade_fx(atlas, receipt)
    if mounted:
        packet, evidence = mounted
        bindings = {**bindings, 'legacy_sha256': bindings['sha256'], 'mounted': evidence}
        native += packet
        bindings.update(sha256=hashlib.sha256(native).hexdigest(), bytes=len(native))
    if receipt.get('shield_noise'):
        tile = bytes.fromhex(receipt['shield_noise']['tile_hex'])
        chunk = pack_shield_noise(tile)
        native += chunk
        bindings = {**bindings, 'shield_noise_bytes': len(chunk),
                    'shield_noise_sha256': hashlib.sha256(chunk).hexdigest()}
        bindings.update(sha256=hashlib.sha256(native).hexdigest(), bytes=len(native))
    receipt['native_grenade_fx'] = bindings
    (output / 'gameplay-fx.rgba').write_bytes(atlas)
    (output / 'grenade-fx.gfx').write_bytes(native)
    encoded = (json.dumps(receipt, indent=2) + '\n').encode('utf-8')
    (output / 'gameplay-fx-receipt.json').write_bytes(encoded)
    return hashlib.sha256(encoded).hexdigest()
