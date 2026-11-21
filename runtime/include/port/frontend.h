#ifndef PORT_FRONTEND_H
#define PORT_FRONTEND_H
#include "types.h"
enum { PORT_FRONTEND_VERSION=1, PORT_FRONTEND_BUTTON_COUNT=6,
 PORT_FRONTEND_UNBOUND=255 };
typedef enum { PORT_MENU_TITLE=0, PORT_MENU_MAIN, PORT_MENU_LOBBY } PortMenu;
typedef enum { PORT_BUTTON_A=0, PORT_BUTTON_B, PORT_BUTTON_C,
 PORT_BUTTON_X, PORT_BUTTON_Y, PORT_BUTTON_Z } PortFrontendButton;
typedef enum { PORT_START_RELEASE=0, PORT_START_PRESS, PORT_START_HELD } PortStartEvent;
#define PORT_ACTION_BIT(action) (UINT32_C(1) << (action))
#define PORT_FRONTEND_RADIAL_ACTIONS \
 ((PORT_ACTION_BIT(PORT_ACTION_COUNT)-1u) & \
 ~(PORT_ACTION_BIT(PORT_ACTION_MOVE)|PORT_ACTION_BIT(PORT_ACTION_TURN)| \
 PORT_ACTION_BIT(PORT_ACTION_STRAFE)|PORT_ACTION_BIT(PORT_ACTION_LOOK)| \
 PORT_ACTION_BIT(PORT_ACTION_RADIAL)))
typedef struct {
 uint32_t radial_mask, gesture_id, held_ticks;
 uint8_t bindings[PORT_FRONTEND_BUTTON_COUNT];
 uint8_t effective_pad, full_radial, radial_open, radial_selected;
 uint8_t start_armed, start_active, hold_fired;
 uint8_t sensitivity, invert, assist, slowdown, auto_vertical;
} PortFrontendPort;
typedef enum { PORT_QUALITY_TEXTURES=0, PORT_QUALITY_LIGHTING,
 PORT_QUALITY_RESOLUTION } PortQualityOption;
typedef enum { PORT_LIGHTING_BASE_ONLY=0, PORT_LIGHTING_BAKED_SOURCE=1 } PortLightingPreference;
typedef enum { PORT_RESOLUTION_80_56=0, PORT_RESOLUTION_160_112=1 } PortResolutionPreference;
typedef struct {
 uint8_t textures_enabled, lighting_mode, resolution, configured_mask;
} PortFrontendQuality;
/* Requested preferences only. configured_mask has one bit per PortQualityOption;
   zero means no preference was selected, even if the storage value is zero.
   OFF textures requests the source-lit flat diagnostic path. ON with BASE_ONLY
   requests a base-color patch; ON with BAKED_SOURCE requests an offline
   base-color/source-lightmap patch. This is not a dual-runtime-lightmap mode.
   Renderer capability/application, source bindings and FPS must be checked by
   the renderer separately. Disabling textures preserves lighting preference.
   Resolution IDs name existing 80x56/160x112 diagnostic kernels, not full-game
   performance guarantees. No map, geometry region or vehicle-sprite requirement
   is changed by these preferences. */
typedef struct {
 uint32_t version, hold_threshold_ticks;
 PortConfig config;
 PortFrontendQuality quality;
 PortFrontendPort ports[PORT_HUMAN_CAPACITY];
 uint16_t score_limit;
 uint8_t menu, ready_mask, sandbox_cycle, suicide, ladders, pistol;
} PortFrontendState;
_Static_assert(sizeof(PortFrontendState)<=1024,"Frontend fixed-state reservation");
_Static_assert(PORT_ACTION_COUNT<32,"Action mask capacity");
/* Initialize with explicit validated configuration and a caller-selected positive
   Start hold threshold. Threshold units are supplied input-service ticks; no
   hardware timing or ergonomic default is assumed. Zero control fields are
   unset/configuration storage, not source-default acceptance. Score must be
   explicitly selected before lobby_validate succeeds. Bindings begin
   unbound, so all discrete actions remain in the three-button radial.
   State and context are caller-owned, non-aliasing and single-threaded.
   No call allocates, draws, polls hardware, starts a match or executes an action.
   Non-OK returns leave state, context and result unchanged. */
PortStatus port_frontend_initialize(PortFrontendState *state,
 const PortConfig *config, uint32_t hold_threshold_ticks);
/* Validate selected config (sandbox weapon cycling rejects two humans),
   playable/test roster and all occupied human ready
   flags. Success returns human-view count only; it does not start a match. */
PortStatus port_frontend_lobby_validate(const PortContext *context,
 const PortFrontendState *state, uint8_t *human_views);
/* state must point to initialized storage. Result.sequence echoes gesture_id;
   result.produced for radial_select is a selection PREVIEW ONLY: never dispatch
   it. radial_open/snapshot return the available-action mask, not an event.
   Only radial_release, start_gesture and six_button_shortcut return action masks
   for a future dispatcher; this module never executes them. Other results are
   capability (0/3/6) for pad_prompt_update, otherwise a local state value.
   lobby_enter.value selects PLAY or TEST_ATTRACT; no humans allowed in test.
   lobby_join uses actor_slot/port and value as profile index (0..255).
   lobby_slot_set.value accepts EMPTY/BOT; humans join through lobby_join.
   ready.value is 0/1; map_set.value is 0..18. Roster/config edits clear ready.
   controls_bind: option_id=button A..Z, value=discrete action or UNBOUND.
   pad_prompt_update.value=manual AUTO/THREE/SIX; observed connection/capability
   comes only from context.inputs[port], supplied by an external service.
   start_gesture.option_id=PortStartEvent, held_ticks=elapsed ticks since PRESS.
   Initial/menu-entry/after-disconnect held input requires RELEASE to arm.
   Shortcut calls translate caller-supplied press edges; they do not poll or
   debounce hardware. Continuous movement/look mapping remains unsupported.
   radial_select.value=action; release yields the action mask once, without
   executing it. Menu contents freeze from open until radial_release.
   settings_start_weapons.option_id selects first(0)/second(1), value=weapon ID.
   settings_performance: option_id=PortQualityOption; TEXTURES value=0/1,
   LIGHTING value=PortLightingPreference, RESOLUTION value=PortResolutionPreference.
   It is available from main/lobby; success stores a validated request only.
   Other implemented option setters consume value; no rendering is implied. */
typedef struct { uint32_t gesture_id; uint32_t held_ticks; uint16_t option_id;
 uint16_t value; uint8_t actor_slot; uint8_t port;
 PortFrontendState *state; } PortFrontendRequest;
typedef struct { uint32_t sequence; uint32_t produced; } PortFrontendResult;
PortStatus port_frontend_title_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_main_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_join(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_leave(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_ready(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_slot_set(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_map_set(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_lobby_start(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_profile_edit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_profile_color(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_profile_save(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_bind(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_sensitivity(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_invert(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_assist(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_slowdown(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_controls_auto_vertical(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_pad_prompt_update(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_start_gesture(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_radial_open(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_radial_snapshot(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_radial_select(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_radial_release(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_radial_full_mode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_six_button_shortcut(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_performance(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_sandbox(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_vehicles(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_score(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_skill(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_suicide(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_ladders(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_pistol(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_settings_start_weapons(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_pause_enter(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_pause_resume(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_pause_restart(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_pause_quit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_save_encode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_save_decode(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_save_commit(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
PortStatus port_frontend_save_recover(PortContext *context, const PortFrontendRequest *request, PortFrontendResult *result);
#endif
