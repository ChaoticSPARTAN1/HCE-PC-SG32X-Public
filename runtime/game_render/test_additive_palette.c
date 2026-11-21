#include "additive_palette.h"

#include <assert.h>
#include <stddef.h>

int main(void)
{
    uint8_t tracker[16 * 256];
    for (unsigned i = 0; i < sizeof(tracker); ++i)
        tracker[i] = (uint8_t)i;
    tracker[256 + 2] = 4;
    tracker[256 + 4] = 5;
    const uint8_t pixels[] = {2, 6, 2, 6};
    const uint8_t protected[] = {1, 3};
    uint8_t slots[] = {255, 255, 255};
    assert(game_additive_palette_slots(pixels, sizeof(pixels), tracker, protected,
                                       sizeof(protected), slots, sizeof(slots)));
    assert(slots[0] == 5 && slots[1] == 7 && slots[2] == 8);

    uint8_t full[256];
    for (unsigned i = 0; i < sizeof(full); ++i)
        full[i] = (uint8_t)i;
    slots[0] = 42;
    assert(!game_additive_palette_slots(full, sizeof(full), tracker, NULL, 0, slots, 1));
    assert(slots[0] == 42);
    assert(!game_additive_palette_slots(pixels, GAME_ADDITIVE_MAX_PIXELS + 1, NULL, NULL, 0, slots, 1));
    return 0;
}
