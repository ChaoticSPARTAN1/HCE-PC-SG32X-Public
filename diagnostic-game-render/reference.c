#include "scene.h"
#include "bvh.h"
#include "viewer_camera.h"
#include "gradient_divide.h"
#ifdef CHECK_SOURCE_VISIBILITY
#include "source_visibility_render.h"
static GameRenderVisibility visibility;
uint32_t trace_pixel = UINT32_MAX;
uint32_t trace_face;
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef CHECK_DEFERRED_BANKS
#include "bank_window.h"
#include "scene-config.h"
static const uint8_t *rom_bytes;
static unsigned bank_requests;

const uint8_t *game_bank_window(unsigned page)
{
    if (page >= GAME_ROM_BYTES / GAME_WINDOW_BYTES) return NULL;
    bank_requests++;
    return rom_bytes + page * GAME_WINDOW_BYTES;
}
#endif

int reference_world_render(const WorldScene *scene, const ViewCamera *camera,
    unsigned width, unsigned height, uint8_t *color, uint16_t *depth,
    WorldStats *stats, const RasterHooks *hooks, const WorldClock *clock,
    const WorldTextures *textures, unsigned mode, const WorldBvh *bvh);

enum { MAX_PIXELS = 160 * 112 };
static uint8_t color[2][MAX_PIXELS + 2];
static uint16_t depth[2][MAX_PIXELS + 2];
static unsigned transforms[2];
#ifdef CHECK_DEFERRED_BANKS
static unsigned eager_requests, deferred_requests;
#endif

static uint8_t *read_packet(const char *name, uint32_t *size)
{
    FILE *file = fopen(name, "rb");
    if (!file) return NULL;
    long length = -1;
    if (!fseek(file, 0, SEEK_END)) length = ftell(file);
    if (length <= 0 || fseek(file, 0, SEEK_SET)) {
        fclose(file);
        return NULL;
    }
    uint8_t *data = malloc((size_t)length);
    if (!data || fread(data, 1, (size_t)length, file) != (size_t)length) {
        free(data);
        data = NULL;
    } else *size = (uint32_t)length;
    fclose(file);
    return data;
}

#ifdef CHECK_FRUSTUM_SUPPORT
static uint32_t candidates[2], nodes[2];
#endif

#ifdef CHECK_COMPACT_BVH
static WorldBvh compact_bvh;
int candidate_world_bvh_open(const uint8_t *data, uint32_t bytes, const WorldScene *scene,
                             WorldBvh *out, const RasterHooks *hooks);
#endif

static int match_frame(const WorldScene *scene, const ViewCamera *camera, const WorldTextures *textures,
                       const WorldBvh *bvh, unsigned width, unsigned height, unsigned mode)
{
    WorldStats stats[2] = {{0}, {0}};
    memset(color, 0xa5, sizeof(color));
    memset(depth, 0xa5, sizeof(depth));
#ifdef CHECK_DEFERRED_BANKS
    bank_requests = 0;
#endif
#ifdef CHECK_SOURCE_VISIBILITY
    int baseline = world_render(scene, camera, width, height, color[0] + 1, depth[0] + 1,
                                &stats[0], NULL, NULL, textures, mode, bvh);
#else
    int baseline = reference_world_render(scene, camera, width, height, color[0] + 1, depth[0] + 1,
                                          &stats[0], NULL, NULL, textures, mode, bvh);
#endif
#ifdef CHECK_DEFERRED_BANKS
    unsigned eager = bank_requests;
    bank_requests = 0;
#endif
    int candidate;
#ifdef CHECK_SOURCE_VISIBILITY
    candidate = world_render_with_source_visibility(scene, camera, width, height, color[1] + 1, depth[1] + 1,
                     &stats[1], NULL, NULL, textures, mode, bvh, &visibility);
#else
#ifdef CHECK_COMPACT_BVH
    const WorldBvh *candidate_bvh = &compact_bvh;
#else
    const WorldBvh *candidate_bvh = bvh;
#endif
    candidate = world_render(scene, camera, width, height, color[1] + 1, depth[1] + 1,
                                  &stats[1], NULL, NULL, textures, mode, candidate_bvh);
#endif
#ifdef CHECK_DEFERRED_BANKS
    eager_requests += eager;
    deferred_requests += bank_requests;
#endif
    if (baseline || candidate || memcmp(color[0], color[1], sizeof(color[0])) ||
        memcmp(depth[0], depth[1], sizeof(depth[0]))) {
        fprintf(stderr, "Image mismatch or render error (%d, %d) for %ux%u mode %u\n",
                baseline, candidate, width, height, mode);
        fprintf(stderr, "Camera position %ld %ld %ld, basis", (long)camera->position[0],
                (long)camera->position[1], (long)camera->position[2]);
        for (unsigned i = 0; i < 9; ++i) fprintf(stderr, " %ld", (long)camera->basis[i]);
        fputc('\n', stderr);
        for (unsigned i = 0; i < width * height; ++i) {
            if (color[0][i + 1] == color[1][i + 1] && depth[0][i + 1] == depth[1][i + 1]) continue;
            fprintf(stderr, "First mismatch at %u,%u, color %u -> %u, depth %u -> %u\n",
                    i % width, i / width, (unsigned)color[0][i + 1], (unsigned)color[1][i + 1],
                    (unsigned)depth[0][i + 1], (unsigned)depth[1][i + 1]);
#ifdef CHECK_SOURCE_VISIBILITY
            trace_pixel = i;
            trace_face = UINT32_MAX;
            world_render(scene, camera, width, height, color[0] + 1, depth[0] + 1,
                         &stats[0], NULL, NULL, textures, mode, bvh);
            uint32_t control_face = trace_face;
            trace_face = UINT32_MAX;
            world_render_with_source_visibility(scene, camera, width, height, color[1] + 1,
                depth[1] + 1, &stats[1], NULL, NULL, textures, mode, bvh, &visibility);
            const uint8_t *row = game_render_visibility_row(&visibility, camera->position);
            if (row)
                fprintf(stderr, "Eye cluster %lu, source face %lu -> %lu\n",
                        (unsigned long)((row - visibility.data - visibility.row_offset) / visibility.row_bytes),
                        (unsigned long)control_face, (unsigned long)trace_face);
            trace_pixel = UINT32_MAX;
#endif
            break;
        }
        return 0;
    }
    if (color[1][0] != 0xa5 || depth[1][0] != 0xa5a5 ||
        color[1][1 + width * height] != 0xa5 || depth[1][1 + width * height] != 0xa5a5) return 0;
    transforms[0] += stats[0].transformed;
    transforms[1] += stats[1].transformed;
#ifdef CHECK_SOURCE_VISIBILITY
    return stats[1].candidates <= stats[0].candidates && stats[1].unique == stats[0].unique;
#elif defined(CHECK_FRUSTUM_SUPPORT)
    for (unsigned i = 0; i < 2; ++i) {
        candidates[i] += stats[i].candidates;
        nodes[i] += stats[i].nodes_tested;
    }
    return stats[0].unique == stats[1].unique;
#elif defined(CHECK_DEPTH_REJECTION)
    return stats[0].projected == stats[1].projected && stats[0].candidates == stats[1].candidates &&
           stats[0].unique == stats[1].unique && stats[0].raster.written == stats[1].raster.written &&
           stats[0].raster.submitted == stats[1].raster.submitted &&
           stats[1].raster.tested <= stats[0].raster.tested;
#else
    return stats[0].projected == stats[1].projected && stats[0].candidates == stats[1].candidates &&
           stats[0].unique == stats[1].unique &&
           memcmp(&stats[0].raster, &stats[1].raster, sizeof(RasterStats)) == 0;
#endif
}

static uint32_t random_state = 0xac713597u;
static uint32_t random_word(void)
{
    random_state ^= random_state << 13;
    random_state ^= random_state >> 17;
    random_state ^= random_state << 5;
    return random_state;
}

static int quotient_checks(void)
{
    for (unsigned trial = 0; trial < 100000; trial++) {
        uint32_t d = trial < 31 ? UINT32_C(1) << trial : (random_word() & INT32_MAX) | 1u;
        RenderDivisor divisor = render_divisor(d);
        uint32_t qs[] = {0, 1, 2, INT32_MAX - 1u, INT32_MAX, UINT32_C(1) << 31, random_word()};
        for (unsigned j = 0; j < sizeof(qs) / sizeof(qs[0]); j++) {
            int64_t base = (int64_t)qs[j] * d;
            int64_t points[] = {base - 1, base, base + 1, base + d - 1};
            for (unsigned k = 0; k < sizeof(points) / sizeof(points[0]); k++) {
                int64_t n = points[k];
                if (render_gradient_divide(n, divisor) != n / d ||
                    render_gradient_divide(-n, divisor) != -n / d) return 0;
            }
        }
        if (render_gradient_divide(INT64_MIN, divisor) != INT64_MIN / d ||
            render_gradient_divide(INT64_MAX, divisor) != INT64_MAX / d) return 0;
    }
    return 1;
}

int main(int argc, char **argv)
{
#ifdef CHECK_DEFERRED_BANKS
    if (argc != 2 || !quotient_checks()) return 1;
    uint32_t rom_size = 0;
    uint8_t *rom = read_packet(argv[1], &rom_size);
    GameCartridge cartridge;
    if (!rom || !game_cartridge_open(rom, rom_size, &cartridge) || rom_size != GAME_ROM_BYTES) return 2;
    rom_bytes = rom;
    GameSlice world = cartridge.assets[GAME_WORLD];
    GameSlice texture_packet = cartridge.assets[GAME_TEXTURES];
    GameSlice hierarchy = cartridge.assets[GAME_HIERARCHY];
    const uint8_t *scene_data = world.data, *texture_data = texture_packet.data, *bvh_data = hierarchy.data;
    uint32_t scene_size = world.bytes, texture_size = texture_packet.bytes, bvh_size = hierarchy.bytes;
#else
    unsigned arguments = 4;
#ifdef CHECK_COMPACT_BVH
    arguments++;
#endif
#ifdef CHECK_SOURCE_VISIBILITY
    arguments++;
#endif
    if ((unsigned)argc != arguments || !quotient_checks()) return 1;
    uint32_t scene_size = 0, texture_size = 0, bvh_size = 0;
    uint8_t *scene_data = read_packet(argv[1], &scene_size);
    uint8_t *texture_data = read_packet(argv[2], &texture_size);
    uint8_t *bvh_data = read_packet(argv[3], &bvh_size);
#endif
    WorldScene scene;
    WorldTextures textures;
    WorldBvh bvh;
    ViewCamera cameras[2];
    if (!scene_data || !texture_data || !bvh_data ||
        !world_open(scene_data, scene_size, &scene) ||
        !world_textures_open(texture_data, texture_size, scene.triangles, &textures, NULL) ||
        !world_bvh_open(bvh_data, bvh_size, &scene, &bvh, NULL) ||
        !world_camera(&scene, 0, &cameras[0]) || !world_camera(&scene, 1, &cameras[1])) return 2;
#ifdef CHECK_SOURCE_VISIBILITY
    uint32_t visibility_size = 0;
    uint8_t *visibility_data = read_packet(argv[4], &visibility_size);
    if (!visibility_data || !game_render_visibility_open(visibility_data, visibility_size, scene.triangles,
                                                         &visibility)) return 7;
#endif
#ifdef CHECK_COMPACT_BVH
    uint32_t compact_size = 0;
    uint8_t *compact_data = read_packet(argv[4], &compact_size);
    if (!compact_data || !candidate_world_bvh_open(compact_data, compact_size, &scene, &compact_bvh, NULL) ||
        candidate_world_bvh_open(compact_data, compact_size - 1, &scene, &compact_bvh, NULL)) return 9;
#endif
    unsigned cases = 0;
    for (unsigned camera = 0; camera < 2; camera++) {
        for (unsigned width = 80; width <= 160; width += 80) {
            for (unsigned views = 1; views <= 2; views++) {
                for (unsigned mode = WORLD_FLAT; mode <= WORLD_BAKED; mode++) {
                    if (!match_frame(&scene, &cameras[camera], &textures, &bvh, width,
                                     (width == 80 ? 56 : 112) / views, mode)) return 3;
                    cases++;
                }
            }
        }
#ifndef CHECK_FIXED_CAMERAS_ONLY
        ViewerFlightState flight;
        const ViewerFlightRates rates = {65536, UINT32_C(1) << 28, UINT32_C(1) << 29};
        if (viewer_flight_initialize(&cameras[camera], &flight) != VIEWER_FLIGHT_OK) return 4;
        for (unsigned frame = 0; frame < 64; frame++) {
            ViewerFlightCommand command = {
                .forward = frame < 32 ? 1 : -1,
                .strafe = frame % 16 < 8 ? 1 : -1,
                .yaw = frame < 32 ? 1 : -1,
                .pitch = frame % 16 < 8 ? 1 : -1,
            };
            ViewCamera moving;
            if (viewer_flight_step(&flight, &command, &rates, 8192, &moving) != VIEWER_FLIGHT_OK) return 5;
            if (!match_frame(&scene, &moving, &textures, &bvh, 80, frame & 1 ? 28 : 56,
                             frame % 3)) return 6;
            cases++;
        }
#endif
    }
#ifdef CHECK_SOURCE_VISIBILITY
    printf("PASS %u complete color/depth comparisons and source visibility work-count bounds. Transforms: %u -> %u.\n",
#elif defined(CHECK_FRUSTUM_SUPPORT)
    printf("PASS %u complete color/depth comparisons with frustum support. Transforms: %u -> %u.\n",
#elif defined(CHECK_DEPTH_REJECTION)
    printf("PASS %u complete color/depth comparisons and depth rejection work-count bounds. Transforms: %u -> %u.\n",
#else
    printf("PASS %u complete color/depth and raster-counter comparisons. Transforms: %u -> %u.\n",
#endif
           cases, transforms[0], transforms[1]);
#ifdef CHECK_FRUSTUM_SUPPORT
    printf("Candidate triangles: %u -> %u. BVH nodes: %u -> %u.\n",
           candidates[0], candidates[1], nodes[0], nodes[1]);
#endif
#ifdef CHECK_DEFERRED_BANKS
    printf("Chart page requests: %u eager, %u deferred.\n", eager_requests, deferred_requests);
    free(rom);
    if (!eager_requests || deferred_requests >= eager_requests) return 8;
#else
    free(scene_data);
    free(texture_data);
    free(bvh_data);
#ifdef CHECK_COMPACT_BVH
    free(compact_data);
#endif
#endif
#ifdef CHECK_SOURCE_VISIBILITY
    free(visibility_data);
#endif
    return 0;
}
