#include "ladder.h"

enum {
    LADDER_ROW = 48,
    LADDER_HEADER = 16,
    LADDER_LIMIT = 64,
    LADDER_MAX_POINTS = 6,
    LADDER_COORD_LIMIT = 134217728,
    LADDER_HORIZONTAL_MARGIN_Q8 = 26,
    LADDER_VERTICAL_MARGIN_Q8 = 44,
    LADDER_REACH_Q16 = 32768
};

static unsigned u16(const uint8_t *p)
{
    return (unsigned)p[0] << 8 | p[1];
}

static int32_t s16(const uint8_t *p)
{
    unsigned value = u16(p);
    return value <= INT16_MAX ? (int32_t)value : (int32_t)value - 65536;
}

static uint32_t u32(const uint8_t *p)
{
    return (uint32_t)u16(p) << 16 | u16(p + 2);
}

static int32_t s32(const uint8_t *p)
{
    uint32_t value = u32(p);
    return value <= INT32_MAX ? (int32_t)value : -1 - (int32_t)~value;
}

static bool valid_row(const uint8_t *row)
{
    unsigned count = row[22], width = u16(row + 12), height = u16(row + 14);
    int32_t nx = s16(row + 16), ny = s16(row + 18), slope = s16(row + 20);
    int64_t normal_length = (int64_t)nx * nx + (int64_t)ny * ny;
    if (count < 3 || count > LADDER_MAX_POINTS || row[23] > 1 ||
        !width || width > INT16_MAX || !height || height > INT16_MAX ||
        slope < -5400 || slope > 5400 ||
        normal_length < INT64_C(268402688) || normal_length > INT64_C(268468224))
        return false;
    for (unsigned i = 0; i < 3; ++i) {
        int32_t value = s32(row + i * 4);
        if (value < -LADDER_COORD_LIMIT || value > LADDER_COORD_LIMIT) return false;
    }
    for (unsigned i = 0; i < LADDER_MAX_POINTS; ++i) {
        const uint8_t *a = row + 24 + i * 4;
        if (i >= count) {
            if (u32(a)) return false;
            continue;
        }
        int32_t x = s16(a), z = s16(a + 2);
        if (x < -(int32_t)width || x > (int32_t)width ||
            z < -(int32_t)height || z > (int32_t)height)
            return false;
        const uint8_t *b = row + 24 + ((i + 1) % count) * 4;
        int32_t dx = s16(b) - x, dz = s16(b + 2) - z;
        for (unsigned j = 0; j < count; ++j) {
            if (j == i || j == (i + 1) % count) continue;
            const uint8_t *p = row + 24 + j * 4;
            if ((int64_t)dx * (s16(p + 2) - z) <= (int64_t)dz * (s16(p) - x))
                return false;
        }
    }
    return true;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
bool game_ladders_open(const uint8_t *data, uint32_t bytes, GameLadders *out)
{
    if (!data || !out || bytes < LADDER_HEADER ||
        u32(data) != UINT32_C(0x4c445231) || u32(data + 4) != 1 || u32(data + 8) != bytes)
        return false;
    uint32_t count = u32(data + 12);
    if (!count || count > LADDER_LIMIT || bytes != LADDER_HEADER + count * LADDER_ROW)
        return false;
    for (unsigned i = 0; i < count; ++i)
        if (!valid_row(data + LADDER_HEADER + i * LADDER_ROW)) return false;
    *out = (GameLadders){data + LADDER_HEADER, count};
    return true;
}

static bool within_contour(const uint8_t *row, int32_t across, int32_t above)
{
    unsigned count = row[22];
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *a = row + 24 + i * 4;
        const uint8_t *b = row + 24 + ((i + 1) % count) * 4;
        int32_t x = s16(a), z = s16(a + 2);
        int32_t dx = s16(b) - x, dz = s16(b + 2) - z;
        int64_t area = (int64_t)dx * (above - z) - (int64_t)dz * (across - x);
        int32_t tolerance = (dx < 0 ? -dx : dx) * LADDER_VERTICAL_MARGIN_Q8 +
                            (dz < 0 ? -dz : dz) * LADDER_HORIZONTAL_MARGIN_Q8;
        if (area < -tolerance) return false;
    }
    return true;
}

bool game_ladder_contact(const GameLadders *ladders, const int32_t eye[3],
                         int32_t feet_q16, uint32_t radius, GameLadderContact *out)
{
    if (!ladders || !ladders->rows || !ladders->count || !eye || !out || radius > 262144)
        return false;
    bool found = false;
    int32_t closest = (int32_t)radius + LADDER_REACH_Q16;
    for (unsigned i = 0; i < ladders->count; ++i) {
        const uint8_t *row = ladders->rows + i * LADDER_ROW;
        int32_t middle = s32(row + 8);
        int32_t above = (feet_q16 - middle) >> 8;
        int32_t height = (int32_t)u16(row + 14);
        if (above < -height - LADDER_VERTICAL_MARGIN_Q8 || above > height + LADDER_VERTICAL_MARGIN_Q8)
            continue;
        int32_t dx = eye[0] - s32(row), dy = eye[1] - s32(row + 4);
        int32_t extent = (int32_t)u16(row + 12);
        int32_t reach = ((extent + LADDER_HORIZONTAL_MARGIN_Q8) << 8) + closest + (height << 5);
        if (dx < -reach || dx > reach || dy < -reach || dy > reach) continue;
        int32_t nx = s16(row + 16), ny = s16(row + 18);
        int32_t distance = (int32_t)(((int64_t)nx * dx + (int64_t)ny * dy +
                                     (int64_t)s16(row + 20) * (feet_q16 - middle)) >> 14);
        int32_t across = (int32_t)(((int64_t)nx * dy - (int64_t)ny * dx) >> 22);
        if (distance < 0) {
            if (!row[23]) continue;
            distance = -distance;
            nx = -nx;
            ny = -ny;
        }
        if (distance > closest || across < -extent - LADDER_HORIZONTAL_MARGIN_Q8 ||
            across > extent + LADDER_HORIZONTAL_MARGIN_Q8 || !within_contour(row, across, above))
            continue;
        closest = distance;
        int32_t low = INT32_MAX, high = INT32_MIN;
        for (unsigned j = 0; j < row[22]; ++j) {
            int32_t z = s16(row + 26 + j * 4);
            if (z < low) low = z;
            if (z > high) high = z;
        }
        *out = (GameLadderContact){nx, ny, distance, middle + low * 256, middle + high * 256};
        found = true;
    }
    return found;
}
