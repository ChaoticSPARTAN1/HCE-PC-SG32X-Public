"""Source-bound triangle texture charts for explicit preview quality modes."""
from collections import Counter
from dataclasses import dataclass
import math

from . import bitmaps, inputs, materials, source_math, tagrecords, world

MISSING = 0xFFFFFFFF


@dataclass(frozen=True)
class TextureBake:
    palette_rgb555: tuple
    face_records: tuple
    patch_bytes: bytes
    quality: dict


@dataclass(frozen=True)
class EnvironmentEmission:
    mask: dict
    scale: float
    offset: tuple
    point: bool
    primary: tuple
    secondary: tuple

    def light(self, uv, light):
        u = uv[0] * self.scale + self.offset[0]
        v = uv[1] * self.scale + self.offset[1]
        red, green, _, _ = sample_rgba(self.mask, u, v, point=self.point)
        return tuple(min(255, channel + (red * primary + green * secondary + 127) // 255)
                     for channel, primary, secondary in zip(light, self.primary, self.secondary))


def sample_rgba(image, u, v, clamp=False, *, point=False):
    """Bilinear source sampling at texel centers; base repeats, lightmaps clamp."""
    width, height, data = image["width"], image["height"], image["rgba"]
    if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0 or
            width * height > bitmaps.MAX_PIXELS or len(data) != width * height * 4 or
            not math.isfinite(u) or not math.isfinite(v)):
        raise inputs.InputError("Invalid finite source texture sample")
    if point:
        ix, iy = math.floor(u * width), math.floor(v * height)
        if clamp:
            ix, iy = max(0, min(width - 1, ix)), max(0, min(height - 1, iy))
        else:
            ix, iy = ix % width, iy % height
        offset = (iy * width + ix) * 4
        return tuple(data[offset:offset + 4])
    x, y = u * width - .5, v * height - .5
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    if clamp:
        xs = (max(0, min(width - 1, ix)), max(0, min(width - 1, ix + 1)))
        ys = (max(0, min(height - 1, iy)), max(0, min(height - 1, iy + 1)))
    else:
        xs, ys = (ix % width, (ix + 1) % width), (iy % height, (iy + 1) % height)
    offsets = ((ys[0] * width + xs[0]) * 4, (ys[0] * width + xs[1]) * 4,
               (ys[1] * width + xs[0]) * 4, (ys[1] * width + xs[1]) * 4)
    weights = ((1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy)
    return tuple(max(0, min(255, int(sum(data[offset + c] * weight for offset, weight in
                                       zip(offsets, weights)) + .5))) for c in range(4))


def triangle_patch(base, texture_uv, lightmap_uv, size, lightmap=None, cancelled=lambda: False,
                   alpha_image=None, alpha_uv=(), emission=None):
    if size not in (16, 32) or len(texture_uv) != 3 or (lightmap is not None and len(lightmap_uv) != 3):
        raise inputs.InputError("A 16/32 chart and three source UV pairs are required")
    if alpha_image is not None and len(alpha_uv) != 3:
        raise inputs.InputError("Alpha-tested chart requires three source bump UV pairs")
    for point in (*texture_uv, *lightmap_uv, *alpha_uv):
        if len(point) != 2 or any(not math.isfinite(v) for v in point):
            raise inputs.InputError("Source chart UV must be finite pairs")
    raw, lit = bytearray(), bytearray()
    for y in range(size):
        inputs._check_cancel(cancelled)
        for x in range(size):
            s, t = (x + .5) / size, (y + .5) / size
            if s + t > 1:
                excess = (s + t - 1) / 2
                s, t = s - excess, t - excess
            bary = (1 - s - t, s, t)
            uv = tuple(sum(weight * pair[c] for weight, pair in zip(bary, texture_uv)) for c in range(2))
            color = sample_rgba(base, *uv)
            alpha = 255
            if alpha_image is not None:
                mask_uv = tuple(sum(weight * pair[c] for weight, pair in zip(bary, alpha_uv)) for c in range(2))
                alpha = 255 if sample_rgba(alpha_image, *mask_uv)[3] >= 128 else 0
            raw.extend((*color[:3], alpha))
            if lightmap is not None:
                light_uv = tuple(sum(weight * pair[c] for weight, pair in zip(bary, lightmap_uv)) for c in range(2))
                light = sample_rgba(lightmap, *light_uv, clamp=True)
                if emission is not None and alpha:
                    light = emission.light(uv, light)
                lit.extend(tuple((color[c] * light[c] + 127) // 255 for c in range(3)) + (alpha,))
    return bytes(raw), bytes(lit) if lightmap is not None else None


def _word(red, green, blue):
    return ((red * 31 + 127) // 255 | ((green * 31 + 127) // 255) << 5 |
            ((blue * 31 + 127) // 255) << 10)


def _channels(word):
    return word & 31, (word >> 5) & 31, (word >> 10) & 31


def _palette(histogram, fixed_words, budget):
    fixed = sorted(set(fixed_words))
    if len(fixed) + 1 > budget:
        raise inputs.InputError("Exact source flat colors exceed the shared palette budget")
    remaining = budget - 1 - len(fixed)
    colors = [(*_channels(word), count) for word, count in sorted(histogram.items()) if word not in fixed]
    boxes = [colors] if colors and remaining else []

    def bounds(box):
        ranges = [max(row[c] for row in box) - min(row[c] for row in box) for c in range(3)]
        axis = max(range(3), key=lambda c: ranges[c])
        return ranges[axis] ** 2 * sum(row[3] for row in box), axis

    while len(boxes) < remaining:
        options = [(bounds(box)[0], i) for i, box in enumerate(boxes) if len(box) > 1]
        if not options:
            break
        _, index = max(options)
        box = boxes.pop(index)
        _, axis = bounds(box)
        box.sort(key=lambda row: (row[axis], row[:3]))
        half = sum(row[3] for row in box) / 2
        running, split = 0, 1
        for i, row in enumerate(box[:-1]):
            running += row[3]
            split = i + 1
            if running >= half:
                break
        boxes.extend((box[:split], box[split:]))
    chosen = []
    for box in boxes:
        population = sum(row[3] for row in box)
        center = tuple((sum(row[c] * row[3] for row in box) + population // 2) // population for c in range(3))
        chosen.append(center[0] | center[1] << 5 | center[2] << 10)
    # Index zero is reserved for masked texels; opaque black can have another index.
    words = (0, *fixed, *sorted(set(chosen) - set(fixed)))
    if len(words) == 1:
        words = (0, 0)
    return tuple(words)


def index_patches(face_patches, flat_words, patch_size, palette_budget=252, cancelled=lambda: False):
    if (patch_size not in (16, 32) or type(palette_budget) is not int or not 2 <= palette_budget <= 252 or
            len(face_patches) != len(flat_words) or
            any(type(word) is not int or not 0 <= word <= 0x7FFF for word in flat_words)):
        raise inputs.InputError("Bounded charts, palette and every source flat color are required")
    histogram = Counter()
    for face in face_patches:
        inputs._check_cancel(cancelled)
        for mode in ("base_rgba", "baked_rgba"):
            patch = face.get(mode)
            if patch is None:
                continue
            if not isinstance(patch, bytes) or len(patch) != patch_size * patch_size * 4:
                raise inputs.InputError("Source triangle chart has the wrong byte count")
            for i in range(0, len(patch), 4):
                if patch[i + 3] >= 128:
                    histogram[_word(*patch[i:i + 3])] += 1
    palette = _palette(histogram, flat_words, palette_budget)
    rgb = [_channels(word) for word in palette]
    remap = {}
    for word in histogram:
        inputs._check_cancel(cancelled)
        color = _channels(word)
        remap[word] = min(range(1, len(palette)), key=lambda i: sum((a - b) ** 2 for a, b in zip(color, rgb[i])))
    fixed_index = {word: palette.index(word, 1) for word in set(flat_words)}
    rows, pixels, square_error, maximum, samples = [], bytearray(), 0, 0, 0
    for face_id, (face, flat) in enumerate(zip(face_patches, flat_words)):
        inputs._check_cancel(cancelled)
        if face["source_face"] != face_id:
            raise inputs.InputError("Texture chart source face identities are incomplete or reordered")
        row = {"source_face": face_id, "flat_index": fixed_index[flat], "flags": 0,
               "base_offset": MISSING, "baked_offset": MISSING,
               "unsupported_reason": face.get("unsupported_reason")}
        for mode, field in (("base_rgba", "base_offset"), ("baked_rgba", "baked_offset")):
            patch = face.get(mode)
            if patch is None:
                continue
            row[field] = len(pixels)
            for i in range(0, len(patch), 4):
                if patch[i + 3] < 128:
                    pixels.append(0); row["flags"] |= 1
                    continue
                index = remap[_word(*patch[i:i + 3])]
                pixels.append(index)
                decoded = tuple((c * 255 + 15) // 31 for c in rgb[index])
                errors = tuple(abs(a - b) for a, b in zip(patch[i:i + 3], decoded))
                maximum = max(maximum, *errors)
                square_error += sum(e * e for e in errors)
                samples += 3
        rows.append(row)
    return TextureBake(palette, tuple(rows), bytes(pixels),
                       {"patch_size": patch_size, "palette_entries": len(palette),
                        "exact_flat_colors": len(set(flat_words)), "opaque_channel_samples": samples,
                        "palette_rgb8_rmse": math.sqrt(square_error / samples) if samples else 0.,
                        "palette_rgb8_max_error": maximum,
                        "scope": "RGB555 chart approximation of source base, lightmap and static environment self illumination"})


def environment_emission(fields, image):
    def values(name):
        return fields[name]["values"]

    dependency = fields["map"]["dependency"]
    if dependency["datum"] == MISSING:
        return None
    if not any(component for band in ("primary", "secondary", "plasma")
               for state in ("on", "off") for component in values(f"{band} {state} color")):
        return None

    def constant_band(name):
        on, off = values(f"{name} on color"), values(f"{name} off color")
        wave, = values(f"{name} animation function")
        if wave not in (0, 1) and on != off:
            raise bitmaps.BitmapUnsupported("Animated environment self illumination")
        color = off if wave == 1 else on
        return tuple(max(0, min(255, round(c * 255))) for c in color)

    if any((*values("plasma on color"), *values("plasma off color"))):
        raise bitmaps.BitmapUnsupported("Environment plasma self illumination")
    primary, secondary = constant_band("primary"), constant_band("secondary")
    if not any((*primary, *secondary)):
        return None

    offset = []
    for axis in "uv":
        wave, = values(f"{axis} animation function")
        scale, = values(f"{axis} animation scale")
        if wave not in (0, 1) and scale:
            raise bitmaps.BitmapUnsupported("Animated environment self illumination coordinates")
        offset.append(scale if wave == 0 else 0.)
    flags, = values("self illumination flags")
    if flags & ~1:
        raise bitmaps.BitmapUnsupported("Unknown environment self illumination sampler flags")
    scale, = values("map scale")
    return EnvironmentEmission(image(dependency["datum"], 0), scale, tuple(offset),
                               bool(flags & 1), primary, secondary)


def environment_default_2d(document, schemas, cancelled):
    globals_tags = [tag for tag in document.tags if tag.group == "matg"]
    if len(globals_tags) != 1:
        raise inputs.InputError("One source rasterizer globals tag is required")
    definition = tagrecords.read_tag(document, globals_tags[0].datum, schemas, cancelled)
    (rasterizer,) = [field["records"] for field in definition.fields if field["name"] == "rasterizer data"]
    if len(rasterizer) != 1:
        raise inputs.InputError("One source rasterizer data entry is required")
    (dependency,) = [field["dependency"] for field in rasterizer[0] if field["name"] == "default 2d"]
    if dependency["group"] != "bitm":
        raise bitmaps.BitmapUnsupported("Source rasterizer default 2D bitmap is missing")
    return dependency


def bake_world_patches(document, bsp, schemas, flat_words, patch_size=16, palette_budget=252,
                       external=None, cancelled=lambda: False, p8_palette=None):
    if len(flat_words) != len(bsp.surfaces):
        raise inputs.InputError("Every source face must retain its original flat word")
    decoded, shaders, emissives = {}, {}, {}
    emissive_faces = emissive_default_faces = 0
    default_diffuse = None
    emissive_omissions = Counter()
    faces = [{"source_face": i, "unsupported_reason": "Source face has no bound material"}
             for i in range(len(bsp.surfaces))]

    def image(datum, page):
        key = datum, page
        if key not in decoded:
            source_records = bitmaps.records(document, datum, schemas, cancelled)
            if page < 0 or page >= len(source_records):
                raise inputs.InputError("Source bitmap page exceeds its original record array")
            decoded[key] = bitmaps.decode_plane(document, source_records[page], external=external,
                                                cancelled=cancelled, palette=p8_palette)
        return decoded[key]

    occupied = set()
    for material in bsp.materials:
        inputs._check_cancel(cancelled)
        problem, base, lightmap, alpha_image, alpha_scale, emission = None, None, None, None, None, None
        used_default = False
        try:
            if material.shader_datum not in shaders:
                shaders[material.shader_datum] = materials.read_shader(document, material.shader_datum, schemas, cancelled)
            shader = shaders[material.shader_datum]
            if shader.group != "senv":
                raise bitmaps.BitmapUnsupported("Source shader " + shader.group + " needs its own rendering path")
            fields = {f["name"]: f for f in shader.fields}
            if material.shader_datum not in emissives:
                try:
                    emissives[material.shader_datum] = environment_emission(fields, image), None
                except bitmaps.BitmapUnsupported as error:
                    emissives[material.shader_datum] = None, str(error)
            emission, _ = emissives[material.shader_datum]
            if fields["shader environment flags"]["values"][0] & 1:
                bump = fields["bump map"]["dependency"]["datum"]
                if p8_palette is None or bump == MISSING:
                    raise bitmaps.BitmapUnsupported("Alpha-tested environment requires verified bump-map alpha conversion")
                alpha_image = image(bump, 0)
                alpha_scale = fields["bump map scale xy"]["values"]
            datum = fields["base map"]["dependency"]["datum"]
            if datum == MISSING:
                if emission is None:
                    raise bitmaps.BitmapUnsupported("Source environment has no base bitmap")
                if default_diffuse is None:
                    dependency = environment_default_2d(document, schemas, cancelled)
                    default_diffuse = image(dependency["datum"], 1)
                base, used_default = default_diffuse, True
            else:
                base = image(datum, 0)
            if material.lightmap_page >= 0 and bsp.lightmap_bitmap_datum != MISSING and material.lightmap_uv:
                lightmap = image(bsp.lightmap_bitmap_datum, material.lightmap_page)
        except bitmaps.BitmapUnsupported as error:
            problem = str(error)
        if material.shader_datum in emissives:
            emission, emission_problem = emissives[material.shader_datum]
            if emission is not None:
                if problem or lightmap is None:
                    emission_problem = "Environment self illumination requires a base and lightmap chart"
                else:
                    emissive_faces += material.surface_count
                    if used_default:
                        emissive_default_faces += material.surface_count
            if emission_problem:
                emissive_omissions[emission_problem] += material.surface_count
        for face_id in range(material.first_surface, material.first_surface + material.surface_count):
            if face_id in occupied:
                raise inputs.InputError("Source triangle belongs to multiple material ranges")
            occupied.add(face_id)
            face = faces[face_id]
            face["unsupported_reason"] = problem
            if base is None or problem:
                continue
            indices = bsp.surfaces[face_id]
            uv = tuple(material.texture_uv[i] for i in indices)
            alpha_uv = tuple((pair[0] * alpha_scale[0], pair[1] * alpha_scale[1]) for pair in uv) if alpha_image else ()
            if lightmap is not None:
                if material.lightmap_uv_encoding == "packed_normal_snorm16":
                    light_uv = tuple(tuple(source_math.component(v, 16) for v in material.lightmap_uv[i][1:3]) for i in indices)
                else:
                    light_uv = tuple(material.lightmap_uv[i][3:5] for i in indices)
            else:
                light_uv = ()
                face["unsupported_reason"] = "Base chart available; source lightmap unavailable for baked mode"
            face["base_rgba"], face["baked_rgba"] = triangle_patch(base, uv, light_uv, patch_size,
                                                                    lightmap, cancelled, alpha_image, alpha_uv, emission)
    result = index_patches(faces, flat_words, patch_size, palette_budget, cancelled)
    result.quality.update({"source_faces": len(faces), "base_faces": sum(f["base_offset"] != MISSING for f in result.face_records),
                           "baked_faces": sum(f["baked_offset"] != MISSING for f in result.face_records),
                           "fallback_faces": sum(f["base_offset"] == MISSING for f in result.face_records),
                           "lighting_recipe": "base RGB multiplied by the saturated source lightmap plus static environment emission",
                           "static_emissive_faces": emissive_faces,
                           "static_emissive_default_diffuse_faces": emissive_default_faces,
                           "emissive_omissions": dict(emissive_omissions),
                           "omitted_shader_features": ["detail blending", "bump attenuation", "specular/reflection",
                                                       "animated and plasma self illumination", "animation", "transparent shader paths"],
                           "p8_palette_sha256": p8_palette.source_sha256 if p8_palette else None,
                           "alpha_test_recipe": "bound source bump alpha with cached bump UV scale; threshold128/255",
                           "codec_identity": bitmaps.codec_identity()})
    return result
