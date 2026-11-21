#ifndef PORT_TYPES_H
#define PORT_TYPES_H
#include <stdint.h>
#include <stddef.h>
typedef enum { PORT_OK=0, PORT_NOT_IMPLEMENTED, PORT_INVALID_ARGUMENT,
 PORT_CAPACITY_EXCEEDED, PORT_SOURCE_MISSING, PORT_UNSUPPORTED, PORT_CANCELLED } PortStatus;
enum { PORT_MAP_COUNT=19, PORT_WEAPON_COUNT=10, PORT_GRENADE_COUNT=2,
 PORT_VEHICLE_VARIANTS=8, PORT_ACTOR_CAPACITY=4, PORT_HUMAN_CAPACITY=2,
 PORT_PROJECTILE_CAPACITY=64, PORT_VEHICLE_CAPACITY=32, PORT_JOB_CAPACITY=64,
 PORT_EVENT_CAPACITY=64, PORT_STREAM_CAPACITY=8, PORT_INVALID_ID=65535 };
/* Object capacities are provisional engineering ceilings, never source facts. */
typedef enum { PORT_EMPTY=0, PORT_HUMAN=1, PORT_BOT=2 } PortActorKind;
typedef enum { PORT_PLAY=0, PORT_TEST_ATTRACT=1 } PortSessionMode;
typedef enum { PORT_PAD_AUTO=0, PORT_PAD_THREE=3, PORT_PAD_SIX=6 } PortPadKind;
typedef struct { uint8_t kind, port, profile, reserved; } PortActorSlot;
typedef struct { PortActorSlot slots[PORT_ACTOR_CAPACITY]; uint8_t mode; } PortRoster;
typedef struct { uint16_t id; uint8_t edition; const char *cache_id; const char *label; } PortMap;
typedef struct { uint16_t id; const char *name; } PortNamedId;
typedef struct { uint8_t map_id, first_weapon, second_weapon, difficulty;
 uint8_t pad_kind[2]; uint8_t vehicle_sprites_required; } PortConfig;
typedef struct { uint32_t sequence, source_tick; uint16_t first, count;
 uint8_t view, state; uint16_t reserved; } PortRenderJob;
typedef struct { int32_t position[3], velocity[3]; uint32_t source_binding;
 uint16_t state, owner; } PortObject;
typedef struct { uint32_t identity, binding, tick; uint16_t actor, type; } PortEvent;
typedef struct { uint32_t sequence, offset, bytes, digest; } PortStreamBlock;
typedef enum { PORT_ACTION_MOVE=0, PORT_ACTION_TURN, PORT_ACTION_STRAFE,
 PORT_ACTION_LOOK, PORT_ACTION_FIRE, PORT_ACTION_CHARGE, PORT_ACTION_JUMP,
 PORT_ACTION_USE_BOARD, PORT_ACTION_SWAP, PORT_ACTION_GRENADE_SELECT,
 PORT_ACTION_GRENADE_THROW, PORT_ACTION_RELOAD, PORT_ACTION_MELEE,
 PORT_ACTION_ZOOM, PORT_ACTION_CROUCH, PORT_ACTION_FLASHLIGHT,
 PORT_ACTION_SCORE, PORT_ACTION_PAUSE, PORT_ACTION_RADIAL, PORT_ACTION_COUNT
} PortAction;
typedef struct { uint32_t sample_tick, held, pressed, released;
 uint8_t port, detected_pad, override_pad, connected; } PortInputSample;
typedef struct { int32_t position[3], rotation[3], aim[3];
 uint32_t first_person_binding, hud_binding, animation_tick;
 uint16_t x, y, width, height; uint8_t actor_slot, controller_port;
 uint8_t active, reserved; } PortHumanView;
typedef struct { uint32_t sequence, simulation_tick;
 uint16_t first_job, job_count; uint8_t requested_view_mask, completed_view_mask;
 uint8_t hud_ready_mask, reserved; } PortFramePublication;
typedef struct { PortRoster roster; uint32_t tick;
 PortHumanView human_views[PORT_HUMAN_CAPACITY];
 PortInputSample inputs[PORT_HUMAN_CAPACITY];
 PortFramePublication publication;
 PortObject actors[PORT_ACTOR_CAPACITY];
 PortObject projectiles[PORT_PROJECTILE_CAPACITY];
 PortObject vehicles[PORT_VEHICLE_CAPACITY];
 PortRenderJob jobs[PORT_JOB_CAPACITY]; PortEvent events[PORT_EVENT_CAPACITY];
 PortStreamBlock streams[PORT_STREAM_CAPACITY];
 uint16_t projectile_count, vehicle_count, job_count, event_count, stream_count;
} PortContext;
/* No allocator, I/O, MMIO, cache barrier or synchronization is hidden here.
   Context and request/output buffers are caller-owned. Stubs never modify them.
   Implementation must bound every count, preserve source identities and use
   explicit cache/bus publication; volatile alone is not a coherence protocol. */
#endif
