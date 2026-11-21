#include "game_audio.h"

enum { HEADER_BYTES = 16, CLIP_BYTES = 12, MAX_CLIPS = 80 };

static unsigned read16(const uint8_t *p)
{
    return (unsigned)p[0] << 8 | p[1];
}

static uint32_t read32(const uint8_t *p)
{
    return (uint32_t)read16(p) << 16 | read16(p + 2);
}

int game_audio_open(GameAudioBank *bank, const void *data, uint32_t bytes)
{
    const uint8_t *p = data;
    if (!bank || !p || bytes < HEADER_BYTES || bytes > (4u << 20) ||
        read32(p) != 0x47554131u || read32(p + 4) != bytes ||
        read16(p + 10) != GAME_AUDIO_RATE || read32(p + 12)) return 0;
    unsigned count = read16(p + 8);
    if (!count || count > MAX_CLIPS || bytes < HEADER_BYTES + count * CLIP_BYTES) return 0;
    uint32_t previous_end = HEADER_BYTES + count * CLIP_BYTES;
    unsigned previous_id = 0;
    for (unsigned i = 0; i < count; i++) {
        const uint8_t *item = p + HEADER_BYTES + i * CLIP_BYTES;
        uint32_t offset = read32(item + 4), length = read32(item + 8);
        unsigned repeat = item[1];
        if ((i && item[0] <= previous_id) || item[0] == 255 ||
            (repeat != 1 && repeat != 2 && repeat != 4 && repeat != 8) || read16(item + 2) ||
            !length || offset > previous_end || offset > bytes || length > bytes - offset) return 0;
        if (offset == previous_end) previous_end += length;
        else {
            const uint8_t *earlier = p + HEADER_BYTES;
            while (earlier != item && (earlier[1] != repeat || read32(earlier + 4) != offset ||
                                       read32(earlier + 8) != length)) earlier += CLIP_BYTES;
            if (earlier == item) return 0;
        }
        previous_id = item[0];
    }
    if (previous_end != bytes) return 0;
    *bank = (GameAudioBank){p, (uint16_t)count};
    return 1;
}

void game_audio_init(GameAudio *audio, const GameAudioBank *bank)
{
    if (!audio) return;
    *audio = (GameAudio){0};
    if (bank) audio->bank = *bank;
}

static int voice_load(const GameAudioBank *bank, GameAudioVoice *voice, unsigned id, unsigned gain)
{
    if (!bank->data || !gain || gain > 128) return 0;
    for (unsigned i = 0; i < bank->count; i++) {
        const uint8_t *item = bank->data + HEADER_BYTES + i * CLIP_BYTES;
        if (item[0] > id) break;
        if (item[0] != id) continue;
        *voice = (GameAudioVoice){(const int8_t *)bank->data + read32(item + 4),
                                 read32(item + 8), 0, item[1], 0, (uint8_t)gain};
        return 1;
    }
    return 0;
}

int game_audio_play(GameAudio *audio, unsigned clip, unsigned gain)
{
    if (!audio || clip == 4 || clip == 5 || clip >= 255) return 0;
    unsigned slot = audio->next_voice;
    for (unsigned i = 1; i < GAME_AUDIO_VOICES; i++) {
        if (audio->voices[i].length) continue;
        slot = i - 1;
        break;
    }
    if (!voice_load(&audio->bank, &audio->voices[slot + 1], clip, gain)) return 0;
    audio->next_voice = (uint8_t)(slot + 1 == GAME_AUDIO_VOICES - 1 ? 0 : slot + 1);
    return 1;
}

void game_audio_music(GameAudio *audio, int enabled)
{
    if (!audio || (!!enabled == !!audio->music)) return;
    audio->music = 0;
    audio->announcement_count = 0;
    audio->voices[0] = (GameAudioVoice){0};
    if (enabled && voice_load(&audio->bank, &audio->voices[0], 4, 80)) audio->music = 1;
}

void game_audio_clear_effects(GameAudio *audio)
{
    if (!audio) return;
    if (!audio->music) audio->voices[0] = (GameAudioVoice){0};
    audio->announcement_count = 0;
    for (unsigned i = 1; i < GAME_AUDIO_VOICES; i++) audio->voices[i] = (GameAudioVoice){0};
    audio->next_voice = 0;
}

static void announce(GameAudio *audio, uint8_t clip)
{
    if (audio->music) return;
    if (!audio->voices[0].length) {
        voice_load(&audio->bank, &audio->voices[0], clip, 112);
    } else if (audio->announcement_count < sizeof(audio->announcements)) {
        audio->announcements[audio->announcement_count++] = clip;
    }
}

static int mix_sample(GameAudio *audio)
{
    int sum = 0;
    for (unsigned i = 0; i < GAME_AUDIO_VOICES; i++) {
        GameAudioVoice *voice = &audio->voices[i];
        if (!voice->length) continue;
        sum += voice->sample[voice->cursor] * (int)voice->gain;
        if (++voice->phase < voice->repeat) continue;
        voice->phase = 0;
        if (++voice->cursor < voice->length) continue;
        if (i || !audio->music) {
            voice->length = 0;
            if (!i && audio->announcement_count) {
                uint8_t clip = audio->announcements[0];
                --audio->announcement_count;
                for (unsigned j = 0; j < audio->announcement_count; ++j)
                    audio->announcements[j] = audio->announcements[j + 1];
                announce(audio, clip);
            }
        } else if (audio->music == 2) {
            voice->cursor = 0;
        } else if (voice_load(&audio->bank, voice, 5, voice->gain)) {
            audio->music = 2;
        } else {
            audio->music = 0;
            voice->length = 0;
        }
    }
    sum /= 128;
    if (sum < -128) return -128;
    if (sum > 127) return 127;
    return sum;
}

/* Sega 32X Hardware Manual sections 3.2 and 3.4 specify the SH2-side
   registers, 3-entry FIFO, cycle-minus-one period and shared mono write. */
static volatile uint16_t *const pwm = (volatile uint16_t *)0x20004030u;

void game_audio_pwm_start(GameAudio *audio, int ntsc)
{
    if (!audio || audio->running) return;
    /* Round the nominal regional clock to the nearest 22.05 kHz period. */
    audio->cycle = (uint16_t)(ntsc ? 1045 : 1035);
    pwm[0] = 0;
    pwm[1] = audio->cycle;
    pwm[0] = 5;
    audio->running = 1;
    game_audio_pwm_pump(audio);
}

void game_audio_pwm_pump(GameAudio *audio)
{
    if (!audio || !audio->running) return;
    /* Never spin waiting for a slot. The empty counter is a poll observation,
       not a count of lost samples or a claim of continuous audio. */
    unsigned status = pwm[2];
    if (status & 0x4000u) audio->empty_checks++;
    for (unsigned i = 0; i < 3 && !(status & 0x8000u); i++) {
        unsigned amplitude = (unsigned)(mix_sample(audio) + 128);
        unsigned width = 1 + ((amplitude * (audio->cycle - 2u)) >> 8);
        pwm[4] = (uint16_t)width;
        audio->written++;
        status = pwm[2];
    }
}

int game_audio_enqueue(volatile GameAudioQueue *queue, GameAudioCommand command)
{
    if (!queue || command.command > GAME_AUDIO_ANNOUNCE) return 0;
    uint32_t head = queue->head;
    if (head - queue->tail >= GAME_AUDIO_QUEUE_SIZE) return 0;
    volatile GameAudioCommand *entry = &queue->commands[head & (GAME_AUDIO_QUEUE_SIZE - 1)];
    entry->command = command.command;
    entry->clip = command.clip;
    entry->value = command.value;
    queue->head = head + 1;
    return 1;
}

void game_audio_consume(GameAudio *audio, volatile GameAudioQueue *queue)
{
    if (!audio || !queue || queue->tail == queue->head) return;
    uint32_t tail = queue->tail;
    volatile const GameAudioCommand *entry = &queue->commands[tail & (GAME_AUDIO_QUEUE_SIZE - 1)];
    GameAudioCommand command = {entry->command, entry->clip, entry->value};
    queue->tail = tail + 1;
    if (command.command == GAME_AUDIO_PLAY) game_audio_play(audio, command.clip, command.value);
    else if (command.command == GAME_AUDIO_MUSIC) game_audio_music(audio, command.value);
    else if (command.command == GAME_AUDIO_CLEAR_EFFECTS) game_audio_clear_effects(audio);
    else if (command.command == GAME_AUDIO_ANNOUNCE) announce(audio, command.clip);
}

typedef struct {
    uint32_t request, ready;
    GameAudioBank bank;
    uint32_t ntsc, written, empty_checks, dropped;
    GameAudioQueue queue;
    uint32_t park_request, parked;
#if GAME_STREAM
    uint32_t map_hold, map_held;
#endif
} GameAudioService;

static GameAudioService shared_service;
static volatile uint16_t *const boot_comm = (volatile uint16_t *)0x2000402eu;
enum { SERVICE_BOOT = 0xa517, SERVICE_REQUEST = 0x47554131, SERVICE_READY = 0x41554431 };

static volatile GameAudioService *service_address(void)
{
#ifdef __sh__
    /* The SH2 cache-through alias keeps the single-writer handshake, stats and
       queue visible across both CPUs without cache-line invalidation. */
    return (volatile GameAudioService *)((uintptr_t)&shared_service | 0x20000000u);
#else
    return &shared_service;
#endif
}

void game_audio_service_prepare(const GameAudioBank *bank, int ntsc)
{
    volatile GameAudioService *service = service_address();
    if (!bank || !bank->data || service->request) return;
    service->bank = *bank;
    service->ntsc = !!ntsc;
    service->request = SERVICE_REQUEST;
    *boot_comm = SERVICE_BOOT;
}

int game_audio_service_ready(void)
{
    return service_address()->ready == SERVICE_READY;
}

int game_audio_service_submit(GameAudioCommand command)
{
    volatile GameAudioService *service = service_address();
    if (service->ready != SERVICE_READY) return 0;
#if GAME_STREAM
    if (service->map_hold || service->map_held) return 0;
#endif
    if (game_audio_enqueue(&service->queue, command)) return 1;
    service->dropped++;
    return 0;
}

GameAudioServiceStats game_audio_service_stats(void)
{
    volatile GameAudioService *service = service_address();
    return (GameAudioServiceStats){service->written, service->empty_checks, service->dropped};
}

int game_audio_service_park(void *context)
{
    volatile GameAudioService *service = service_address();
    (void)context;
    if (service->ready != SERVICE_READY) return 1;
#if GAME_STREAM
    if (service->map_held) return 1;
#endif
    service->park_request = 1;
    for (uint32_t tries = 0; tries < 262144; ++tries) {
        if (service->parked) return 1;
    }
    service->park_request = 0;
    return 0;
}

void game_audio_service_resume(void *context)
{
    (void)context;
    service_address()->park_request = 0;
}

#if GAME_STREAM
int game_audio_service_hold_map(void)
{
    volatile GameAudioService *service = service_address();
    if (service->ready != SERVICE_READY || service->map_hold || service->map_held) return 0;
    service->map_hold = 1;
    for (uint32_t tries = 0; tries < 262144; ++tries)
        if (service->map_held) return 1;
    return 0;
}

int game_audio_service_bind_map(const GameAudioBank *bank)
{
    volatile GameAudioService *service = service_address();
    if (!bank || !bank->data || !service->map_hold || !service->map_held) return 0;
    service->bank = *bank;
    service->queue.head = service->queue.tail = 0;
    service->map_hold = 0;
    for (uint32_t tries = 0; tries < 262144; ++tries)
        if (!service->map_held) return 1;
    return 0;
}
#endif

#ifdef __sh__
static __attribute__((noinline)) void relax_pwm_bus(void)
{
    /* A FIFO period is about 1040 cycles. Relax between full reads so the
       idle loop does not monopolize the shared bus. */
    __asm__ volatile(".rept 32\n\tnop\n\t.endr");
}
#endif

_Noreturn void game_audio_slave_entry(void)
{
    volatile GameAudioService *service = service_address();
    while (*boot_comm != SERVICE_BOOT || service->request != SERVICE_REQUEST) {}
    GameAudioBank bank = service->bank;
    GameAudio audio;
    game_audio_init(&audio, &bank);
    game_audio_pwm_start(&audio, (int)service->ntsc);
    service->ready = SERVICE_READY;
    uint32_t published = audio.written;
    for (;;) {
#if GAME_STREAM
        if (service->map_hold) {
            service->map_held = 1;
            while (service->map_hold) {
                /* Keep PWM centered without reading stale ROM voice data. */
                if (!(pwm[2] & 0x8000u)) pwm[4] = audio.cycle / 2;
#ifdef __sh__
                relax_pwm_bus();
#endif
            }
#ifdef __sh__
            volatile uint8_t *cache = (volatile uint8_t *)0xfffffe92u;
            *cache = (uint8_t)((*cache & 0xcfu) | 0x10u);
#endif
            bank = service->bank;
            game_audio_init(&audio, &bank);
            game_audio_pwm_start(&audio, (int)service->ntsc);
            published = audio.written;
            service->map_held = 0;
            continue;
        }
#endif
        if (service->park_request) {
            service->parked = 1;
            while (service->park_request) {}
            service->parked = 0;
            continue;
        }
        uint32_t before = audio.written;
        game_audio_pwm_pump(&audio);
        if (audio.written == before) {
#ifdef __sh__
            relax_pwm_bus();
#endif
            continue;
        }
        game_audio_consume(&audio, &service->queue);
        /* Publish on sample progress rather than writing shared SDRAM during
           each FIFO-full poll. Readers accept a bounded stale diagnostic. */
        if (audio.written - published >= 64u) {
            service->written = published = audio.written;
            service->empty_checks = audio.empty_checks;
        }
    }
}
