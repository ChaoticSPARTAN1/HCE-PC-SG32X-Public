#ifndef GAME_AUDIO_H
#define GAME_AUDIO_H

#include <stdint.h>

enum {
    GAME_AUDIO_RATE = 22050,
    GAME_AUDIO_VOICES = 6,
    GAME_AUDIO_LOOP_VOICE = 1,
    GAME_AUDIO_SFX_FIRST = 2,
    GAME_AUDIO_SFX_COUNT = 4,
    GAME_AUDIO_ANNOUNCE_QUEUE = 8,
    GAME_AUDIO_QUEUE_SIZE = 16
};

enum {
    /* UI & title music */
    GAME_AUDIO_UI_CURSOR = 0,
    GAME_AUDIO_UI_FORWARD = 1,
    GAME_AUDIO_UI_BACK = 2,
    GAME_AUDIO_MUSIC_START = 4,
    GAME_AUDIO_MUSIC_LOOP = 5,
    GAME_AUDIO_TITLE_BADGE = 6,

    /* Handheld weapon primary fire (16 + weapon_id, 0..9) */
    GAME_AUDIO_FIRE_BASE = 16,
    GAME_AUDIO_FIRE_PISTOL = 16,
    GAME_AUDIO_FIRE_AR = 17,
    GAME_AUDIO_FIRE_SNIPER = 18,
    GAME_AUDIO_FIRE_ROCKET = 19,
    GAME_AUDIO_FIRE_NEEDLER = 20,
    GAME_AUDIO_FIRE_PLASMA_RIFLE = 21,
    GAME_AUDIO_FIRE_SHOTGUN = 22,
    GAME_AUDIO_FIRE_PLASMA_PISTOL = 23,
    GAME_AUDIO_FIRE_FUEL_ROD = 24,
    GAME_AUDIO_FIRE_FLAMETHROWER = 25,

    /* Handheld weapon reload & melee (base + weapon_id) */
    GAME_AUDIO_RELOAD_BASE = 32,
    GAME_AUDIO_EMPTY_RELOAD_BASE = 48,
    GAME_AUDIO_MELEE_BASE = 64,

    /* Combat, secondary weapon & weapon-mechanics cues */
    GAME_AUDIO_PLASMA_CHARGED = 80,
    GAME_AUDIO_GRENADE_THROW = 81,
    GAME_AUDIO_GRENADE_BLAST_BASE = 82,
    GAME_AUDIO_FRAG_BLAST = 82,
    GAME_AUDIO_PLASMA_GRENADE_BLAST = 83,
    GAME_AUDIO_WEAPON_OVERHEAT = 84,
    GAME_AUDIO_ROCKET_IMPACT = 85,
    GAME_AUDIO_NEEDLER_DETONATE = 86,
    GAME_AUDIO_NEEDLER_SUPERCOMBINE = 87,
    GAME_AUDIO_SHOTGUN_PUMP = 88,
    GAME_AUDIO_SHOTGUN_READY = 89,
    GAME_AUDIO_SHOTGUN_RELOAD_ENTER = 90,
    GAME_AUDIO_SHOTGUN_RELOAD_EXIT_EMPTY = 91,
    GAME_AUDIO_PLASMA_CHARGE_START = 92,
    GAME_AUDIO_PLASMA_CHARGE_LOOP = 93,
    GAME_AUDIO_PLASMA_PISTOL_OVERHEAT = 94,
    GAME_AUDIO_FUEL_ROD_OVERHEAT = 95,

    /* Mounted vehicle weapons & impacts (96 + vehicle_id, secondary at 104..105) */
    GAME_AUDIO_MOUNT_FIRE_BASE = 96,
    GAME_AUDIO_MOUNT_WARTHOG = 96,
    GAME_AUDIO_MOUNT_GHOST = 97,
    GAME_AUDIO_MOUNT_SCORPION_CANNON = 98,
    GAME_AUDIO_MOUNT_BANSHEE_PLASMA = 99,
    GAME_AUDIO_MOUNT_RWARTHOG = 100,
    GAME_AUDIO_MOUNT_SHADE_TURRET = 101,
    GAME_AUDIO_MOUNT_MP_WARTHOG = 102,
    GAME_AUDIO_MOUNT_WRAITH_MORTAR = 103,
    GAME_AUDIO_MOUNT_SCORPION_COAX = 104,
    GAME_AUDIO_MOUNT_BANSHEE_FUEL_ROD = 105,
    GAME_AUDIO_BANSHEE_IMPACT = 106,
    GAME_AUDIO_FUEL_ROD_IMPACT = 107,
    GAME_AUDIO_SCORPION_SHELL_FLYBY = 108,
    GAME_AUDIO_SCORPION_SUSPENSION = 109,
    GAME_AUDIO_FLAMETHROWER_IGNITE = 110,

    /* Multiplayer announcer & match cues (112 + MultiplayerInformationSound index) */
    GAME_AUDIO_GAME_OVER = 113,
    GAME_AUDIO_BLUE_FLAG_BASE = 120,
    GAME_AUDIO_RED_FLAG_BASE = 123,
    GAME_AUDIO_DOUBLE_KILL = 126,
    GAME_AUDIO_TRIPLE_KILL = 127,
    GAME_AUDIO_KILLTACULAR = 128,
    GAME_AUDIO_RUNNING_RIOT = 129,
    GAME_AUDIO_KILLING_SPREE = 130,
    GAME_AUDIO_ODDBALL = 131,
    GAME_AUDIO_SLAYER = 133,
    GAME_AUDIO_CTF = 134,
    GAME_AUDIO_TELEPORT = 139,
    GAME_AUDIO_RESPAWN_COUNTDOWN = 141,
    GAME_AUDIO_HILL_MOVE = 142,
    GAME_AUDIO_PLAYER_RESPAWN = 143,
    GAME_AUDIO_TEAM_KOTH = 144,
    GAME_AUDIO_TEAM_ODDBALL = 145,
    GAME_AUDIO_TEAM_SLAYER = 147,
    GAME_AUDIO_KOTH = 148,
    GAME_AUDIO_HILL_CONTESTED = 151,
    GAME_AUDIO_HILL_CONTROLLED = 152,
    GAME_AUDIO_HILL_OCCUPIED = 153,

    /* Five distinct owned player death grunts (156..160) */
    GAME_AUDIO_DEATH_BASE = 156,
    GAME_AUDIO_DEATH_COUNT = 5,
    GAME_AUDIO_DEATH_QUIET = 156,
    GAME_AUDIO_DEATH_VIOLENT = 157,
    GAME_AUDIO_DEATH_GRUNT_2 = 158,
    GAME_AUDIO_DEATH_GRUNT_3 = 159,
    GAME_AUDIO_DEATH_GRUNT_4 = 160,

    /* Continuous vehicle engine loops (161 + vehicle_id, 0..7) */
    GAME_AUDIO_ENGINE_BASE = 161,
    GAME_AUDIO_ENGINE_WARTHOG = 161,
    GAME_AUDIO_ENGINE_GHOST = 162,
    GAME_AUDIO_ENGINE_SCORPION = 163,
    GAME_AUDIO_ENGINE_BANSHEE = 164,
    GAME_AUDIO_ENGINE_RWARTHOG = 165,
    GAME_AUDIO_ENGINE_SHADE_TURRET = 166,
    GAME_AUDIO_ENGINE_MP_WARTHOG = 167,
    GAME_AUDIO_ENGINE_WRAITH = 168,

    /* Shield, powerup & flesh/blood combat cues */
    GAME_AUDIO_SHIELD_HIT = 170,
    GAME_AUDIO_SHIELD_LOW = 171,
    GAME_AUDIO_SHIELD_DEPLETED = 172,
    GAME_AUDIO_SHIELD_RECHARGE = 173,
    GAME_AUDIO_OVERSHIELD_PICKUP = 174,
    GAME_AUDIO_CAMO_PICKUP = 175,
    GAME_AUDIO_HEALTH_PICKUP = 176,
    GAME_AUDIO_FLESH_HIT = 177,
    GAME_AUDIO_BLOOD_IMPACT = 178,
    GAME_AUDIO_SHIELD_IMPACT_EXT = 179
};

typedef struct {
    const uint8_t *data;
    uint16_t count;
} GameAudioBank;

typedef struct {
    const int8_t *sample;
    uint32_t length, cursor;
    uint8_t repeat, phase, gain_l, gain_r, clip_id, looping;
} GameAudioVoice;

typedef struct {
    GameAudioBank bank;
    GameAudioVoice voices[GAME_AUDIO_VOICES];
    uint32_t empty_checks, written;
    uint16_t cycle;
    uint8_t music, next_voice, running, last_announced;
    uint8_t announcements[GAME_AUDIO_ANNOUNCE_QUEUE], announcement_count;
} GameAudio;

/* GUA1 holds source-derived signed PCM8 mono with 1, 2, 4 or 8 PWM periods/sample. */
int game_audio_open(GameAudioBank *bank, const void *data, uint32_t bytes);
void game_audio_init(GameAudio *audio, const GameAudioBank *bank);
/* Effect gain is 0..128 per channel. Zero/missing clips leave active voices unchanged. */
int game_audio_play(GameAudio *audio, unsigned clip, unsigned gain);
int game_audio_play_spatial(GameAudio *audio, unsigned clip, unsigned gain_l, unsigned gain_r);
/* Voice 1 continuous loop channel. clip==0 or zero gains stops it; same clip updates stereo gain seamlessly. */
int game_audio_set_loop(GameAudio *audio, unsigned clip, unsigned gain_l, unsigned gain_r);
void game_audio_music(GameAudio *audio, int enabled);
void game_audio_clear_effects(GameAudio *audio);
void game_audio_mix_stereo(GameAudio *audio, int *out_l, int *out_r);
/* Exclusive PWM owner. The same CPU must run start and pump. */
void game_audio_pwm_start(GameAudio *audio, int ntsc);
void game_audio_pwm_pump(GameAudio *audio);

/* A single producer and single consumer can share this queue through uncached
   SDRAM aliases. Clear the queue before releasing the consumer. The producer
   submits commands and the consumer owns all GameAudio and PWM operations. */
enum {
    GAME_AUDIO_PLAY = 0,
    GAME_AUDIO_MUSIC = 1,
    GAME_AUDIO_CLEAR_EFFECTS = 2,
    GAME_AUDIO_ANNOUNCE = 3,
    GAME_AUDIO_PLAY_SPATIAL = 4,
    GAME_AUDIO_SET_LOOP = 5
};
#define GAME_AUDIO_STEREO_VALUE(l, r) \
    ((uint16_t)(((unsigned)(l) & 0xffu) | (((unsigned)(r) & 0xffu) << 8)))
typedef struct { uint8_t command, clip; uint16_t value; } GameAudioCommand;
typedef struct {
    volatile uint32_t head, tail;
    volatile GameAudioCommand commands[GAME_AUDIO_QUEUE_SIZE];
} GameAudioQueue;

int game_audio_enqueue(volatile GameAudioQueue *queue, GameAudioCommand command);
void game_audio_consume(GameAudio *audio, volatile GameAudioQueue *queue);

typedef struct { uint32_t written, empty_checks, dropped; } GameAudioServiceStats;

/* Slave SH-2 parallel render work-stealing job callback. Long jobs should call
   game_audio_slave_pump() every ~1,500 cycles to keep the 3-entry PWM FIFO fed. */
typedef void (*GameSlaveJobFn)(void *ctx, uint32_t arg);

/* Prepare after master BSS initialization. COMM7 is reserved until the slave
   acknowledges via service_ready. Bank storage remains at one immutable ROM
   address throughout service. The master submits, the slave alone mixes. */
void game_audio_service_prepare(const GameAudioBank *bank, int ntsc);
int game_audio_service_ready(void);
int game_audio_service_submit(GameAudioCommand command);
int game_audio_service_play_spatial(uint8_t clip_id, uint8_t gain_l, uint8_t gain_r);
int game_audio_service_set_loop(uint8_t clip_id, uint8_t gain_l, uint8_t gain_r);
int game_audio_service_park(void *context);
void game_audio_service_resume(void *context);
int game_audio_slave_submit_job(GameSlaveJobFn fn, void *ctx, uint32_t arg);
void game_audio_slave_wait_job(void (*poll)(void *), void *poll_ctx);
void game_audio_slave_pump(void);
#if GAME_STREAM
/* Hold is independent of the short mapper park. Rebind only after the new
   cartridge bank has been validated. */
int game_audio_service_hold_map(void);
int game_audio_service_bind_map(const GameAudioBank *bank);
#endif
GameAudioServiceStats game_audio_service_stats(void);
_Noreturn void game_audio_slave_entry(void);

#endif
