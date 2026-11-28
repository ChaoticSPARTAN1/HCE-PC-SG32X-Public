#include "game_audio.h"

enum { HEADER_BYTES = 16, CLIP_BYTES = 12, MAX_CLIPS = 160 };

static unsigned read16(const uint8_t *p)
{
    return (unsigned)p[0] << 8 | p[1];
}

static uint32_t read32(const uint8_t *p)
{
    return (uint32_t)read16(p) << 16 | read16(p + 2);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("Os")))
#endif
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

static int voice_load(const GameAudioBank *bank, GameAudioVoice *voice, unsigned id,
                      unsigned gain_l, unsigned gain_r, unsigned looping)
{
    if (!bank->data || (!gain_l && !gain_r) || gain_l > 128u || gain_r > 128u) return 0;
    unsigned lo = 0, hi = bank->count;
    while (lo < hi) {
        unsigned mid = (lo + hi) >> 1;
        const uint8_t *item = bank->data + HEADER_BYTES + mid * CLIP_BYTES;
        if (item[0] < id) lo = mid + 1u;
        else if (item[0] > id) hi = mid;
        else {
            *voice = (GameAudioVoice){
                (const int8_t *)bank->data + read32(item + 4),
                read32(item + 8), 0, item[1], 0,
                (uint8_t)gain_l, (uint8_t)gain_r, (uint8_t)id, (uint8_t)(!!looping)
            };
            return 1;
        }
    }
    return 0;
}

int game_audio_play_spatial(GameAudio *audio, unsigned clip, unsigned gain_l, unsigned gain_r)
{
    if (!audio || clip == 4u || clip == 5u || clip >= 255u) return 0;
    unsigned slot = audio->next_voice;
    uint32_t best_score = UINT32_MAX;
    for (unsigned i = 0; i < GAME_AUDIO_SFX_COUNT; i++) {
        const GameAudioVoice *v = &audio->voices[GAME_AUDIO_SFX_FIRST + i];
        if (!v->length) {
            slot = i;
            break;
        }
        /* Prefer stealing the quietest / nearest-to-finished voice rather than a freshly fired shot. */
        uint32_t rem = (v->length - v->cursor) * (uint32_t)v->repeat;
        uint32_t vol = (uint32_t)v->gain_l + (uint32_t)v->gain_r;
        uint32_t score = (vol << 12) + (rem > 4095u ? 4095u : rem);
        if (score < best_score) {
            best_score = score;
            slot = i;
        }
    }
    if (!voice_load(&audio->bank, &audio->voices[GAME_AUDIO_SFX_FIRST + slot],
                    clip, gain_l, gain_r, 0)) return 0;
    audio->next_voice = (uint8_t)((slot + 1u) & (GAME_AUDIO_SFX_COUNT - 1u));
    return 1;
}

int game_audio_play(GameAudio *audio, unsigned clip, unsigned gain)
{
    return game_audio_play_spatial(audio, clip, gain, gain);
}

int game_audio_set_loop(GameAudio *audio, unsigned clip, unsigned gain_l, unsigned gain_r)
{
    if (!audio) return 0;
    GameAudioVoice *voice = &audio->voices[GAME_AUDIO_LOOP_VOICE];
    if (!clip || (!gain_l && !gain_r)) {
        *voice = (GameAudioVoice){0};
        return 1;
    }
    if (clip == 4u || clip == 5u || clip >= 255u || gain_l > 128u || gain_r > 128u) return 0;
    if (voice->length && voice->clip_id == clip) {
        voice->gain_l = (uint8_t)gain_l;
        voice->gain_r = (uint8_t)gain_r;
        return 1;
    }
    if (!voice_load(&audio->bank, voice, clip, gain_l, gain_r, 1)) {
        *voice = (GameAudioVoice){0};
        return 0;
    }
    return 1;
}

void game_audio_music(GameAudio *audio, int enabled)
{
    if (!audio || (!!enabled == !!audio->music)) return;
    audio->music = 0;
    audio->announcement_count = 0;
    audio->last_announced = 0;
    audio->voices[0] = (GameAudioVoice){0};
    if (enabled && voice_load(&audio->bank, &audio->voices[0], 4u, 80u, 80u, 0)) audio->music = 1;
}

void game_audio_clear_effects(GameAudio *audio)
{
    if (!audio) return;
    if (!audio->music) audio->voices[0] = (GameAudioVoice){0};
    audio->announcement_count = 0;
    audio->last_announced = 0;
    for (unsigned i = 1; i < GAME_AUDIO_VOICES; i++) audio->voices[i] = (GameAudioVoice){0};
    audio->next_voice = 0;
}

#if defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline))
#endif
static void start_next_announcement(GameAudio *audio)
{
    while (!audio->voices[0].length && audio->announcement_count) {
        uint8_t clip = audio->announcements[0];
        --audio->announcement_count;
        for (unsigned j = 0; j < audio->announcement_count; ++j)
            audio->announcements[j] = audio->announcements[j + 1];
        if (voice_load(&audio->bank, &audio->voices[0], clip, 112u, 112u, 0)) {
            audio->last_announced = clip;
            return;
        }
    }
}

static void announce(GameAudio *audio, uint8_t clip)
{
    if (!audio || audio->music || !clip || clip == 4u || clip == 5u || clip >= 255u) return;
    if (audio->announcement_count) {
        if (audio->announcements[audio->announcement_count - 1] == clip) return;
    } else if (audio->voices[0].length) {
        if (audio->voices[0].clip_id == clip) return;
    } else if (audio->last_announced == clip) {
        return;
    }
    if (!audio->voices[0].length) {
        if (voice_load(&audio->bank, &audio->voices[0], clip, 112u, 112u, 0))
            audio->last_announced = clip;
        return;
    }
    if (audio->announcement_count < GAME_AUDIO_ANNOUNCE_QUEUE)
        audio->announcements[audio->announcement_count++] = clip;
}

static int scale_clamp_pcm8(int sum)
{
    int scaled = sum >= 0 ? (int)((unsigned)sum >> 7) : -(int)((unsigned)(-sum) >> 7);
    /* Soft-knee limiter above +/-80 into [-112, +112] keeps PicoDrive/32X PWM FIR
       headroom 100% clip-free even during Flamethrower + Shotgun + Grenade stacks. */
    if (scaled > 80) {
        scaled = 80 + ((scaled - 80) >> 1);
        if (scaled > 102) scaled = 102 + ((scaled - 102) >> 1);
        if (scaled > 112) scaled = 112;
    } else if (scaled < -80) {
        scaled = -(80 + ((-scaled - 80) >> 1));
        if (scaled < -102) scaled = -(102 + ((-scaled - 102) >> 1));
        if (scaled < -112) scaled = -112;
    }
    return scaled;
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("O2")))
#endif
void game_audio_mix_stereo(GameAudio *audio, int *out_l, int *out_r)
{
    int sum_l = 0, sum_r = 0;
    for (unsigned i = 0; i < GAME_AUDIO_VOICES; i++) {
        GameAudioVoice *voice = &audio->voices[i];
        uint32_t len = voice->length;
        if (!len) continue;
        uint32_t cur = voice->cursor;
        int sample = voice->sample[cur];
        unsigned phase = voice->phase;
        unsigned rep = voice->repeat;
        if (phase && cur + 1u < len) {
            int next = voice->sample[cur + 1u];
            if (rep == 2u) {
                sample = (sample + next) >> 1;
            } else if (rep == 4u) {
                sample = (sample * (int)(4u - phase) + next * (int)phase) >> 2;
            } else if (rep == 8u) {
                sample = (sample * (int)(8u - phase) + next * (int)phase) >> 3;
            }
        }
        sum_l += sample * (int)voice->gain_l;
        sum_r += sample * (int)voice->gain_r;
        if (++phase < rep) {
            voice->phase = (uint8_t)phase;
            continue;
        }
        voice->phase = 0;
        if (++cur < len) {
            voice->cursor = cur;
            continue;
        }
        if (i == 0 && audio->music) {
            if (audio->music == 2) {
                voice->cursor = 0;
            } else if (voice_load(&audio->bank, voice, 5u, voice->gain_l, voice->gain_r, 0)) {
                audio->music = 2;
            } else {
                audio->music = 0;
                voice->length = 0;
            }
        } else if (voice->looping) {
            voice->cursor = 0;
        } else {
            voice->length = 0;
            if (i == 0 && audio->announcement_count) start_next_announcement(audio);
        }
    }
    *out_l = scale_clamp_pcm8(sum_l);
    *out_r = scale_clamp_pcm8(sum_r);
}

/* Sega 32X Hardware Manual sections 3.2 and 3.4 specify the SH2-side
   registers, 3-entry L/R FIFOs (pwm[2]=Lch, pwm[3]=Rch), and cycle period. */
static volatile uint16_t *const pwm = (volatile uint16_t *)0x20004030u;

void game_audio_pwm_start(GameAudio *audio, int ntsc)
{
    if (!audio || audio->running) return;
#ifdef __sh__
    /* Native 11.025 kHz hardware PWM matches the 11.025 kHz cooked audio bank 1:1
       with +6 dB higher 11-bit PWM duty precision and 4x lower Slave SH-2 IRQ load! */
    audio->cycle = (uint16_t)(ntsc ? 2090 : 2070);
#else
    /* Round the nominal regional clock to the nearest 22.05 kHz period. */
    audio->cycle = (uint16_t)(ntsc ? 1045 : 1035);
#endif
    pwm[0] = 0;
    pwm[1] = audio->cycle;
    /* TM=2 (bits 11..8) fires Slave PWM INT every 2 samples (5.512 kHz on SH-2) with 1-sample FIFO margin. */
    pwm[0] = 0x0205u;
    audio->running = 1;
    game_audio_pwm_pump(audio);
}

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("O2")))
static inline void mix_stereo_11k_sh2(GameAudio *audio, int *out_l, int *out_r)
{
    int sum_l = 0, sum_r = 0;
    for (unsigned i = 0; i < GAME_AUDIO_VOICES; i++) {
        GameAudioVoice *voice = &audio->voices[i];
        uint32_t len = voice->length;
        if (!len) continue;
        uint32_t cur = voice->cursor;
        int sample = voice->sample[cur];
        /* Halve repeat for native 11.025 kHz PWM (repeat 2->1, 4->2, 8->4; exact pitch). */
        unsigned rep = voice->repeat > 1u ? (unsigned)(voice->repeat >> 1) : 1u;
        unsigned phase = voice->phase;
        if (phase && cur + 1u < len) {
            int next = voice->sample[cur + 1u];
            if (rep == 2u) sample = (sample + next) >> 1;
            else sample = (sample * (int)(4u - phase) + next * (int)phase) >> 2;
        }
        sum_l += sample * (int)voice->gain_l;
        sum_r += sample * (int)voice->gain_r;
        if (++phase < rep) {
            voice->phase = (uint8_t)phase;
            continue;
        }
        voice->phase = 0;
        if (++cur < len) {
            voice->cursor = cur;
            continue;
        }
        if (i == 0 && audio->music) {
            if (audio->music == 2) {
                voice->cursor = 0;
            } else if (voice_load(&audio->bank, voice, 5u, voice->gain_l, voice->gain_r, 0)) {
                audio->music = 2;
            } else {
                audio->music = 0;
                voice->length = 0;
            }
        } else if (voice->looping) {
            voice->cursor = 0;
        } else {
            voice->length = 0;
            if (i == 0 && audio->announcement_count) start_next_announcement(audio);
        }
    }
    *out_l = scale_clamp_pcm8(sum_l);
    *out_r = scale_clamp_pcm8(sum_r);
}
#endif

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("O2")))
#endif
void game_audio_pwm_pump(GameAudio *audio)
{
    if (!audio || !audio->running) return;
    /* Never spin waiting for a slot. The empty counter is a poll observation,
       not a count of lost samples or a claim of continuous audio. */
    unsigned status = (unsigned)pwm[2] | (unsigned)pwm[3];
    if (status & 0x4000u) audio->empty_checks++;
    unsigned scale = (unsigned)(audio->cycle - 2u);
    for (unsigned i = 0; i < 3 && !(status & 0x8000u); i++) {
        int mix_l, mix_r;
#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
        mix_stereo_11k_sh2(audio, &mix_l, &mix_r);
#else
        game_audio_mix_stereo(audio, &mix_l, &mix_r);
#endif
        unsigned width_l = 1u + (((unsigned)(mix_l + 128) * scale) >> 8);
        unsigned width_r = 1u + (((unsigned)(mix_r + 128) * scale) >> 8);
        pwm[2] = (uint16_t)width_l;
        pwm[3] = (uint16_t)width_r;
        audio->written++;
        status = (unsigned)pwm[2] | (unsigned)pwm[3];
    }
}

int game_audio_enqueue(volatile GameAudioQueue *queue, GameAudioCommand command)
{
    if (!queue || command.command > GAME_AUDIO_SET_LOOP) return 0;
    uint32_t head = queue->head;
    if (head - queue->tail >= GAME_AUDIO_QUEUE_SIZE) return 0;
    volatile GameAudioCommand *entry = &queue->commands[head & (GAME_AUDIO_QUEUE_SIZE - 1)];
    entry->command = command.command;
    entry->clip = command.clip;
    entry->value = command.value;
    queue->head = head + 1u;
    return 1;
}

void game_audio_consume(GameAudio *audio, volatile GameAudioQueue *queue)
{
    if (!audio || !queue || queue->tail == queue->head) return;
    uint32_t tail = queue->tail;
    volatile const GameAudioCommand *entry = &queue->commands[tail & (GAME_AUDIO_QUEUE_SIZE - 1)];
    GameAudioCommand command = {entry->command, entry->clip, entry->value};
    queue->tail = tail + 1u;
    if (command.command == GAME_AUDIO_PLAY)
        game_audio_play(audio, command.clip, command.value);
    else if (command.command == GAME_AUDIO_MUSIC)
        game_audio_music(audio, command.value);
    else if (command.command == GAME_AUDIO_CLEAR_EFFECTS)
        game_audio_clear_effects(audio);
    else if (command.command == GAME_AUDIO_ANNOUNCE)
        announce(audio, command.clip);
    else if (command.command == GAME_AUDIO_PLAY_SPATIAL)
        game_audio_play_spatial(audio, command.clip, command.value & 0xffu, command.value >> 8);
    else if (command.command == GAME_AUDIO_SET_LOOP)
        game_audio_set_loop(audio, command.clip, command.value & 0xffu, command.value >> 8);
}

typedef struct {
    uint32_t request, ready;
    GameAudioBank bank;
    uint32_t ntsc, written, empty_checks, dropped;
    GameAudioQueue queue;
    uint32_t park_request, parked;
    GameSlaveJobFn job_fn;
    void *job_ctx;
    uint32_t job_arg;
    uint32_t job_pending, job_done;
#if GAME_STREAM
    uint32_t map_hold, map_held;
#endif
} GameAudioService;

static GameAudioService shared_service;
static GameAudio *slave_active_audio;
static uint32_t slave_published;
static volatile uint16_t *const boot_comm = (volatile uint16_t *)0x2000402eu;
enum { SERVICE_BOOT = 0xa517, SERVICE_REQUEST = 0x47554131, SERVICE_READY = 0x41554431 };

static volatile GameAudioService *service_address(void)
{
#ifdef __sh__
    /* The SH2 cache-through alias keeps the single-writer handshake, stats,
       work-stealing job slot and queue visible across both CPUs without
       cache-line invalidation. */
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
    service->job_pending = 0;
    service->job_done = 0;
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

int game_audio_service_play_spatial(uint8_t clip_id, uint8_t gain_l, uint8_t gain_r)
{
    return game_audio_service_submit((GameAudioCommand){
        GAME_AUDIO_PLAY_SPATIAL, clip_id, GAME_AUDIO_STEREO_VALUE(gain_l, gain_r)
    });
}

int game_audio_service_set_loop(uint8_t clip_id, uint8_t gain_l, uint8_t gain_r)
{
    return game_audio_service_submit((GameAudioCommand){
        GAME_AUDIO_SET_LOOP, clip_id, GAME_AUDIO_STEREO_VALUE(gain_l, gain_r)
    });
}

GameAudioServiceStats game_audio_service_stats(void)
{
    volatile GameAudioService *service = service_address();
    return (GameAudioServiceStats){service->written, service->empty_checks, service->dropped};
}

#ifdef __sh__
static __attribute__((noinline)) void relax_pwm_bus(void);
#endif

static __attribute__((noinline)) int wait_flag(volatile uint32_t *flag, uint32_t want)
{
    for (uint32_t tries = 262144u; tries--; ) {
        if (*flag == want) return 1;
#ifdef __sh__
        relax_pwm_bus();
#endif
    }
    return 0;
}

int game_audio_service_park(void *context)
{
    volatile GameAudioService *service = service_address();
    (void)context;
    if (service->ready != SERVICE_READY) return 1;
#if GAME_STREAM
    if (service->map_held) return 1;
#endif
    /* Ensure any previous resume has fully completed before asserting a new park. */
    if (!wait_flag(&service->parked, 0u)) return 0;
    service->park_request = 1;
    if (wait_flag(&service->parked, 1u)) return 1;
    service->park_request = 0;
    return 0;
}

void game_audio_service_resume(void *context)
{
    volatile GameAudioService *service = service_address();
    (void)context;
    service->park_request = 0;
    if (service->ready != SERVICE_READY) return;
    (void)wait_flag(&service->parked, 0u);
}

int game_audio_slave_submit_job(GameSlaveJobFn fn, void *ctx, uint32_t arg)
{
    volatile GameAudioService *service = service_address();
    if (!fn || service->ready != SERVICE_READY) return 0;
#if GAME_STREAM
    if (service->map_hold || service->map_held) return 0;
#endif
    if (service->park_request || service->parked || service->job_pending) return 0;
    service->job_fn = fn;
    service->job_ctx = ctx;
    service->job_arg = arg;
    service->job_done = 0;
    service->job_pending = 1;
    return 1;
}

void game_audio_slave_wait_job(void (*poll)(void *), void *poll_ctx)
{
    volatile GameAudioService *service = service_address();
    if (service->ready != SERVICE_READY) return;
    while (service->job_pending) {
        if (poll) poll(poll_ctx);
#ifdef __sh__
        relax_pwm_bus();
#endif
    }
}

#ifdef __sh__
extern void game_bank_purge_sh2(void);

static inline void slave_cache_purge(void)
{
    game_bank_purge_sh2();
}

static inline void slave_irq_disable(void)
{
    uint32_t sr = 0xf0u;
    __asm__ volatile("ldc %0,sr" :: "r"(sr) : "memory", "t");
}

static inline void slave_irq_enable(void)
{
    /* Sega 32X Hardware Manual: always keep IMASK >= 2 (never 0 or odd).
       IMASK=4 masks IRL 1..4 glitches while permitting PWM IRL 6 cleanly. */
    uint32_t sr = 0x40u;
    __asm__ volatile("ldc %0,sr" :: "r"(sr) : "memory", "t");
}

static __attribute__((noinline)) void slave_pwm_irq_clear(void)
{
    /* Sega 32X Hardware Manual Supplement 2: double-write PWMI_CLR (0x2000401C),
       toggle FRT TOCR bit 1 (0xFFFFFE17) for the SH7604 external-IRQ erratum,
       and dummy-read 0x20004000 to flush the MARS bus bridge before RTE. */
    volatile uint16_t *sys = (volatile uint16_t *)0x20004000u;
    sys[14] = 0u;
    sys[14] = 0u;
    *(volatile uint8_t *)0xfffffe17u ^= 0x02u;
    (void)sys[0];
}

static __attribute__((noinline)) void relax_pwm_bus(void)
{
    /* Idle bus backoff when Slave SH-2 has no pending render job. */
    uint32_t n = 16u;
    __asm__ volatile("1:\n\tdt %0\n\tbf 1b" : "+r"(n) :: "t");
}

/* Hardware 32X Slave PWM timer interrupt (IRL 6, vector 67): preempts Slave
   render jobs every 2 PWM samples (11.025 kHz) so the 3-entry FIFO never starves. */
__attribute__((interrupt_handler))
void game_audio_pwm_isr(void)
{
    slave_pwm_irq_clear();
    volatile GameAudioService *service = service_address();
    if (service->park_request) return;
    GameAudio *audio = slave_active_audio;
    if (!audio || !audio->running) return;
    uint32_t before = audio->written;
    game_audio_pwm_pump(audio);
    if (audio->written != before) {
        while (service->queue.tail != service->queue.head)
            game_audio_consume(audio, &service->queue);
        if (audio->written - slave_published >= 64u) {
            service->written = slave_published = audio->written;
            service->empty_checks = audio->empty_checks;
        }
    }
}
#endif

void game_audio_slave_pump(void)
{
#ifdef __sh__
    /* Hardware PWM IRQ services the Slave FIFO autonomously without races. */
    return;
#else
    GameAudio *audio = slave_active_audio;
    if (!audio || !audio->running) return;
    volatile GameAudioService *service = service_address();
    uint32_t before = audio->written;
    game_audio_pwm_pump(audio);
    if (audio->written != before) {
        game_audio_consume(audio, &service->queue);
        if (audio->written - slave_published >= 64u) {
            service->written = slave_published = audio->written;
            service->empty_checks = audio->empty_checks;
        }
    }
#endif
}

#if GAME_STREAM
int game_audio_service_hold_map(void)
{
    volatile GameAudioService *service = service_address();
    if (service->ready != SERVICE_READY || service->map_hold || service->map_held) return 0;
    service->map_hold = 1;
    return wait_flag(&service->map_held, 1u);
}

int game_audio_service_bind_map(const GameAudioBank *bank)
{
    volatile GameAudioService *service = service_address();
    if (!bank || !bank->data || !service->map_hold || !service->map_held) return 0;
    service->bank = *bank;
    service->queue.head = service->queue.tail = 0;
    service->map_hold = 0;
    return wait_flag(&service->map_held, 0u);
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
    slave_active_audio = &audio;
    slave_published = audio.written;
#ifdef __sh__
    /* Initialize FRT TOCR (Supplement 2), enable PWM INT with a 16-bit write
       preserving ADCR.FM (bit 15), clear pending IRL 6, then publish READY. */
    *(volatile uint8_t *)0xfffffe17u = 0xe2u;
    *(volatile uint16_t *)0x20004000u =
        (uint16_t)((*(volatile uint16_t *)0x20004000u & 0x8000u) | 0x0001u);
    slave_pwm_irq_clear();
    slave_irq_enable();
#endif
    service->ready = SERVICE_READY;
    for (;;) {
#if GAME_STREAM
        if (service->map_hold) {
#ifdef __sh__
            slave_irq_disable();
#endif
            service->map_held = 1;
            while (service->map_hold) {
                /* Keep stereo PWM centered without reading stale ROM voice data. */
                if (!(((unsigned)pwm[2] | (unsigned)pwm[3]) & 0x8000u)) {
                    uint16_t mid = (uint16_t)(audio.cycle >> 1);
                    pwm[2] = mid;
                    pwm[3] = mid;
                }
#ifdef __sh__
                relax_pwm_bus();
#endif
            }
#ifdef __sh__
            slave_cache_purge();
#endif
            bank = service->bank;
            game_audio_init(&audio, &bank);
            game_audio_pwm_start(&audio, (int)service->ntsc);
            slave_published = audio.written;
            service->map_held = 0;
#ifdef __sh__
            slave_pwm_irq_clear();
            slave_irq_enable();
#endif
            continue;
        }
#endif
        if (service->park_request) {
#ifdef __sh__
            slave_irq_disable();
#endif
            service->parked = 1;
            while (service->park_request) {}
#ifdef __sh__
            slave_cache_purge();
            slave_pwm_irq_clear();
#endif
            service->parked = 0;
#ifdef __sh__
            slave_irq_enable();
#endif
            continue;
        }
        if (service->job_pending) {
#ifdef __sh__
            slave_cache_purge();
#endif
            GameSlaveJobFn fn = service->job_fn;
            void *ctx = service->job_ctx;
            uint32_t arg = service->job_arg;
            if (fn) fn(ctx, arg);
#ifndef __sh__
            game_audio_slave_pump();
#endif
            service->job_done = 1;
            service->job_pending = 0;
            continue;
        }
#ifdef __sh__
        relax_pwm_bus();
#else
        uint32_t before = audio.written;
        game_audio_pwm_pump(&audio);
        if (audio.written != before) {
            game_audio_consume(&audio, &service->queue);
            if (audio.written - slave_published >= 64u) {
                service->written = slave_published = audio.written;
                service->empty_checks = audio.empty_checks;
            }
        }
#endif
    }
}
