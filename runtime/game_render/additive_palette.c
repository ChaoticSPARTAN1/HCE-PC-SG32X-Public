#include "additive_palette.h"

bool game_additive_palette_slots(const uint8_t *pixels, unsigned pixel_count,
                                 const uint8_t tracker[16 * 256],
                                 const uint8_t *protected, unsigned protected_count,
                                 uint8_t *slots, unsigned slot_count)
{
    if (!pixels || !pixel_count || pixel_count > GAME_ADDITIVE_MAX_PIXELS ||
        !slots || !slot_count || slot_count > GAME_ADDITIVE_PALETTE_COLORS ||
        (protected_count && !protected) || protected_count > 256)
        return false;

    uint8_t flags[256] = {0};
    for (unsigned i = 0; i < pixel_count; ++i)
        flags[pixels[i]] = 1;
    if (tracker) {
        /* Bit 0 marks original backgrounds, bit 1 marks derived HUD colors.
           Keeping them distinct avoids following the table transitively. */
        for (unsigned i = 0; i < 256; ++i) {
            if (!(flags[i] & 1))
                continue;
            for (unsigned row = 1; row < 16; ++row)
                flags[tracker[row * 256 + i]] |= 2;
        }
    }
    for (unsigned i = 0; i < protected_count; ++i)
        flags[protected[i]] |= 2;

    uint8_t selected[GAME_ADDITIVE_PALETTE_COLORS];
    unsigned count = 0;
    /* The first-person emissive color and the three fixed HUD colors
       have stable meanings even when their pixels are absent. */
    for (unsigned i = 1; i < 253 && count < slot_count; ++i) {
        if (!flags[i])
            selected[count++] = (uint8_t)i;
    }
    if (count != slot_count)
        return false;
    for (unsigned i = 0; i < count; ++i)
        slots[i] = selected[i];
    return true;
}
