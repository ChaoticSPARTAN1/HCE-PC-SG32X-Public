#ifndef GAME_AUDIO_H
#define GAME_AUDIO_H

#include <stdint.h>

enum { GAME_AUDIO_RATE = 22050, GAME_AUDIO_VOICES = 4, GAME_AUDIO_QUEUE_SIZE = 16 };
enum { GAME_AUDIO_FIRE_BASE = 16, GAME_AUDIO_RELOAD_BASE = 32,
       GAME_AUDIO_EMPTY_RELOAD_BASE = 48, GAME_AUDIO_MELEE_BASE = 64,
       GAME_AUDIO_PLASMA_CHARGED = 80, GAME_AUDIO_GRENADE_THROW = 81,
       GAME_AUDIO_GRENADE_BLAST_BASE = 82, GAME_AUDIO_WEAPON_OVERHEAT = 84,
       GAME_AUDIO_MOUNT_FIRE_BASE = 96, GAME_AUDIO_BANSHEE_IMPACT = 106, GAME_AUDIO_FUEL_ROD_IMPACT = 107,
       GAME_AUDIO_GAME_OVER = 113, GAME_AUDIO_BLUE_FLAG_BASE = 120, GAME_AUDIO_RED_FLAG_BASE = 123,
       GAME_AUDIO_DOUBLE_KILL = 126,
       GAME_AUDIO_RUNNING_RIOT = 129, GAME_AUDIO_KILLING_SPREE = 130,
       GAME_AUDIO_ODDBALL = 131, GAME_AUDIO_SLAYER = 133, GAME_AUDIO_CTF = 134, GAME_AUDIO_TELEPORT = 139,
       GAME_AUDIO_RESPAWN_COUNTDOWN = 141, GAME_AUDIO_TEAM_SLAYER = 147,
       GAME_AUDIO_PLAYER_RESPAWN = 143, GAME_AUDIO_DEATH_QUIET = 156 };

typedef struct {
    const uint8_t *data;
    uint16_t count;
} GameAudioBank;

typedef struct {
    const int8_t *sample;
    uint32_t length, cursor;
    uint8_t repeat, phase, gain;
} GameAudioVoice;

typedef struct {
    GameAudioBank bank;
    GameAudioVoice voices[GAME_AUDIO_VOICES];
    uint32_t empty_checks, written;
    uint16_t cycle;
    uint8_t music, next_voice, running;
    uint8_t announcements[4], announcement_count;
} GameAudio;

/* GUA1 holds source-derived signed PCM8 mono with 1, 2 or 4 PWM periods/sample. */
int game_audio_open(GameAudioBank *bank, const void *data, uint32_t bytes);
void game_audio_init(GameAudio *audio, const GameAudioBank *bank);
/* Effect gain is 0..128. Zero/missing clips leave active voices unchanged. */
int game_audio_play(GameAudio *audio, unsigned clip, unsigned gain);
void game_audio_music(GameAudio *audio, int enabled);
void game_audio_clear_effects(GameAudio *audio);
/* Exclusive PWM owner. The same CPU must run start and pump. */
void game_audio_pwm_start(GameAudio *audio, int ntsc);
void game_audio_pwm_pump(GameAudio *audio);

/* A single producer and single consumer can share this queue through uncached
   SDRAM aliases. Clear the queue before releasing the consumer. The producer
   submits commands and the consumer owns all GameAudio and PWM operations. */
enum { GAME_AUDIO_PLAY, GAME_AUDIO_MUSIC, GAME_AUDIO_CLEAR_EFFECTS, GAME_AUDIO_ANNOUNCE };
typedef struct { uint8_t command, clip, value; } GameAudioCommand;
typedef struct {
    volatile uint32_t head, tail;
    volatile GameAudioCommand commands[GAME_AUDIO_QUEUE_SIZE];
} GameAudioQueue;

int game_audio_enqueue(volatile GameAudioQueue *queue, GameAudioCommand command);
void game_audio_consume(GameAudio *audio, volatile GameAudioQueue *queue);

typedef struct { uint32_t written, empty_checks, dropped; } GameAudioServiceStats;

/* Prepare after master BSS initialization. COMM7 is reserved until the slave
   acknowledges via service_ready. Bank storage remains at one immutable ROM
   address throughout service. The master submits, the slave alone mixes. */
void game_audio_service_prepare(const GameAudioBank *bank, int ntsc);
int game_audio_service_ready(void);
int game_audio_service_submit(GameAudioCommand command);
int game_audio_service_park(void *context);
void game_audio_service_resume(void *context);
#if GAME_STREAM
/* Hold is independent of the short mapper park. Rebind only after the new
   cartridge bank has been validated. */
int game_audio_service_hold_map(void);
int game_audio_service_bind_map(const GameAudioBank *bank);
#endif
GameAudioServiceStats game_audio_service_stats(void);
_Noreturn void game_audio_slave_entry(void);

#endif
