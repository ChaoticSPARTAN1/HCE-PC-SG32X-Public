"""Build big-endian world, navigation, spawn and texture packets."""

from collections import Counter
import math
import struct

from . import inputs, source_math, texturebake, world


Q30 = 1 << 30
NAV_MARGIN = 4
NAV_COORDINATE_BOUND = 1 << 27
SLAYER_TYPES = frozenset((2, 12, 13, 14))
CTF_TYPES = frozenset((1, 12))


def fixed(value, bits=16):
    if not math.isfinite(value):
        raise inputs.InputError("Map fixed-point value is not finite")
    word = round(value * (1 << bits))
    if not -(1 << 31) <= word < (1 << 31):
        raise inputs.InputError("Map value exceeds the fixed-point storage domain")
    return word


def biped_camera(document, schemas):
    """Read the multiplayer unit binding and its original dimensions."""
    globals_tags = [tag for tag in document.tags if tag.group == 'matg']
    if len(globals_tags) != 1:
        raise inputs.InputError("One multiplayer globals tag is required")
    layout = schemas.layout('Globals')
    field = layout.field('multiplayer information')
    info = schemas.layout(field.definition['struct'])
    count, address = world._reflexive(document.read_tag, globals_tags[0].address + field.offset,
                                      info.bytes, maximum=32767)
    if count != 1:
        raise inputs.InputError("One source multiplayer information entry is required")
    datum = struct.unpack('<I', document.read_tag(address + info.field('unit').offset + 12, 4))[0]
    tag = world._dependency(document, datum, 'bipd')
    if tag is None:
        raise inputs.InputError("Source multiplayer biped is missing")
    biped = schemas.layout('Biped')
    fields = ('camera field of view', 'standing camera height', 'crouching camera height',
              'standing collision height', 'collision radius', 'maximum slope angle')
    values = {name: struct.unpack('<f', document.read_tag(tag.address + biped.field(name).offset, 4))[0]
              for name in fields}
    world._finite(tuple(values.values()))
    if not 0 <= values['maximum slope angle'] < math.pi/2:
        raise inputs.InputError('Source biped maximum walkable slope is invalid')
    radius, height = values['collision radius'], values['standing collision height']
    eye = values['standing camera height']
    if not 0 < radius <= height / 2 or not 0 < eye <= height or not 0 < values['camera field of view'] < math.pi:
        raise inputs.InputError("Source multiplayer biped dimensions or field of view are invalid")
    return {'datum': datum, 'path': tag.path, **values,
            'radius_q16': math.ceil(radius * 65536),
            'halfsegment_q16': math.ceil((height / 2 - radius) * 65536),
            'eye_to_center_q16': math.ceil((eye - height / 2) * 65536)}


def navigation_packet(tree, cancelled, materials=None, leaf_clusters=None):
    """Preserve partition planes, optionally binding materials and NCB2 leaf clusters."""
    if not 0 < len(tree.nodes3d) <= 65535 or not 0 < len(tree.planes) <= 65535:
        raise inputs.InputError("Source collision tree exceeds NCB1 count limits")
    planes = []
    for nx, ny, nz, distance in tree.planes:
        inputs._check_cancel(cancelled)
        normal = tuple(fixed(value, 30) for value in (nx, ny, nz))
        dist = fixed(distance)
        norm_error = abs(sum(value * value for value in normal) - (1 << 60))
        if (any(abs(value) > Q30 for value in normal) or norm_error > 1 << 38 or
                abs(dist) > NAV_COORDINATE_BOUND):
            raise inputs.InputError("Source plane exceeds the reviewed NCB1 domain")
        planes.append((*normal, dist))

    use_ncb2 = leaf_clusters is not None and len(leaf_clusters) > 0
    if use_ncb2:
        if len(leaf_clusters) > 0x7FFFFFFF:
            raise inputs.InputError("Source render leaf count exceeds NCB2 limits")

        def terminal(child):
            if child == 0xFFFFFFFF:
                return 0xFFFFFFFF
            if child & 0x80000000:
                leaf = child & 0x7FFFFFFF
                if leaf >= len(leaf_clusters):
                    raise inputs.InputError("Source collision leaf exceeds NCB2 leaf cluster table")
                return 0x80000000 | leaf
            return child
    else:
        def terminal(child):
            return 0x80000000 if child & 0x80000000 and child != 0xFFFFFFFF else child

    nodes = tuple((plane, terminal(back), terminal(front)) for plane, back, front in tree.nodes3d)
    header_bytes = 64 if use_ncb2 else 32
    plane_offset = header_bytes + 12 * len(nodes)
    plane_materials = b''
    if materials is not None:
        candidates = [set() for _ in planes]
        for plane, _, _, _, material in tree.surfaces:
            inputs._check_cancel(cancelled)
            value = materials[material][3] if material >= 0 else 255
            candidates[plane & 0x7FFFFFFF].add(value if 0 <= value < 33 else 255)
        plane_materials = bytes(next(iter(row)) if len(row) == 1 else 255 for row in candidates)
    version = 2 if materials is not None else 1
    if not use_ncb2:
        total = plane_offset + 16 * len(planes) + len(plane_materials)
        packet = bytearray(struct.pack('>8I', 0x4E434231, version, len(nodes), len(planes),
                                       32, plane_offset, total, NAV_MARGIN))
        packet.extend(b''.join(struct.pack('>3I', *node) for node in nodes))
        packet.extend(b''.join(struct.pack('>4i', *plane) for plane in planes))
        packet.extend(plane_materials)
        return bytes(packet), nodes, tuple(planes)

    after_materials = plane_offset + 16 * len(planes) + len(plane_materials)
    leaf_cluster_offset = (after_materials + 3) & ~3
    leaf_words = struct.pack(
        f'>{len(leaf_clusters)}H',
        *(cluster if isinstance(cluster, int) and 0 <= cluster < 0xFFFF else 0xFFFF
          for cluster in leaf_clusters),
    )
    leaf_pad = (-len(leaf_words)) & 3
    total = leaf_cluster_offset + len(leaf_words) + leaf_pad
    packet = bytearray(struct.pack(
        '>16I', 0x4E434232, version, len(nodes), len(planes),
        header_bytes, plane_offset, total, NAV_MARGIN,
        0, 0, 0, 0, len(leaf_clusters), leaf_cluster_offset, 0, 0))
    packet.extend(b''.join(struct.pack('>3I', *node) for node in nodes))
    packet.extend(b''.join(struct.pack('>4i', *plane) for plane in planes))
    packet.extend(plane_materials)
    packet.extend(bytes(leaf_cluster_offset - after_materials))
    packet.extend(leaf_words)
    packet.extend(bytes(leaf_pad))
    return bytes(packet), nodes, tuple(planes)


def _standing_clear(nodes, planes, eye, biped, certificates=None):
    """Evaluate the zero-length NCB1/NCB2 sweep with the native visit/stack bounds."""
    center = (*eye[:2], eye[2] - biped['eye_to_center_q16'])
    radius = biped['radius_q16']
    halfsegment = biped['halfsegment_q16']
    if any(abs(v) > NAV_COORDINATE_BOUND for v in center) or radius > 262144 or halfsegment > 524288:
        return False
    stack = [(0, 0)]
    remaining = len(nodes) * 4 + 64
    while stack:
        child, terminal_edge = stack.pop()
        remaining -= 1
        if remaining < 0 or len(stack) >= 64:
            return False
        if child == 0xFFFFFFFF:
            if certificates and any(axis.separates(center, radius + NAV_MARGIN, halfsegment)
                                    for axis in certificates.get(terminal_edge, ())):
                continue
            return False
        if child & 0x80000000:
            continue
        plane, back, front = nodes[child]
        nx, ny, nz, distance = planes[plane]
        projection = nx * center[0] + ny * center[1] + nz * center[2] - distance * Q30
        support = (radius + NAV_MARGIN) * Q30 + halfsegment * abs(nz)
        if projection <= support:
            stack.append((back, child * 2))
        if projection >= -support:
            stack.append((front, child * 2 + 1))
        if len(stack) > 64:
            return False
    return True


def camera_for_start(start, biped):
    a = start['facing']
    sine, cosine = fixed(math.sin(a), 30), fixed(math.cos(a), 30)
    x, y, z = start['position']
    eye = fixed(x), fixed(y), fixed(z + biped['standing camera height'])
    return (*eye, sine, -cosine, 0, 0, 0, Q30, cosine, sine, 0)


def _spawn_floor_faces(tree, minimum_normal_z, cancelled):
    floors = []
    surfaces = []
    for i, surface in enumerate(tree.surfaces):
        inputs._check_cancel(cancelled)
        plane = surface[0] & 0x7fffffff
        sign = -1 if surface[0] & 0x80000000 else 1
        nx, ny, nz, distance = (sign * v for v in tree.planes[plane])
        norm = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nz == 0:
            continue
        vertices = tuple(pt[:2] for _, pt in tree.polygon_vertices(i, cancelled))
        xs, ys = zip(*vertices)
        face = (i, plane, nx / norm, ny / norm, nz / norm, distance / norm,
                      (min(xs), max(xs), min(ys), max(ys)), vertices)
        surfaces.append(face)
        if nz >= minimum_normal_z * norm:
            floors.append(face)
    return floors, surfaces


def _inside_spawn_floor(x, y, vertices):
    positive = negative = False
    for (x0, y0), (x1, y1) in zip(vertices, vertices[1:] + vertices[:1]):
        cross = (x1-x0) * (y-y0) - (y1-y0) * (x-x0)
        positive |= cross > 0
        negative |= cross < 0
        if positive and negative:
            return False
    return positive or negative


def _grounded_spawn(start, eye, biped, faces, nodes, planes, certificates):
    x, y, foot = start['position']
    radius = biped['radius_q16']
    nearest = None
    floors, surfaces = faces
    for face in floors:
        index, plane, nx, ny, nz, d, (xmin, xmax, ymin, ymax), polygon = face
        if not xmin <= x <= xmax or not ymin <= y <= ymax or not _inside_spawn_floor(x, y, polygon):
            continue
        floor = (d - nx*x - ny*y) / nz
        key = (abs(floor-foot), index)
        if nearest is None or key < nearest[0]:
            nearest = (key, face, floor)
    if nearest is None:
        return None
    _, (index, plane, nx, ny, nz, _, _, polygon), floor = nearest
    if floor > foot:
        max_step = (radius / 65536) * (1 / math.cos(biped['maximum slope angle']) - 1)
        if floor - foot > max_step:
            return None
        # A below-floor marker can settle on this face only with an unobstructed vertical projection.
        for _, other, ax, ay, az, offset, bounds, outline in surfaces:
            if other == plane:
                continue
            x0, x1, y0, y1 = bounds
            if x0 <= x <= x1 and y0 <= y <= y1 and _inside_spawn_floor(x, y, outline):
                height = (offset - ax*x - ay*y) / az
                if foot < height < floor:
                    return None
    xq, yq = eye[0] / 65536, eye[1] / 65536
    rr = (radius + NAV_MARGIN) / 65536
    if not _inside_spawn_floor(xq - rr*nx, yq - rr*ny, polygon):
        return None
    # The lower sphere is tangent to the finite inclined face. Keep authored XY and heading.
    # Quantize outward both against the original plane and its stored Q30 counterpart.
    z = ((floor - ((xq-x)*nx + (yq-y)*ny) / nz) * 65536 +
         (radius + NAV_MARGIN) / nz + biped['halfsegment_q16'] + biped['eye_to_center_q16'])
    qx, qy, qz, qd = planes[plane]
    if qz < 0:
        qx, qy, qz, qd = -qx, -qy, -qz, -qd
    if qz <= 0:
        return None
    min_center = (qd*Q30 - qx*eye[0] - qy*eye[1] + (radius+NAV_MARGIN)*Q30) // qz + 1
    raised = max(math.ceil(z) + 1, min_center + biped['halfsegment_q16'] + biped['eye_to_center_q16'])
    candidate = (eye[0], eye[1], raised)
    if raised <= eye[2] or not _standing_clear(nodes, planes, candidate, biped, certificates):
        return None
    # The nearby lower stationary pose must already touch the same floor's expanded halfspace.
    # This is the vertical quantization difference between source and serialized supports.
    lower = (eye[0], eye[1], min_center + biped['halfsegment_q16'] + biped['eye_to_center_q16'] - 1)
    if _standing_clear(nodes, planes, lower, biped, certificates):
        return None
    return candidate, index, plane


def spawn_packet(starts, biped, nodes, planes, cancelled, certificates=None, tree=None, grounded=None):
    floors = None
    rows, accepted, rejected = [], [], []
    for index, start in enumerate(starts):
        inputs._check_cancel(cancelled)
        if start['bsp'] != 0:
            rejected.append({'index': index, 'reason': 'Start has no binding to this BSP'})
            continue
        eye = camera_for_start(start, biped)[:3]
        if not _standing_clear(nodes, planes, eye, biped, certificates):
            if tree is not None and floors is None:
                floors = _spawn_floor_faces(tree, math.cos(biped['maximum slope angle']), cancelled)
            support = _grounded_spawn(start, eye, biped, floors, nodes, planes, certificates) if floors else None
            if not support:
                rejected.append({'index': index, 'reason': 'No clear standing capsule at the authored start or its walkable support'})
                continue
            supported_eye, face, plane = support
            if grounded is not None:
                grounded.append({'index': index, 'face': face, 'plane': plane, 'lift_q16': supported_eye[2] - eye[2]})
            eye = supported_eye
        yaw = round(start['facing'] / math.tau * (1 << 32)) & 0xFFFFFFFF
        rows.append(struct.pack('>3iIhh4HI', *eye, yaw, start['bsp'], start['team'],
                                *start['game_types'], index))
        accepted.append(index)
    body = b''.join(rows)
    return struct.pack('>4s3I', b'SPN1', 1, 16 + len(body), len(rows)) + body, accepted, rejected


def ctf_packet(objectives, starts):
    homes = [None, None]
    for row in objectives:
        if row['type'] != 0 or row['usage_id'] not in (0, 1):
            continue
        team = row['usage_id']
        if homes[team] is not None:
            raise inputs.InputError('Multiple source flag homes for one team')
        homes[team] = tuple(map(fixed, row['position']))
    if None in homes or homes[0] == homes[1]:
        raise inputs.InputError('Capture the Flag requires distinct original flag homes')
    if any(sum(start['team'] == team and bool(CTF_TYPES.intersection(start['game_types']))
               for start in starts) < 2 for team in range(2)):
        raise inputs.InputError('Capture the Flag requires two validated source starts per team')
    return struct.pack('>4sII6i', b'CTF1', 1, 36, *homes[0], *homes[1])


def teleporter_packet(objectives, biped, nodes, planes):
    pairs = {}
    order = []
    for marker in objectives:
        kind = marker['type']
        if kind not in (6, 7):
            continue
        pair = pairs.setdefault(marker['usage_id'], {})
        if kind in pair:
            raise inputs.InputError('Duplicate source teleporter endpoint')
        pair[kind] = marker
        if kind == 6:
            order.append(marker['usage_id'])
    if len(pairs) > 32:
        raise inputs.InputError('Source teleporter count exceeds the native profile')
    offsets = sorted(((forward, up) for forward in range(-4, 5) for up in range(-4, 5)),
                     key=lambda offset: (sum(v * v for v in offset), abs(offset[0]), -offset[1], -offset[0]))
    rows, records = [], []
    if any(set(pair) != {6, 7} or not 0 <= channel <= 65535 for channel, pair in pairs.items()):
        raise inputs.InputError('Unpaired or invalid source teleporter channel')
    for channel in order:
        pair = pairs[channel]
        sender, receiver = pair[6], pair[7]
        entrance = camera_for_start(sender, biped)[:3]
        source = tuple(map(fixed, sender['position']))
        nominal = camera_for_start(receiver, biped)[:3]
        yaw = receiver['facing']
        destination = None
        for forward, up in offsets:
            step = forward * 8192
            candidate = (nominal[0] + round(step * math.cos(yaw)),
                         nominal[1] + round(step * math.sin(yaw)), nominal[2] + up * 8192)
            if _standing_clear(nodes, planes, candidate, biped):
                destination = candidate
                break
        if destination is None:
            raise inputs.InputError(f'Source teleporter {channel} has no nearby standing clearance')
        relative_yaw = round((yaw - sender['facing']) * (1 << 32) / math.tau) & 0xFFFFFFFF
        rows.append(struct.pack('>6i2I2H', *source, *destination, relative_yaw, 0, channel, 0))
        records.append({'channel': channel, 'sender': sender, 'receiver': receiver,
                        'entry_eye_q16': entrance, 'exit_eye_q16': destination,
                        'entry_feet_q16': source, 'relative_yaw_turn32': relative_yaw,
                        'exit_adjustment_q16': tuple(a - b for a, b in zip(destination, nominal))})
    if not rows:
        return None, records
    return struct.pack('>4s3I', b'TLP2', 2, 16 + 36 * len(rows), len(rows)) + b''.join(rows), records


def _material_lights(region, schemas):
    layout = schemas.layout('ScenarioStructureBSP')
    lightmap = schemas.layout('ScenarioStructureBSPLightmap')
    material = schemas.layout('ScenarioStructureBSPMaterial')
    count, address = world._reflexive(region.read, region.root + layout.field('lightmaps').offset,
                                      lightmap.bytes)
    for index in range(count):
        light_address = address + index * lightmap.bytes
        size, start = world._reflexive(region.read, light_address + lightmap.field('materials').offset,
                                        material.bytes)
        for row in range(size):
            raw = region.read(start + row * material.bytes, material.bytes)
            ambient = struct.unpack_from('<3f', raw, material.field('ambient color').offset)
            distant = struct.unpack_from('<H', raw, material.field('distant light count').offset)[0]
            if distant > 2:
                raise inputs.InputError("Source material exceeds its two distant light channels")
            lights = tuple(struct.unpack_from('<6f', raw, 56 + i * 24) for i in range(distant))
            world._finite(ambient + tuple(v for light in lights for v in light))
            yield ambient, lights, raw.hex()


def _flat_color(points, ambient, lights):
    p, q, r = points
    a, b, c = (y - x for x, y in zip(p, q))
    d, e, f = (y - x for x, y in zip(p, r))
    normal = (b * f - c * e, c * d - a * f, a * e - b * d)
    length = math.sqrt(sum(x * x for x in normal))
    normal = tuple(x / length if length else 0 for x in normal)
    rgb = list(ambient)
    for light in lights:
        amount = max(0, -sum(normal[i] * light[3 + i] for i in range(3)))
        for i in range(3):
            rgb[i] += light[i] * amount
    red, green, blue = (round(max(0, min(1, x)) * 31) for x in rgb)
    return red | green << 5 | blue << 10


def _reduce_flat_words(words):
    """Keep exact source-channel estimates where the indexed palette can hold them."""
    if len(set(words)) <= 243:
        return words
    palette = texturebake._palette(Counter(words), (), 244)[1:]
    decoded = {color: texturebake._channels(color) for color in set(words) | set(palette)}
    mapping = {color: min(palette, key=lambda candidate: sum((a - b) ** 2 for a, b in
               zip(decoded[color], decoded[candidate]))) for color in set(words)}
    return tuple(mapping[color] for color in words)


def world_packet(bsp, region, schemas, starts, biped, *, battle_creek, cancelled,
                 neutral_faces=frozenset()):
    """Keep source vertex order and every original face in WLD5."""
    cameras = tuple(camera_for_start(start, biped) for start in starts[:2])
    if len(cameras) != 2:
        raise inputs.InputError("Two source camera starts are required for WLD5")
    vertex_data, triangles, words = bytearray(), [None] * len(bsp.surfaces), [None] * len(bsp.surfaces)
    raw_materials = []
    points = []
    for material, (ambient, lights, raw) in zip(bsp.materials, _material_lights(region, schemas), strict=True):
        inputs._check_cancel(cancelled)
        base = len(points)
        points.extend(material.positions)
        raw_materials.append(raw)
        for i, position in enumerate(material.positions):
            luv = material.lightmap_uv[i][-2:] if i < len(material.lightmap_uv) else (0, 0)
            if material.lightmap_uv_encoding == 'packed_normal_snorm16':
                luv = tuple(source_math.component(v, 16) for v in luv)
            vertex_data.extend(struct.pack('>7i', *(fixed(v) for v in (*position, *material.texture_uv[i], *luv))))
        for face in range(material.first_surface, material.first_surface + material.surface_count):
            if triangles[face] is not None:
                raise inputs.InputError("Render face has multiple source material batches")
            local = bsp.surfaces[face]
            triangles[face] = tuple(base + index for index in local)
            words[face] = _flat_color(tuple(material.positions[index] for index in local), ambient, lights)
    if any(triangle is None for triangle in triangles):
        raise inputs.InputError("Render face lacks its source vertex binding")
    # A zero-RGB additive surface has no opaque color or depth contribution.
    # Degenerate its target triangle while retaining its source face ID.
    for face in neutral_faces:
        triangles[face] = (triangles[face][0],) * 3
    words = tuple(words)
    reduced = _reduce_flat_words(words)
    # The frozen Battle Creek packet indexes colors by source material traversal order.
    if battle_creek:
        order = (face for material in bsp.materials for face in
                 range(material.first_surface, material.first_surface + material.surface_count))
        palette = tuple(dict.fromkeys(reduced[i] for i in order))
        far = max(fixed(math.dist(tuple(v / 65536 for v in camera[:3]), point)) + 65536
                  for camera in cameras for point in points)
    else:
        palette = tuple(dict.fromkeys(reduced))
        # Include any map-relative view position in a conservative whole-map extent.
        extent = tuple(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))
        far = fixed(math.hypot(*extent) + 1)
    palette_indices = {color: i for i, color in enumerate(palette)}
    faces = b''.join(struct.pack('>4I', *triangle, palette_indices[color])
                     for triangle, color in zip(triangles, reduced, strict=True))
    triangle_offset = 64 + len(vertex_data)
    camera_offset = triangle_offset + len(faces)
    palette_offset = camera_offset + 96
    total = palette_offset + 2 * len(palette)
    header = struct.pack('>16I', 0x574C4435, 1, total, len(points), len(triangles), 2,
                         len(palette), 64, triangle_offset, camera_offset, palette_offset,
                         256, far, fixed(math.tan(biped['camera field of view'] / 2)), 0, 0)
    return (header + vertex_data + faces + b''.join(struct.pack('>12i', *camera) for camera in cameras)
            + struct.pack(f'>{len(palette)}H', *palette)), reduced, raw_materials, {
                'vertices': len(points), 'triangles': len(triangles), 'flat_palette_colors': len(palette),
                'source_flat_words_reduced': len(set(words) - set(reduced)), 'camera_far_q16': far}


def compact_world(data, cancelled=lambda: False):
    """Share exact XYZ records while retaining each face's original attribute records."""
    if len(data) < 64:
        raise inputs.InputError("World header is truncated before packing")
    header = list(struct.unpack_from('>16I', data))
    magic, version, size, vertices, faces, cameras, palette, vertex, triangle, camera, colors = header[:11]
    if (magic != 0x574C4435 or version != 1 or size != len(data) or not vertices or not faces or
            cameras != 2 or not 1 <= palette <= 252 or vertex != 64 or triangle != vertex + 28 * vertices or
            camera != triangle + 16 * faces or colors != camera + 48 * cameras or size != colors + 2 * palette or
            any(header[14:])):
        raise inputs.InputError("World layout is invalid before packing")
    if vertices > 65536:
        return data
    position_ids, vertex_positions, attributes = {}, [], bytearray()
    for index in range(vertices):
        if not index & 255:
            inputs._check_cancel(cancelled)
        offset = vertex + index * 28
        position = data[offset:offset + 12]
        vertex_positions.append(position_ids.setdefault(position, len(position_ids)))
        attributes.extend(data[offset + 12:offset + 28])
    if len(position_ids) == vertices:
        return data
    packed_faces = bytearray()
    for index, (a, b, c, flat) in enumerate(struct.iter_unpack('>4I', memoryview(data)[triangle:camera])):
        if not index & 255:
            inputs._check_cancel(cancelled)
        if max(a, b, c) >= vertices or flat >= palette:
            raise inputs.InputError("World face has an invalid source vertex or palette index")
        refs = [vertex_positions[i] << 16 | i for i in (a, b, c)]
        packed_faces.extend(struct.pack('>4I', *refs, flat))
    positions = b''.join(position_ids)
    vertex = 64 + len(positions)
    triangle = vertex + len(attributes)
    header[0] = 0x574C4436
    header[2] = triangle + len(packed_faces) + size - camera
    header[7:11] = vertex, triangle, triangle + len(packed_faces), triangle + len(packed_faces) + 96
    header[14] = len(position_ids)
    return struct.pack('>16I', *header) + positions + attributes + packed_faces + data[camera:]


WORLD_GROUP_FACES = 8


def group_world(data, cancelled=lambda: False):
    """Append conservative bounds over successive groups in a compact world."""
    if data[:4] != b"WLD6":
        return data
    if len(data) < 64:
        raise inputs.InputError("World group source header is truncated")
    count, = struct.unpack_from(">I", data, 16)
    face_offset, face_end = struct.unpack_from(">2I", data, 32)
    position_count, = struct.unpack_from(">I", data, 56)
    if not count or not position_count or not 64 + position_count * 12 <= face_offset <= face_end <= len(data):
        raise inputs.InputError("World group source sections are invalid")
    if face_end - face_offset != count * 16:
        raise inputs.InputError("World group source face extent is invalid")
    positions = tuple(struct.iter_unpack(">3i", memoryview(data)[64:64 + position_count * 12]))
    if any(abs(value) > 1 << 28 for position in positions for value in position):
        return data
    group_offset = (len(data) + 3) & ~3
    result = bytearray(data)
    result.extend(bytes(group_offset - len(result)))
    for start in range(0, count, WORLD_GROUP_FACES):
        inputs._check_cancel(cancelled)
        points = []
        for face in range(start, min(start + WORLD_GROUP_FACES, count)):
            refs = struct.unpack_from(">3I", data, face_offset + face * 16)
            indices = tuple(ref >> 16 for ref in refs)
            if max(indices) >= position_count:
                raise inputs.InputError("World group has an invalid position reference")
            points.extend(positions[index] for index in indices)
        axes = tuple(zip(*points))
        result.extend(struct.pack(">6i", *(min(axis) for axis in axes), *(max(axis) for axis in axes)))
    struct.pack_into(">4s", result, 0, b"WLD7")
    struct.pack_into(">I", result, 8, len(result))
    struct.pack_into(">I", result, 60, group_offset)
    return bytes(result)


def pack_world_groups(grouped, cancelled=lambda: False):
    """Encode WLD7 bounds as outward-rounded signed 16-bit coordinates."""
    if grouped[:4] != b"WLD7":
        return grouped
    offset, = struct.unpack_from(">I", grouped, 60)
    bounds = tuple(struct.iter_unpack(">6i", memoryview(grouped)[offset:]))
    minimum = min(min(row[:3]) for row in bounds)
    maximum = max(max(row[3:]) for row in bounds)
    shift = 0
    while minimum < -(32768 << shift) or maximum > (32767 << shift):
        shift += 1
    step = 1 << shift
    result = bytearray(grouped[:offset])
    result.extend(struct.pack(">I", shift))
    for row in bounds:
        inputs._check_cancel(cancelled)
        lows = (value // step for value in row[:3])
        highs = (-(-value // step) for value in row[3:])
        result.extend(struct.pack(">6h", *lows, *highs))
    struct.pack_into(">4s", result, 0, b"WLD8")
    struct.pack_into(">I", result, 8, len(result))
    return bytes(result)


def _texture_uncullable_faces(texture_packet, face_count):
    """Return face indices that must remain double-sided (masked or flat-fallback)."""
    if texture_packet is None:
        return frozenset()
    if not isinstance(texture_packet, (bytes, bytearray, memoryview)) or len(texture_packet) < 64:
        raise inputs.InputError("Texture packet header is truncated before backface classification")
    magic, _, length, faces, _, _, face_offset = struct.unpack_from(">7I", texture_packet)
    if length != len(texture_packet) or faces != face_count:
        raise inputs.InputError("Texture packet dimensions disagree with world face count")
    uncullable = set()
    if magic == 0x54585035:  # TXP5
        if face_offset + faces * 20 > length:
            raise inputs.InputError("TXP5 face table exceeds packet bounds")
        for idx, (face, flags, _, base_off, baked_off) in enumerate(
                struct.iter_unpack(">5I", memoryview(texture_packet)[face_offset:face_offset + faces * 20])):
            if face != idx:
                raise inputs.InputError("TXP5 face index order is invalid")
            if (flags & 1) or base_off == texturebake.MISSING or baked_off == texturebake.MISSING:
                uncullable.add(idx)
    elif magic == 0x42545831:  # BTX1
        if face_offset + faces * 6 > length:
            raise inputs.InputError("BTX1 face table exceeds packet bounds")
        for idx, (flags, _, base_chart, baked_chart) in enumerate(
                struct.iter_unpack(">BBHH", memoryview(texture_packet)[face_offset:face_offset + faces * 6])):
            if (flags & 1) or base_chart == 0xFFFF or baked_chart == 0xFFFF:
                uncullable.add(idx)
    else:
        raise inputs.InputError("Unsupported texture packet magic for WLD9 packing")
    return frozenset(uncullable)


def compact_world_wld9(data, texture_packet=None, cancelled=lambda: False, *, face_order=None):
    """Pack world geometry into WLD9 with deduplicated XYZ and precomputed backface planes."""
    if len(data) < 64:
        raise inputs.InputError("World header is truncated before WLD9 packing")
    header = list(struct.unpack_from(">16I", data))
    magic, version, size, vertices, faces, cameras, palette, vertex_off, triangle_off, camera_off, palette_off = header[:11]
    if magic == 0x574C4439:
        if version != 1 or size != len(data):
            raise inputs.InputError("WLD9 envelope is invalid")
        return bytes(data)
    if (magic not in (0x574C4435, 0x574C4436, 0x574C4437, 0x574C4438) or version != 1 or
            size != len(data) or not vertices or not faces or cameras != 2 or not 1 <= palette <= 252 or
            camera_off != triangle_off + 16 * faces or palette_off != camera_off + 96 or
            palette_off + 2 * palette > size):
        raise inputs.InputError("World layout is invalid before WLD9 packing")

    if magic == 0x574C4435:
        if vertex_off != 64 or triangle_off != 64 + 28 * vertices or size != palette_off + 2 * palette:
            raise inputs.InputError("WLD5 layout is invalid before WLD9 packing")
        position_ids = {}
        unique_positions = []
        vertex_to_pos = []
        for index in range(vertices):
            if not index & 255:
                inputs._check_cancel(cancelled)
            pos = struct.unpack_from(">3i", data, vertex_off + index * 28)
            pid = position_ids.get(pos)
            if pid is None:
                pid = len(unique_positions)
                position_ids[pos] = pid
                unique_positions.append(pos)
            vertex_to_pos.append(pid)
        raw_faces = []
        for index, (a, b, c, flat) in enumerate(
                struct.iter_unpack(">4I", memoryview(data)[triangle_off:camera_off])):
            if not index & 255:
                inputs._check_cancel(cancelled)
            if max(a, b, c) >= vertices or flat >= palette:
                raise inputs.InputError("World face has an invalid source vertex or palette index")
            raw_faces.append((vertex_to_pos[a], vertex_to_pos[b], vertex_to_pos[c], flat))
    else:
        pos_count = header[14]
        if not pos_count or vertex_off != 64 + pos_count * 12 or triangle_off != vertex_off + vertices * 16:
            raise inputs.InputError("Compact world layout is invalid before WLD9 packing")
        unique_positions = list(struct.iter_unpack(">3i", memoryview(data)[64:64 + pos_count * 12]))
        raw_faces = []
        for index, (a, b, c, flat) in enumerate(
                struct.iter_unpack(">4I", memoryview(data)[triangle_off:camera_off])):
            if not index & 255:
                inputs._check_cancel(cancelled)
            pa, pb, pc = a >> 16, b >> 16, c >> 16
            if max(pa, pb, pc) >= pos_count or flat >= palette:
                raise inputs.InputError("Compact world face has an invalid position or palette index")
            raw_faces.append((pa, pb, pc, flat))

    pos_count = len(unique_positions)
    if pos_count > 65536:
        raise inputs.InputError("Unique position count exceeds WLD9 uint16 index domain")

    if face_order is not None and len(face_order) == faces:
        # Renumber unique positions in BVH leaf encounter order to maximize 256-slot
        # vcache locality and SH-2 L1 cache line reuse without changing face ordering.
        old_to_new = [-1] * pos_count
        reordered_positions = []
        for step, fidx in enumerate(face_order):
            if not step & 255:
                inputs._check_cancel(cancelled)
            if 0 <= fidx < faces:
                p0, p1, p2, _ = raw_faces[fidx]
                for p in (p0, p1, p2):
                    if old_to_new[p] < 0:
                        old_to_new[p] = len(reordered_positions)
                        reordered_positions.append(unique_positions[p])
        if len(reordered_positions) < pos_count:
            for p in range(pos_count):
                if old_to_new[p] < 0:
                    old_to_new[p] = len(reordered_positions)
                    reordered_positions.append(unique_positions[p])
        unique_positions = reordered_positions
        raw_faces = [(old_to_new[p0], old_to_new[p1], old_to_new[p2], flat)
                     for p0, p1, p2, flat in raw_faces]

    uncullable = _texture_uncullable_faces(texture_packet, faces)
    pad_q16 = 16 * 65536
    pad_min = tuple(min(p[k] for p in unique_positions) - pad_q16 for k in range(3))
    pad_max = tuple(max(p[k] for p in unique_positions) + pad_q16 for k in range(3))

    packed_faces = bytearray()
    for idx, (p0, p1, p2, flat) in enumerate(raw_faces):
        if not idx & 255:
            inputs._check_cancel(cancelled)
        v0, v1, v2 = unique_positions[p0], unique_positions[p1], unique_positions[p2]
        # Outward front-facing normal N = normalize((v2 - v0) x (v1 - v0)):
        # front-facing (bf_area > 0) iff dot(N, cam - v0) > 0.
        e1x, e1y, e1z = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        e2x, e2y, e2z = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        e3x, e3y, e3z = v2[0] - v1[0], v2[1] - v1[1], v2[2] - v1[2]
        max_edge_sq = max(
            e1x * e1x + e1y * e1y + e1z * e1z,
            e2x * e2x + e2y * e2y + e2z * e2z,
            e3x * e3x + e3y * e3y + e3z * e3z,
        )
        size_q8 = min(255, max(1, math.ceil(math.sqrt(max_edge_sq) / 4096.0)))
        cx = e1y * e2z - e1z * e2y
        cy = e1z * e2x - e1x * e2z
        cz = e1x * e2y - e1y * e2x
        length = math.sqrt(cx * cx + cy * cy + cz * cz)
        if idx in uncullable or length == 0.0 or p0 == p1 or p1 == p2 or p0 == p2:
            packed_faces.extend(struct.pack(">3HBBbbbBi", p0, p1, p2, flat, 1, 0, 0, 0, size_q8, 0))
            continue
        nx_f, ny_f, nz_f = cx / length, cy / length, cz / length
        nx = max(-127, min(127, round(nx_f * 127.0)))
        ny = max(-127, min(127, round(ny_f * 127.0)))
        nz = max(-127, min(127, round(nz_f * 127.0)))
        if (nx, ny, nz) == (0, 0, 0):
            packed_faces.extend(struct.pack(">3HBBbbbBi", p0, p1, p2, flat, 1, 0, 0, 0, size_q8, 0))
            continue
        v0x8, v0y8, v0z8 = v0[0] >> 8, v0[1] >> 8, v0[2] >> 8
        d_exact = nx * v0x8 + ny * v0y8 + nz * v0z8
        l0 = max(abs(pad_min[0] - v0[0]), abs(pad_max[0] - v0[0])) / 256.0 + 1.0
        l1 = max(abs(pad_min[1] - v0[1]), abs(pad_max[1] - v0[1])) / 256.0 + 1.0
        l2 = max(abs(pad_min[2] - v0[2]), abs(pad_max[2] - v0[2])) / 256.0 + 1.0
        err_quant = (abs(nx - 127.0 * nx_f) * l0 +
                     abs(ny - 127.0 * ny_f) * l1 +
                     abs(nz - 127.0 * nz_f) * l2)
        err_shift = 127.0 * (abs(nx_f) + abs(ny_f) + abs(nz_f))
        err = math.ceil(err_quant + err_shift) + 512
        plane_d = d_exact - err
        max_dot = abs(d_exact) + 127 * (math.ceil(l0) + math.ceil(l1) + math.ceil(l2)) + err
        if abs(plane_d) >= (1 << 30) or max_dot >= (1 << 30):
            packed_faces.extend(struct.pack(">3HBBbbbBi", p0, p1, p2, flat, 1, 0, 0, 0, size_q8, 0))
            continue
        packed_faces.extend(struct.pack(">3HBBbbbBi", p0, p1, p2, flat, 0, nx, ny, nz, size_q8, plane_d))

    pos_bytes = b"".join(struct.pack(">3i", *p) for p in unique_positions)
    face_offset = 64 + len(pos_bytes)
    new_camera_off = face_offset + len(packed_faces)
    new_palette_off = new_camera_off + 96
    palette_bytes = bytes(data[palette_off:palette_off + 2 * palette])
    camera_bytes = bytes(data[camera_off:camera_off + 96])
    total = new_palette_off + len(palette_bytes)
    out_header = struct.pack(
        ">16I", 0x574C4439, 1, total, pos_count, faces, cameras, palette,
        0, face_offset, new_camera_off, new_palette_off,
        header[11], header[12], header[13], pos_count, 0,
    )
    return out_header + pos_bytes + bytes(packed_faces) + camera_bytes + palette_bytes


def texture_packet(baked):
    """Write TXP5, retaining source-face identity and explicit unavailable charts."""
    face_offset = 64
    palette_offset = face_offset + len(baked.face_records) * 20
    pixel_offset = (palette_offset + len(baked.palette_rgb555) * 2 + 3) & ~3
    total = pixel_offset + len(baked.patch_bytes)
    data = bytearray(struct.pack('>16I', 0x54585035, 1, total, len(baked.face_records),
                                 baked.quality['patch_size'], len(baked.palette_rgb555), face_offset,
                                 palette_offset, pixel_offset, len(baked.patch_bytes), 0, 0, 0, 0, 0, 0))
    for index, row in enumerate(baked.face_records):
        if row['source_face'] != index:
            raise inputs.InputError("Texture packet source face order differs from the world packet")
        offsets = tuple(v + pixel_offset if v != texturebake.MISSING else v
                        for v in (row['base_offset'], row['baked_offset']))
        data.extend(struct.pack('>5I', index, row['flags'], row['flat_index'], *offsets))
    data.extend(struct.pack(f'>{len(baked.palette_rgb555)}H', *baked.palette_rgb555))
    data.extend(bytes(pixel_offset - len(data)))
    data.extend(baked.patch_bytes)
    return bytes(data)
