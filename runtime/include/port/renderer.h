#ifndef PORT_RENDERER_H
#define PORT_RENDERER_H
#include "types.h"
typedef struct { uint32_t frame_id; uint32_t sequence; uint16_t cell_id; uint16_t material_id; uint8_t view_id; uint8_t quality; } PortRendererRequest;
typedef struct { uint32_t sequence; uint32_t produced; } PortRendererResult;
PortStatus port_renderer_initialize(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_build(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_projection(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_visibility(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_clip(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_first_person(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_view_hud(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cells_union(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_portal_cull(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_lod_select(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_palette_bind(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_lighting_apply(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_material_shade(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_triangle_transform(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_triangle_clip(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_triangle_flat(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_triangle_textured(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_triangle_gouraud(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_direct15_path(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_sprite_mask(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_sprite_scale(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_sprite_depth(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_near_plane(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_depth_test(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_transparency_resolve(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_jobs_build(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_jobs_publish(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_jobs_acquire(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_jobs_complete(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_frame_join(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_frame_present(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_lookup(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_reserve(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_pin(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_unpin(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_evict(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_cache_publish(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
PortStatus port_renderer_bank_prefetch(PortContext *context, const PortRendererRequest *request, PortRendererResult *result);
#endif
