#include "grenade_fx.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    uint8_t packet[65536], color[80 * 56];
    uint16_t depth[80 * 56], palette[] = {0, 0x0001, 0x7fff};
    ViewCamera camera = {{0,0,0}, {0,1073741824,0, 0,0,1073741824, 1073741824,0,0}};
    const ViewFrustum frustum = {256, 64 * 65536, 65536, 22937};
    const ViewViewport viewport = {0,0,80,28};
    const int32_t position[] = {2 * 65536, 0, 0};
    ViewPrepared prepared;
    GrenadeFx fx;
    assert(argc == 2);
    FILE *file = fopen(argv[1], "rb");
    assert(file);
    size_t bytes = fread(packet, 1, sizeof(packet), file);
    assert(bytes < sizeof(packet) && feof(file) && !fclose(file));
    assert(grenade_fx_open(packet, (uint32_t)bytes, palette, 3, &fx));
    assert(!grenade_fx_open(packet, (uint32_t)bytes - 1, palette, 3, &fx));
    assert(view_prepare(&camera, &frustum, &viewport, &prepared) == VIEW_OK);
    memset(color, 0, sizeof(color));
    memset(depth, 0, sizeof(depth));
    assert(!grenade_fx_draw(&fx, FX_PLASMA_BLAST, 0, position, &prepared, color, depth, NULL));
    memset(depth, 255, sizeof(depth));
    assert(grenade_fx_draw(&fx, FX_PLASMA_BLAST, 0, position, &prepared, color, depth, NULL));
    assert(!grenade_fx_draw(&fx, FX_PLASMA_BLAST, fx.layers[FX_PLASMA_BLAST].ticks,
                            position, &prepared, color, depth, NULL));
    for (unsigned i = 0; i < sizeof(color); ++i) {
        assert(depth[i] == UINT16_MAX);
        if (i >= 80 * 28) assert(color[i] == 0);
    }
    puts("Grenade packet bounds, occlusion, visible writes, expiry and split-view isolation passed");
    return 0;
}
