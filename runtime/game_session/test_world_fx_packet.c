#include "grenade_fx.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

enum {
    HEADER = 48, ROW = 12, FRAME = WORLD_WEAPON_FX_FRAME_BYTES, ADD = 128, THIRD_PERSON = 2,
    TABLE = 16 * 256, BINDING = 8 + TABLE, WIDTH = 80, HEIGHT = 28, AREA = WIDTH * HEIGHT, UNIT = 65536
};
static const uint16_t palette[] = {0x0400, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
enum { COLORS = sizeof(palette) / sizeof(*palette) };
static const unsigned counts[] = {
    FX_GRENADE_LAYERS, FX_PRIMARY_MOUNTED_LAYERS, FX_SECONDARY_MOUNTED_LAYERS, FX_HANDHELD_IMPACT_LAYERS
};

static void put32(uint8_t *p, uint32_t value)
{
    p[0] = (uint8_t)(value >> 24);
    p[1] = (uint8_t)(value >> 16);
    p[2] = (uint8_t)(value >> 8);
    p[3] = (uint8_t)value;
}

static uint32_t fixture_hash(const uint8_t *src)
{
    uint8_t bytes[32 + 2 * COLORS];
    memcpy(bytes, src, 32);
    for (unsigned i = 0; i < COLORS; ++i) {
        bytes[32 + i * 2] = (uint8_t)(palette[i] >> 8);
        bytes[33 + i * 2] = (uint8_t)palette[i];
    }
    uint32_t hash = UINT32_C(0x811c9dc5);
    for (unsigned i = 0; i < sizeof(bytes); ++i)
        hash = (hash ^ bytes[i]) * UINT32_C(0x01000193);
    return hash;
}

static unsigned pack_layer_chunk(uint8_t *packet, unsigned version, unsigned first_mode, bool bind)
{
    unsigned count = counts[version - 1];
    unsigned frames_start = HEADER + ROW * count;
    unsigned active = version == 1 ? count : 2;
    unsigned frame_end = frames_start + active * FRAME;
    unsigned bytes = frame_end + (bind ? BINDING : 0);
    memset(packet, 0, bytes);
    put32(packet, UINT32_C(0x47465830) + version);
    put32(packet + 4, bytes);
    put32(packet + 8, count);
    put32(packet + 12, WORLD_WEAPON_FX_SIDE);
    packet[17] = (uint8_t)version;
    packet[19] = (uint8_t)(version + 1);
    for (unsigned i = 0; i < active; ++i) {
        uint8_t *row = packet + HEADER + i * ROW;
        unsigned offset = frames_start + i * FRAME;
        row[0] = 1;
        row[1] = 3;
        row[2] = i ? 0 : (uint8_t)first_mode;
        put32(row + 4, UNIT);
        put32(row + 8, offset);
        memset(packet + offset, i ? 0x1f : 0x0f, FRAME);
    }
    if (bind) {
        uint8_t *binding = packet + frame_end;
        memcpy(binding, "ADD1", 4);
        uint32_t hash = fixture_hash(packet + 16);
        if (version == 1) assert(hash == UINT32_C(0x99f9bbf9));
        put32(binding + 4, hash);
        uint8_t *table = binding + 8;
        for (unsigned i = 0; i < TABLE; ++i) table[i] = (uint8_t)i;
        /* Use nonzero source nibble 0 and zero source nibble 2. */
        for (unsigned x = 1; x < COLORS; ++x) {
            table[x] = (uint8_t)(x + version < COLORS ? x + version : COLORS - 1);
            table[256 + x] = (uint8_t)(x + version + 1 < COLORS ? x + version + 1 : COLORS - 1);
        }
    }
    return bytes;
}

static unsigned pack_tracer_chunk(uint8_t *packet)
{
    enum { TRACER_ROW = 28, BYTES = HEADER + TRACER_ROW * MATCH_TRACER_KINDS };
    memset(packet, 0, BYTES);
    memcpy(packet, "GFX5", 4);
    put32(packet + 4, BYTES);
    put32(packet + 8, MATCH_TRACER_KINDS);
    put32(packet + 12, 8);
    for (unsigned i = 0; i < MATCH_TRACER_KINDS; ++i) {
        uint8_t *row = packet + HEADER + i * TRACER_ROW;
        put32(row + 12, UNIT);
        row[16] = 8;
        row[18] = 1;
    }
    return BYTES;
}

static ViewPrepared prepare(unsigned y)
{
    const ViewCamera camera = {{0, 0, 0}, {0, 1073741824, 0, 0, 0, 1073741824, 1073741824, 0, 0}};
    const ViewFrustum frustum = {256, 64 * UNIT, UNIT, UNIT * HEIGHT / WIDTH};
    const ViewViewport viewport = {0, (uint16_t)y, WIDTH, HEIGHT};
    ViewPrepared view;
    assert(view_prepare(&camera, &frustum, &viewport, &view) == VIEW_OK);
    return view;
}

static void test_legacy_and_additive(void)
{
    uint8_t packet[24000], color[2 * AREA];
    uint16_t depth[2 * AREA], old_depth[2 * AREA];
    unsigned starts[4], ends[4];
    GrenadeFx fx;
    unsigned bytes = 0;
    for (unsigned i = 0; i < 4; ++i) {
        bytes += pack_layer_chunk(packet + bytes, i + 1, i ? THIRD_PERSON : 0, false);
        assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
        for (unsigned section = 0; section < 4; ++section) assert(!fx.blend[section]);
    }
    bytes += pack_tracer_chunk(packet + bytes);
    assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    assert(fx.tracer_rules[0].ticks == 1);

    bytes = 0;
    for (unsigned i = 0; i < 4; ++i) {
        starts[i] = bytes;
        bytes += pack_layer_chunk(packet + bytes, i + 1, i == 1 ? ADD | THIRD_PERSON : ADD, true);
        ends[i] = bytes;
        assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    }
    bytes += pack_tracer_chunk(packet + bytes);
    assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    assert(fx.tracer_rules[0].ticks == 1);
    for (unsigned i = 0; i < 4; ++i) assert(fx.blend[i] == packet + ends[i] - TABLE);
    assert(fx.layers[0].additive && !fx.layers[1].additive);
    assert(fx.mounted[0].additive && fx.mounted[0].third_person == THIRD_PERSON);

    memset(color, 1, sizeof(color));
    memset(depth, 0, sizeof(depth));
    memset(depth + AREA, 255, AREA * sizeof(*depth));
    memcpy(old_depth, depth, sizeof(depth));
    const unsigned center = 14 * WIDTH + 40;
    const int32_t position[] = {2 * UNIT, 0, 0};
    const ViewPrepared first = prepare(0), second = prepare(HEIGHT);
    assert(!grenade_fx_draw(&fx, 0, 0, position, &first, color, depth, NULL));
    assert(grenade_fx_draw(&fx, 0, 0, position, &second, color + AREA, depth + AREA, NULL));
    assert(color[center] == 1 && color[AREA + center] == 2);
    memset(color + AREA, 1, AREA);
    assert(grenade_fx_draw(&fx, 1, 0, position, &second, color + AREA, depth + AREA, NULL));
    assert(color[AREA + center] == 2);
    assert(!grenade_fx_draw(&fx, 0, 3, position, &second, color + AREA, depth + AREA, NULL));

    const unsigned mounted_ids[] = {0, FX_PRIMARY_MOUNTED_LAYERS, FX_HANDHELD_IMPACT_BASE};
    for (unsigned i = 0; i < 3; ++i) {
        memset(color + AREA, 1, AREA);
        assert(!mounted_fx_draw(&fx, mounted_ids[i], 0, position, &first, color, depth, NULL, false));
        if (!i)
            assert(!mounted_fx_draw(&fx, mounted_ids[i], 0, position, &second,
                                    color + AREA, depth + AREA, NULL, true));
        assert(mounted_fx_draw(&fx, mounted_ids[i], 0, position, &second,
                               color + AREA, depth + AREA, NULL, false));
        assert(color[AREA + center] == 3 + i);
    }
    assert(!memcmp(depth, old_depth, sizeof(depth)));

    /* An active destination can map to palette index zero. */
    packet[ends[3] - TABLE + 1] = 0;
    assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    memset(color + AREA, 1, AREA);
    assert(mounted_fx_draw(&fx, FX_HANDHELD_IMPACT_BASE, 0, position, &second,
                           color + AREA, depth + AREA, NULL, false));
    assert(color[AREA + center] == 0);

    /* An additive section can precede a legacy optional section. */
    bytes = starts[1] + pack_layer_chunk(packet + starts[1], 2, THIRD_PERSON, false);
    assert(grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    assert(fx.blend[0] && !fx.blend[1]);
    assert(fx.mounted[0].third_person == THIRD_PERSON && !fx.mounted[0].additive);
}

static void reject_byte(uint8_t *packet, unsigned bytes, unsigned offset, uint8_t invalid)
{
    uint8_t previous = packet[offset];
    GrenadeFx fx;
    uint8_t output_before[sizeof(fx)];
    memset(&fx, 0xa5, sizeof(fx));
    memcpy(output_before, &fx, sizeof(fx));
    assert(previous != invalid);
    packet[offset] = invalid;
    assert(!grenade_fx_open(packet, bytes, palette, COLORS, &fx));
    assert(!memcmp(output_before, &fx, sizeof(fx)));
    packet[offset] = previous;
}

static void test_rejections(void)
{
    uint8_t packet[8000];
    GrenadeFx fx;
    unsigned bytes = pack_layer_chunk(packet, 1, ADD, true);
    unsigned trailer = bytes - BINDING;
    unsigned table = trailer + 8;
    reject_byte(packet, bytes, HEADER, 5);
    reject_byte(packet, bytes, HEADER + 2, ADD | 64);
    reject_byte(packet, bytes, HEADER + 2, ADD | THIRD_PERSON);
    reject_byte(packet, bytes, HEADER + 2, 0);
    reject_byte(packet, bytes, HEADER + 3, 1);
    reject_byte(packet, bytes, HEADER + 11, (uint8_t)(packet[HEADER + 11] + 1));
    reject_byte(packet, bytes, 17, 3);
    reject_byte(packet, bytes, trailer, 'B');
    reject_byte(packet, bytes, trailer + 7, (uint8_t)(packet[trailer + 7] ^ 1u));
    reject_byte(packet, bytes, table + 1, COLORS);
    reject_byte(packet, bytes, table + 255, 254);
    reject_byte(packet, bytes, table + 512 + 1, 2);
    assert(!grenade_fx_open(packet, bytes - 1, palette, COLORS, &fx));
    assert(!grenade_fx_open(packet, bytes, palette, COLORS - 1, &fx));
    uint16_t changed_palette[COLORS];
    memcpy(changed_palette, palette, sizeof(palette));
    changed_palette[0] ^= 1;
    assert(!grenade_fx_open(packet, bytes, changed_palette, COLORS, &fx));
    put32(packet + 4, bytes - 1);
    assert(!grenade_fx_open(packet, bytes - 1, palette, COLORS, &fx));
    put32(packet + 4, bytes + 1);
    assert(!grenade_fx_open(packet, bytes + 1, palette, COLORS, &fx));
    bytes = pack_layer_chunk(packet, 1, ADD, false);
    assert(!grenade_fx_open(packet, bytes, palette, COLORS, &fx));
}

int main(void)
{
    test_legacy_and_additive();
    test_rejections();
    puts("World effect packets passed legacy layout, LUT binding, validation, and split-depth rendering");
    return 0;
}
