#include "game_ui.h"
#include "port/registry.h"
#include "waypoint.h"

enum {
    UP = 1, DOWN = 2, LEFT = 4, RIGHT = 8, B = 16, C = 32, A = 64, START = 128,
    GLYPHS = 95, BASE_IMAGES = 24, WEAPON_IMAGES = 10,
    HEADER = 48, GLYPH_BYTES = 8, IMAGE_BYTES = 8,
    IMAGE_TABLE = HEADER + GLYPHS * GLYPH_BYTES,
    TRACKER_SIZE = 32, TRACKER_FRAME = TRACKER_SIZE * TRACKER_SIZE / 2,
    TRACKER_HEADER = 68, TRACKER_ART = TRACKER_HEADER + GAME_UI_TRACKER_PHASES * TRACKER_FRAME,
    TRACKER_BYTES = TRACKER_ART + 16 * 256,
    LOGO = 0, PANEL, BORDER, CARNAGE, HEALTH, RETICLE, PROFILE,
    PROFILES = BASE_IMAGES - PROFILE,
    GRADIENT = BASE_IMAGES + WEAPON_IMAGES, MAIN_ART, MULTIPLAYER_ART = MAIN_ART + 4,
    MULTIPLAYER_HEADER, PROFILE_HEADER, MAP_HEADER, TYPE_HEADER, SHELL_IMAGES,
    HUD_SHIELD_FRAME = SHELL_IMAGES, HUD_SHIELD, HUD_HEALTH, HUD_TRACKER, HUD_TRACKER_CENTER,
    HUD_BLIP, HUD_GRENADE, HUD_PLASMA_GRENADE, HUD_WEAPON_ICON,
    HUD_AMMO_METER = HUD_WEAPON_ICON + WEAPON_IMAGES, HUD_IMAGES = HUD_AMMO_METER + WEAPON_IMAGES,
    LIGHT = GAME_UI_MENU_BASE + 13, DIM = GAME_UI_MENU_BASE + 14,
    BACK = GAME_UI_MENU_BASE + 15, DISABLED = 223,
    MAP_ROW = 0, BOTS_ROW, SCORE_ROW, TIME_ROW, TEXTURE_ROW, RESOLUTION_ROW, FRAMING_ROW, LOBBY_ROWS,
    CREDITS_ROW = 4
};

static const uint8_t limits[] = {5, 10, 15, 25, 50};
static const uint8_t ctf_limits[] = {1, 3, 5, 10};
static const uint8_t oddball_limits[] = {1, 2, 5, 10, 15};
static const uint8_t time_limits[] = {1, 5, 10, 15};

enum { SLAYER, CAPTURE_THE_FLAG, TEAM_SLAYER, ODDBALL, WEAPON_TEST, GAME_TYPES };

static unsigned game_type_id(const GameUiSetup *setup)
{
    if (setup->ctf) return CAPTURE_THE_FLAG;
    if (setup->team_slayer) return TEAM_SLAYER;
    if (setup->oddball) return ODDBALL;
    return setup->weapon_test ? WEAPON_TEST : SLAYER;
}

int game_ui_team_mode(const GameUiSetup *setup)
{
    return setup->ctf || setup->team_slayer;
}

static unsigned count_humans(unsigned mask)
{
    return (mask & 1u) + ((mask >> 1) & 1u);
}

static void enter(GameUi *ui, GameUiScreen screen)
{
    ui->screen = (uint8_t)screen;
    ui->armed = ui->row = ui->error = 0;
    ui->radial_mask[0] = ui->radial_mask[1] = 0;
    ui->radial_choice[0] = ui->radial_choice[1] = 0;
}

int game_ui_init(GameUi *ui, uint32_t maps, unsigned default_map)
{
    if (!ui || default_map >= GAME_UI_MAPS || !(maps & (1u << default_map)) ||
        (maps >> GAME_UI_MAPS)) return 0;
    *ui = (GameUi){0};
    ui->available_maps = maps;
    ui->setup.map = (uint8_t)default_map;
    ui->setup.score_limit = 25;
    ui->setup.minutes = 5;
    ui->setup.textures = 1;
    ui->setup.color[1] = 1;
    ui->setup.teams[1] = 1;
    return 1;
}

static void join(GameUi *ui, unsigned port)
{
    unsigned bit = 1u << port;
    if (ui->setup.humans & bit) return;
    ui->setup.humans |= (uint8_t)bit;
    ui->ready = 0;
    if (ui->setup.bots > GAME_UI_ACTORS - count_humans(ui->setup.humans))
        ui->setup.bots--;
}

static void remove_player(GameUi *ui, unsigned port)
{
    unsigned bit = 1u << port;
    ui->setup.humans &= (uint8_t)~bit;
    ui->ready &= (uint8_t)~bit;
    if (port == ui->owner && ui->setup.humans) ui->owner = (uint8_t)(port ^ 1u);
}

static unsigned remove_disconnected(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS])
{
    unsigned removed = 0;
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
        if ((ui->setup.humans & (1u << port)) && !pads[port].detected) {
            remove_player(ui, port);
            removed = 1;
        }
    }
    return removed;
}

static unsigned rotate(unsigned value, unsigned size, int direction)
{
    if (direction > 0) return value + 1 == size ? 0 : value + 1;
    return value ? value - 1 : size - 1;
}

static void lobby_adjust(GameUi *ui, int direction)
{
    unsigned old = ui->setup.map;
    unsigned limit;
    switch (ui->row) {
    case MAP_ROW:
        do {
            old = rotate(old, GAME_UI_MAPS, direction);
        } while (!(ui->available_maps & (1u << old)));
        ui->setup.map = (uint8_t)old;
        break;
    case BOTS_ROW:
        limit = GAME_UI_ACTORS + 1 - count_humans(ui->setup.humans);
        ui->setup.bots = (uint8_t)rotate(ui->setup.bots, limit, direction);
        break;
    case SCORE_ROW: {
        const uint8_t *choices = limits;
        unsigned count = sizeof(limits);
        if (ui->setup.ctf) {
            choices = ctf_limits;
            count = sizeof(ctf_limits);
        } else if (ui->setup.oddball) {
            choices = oddball_limits;
            count = sizeof(oddball_limits);
        }
        for (old = 0; old + 1 < count && choices[old] != ui->setup.score_limit; old++) {}
        ui->setup.score_limit = choices[rotate(old, count, direction)];
        break;
    }
    case TIME_ROW:
        for (old = 0; old + 1 < sizeof(time_limits) && time_limits[old] != ui->setup.minutes; old++) {}
        ui->setup.minutes = time_limits[rotate(old, sizeof(time_limits), direction)];
        break;
    case TEXTURE_ROW: ui->setup.textures ^= 1u; break;
    case RESOLUTION_ROW:
        ui->setup.detail = (uint8_t)rotate(ui->setup.detail, GAME_UI_DETAIL_COUNT, direction);
        break;
    case FRAMING_ROW: ui->setup.narrow_split = (uint8_t)rotate(ui->setup.narrow_split, 3, direction); break;
    default: return;
    }
    ui->ready = 0;
}

static uint16_t armed_press(GameUi *ui, const GameUiPad *pad, unsigned port)
{
    unsigned bit = 1u << port;
    if (!pad->detected) ui->armed &= (uint8_t)~bit;
    else if (ui->armed & bit) return pad->pressed;
    else if (!pad->held) ui->armed |= (uint8_t)bit;
    return 0;
}

int game_ui_uses_menu_music(GameUiScreen screen)
{
    return screen == GAME_UI_TITLE || screen == GAME_UI_LOBBY || screen >= GAME_UI_MAIN_MENU;
}

static uint8_t shell_menu(GameUi *ui, uint16_t key)
{
    int multiplayer = ui->screen == GAME_UI_MULTIPLAYER;
    if (key & B) {
        enter(ui, multiplayer ? GAME_UI_MAIN_MENU : GAME_UI_TITLE);
        if (multiplayer) ui->row = 1;
        return GAME_UI_BACK;
    }
    if (key & (UP | DOWN)) {
        ui->row = (uint8_t)rotate(ui->row, multiplayer ? 4 : CREDITS_ROW + 1, (key & DOWN) ? 1 : -1);
        ui->error = 0;
        return GAME_UI_CURSOR;
    }
    if (key & (A | START)) {
        if (ui->row == 1) {
            enter(ui, multiplayer ? GAME_UI_PROFILES : GAME_UI_MULTIPLAYER);
            return GAME_UI_FORWARD;
        }
        if (!multiplayer && ui->row == CREDITS_ROW) {
            enter(ui, GAME_UI_CREDITS);
            return GAME_UI_FORWARD;
        }
        ui->error = 1;
        return GAME_UI_DENIED;
    }
    return GAME_UI_SILENT;
}

static uint8_t choose_profiles(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS],
                               const uint16_t pressed[GAME_UI_PORTS])
{
    uint8_t sound = remove_disconnected(ui, pads) ? GAME_UI_BACK : GAME_UI_SILENT;
    unsigned prior_ready = ui->ready;
    unsigned prior_humans = ui->setup.humans;
    unsigned advance = 0;
    if (!prior_humans && !pads[ui->owner].detected && pads[ui->owner ^ 1u].detected) ui->owner ^= 1u;
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
        unsigned bit = 1u << port;
        uint16_t key = pressed[port];
        if (!(ui->setup.humans & bit)) {
            if (key & (A | START)) {
                if (!ui->setup.humans) ui->owner = (uint8_t)port;
                join(ui, port);
                sound = GAME_UI_FORWARD;
            } else if ((key & B) && !ui->setup.humans && port == ui->owner) {
                enter(ui, GAME_UI_MULTIPLAYER);
                ui->row = 1;
                return GAME_UI_BACK;
            }
            continue;
        }
        if (key & B) {
            if (ui->ready & bit) ui->ready &= (uint8_t)~bit;
            else remove_player(ui, port);
            sound = GAME_UI_BACK;
        } else if (key & (LEFT | RIGHT | C)) {
            ui->setup.color[port] = (uint8_t)rotate(ui->setup.color[port], PROFILES, (key & LEFT) ? -1 : 1);
            ui->ready &= (uint8_t)~bit;
            sound = GAME_UI_CURSOR;
        } else if (key & (A | START)) {
            if (port == ui->owner && (prior_ready & bit)) advance = 1;
            ui->ready |= (uint8_t)bit;
            sound = GAME_UI_FORWARD;
        }
    }
    if (advance && ui->setup.humans == prior_humans && ui->ready == ui->setup.humans) {
        enter(ui, GAME_UI_MAP_SELECT);
        return GAME_UI_FORWARD;
    }
    return sound;
}

GameUiEvent game_ui_step(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS])
{
    GameUiEvent out = {GAME_UI_NO_COMMAND, GAME_UI_SILENT};
    uint16_t pressed[GAME_UI_PORTS];
    unsigned port;
    if (!ui || !pads || ui->screen == GAME_UI_PLAY) return out;
    for (port = 0; port < GAME_UI_PORTS; port++) pressed[port] = armed_press(ui, &pads[port], port);
    if (ui->screen == GAME_UI_TITLE) {
        for (port = 0; port < GAME_UI_PORTS; port++) {
            if (!(pressed[port] & (A | START))) continue;
            ui->owner = (uint8_t)port;
            enter(ui, GAME_UI_MAIN_MENU);
            ui->row = 1;
            out.sound = GAME_UI_FORWARD;
            break;
        }
        return out;
    }
    if (ui->screen == GAME_UI_MAIN_MENU || ui->screen == GAME_UI_MULTIPLAYER) {
        if (!pads[ui->owner].detected && pads[ui->owner ^ 1u].detected) ui->owner ^= 1u;
        out.sound = shell_menu(ui, pressed[ui->owner]);
        return out;
    }
    if (ui->screen == GAME_UI_CREDITS) {
        if (!pads[ui->owner].detected && pads[ui->owner ^ 1u].detected) ui->owner ^= 1u;
        if (pressed[ui->owner] & (A | B | START)) {
            enter(ui, GAME_UI_MAIN_MENU);
            ui->row = CREDITS_ROW;
            out.sound = GAME_UI_BACK;
        }
        return out;
    }
    if (ui->screen == GAME_UI_PROFILES) {
        out.sound = choose_profiles(ui, pads, pressed);
        return out;
    }
    if (ui->screen == GAME_UI_MAP_SELECT || ui->screen == GAME_UI_GAME_TYPE) {
        if (remove_disconnected(ui, pads)) {
            if (!ui->setup.humans) enter(ui, GAME_UI_PROFILES);
            out.sound = GAME_UI_BACK;
            return out;
        }
        uint16_t key = pressed[ui->owner];
        int map = ui->screen == GAME_UI_MAP_SELECT;
        if (key & B) {
            enter(ui, map ? GAME_UI_PROFILES : GAME_UI_MAP_SELECT);
            out.sound = GAME_UI_BACK;
        } else if (key & (A | START)) {
            enter(ui, map ? GAME_UI_GAME_TYPE : GAME_UI_LOBBY);
            ui->ready = ui->setup.humans;
            out.sound = GAME_UI_FORWARD;
        } else if (map && (key & (UP | DOWN | LEFT | RIGHT))) {
            lobby_adjust(ui, (key & (DOWN | RIGHT)) ? 1 : -1);
            ui->ready = ui->setup.humans;
            out.sound = GAME_UI_CURSOR;
        } else if (!map && (key & (UP | DOWN | LEFT | RIGHT))) {
            static const uint8_t defaults[GAME_TYPES] = {25, 3, 50, 2, 25};
            unsigned mode = game_type_id(&ui->setup);
            int direction = (key & (RIGHT | DOWN)) ? 1 : -1;
            do {
                mode = rotate(mode, GAME_TYPES, direction);
            } while ((mode == CAPTURE_THE_FLAG && !ui->ctf_available) ||
                     (mode == ODDBALL && !ui->oddball_available));
            ui->setup.ctf = mode == CAPTURE_THE_FLAG;
            ui->setup.team_slayer = mode == TEAM_SLAYER;
            ui->setup.oddball = mode == ODDBALL;
            ui->setup.weapon_test = mode == WEAPON_TEST;
            ui->setup.score_limit = defaults[mode];
            out.sound = GAME_UI_CURSOR;
        }
        return out;
    }
    if (ui->screen == GAME_UI_LOBBY) {
        if (remove_disconnected(ui, pads)) {
            if (!ui->setup.humans) enter(ui, GAME_UI_PROFILES);
            out.sound = GAME_UI_BACK;
            return out;
        }
        if (pressed[ui->owner] & B) {
            enter(ui, GAME_UI_GAME_TYPE);
            out.sound = GAME_UI_BACK;
            return out;
        }
        for (port = 0; port < GAME_UI_PORTS; port++) {
            unsigned bit = 1u << port;
            uint16_t key = pressed[port];
            if (ui->setup.humans & bit) {
                if ((key & B) && !(ui->ready & bit)) {
                    remove_player(ui, port);
                    out.sound = GAME_UI_BACK;
                } else if (key & (A | B)) {
                    ui->ready ^= (uint8_t)bit;
                    out.sound = (ui->ready & bit) ? GAME_UI_FORWARD : GAME_UI_BACK;
                } else if (key & C) {
                    if (game_ui_team_mode(&ui->setup)) ui->setup.teams[port] ^= 1u;
                    else ui->setup.color[port] = (uint8_t)rotate(ui->setup.color[port], PROFILES, 1);
                    ui->ready &= (uint8_t)~bit;
                    out.sound = GAME_UI_CURSOR;
                }
            } else if (key & (A | START)) {
                join(ui, port);
                pressed[port] = 0;
                out.sound = GAME_UI_FORWARD;
            }
        }
        if (!ui->setup.humans) {
            enter(ui, GAME_UI_PROFILES);
            return out;
        }
        uint16_t key = pressed[ui->owner];
        if (key & (UP | DOWN)) {
            ui->row = (uint8_t)rotate(ui->row, LOBBY_ROWS, (key & DOWN) ? 1 : -1);
            out.sound = GAME_UI_CURSOR;
        } else if (key & (LEFT | RIGHT)) {
            lobby_adjust(ui, (key & RIGHT) ? 1 : -1);
            out.sound = GAME_UI_CURSOR;
        } else if (key & START) {
            if (game_ui_team_mode(&ui->setup) && !ui->setup.bots &&
                (ui->setup.humans != 3 || ui->setup.teams[0] == ui->setup.teams[1])) {
                ui->error = 3;
                out.sound = GAME_UI_DENIED;
            } else if (ui->ready == ui->setup.humans) {
                enter(ui, GAME_UI_PLAY);
                out.command = GAME_UI_START;
                out.sound = GAME_UI_FORWARD;
            } else {
                ui->error = 1;
                out.sound = GAME_UI_DENIED;
            }
        }
        if (out.sound == GAME_UI_FORWARD) ui->error = 0;
        return out;
    }
    unsigned controlling = ui->screen == GAME_UI_PAUSE ? ui->pause_owner : ui->owner;
    uint16_t key = pressed[controlling];
    if (!pads[controlling].detected) {
        unsigned other = controlling ^ 1u;
        if (ui->setup.humans & (1u << other)) key = pressed[other];
    }
    if (ui->screen == GAME_UI_PAUSE) {
        if (key & (UP | DOWN)) {
            ui->row = (uint8_t)rotate(ui->row, 3, (key & DOWN) ? 1 : -1);
            out.sound = GAME_UI_CURSOR;
        } else if (key & (A | B | START)) {
            static const GameUiCommand commands[] = {GAME_UI_RESUME, GAME_UI_RESTART, GAME_UI_QUIT};
            out.command = (key & (B | START)) ? GAME_UI_RESUME : commands[ui->row];
            out.sound = out.command == GAME_UI_QUIT ? GAME_UI_BACK : GAME_UI_FORWARD;
            enter(ui, out.command == GAME_UI_QUIT ? GAME_UI_LOBBY : GAME_UI_PLAY);
            if (out.command == GAME_UI_QUIT) ui->ready = 0;
        }
    } else if (ui->screen == GAME_UI_RESULTS && (key & (A | B | START))) {
        enter(ui, GAME_UI_MAP_SELECT);
        out.command = GAME_UI_QUIT;
        out.sound = GAME_UI_BACK;
    }
    return out;
}

void game_ui_pause(GameUi *ui, unsigned port)
{
    if (!ui || ui->screen != GAME_UI_PLAY || port >= GAME_UI_PORTS ||
        !(ui->setup.humans & (1u << port))) return;
    enter(ui, GAME_UI_PAUSE);
    ui->pause_owner = (uint8_t)port;
}

void game_ui_results(GameUi *ui, const int16_t scores[GAME_UI_ACTORS])
{
    if (!ui || !scores || ui->screen != GAME_UI_PLAY) return;
    for (unsigned i = 0; i < GAME_UI_ACTORS; i++) ui->scores[i] = scores[i];
    enter(ui, GAME_UI_RESULTS);
}

void game_ui_match_failed(GameUi *ui)
{
    if (!ui || ui->screen != GAME_UI_PLAY) return;
    enter(ui, GAME_UI_LOBBY);
    ui->ready = 0;
    ui->error = 2;
}

void game_ui_radial_open(GameUi *ui, unsigned port, unsigned actions)
{
    if (!ui || ui->screen != GAME_UI_PLAY || port >= GAME_UI_PORTS ||
        !(ui->setup.humans & (1u << port)) || ui->radial_mask[port]) return;
    unsigned allowed = GAME_UI_RELOAD | GAME_UI_SWAP | GAME_UI_MELEE | GAME_UI_GRENADE;
    if (ui->setup.weapon_test) {
        allowed |= GAME_UI_NEXT_WEAPON;
        actions |= GAME_UI_NEXT_WEAPON;
    }
    ui->radial_mask[port] = (uint8_t)(actions & allowed);
    ui->radial_choice[port] = 0;
}

void game_ui_radial_select(GameUi *ui, unsigned port, uint16_t held)
{
    if (!ui || port >= GAME_UI_PORTS || !ui->radial_mask[port]) return;
    unsigned action = 0;
    switch (held & (UP | DOWN | LEFT | RIGHT)) {
    case UP: action = GAME_UI_RELOAD; break;
    case RIGHT: action = GAME_UI_SWAP; break;
    case DOWN: action = GAME_UI_MELEE; break;
    case LEFT: action = GAME_UI_GRENADE; break;
    default: break;
    }
    if ((held & C) && (ui->radial_mask[port] & GAME_UI_NEXT_WEAPON)) action = GAME_UI_NEXT_WEAPON;
    if (action) ui->radial_choice[port] = (uint8_t)(action & ui->radial_mask[port]);
}

unsigned game_ui_radial_close(GameUi *ui, unsigned port, int commit)
{
    if (!ui || port >= GAME_UI_PORTS) return 0;
    unsigned action = commit ? ui->radial_mask[port] & ui->radial_choice[port] : 0;
    ui->radial_mask[port] = ui->radial_choice[port] = 0;
    return action;
}

static unsigned u16(const uint8_t *p) { return ((unsigned)p[0] << 8) | p[1]; }
static uint32_t u32(const uint8_t *p) { return ((uint32_t)u16(p) << 16) | u16(p + 2); }

int game_ui_assets_open(GameUiAssets *assets, const void *data, uint32_t bytes)
{
    const uint8_t *p = data;
    if (!assets || !p || bytes < HEADER || bytes > 1u << 20 ||
        u32(p + 4) != bytes || u16(p + 8) != GLYPHS) return 0;
    uint32_t magic = u32(p), image_end = bytes;
    unsigned has_waypoints = magic == 0x47554934u;
    unsigned packed = magic == 0x47554932u || magic == 0x47554933u || has_waypoints;
    if (!packed && magic != 0x47554931u) return 0;
    const uint8_t *tracker = 0;
    const uint8_t *waypoints = 0;
    unsigned count = u16(p + 10);
    if (magic == 0x47554933u || has_waypoints) {
        unsigned tail = TRACKER_BYTES + (has_waypoints ? GAME_UI_WAYPOINT_BYTES : 0);
        if (count != HUD_IMAGES || bytes < HEADER + tail) return 0;
        image_end -= tail;
        tracker = p + image_end;
        if (u32(tracker) != 0x52445231u && u32(tracker) != 0x52445232u) return 0;
        for (unsigned i = 0; i < 256; ++i)
            if (tracker[TRACKER_ART + i] != i) return 0;
        if (has_waypoints) {
            waypoints = tracker + TRACKER_BYTES;
            if (u32(waypoints) != 0x57505431u || u32(waypoints + 4) != GAME_UI_WAYPOINT_BYTES ||
                waypoints[11] != 128) return 0;
            for (unsigned i = 0; i < 256; ++i)
                if (waypoints[GAME_UI_WAYPOINT_ART + i] != i) return 0;
        }
    }
    unsigned range = u32(p + 12);
    if (count == HUD_IMAGES ? (range < 256 || range > 128u * 256u) :
        (range || (count != BASE_IMAGES && count != BASE_IMAGES + WEAPON_IMAGES && count != SHELL_IMAGES))) return 0;
    unsigned body = IMAGE_TABLE + count * IMAGE_BYTES;
    if (body > image_end) return 0;
    for (unsigned i = 0; i < 16; i++) if (u16(p + 16 + i * 2) & 0x8000u) return 0;
    for (unsigned i = 0; i < GLYPHS; i++) {
        const uint8_t *g = p + HEADER + i * GLYPH_BYTES;
        unsigned length = g[2] * g[3], offset = body + u16(g + 6);
        if (g[2] > 32 || g[3] > 32 || !g[4] || g[4] > 32 || g[5] ||
            offset > image_end || length > image_end - offset) return 0;
    }
    for (unsigned i = 0; i < count; i++) {
        const uint8_t *d = p + IMAGE_TABLE + i * IMAGE_BYTES;
        unsigned w = u16(d), h = u16(d + 2);
        uint32_t offset = u32(d + 4);
        if (!w || w > 320 || !h || h > 224 || offset < body || offset > image_end)
            return 0;
        unsigned length = w * h;
        if (i == HUD_SHIELD || i == HUD_HEALTH || i >= HUD_AMMO_METER) length = (length + 1) / 2;
        else if (i >= SHELL_IMAGES) length = (length + 7) / 8;
        else if (packed) length = (length + 1) / 2;
        if (length > image_end - offset) return 0;
    }
    *assets = (GameUiAssets){p, bytes, (uint16_t)count, (uint16_t)range, (uint8_t)packed, tracker, waypoints};
    return 1;
}

void game_ui_menu_palette(const GameUiAssets *assets, volatile uint16_t *palette)
{
    if (!assets || !assets->data || !palette) return;
    for (unsigned i = 0; i < 16; i++) palette[GAME_UI_MENU_BASE + i] = (uint16_t)u16(assets->data + 16 + i * 2);
    palette[DISABLED] = 0x35ad;
}

void game_ui_preview_palette(const uint8_t *preview, volatile uint16_t *palette)
{
    for (unsigned i = 0; i < 16; i++) palette[1 + i] = (uint16_t)u16(preview + 4 + i * 2);
}

void game_ui_hud_palette(const GameUiAssets *assets, volatile uint16_t *palette)
{
    if (!assets || !assets->data || !palette) return;
    palette[GAME_UI_HUD_INK] = (uint16_t)u16(assets->data + 16);
    palette[GAME_UI_HUD_DIM] = (uint16_t)u16(assets->data + 40);
    palette[GAME_UI_HUD_BACK] = 0;
}

unsigned game_ui_tracker_phase(const GameUiAssets *assets, uint32_t tick)
{
    if (assets->tracker && assets->tracker[3] == '2')
        return (tick % 63u) * GAME_UI_TRACKER_PHASES / 63u;
    return (tick / 3u) % GAME_UI_TRACKER_PHASES;
}

static int valid_canvas(const GameUiCanvas *canvas)
{
    return canvas && canvas->pixels && canvas->width && canvas->width <= 320 &&
           canvas->height && canvas->height <= 224 && canvas->stride >= canvas->width;
}

static void progress(const GameUiCanvas *canvas)
{
    if (canvas->progress) canvas->progress(canvas->context);
}

static void box(const GameUiCanvas *canvas, int x, int y, int w, int h, uint8_t ink)
{
    int right = x + w, bottom = y + h;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (right > canvas->width) right = canvas->width;
    if (bottom > canvas->height) bottom = canvas->height;
    if (right <= x || bottom <= y) return;
    for (; y < bottom; y++) {
        volatile uint8_t *row = canvas->pixels + y * canvas->stride;
        for (int i = x; i < right; i++) row[i] = ink;
        if (!(y & 3)) progress(canvas);
    }
}

static inline unsigned palette_nibble(const uint8_t *pixels, unsigned i)
{
    return (pixels[i / 2] >> (i & 1 ? 0 : 4)) & 15u;
}

static void blit(const GameUiCanvas *canvas, const uint8_t *pixels, int x, int y,
                 unsigned width, unsigned height, unsigned ink, unsigned packed)
{
    for (unsigned row = 0; row < height; row++) {
        int py = y + (int)row;
        if (py < 0 || py >= canvas->height) continue;
        volatile uint8_t *dst = canvas->pixels + py * canvas->stride;
        for (unsigned col = 0; col < width; col++) {
            int px = x + (int)col;
            unsigned i = row * width + col;
            unsigned value = packed ? palette_nibble(pixels, i) : pixels[i];
            if (px >= 0 && px < canvas->width && value) {
                if (ink) dst[px] = (uint8_t)ink;
                else if (value < 16) dst[px] = (uint8_t)(GAME_UI_MENU_BASE + value);
            }
        }
        if (!(row & 3u)) progress(canvas);
    }
}

static const uint8_t *glyph(const GameUiAssets *assets, unsigned c)
{
    if (c < 32 || c > 126) c = '?';
    return assets->data + HEADER + (c - 32) * GLYPH_BYTES;
}

static void label(const GameUiCanvas *canvas, const GameUiAssets *assets, int x, int y,
                  const char *s, unsigned ink)
{
    while (*s && x < canvas->width) {
        const uint8_t *g = glyph(assets, (uint8_t)*s++);
        unsigned body = IMAGE_TABLE + assets->images * IMAGE_BYTES;
        blit(canvas, assets->data + body + u16(g + 6), x + (int8_t)g[0], y + (int8_t)g[1], g[2], g[3], ink, 0);
        x += g[4];
    }
    progress(canvas);
}

static int text_width(const GameUiAssets *assets, const char *s)
{
    int width = 0;
    while (*s) width += glyph(assets, (uint8_t)*s++)[4];
    return width;
}

static void centered(const GameUiCanvas *canvas, const GameUiAssets *assets,
                     int x, int y, const char *s, unsigned ink)
{
    label(canvas, assets, x - text_width(assets, s) / 2, y, s, ink);
}

static void image(const GameUiCanvas *canvas, const GameUiAssets *assets,
                  unsigned id, int x, int y, unsigned ink)
{
    const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
    blit(canvas, assets->data + u32(item + 4), x, y, u16(item), u16(item + 2), ink, assets->packed_images);
}

static void shell_background(const GameUiCanvas *canvas, const GameUiAssets *assets)
{
    const uint8_t *item = assets->data + IMAGE_TABLE + GRADIENT * IMAGE_BYTES;
    unsigned width = u16(item), height = u16(item + 2);
    const uint8_t *pixels = assets->data + u32(item + 4);
    for (unsigned y = 0; y < canvas->height && y < height; ++y) {
        unsigned end = 0;
        for (unsigned col = 0; col < width; ++col) {
            unsigned start = end;
            end = canvas->width * (col + 1u) / width;
            unsigned i = y * width + col;
            unsigned pixel = assets->packed_images ? palette_nibble(pixels, i) : pixels[i];
            if (pixel)
                for (unsigned x = start; x < end; ++x)
                    canvas->pixels[y * canvas->stride + x] = (uint8_t)(GAME_UI_MENU_BASE + pixel);
        }
        if (canvas->progress) canvas->progress(canvas->context);
    }
}

static void number(const GameUiCanvas *canvas, const GameUiAssets *assets,
                   int x, int y, int value, unsigned ink)
{
    char text[7], *s = text + sizeof(text);
    unsigned magnitude = (unsigned)(value < 0 ? -(int32_t)value : value);
    *--s = 0;
    do {
        *--s = (char)('0' + magnitude % 10);
        magnitude /= 10;
    } while (magnitude);
    if (value < 0) *--s = '-';
    label(canvas, assets, x, y, s, ink);
}

static const char *map_name(unsigned map_id)
{
    const PortMap *map;
    return port_map_get((uint16_t)map_id, &map) == PORT_OK ? map->label : "Map unavailable";
}

static void shell_screen(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    static const char *const main_rows[] = {"LOAD CAMPAIGN", "MULTIPLAYER", "SETTINGS", "GAME DEMOS", "CREDITS"};
    static const char *const multiplayer_rows[] = {"COOPERATIVE PLAY", "SPLIT SCREEN", "SYSTEM LINK PLAY", "EDIT GAMETYPES"};
    int main = ui->screen == GAME_UI_MAIN_MENU;
    int art = assets->images >= SHELL_IMAGES;
    if (main) image(canvas, assets, LOGO, 24, 18, 0);
    else if (art) image(canvas, assets, MULTIPLAYER_HEADER, 18, 5, 0);
    else label(canvas, assets, 18, 25, "MULTIPLAYER", LIGHT);
    for (unsigned i = 0; i < (main ? CREDITS_ROW + 1u : 4u); ++i) {
        int x = main ? 39 : 27;
        int y = main ? 112 + (int)i * 20 : 67 + (int)i * 22;
        int selected = ui->row == i;
        int main_art = art && main && i < CREDITS_ROW;
        if (main_art) {
            image(canvas, assets, MAIN_ART + i, x + 1, y + 1, BACK);
            image(canvas, assets, MAIN_ART + i, x, y, i != 1 ? DISABLED : selected ? LIGHT : 0);
        }
        if (art && !main && selected) image(canvas, assets, MULTIPLAYER_ART, x, y, 0);
        if (selected) label(canvas, assets, x - 6, y + 12, ">", LIGHT);
        if (!main_art)
            label(canvas, assets, x + 15, y + 12, (main ? main_rows : multiplayer_rows)[i], selected ? LIGHT : DIM);
    }
    if (ui->error) label(canvas, assets, 173, 105, "Unavailable", LIGHT);
    label(canvas, assets, 18, 218, "A  Select     B  Back", DIM);
}

static void credits_screen(const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    label(canvas, assets, 24, 39, "CREDITS", LIGHT);
    box(canvas, 24, 58, 272, 1, DIM);
    label(canvas, assets, 24, 78, "32X Port", DIM);
    label(canvas, assets, 24, 97, "ChaoticSPARTAN1", LIGHT);
    label(canvas, assets, 18, 218, "B  Back", DIM);
}

static void profile_screen(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    if (assets->images >= SHELL_IMAGES) image(canvas, assets, PROFILE_HEADER, 18, 5, 0);
    else label(canvas, assets, 18, 25, "SELECT PROFILE", LIGHT);
    for (unsigned slot = 0; slot < GAME_UI_ACTORS; ++slot) {
        int x = 12 + 150 * (slot & 1u), y = 42 + 68 * (slot >> 1);
        image(canvas, assets, PANEL, x, y, 0);
        image(canvas, assets, BORDER, x, y, 0);
        unsigned bit = 1u << slot;
        if (slot < GAME_UI_PORTS && (ui->setup.humans & bit)) {
            image(canvas, assets, PROFILE + ui->setup.color[slot], x + 4, y + 2, 0);
            label(canvas, assets, x + 39, y + 15, slot ? "Player 2" : "Player 1", LIGHT);
            label(canvas, assets, x + 39, y + 30, ui->ready & bit ? "Profile Selected" : "Choose a Profile", DIM);
        } else label(canvas, assets, x + 12, y + 24, slot < GAME_UI_PORTS ? "Press A to Join" : "Open slot", DIM);
    }
    if (ui->setup.humans && ui->ready == ui->setup.humans) {
        centered(canvas, assets, 160, 179, "Press A when all players", LIGHT);
        centered(canvas, assets, 160, 194, "have selected profiles", LIGHT);
    }
    label(canvas, assets, 18, 218, "A  Select     B  Back     Left/Right  Color", DIM);
}

static const char *game_type(const GameUiSetup *setup)
{
    static const char *const names[GAME_TYPES] = {"Slayer", "Capture the Flag", "Team Slayer", "Oddball", "Weapon Test"};
    return names[game_type_id(setup)];
}

static void selection_screen(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas,
                             const uint8_t *preview)
{
    int loading = ui->screen == GAME_UI_LOADING;
    int map = loading || ui->screen == GAME_UI_MAP_SELECT;
    if (loading) label(canvas, assets, 18, 25, "Loading level...", LIGHT);
    else if (assets->images >= SHELL_IMAGES) image(canvas, assets, map ? MAP_HEADER : TYPE_HEADER, 18, 5, 0);
    else label(canvas, assets, 18, 25, map ? "SELECT MAP" : "SELECT GAMETYPE", LIGHT);
    int panel_y = preview ? 151 : 83;
    image(canvas, assets, PANEL, 87, panel_y, 0);
    image(canvas, assets, BORDER, 87, panel_y, 0);
    centered(canvas, assets, 160, panel_y + 25,
             map ? map_name(ui->setup.map) : game_type(&ui->setup), LIGHT);
    if (preview && canvas->width >= 224 && canvas->height >= 150) {
        box(canvas, 94, 44, GAME_UI_PREVIEW_WIDTH + 4, GAME_UI_PREVIEW_HEIGHT + 4, DIM);
        const uint8_t *art = preview + GAME_UI_PREVIEW_HEADER;
        for (unsigned y = 0; y < GAME_UI_PREVIEW_HEIGHT; ++y) {
            volatile uint8_t *row = canvas->pixels + (46 + y) * canvas->stride + 96;
            for (unsigned x = 0; x < GAME_UI_PREVIEW_WIDTH; x += 2) {
                unsigned pair = *art++;
                row[x] = (uint8_t)((pair >> 4) + 1);
                row[x + 1] = (uint8_t)((pair & 15) + 1);
            }
            if (!(y & 3)) progress(canvas);
        }
    }
    if (!loading) label(canvas, assets, 18, 218, map ? "A  Select     B  Back     D-pad  Change" :
                        "A  Select     B  Back     Left/Right  Change", DIM);
}

static void lobby(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    static const char *const labels[LOBBY_ROWS] = {
        "Map", "Bots", "Score limit", "Minutes", "Textures", "Detail", "Split framing"
    };
    unsigned bots = ui->setup.bots;
    int teams = game_ui_team_mode(&ui->setup);
    unsigned members[2] = {0};
    for (unsigned i = 0; i < GAME_UI_PORTS; ++i)
        if (ui->setup.humans & (1u << i)) ++members[ui->setup.teams[i]];
    label(canvas, assets, 12, 18, "Split Screen", LIGHT);
    const char *type = game_type(&ui->setup);
    label(canvas, assets, 308 - text_width(assets, type), 18, type, DIM);
    for (unsigned i = 0; i < GAME_UI_ACTORS; i++) {
        int x = 12 + 150 * (i & 1u), y = 24 + 42 * (i >> 1);
        unsigned human = i < 2 && (ui->setup.humans & (1u << i));
        unsigned bot = !human && bots;
        image(canvas, assets, PANEL, x, y, 0);
        image(canvas, assets, BORDER, x, y, 0);
        if (human) {
            unsigned color = teams ? 2 + ui->setup.teams[i] : ui->setup.color[i];
            image(canvas, assets, PROFILE + color, x + 4, y + 2, 0);
            label(canvas, assets, x + 37, y + 16, teams ?
                  (ui->setup.teams[i] ? "Blue Team" : "Red Team") : i ? "Player 2" : "Player 1", LIGHT);
            label(canvas, assets, x + 37, y + 31, ui->ready & (1u << i) ? "Ready" : "A  Ready", DIM);
        } else if (bot) {
            bots--;
            unsigned team = members[0] > members[1];
            ++members[team];
            if (teams) image(canvas, assets, PROFILE + 2 + team, x + 4, y + 2, 0);
            label(canvas, assets, x + (teams ? 37 : 10), y + 23, teams ?
                  (team ? "Blue Team Bot" : "Red Team Bot") : "Bot", LIGHT);
            if (i < 2) label(canvas, assets, x + (teams ? 37 : 10), y + 36, "Start to join", DIM);
        } else {
            label(canvas, assets, x + 10, y + 23, i < 2 ? "Start to join" : "Open slot", DIM);
        }
    }
    for (unsigned i = 0; i < LOBBY_ROWS; i++) {
        int y = 119 + (int)i * 13;
        unsigned ink = ui->row == i ? LIGHT : DIM;
        if (ui->row == i) label(canvas, assets, 8, y, ">", LIGHT);
        label(canvas, assets, 22, y, i == SCORE_ROW && ui->setup.oddball ? "Ball hold minutes" : labels[i], ink);
        switch (i) {
        case MAP_ROW: label(canvas, assets, 148, y, map_name(ui->setup.map), ink); break;
        case BOTS_ROW: number(canvas, assets, 148, y, ui->setup.bots, ink); break;
        case SCORE_ROW: number(canvas, assets, 148, y, ui->setup.score_limit, ink); break;
        case TIME_ROW: number(canvas, assets, 148, y, ui->setup.minutes, ink); break;
        case TEXTURE_ROW: label(canvas, assets, 148, y, ui->setup.textures ? "On" : "Off", ink); break;
        case RESOLUTION_ROW: {
            static const char *const detail_names[GAME_UI_DETAIL_COUNT] = {"Low", "High", "Fast"};
            label(canvas, assets, 148, y, detail_names[ui->setup.detail], ink);
            break;
        }
        case FRAMING_ROW: {
            static const char *const framing[] = {"Full width", "Side borders", "Compact"};
            label(canvas, assets, 148, y, framing[ui->setup.narrow_split], ink);
            break;
        }
        }
    }
    if (ui->error) label(canvas, assets, 12, 207, ui->error == 3 ? "Both teams need a player" :
                         ui->error == 2 ? "Map load failed" : "Ready all players", LIGHT);
    label(canvas, assets, 12, 219, teams ? "Start  Play    A  Ready    B  Back    C  Team" :
          "Start  Play    A  Ready    B  Back    C  Color", DIM);
}

static void draw(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas, int backdrop,
                 const uint8_t *preview)
{
    if (!ui || !assets || !assets->data || !valid_canvas(canvas) || ui->screen == GAME_UI_PLAY) return;
    if (!backdrop) box(canvas, 0, 0, canvas->width, canvas->height, BACK);
    if ((ui->screen >= GAME_UI_MULTIPLAYER || ui->screen == GAME_UI_LOBBY) && assets->images >= SHELL_IMAGES)
        shell_background(canvas, assets);
    if (ui->screen == GAME_UI_TITLE) {
        image(canvas, assets, LOGO, 24, 35, 0);
        if (backdrop) centered(canvas, assets, 161, 180, "Press Start", BACK);
        centered(canvas, assets, 160, 179, "Press Start", LIGHT);
    } else if (ui->screen == GAME_UI_MAIN_MENU || ui->screen == GAME_UI_MULTIPLAYER) {
        shell_screen(ui, assets, canvas);
    } else if (ui->screen == GAME_UI_CREDITS) {
        credits_screen(assets, canvas);
    } else if (ui->screen == GAME_UI_PROFILES) {
        profile_screen(ui, assets, canvas);
    } else if (ui->screen == GAME_UI_MAP_SELECT || ui->screen == GAME_UI_GAME_TYPE || ui->screen == GAME_UI_LOADING) {
        selection_screen(ui, assets, canvas, preview);
    } else if (ui->screen == GAME_UI_LOBBY) {
        lobby(ui, assets, canvas);
    } else if (ui->screen == GAME_UI_PAUSE) {
        static const char *const rows[] = {"Resume Game", "Restart Match", "Quit Match"};
        label(canvas, assets, 44, 42, "Game Paused", LIGHT);
        for (unsigned i = 0; i < 3; i++) {
            int y = 86 + (int)i * 26;
            if (i == ui->row) label(canvas, assets, 44, y, ">", LIGHT);
            label(canvas, assets, 64, y, rows[i], i == ui->row ? LIGHT : DIM);
        }
        label(canvas, assets, 44, 206, "A  Select      B  Resume", DIM);
    } else {
        image(canvas, assets, CARNAGE, 0, 28, 0);
        unsigned bots = ui->setup.bots;
        int teams = game_ui_team_mode(&ui->setup);
        for (unsigned i = 0; i < (teams ? 2u : GAME_UI_ACTORS); i++) {
            int y = 71 + (int)i * 27;
            if (teams) {
                label(canvas, assets, 42, y, i ? "Blue Team" : "Red Team", LIGHT);
            } else if (i < 2 && (ui->setup.humans & (1u << i))) {
                label(canvas, assets, 42, y, i ? "Player 2" : "Player 1", LIGHT);
            } else if (bots) {
                label(canvas, assets, 42, y, "Bot", LIGHT);
                bots--;
            } else continue;
            number(canvas, assets, 224, y, ui->scores[i], LIGHT);
        }
        label(canvas, assets, 20, 206, "A  Continue", DIM);
    }
}

void game_ui_draw(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    draw(ui, assets, canvas, 0, 0);
}

void game_ui_draw_map(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas,
                      const uint8_t *preview)
{
    draw(ui, assets, canvas, 0, preview);
}

void game_ui_draw_over_backdrop(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas)
{
    draw(ui, assets, canvas, 1, 0);
}

static void hud_image(const GameUiCanvas *c, const GameUiAssets *assets, unsigned id,
                      int x, int y, unsigned ink, unsigned fill)
{
    const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
    const uint8_t *pixels = assets->data + u32(item + 4);
    unsigned w = u16(item), h = u16(item + 2);
    int meter = id == HUD_SHIELD || id == HUD_HEALTH || id >= HUD_AMMO_METER;
    for (unsigned row = 0; row < h; ++row) {
        int py = y + (int)row;
        if (py < 0 || py >= c->height) continue;
        volatile uint8_t *dst = c->pixels + py * c->stride;
        for (unsigned col = 0; col < w; ++col) {
            int px = x + (int)col;
            if (px < 0 || px >= c->width) continue;
            unsigned i = row * w + col;
            if (meter) {
                unsigned value = palette_nibble(pixels, i);
                if (value && value <= fill) dst[px] = (uint8_t)ink;
            } else if (pixels[i / 8] & (0x80u >> (i & 7))) dst[px] = (uint8_t)ink;
        }
        if (!(row & 3u)) progress(c);
    }
}

static void radial(const GameUi *ui, const GameUiAssets *assets,
                   const GameUiCanvas *canvas, const GameUiHud *hud)
{
    unsigned mask = ui->radial_mask[hud->port];
    if (!mask) return;
    enum { INK = GAME_UI_HUD_INK, EDGE = GAME_UI_HUD_DIM, BG = GAME_UI_HUD_BACK };
    static const char *const names[] = {"Reload", "Swap", "Melee", "Throw", "Cycle"};
    static const char *const arrows[] = {"^", ">", "v", "<", "C"};
    static const char *const weapons[WEAPON_IMAGES] = {
        "Pistol", "Assault Rifle", "Sniper Rifle", "Rocket Launcher", "Needler",
        "Plasma Rifle", "Shotgun", "Plasma Pistol", "Fuel Rod Gun", "Flamethrower"
    };
    static const int8_t dx[] = {0, 46, 0, -46, 46}, dy[] = {-21, -4, 12, -4, 12};
    int cx = canvas->width / 2, cy = canvas->height / 2;
    int single = mask == GAME_UI_GRENADE;
    int test = (mask & GAME_UI_NEXT_WEAPON) != 0;
    int two_actions = mask == (GAME_UI_GRENADE | GAME_UI_NEXT_WEAPON);
    int half_width = single ? 68 : 94;
    int half_height = single || two_actions ? 26 : 38;
    box(canvas, cx - half_width, cy - half_height, 2 * half_width, 2 * half_height, EDGE);
    box(canvas, cx - half_width + 1, cy - half_height + 1, 2 * half_width - 2, 2 * half_height - 2, BG);
    centered(canvas, assets, cx, cy - half_height + 12,
             test && hud->weapon < WEAPON_IMAGES ? weapons[hud->weapon] : "Actions", INK);
    for (unsigned i = 0; i < 5; ++i) {
        unsigned bit = 2u << i;
        if (!(mask & bit)) continue;
        int x = single ? cx : cx + dx[i], y = cy + dy[i];
        if (test && i == 2) x -= 46;
        if (two_actions && i == 4) y = cy - 4;
        int selected = ui->radial_choice[hud->port] == bit;
        unsigned ink = selected ? BG : INK;
        box(canvas, x - 43, y, 86, 15, selected ? INK : EDGE);
        if (!selected) box(canvas, x - 42, y + 1, 84, 13, BG);
        label(canvas, assets, x - 39, y + 11, arrows[i], ink);
        if (i == 3 && hud->mounted_secondary) {
            label(canvas, assets, x - 25, y + 11, "Secondary", ink);
            continue;
        }
        label(canvas, assets, x - 7, y + 11, names[i], ink);
        if (assets->images != HUD_IMAGES) continue;
        unsigned weapon = i == 1 ? hud->other_weapon : hud->weapon;
        if (i == 4 && weapon < WEAPON_IMAGES) weapon = (weapon + 1) % WEAPON_IMAGES;
        if (i == 3) {
            hud_image(canvas, assets, hud->grenade ? HUD_PLASMA_GRENADE : HUD_GRENADE,
                      x - 27, y + 3, ink, 0);
            number(canvas, assets, x + 34, y + 11, hud->grenades, ink);
        } else if (i == 2) {
            box(canvas, x - 27, y + 5, 10, 5, ink);
            box(canvas, x - 25, y + 10, 4, 3, ink);
        } else if (weapon < WEAPON_IMAGES) {
            hud_image(canvas, assets, HUD_WEAPON_ICON + weapon, x - 28, y + 3, ink, 0);
        }
    }
    centered(canvas, assets, cx, cy + half_height - 2, "A Confirm   B Cancel", INK);
}

static void motion_tracker(const GameUiCanvas *c, const GameUiAssets *assets, int x, int y, unsigned phase)
{
    if (phase >= GAME_UI_TRACKER_PHASES) phase = 0;
    const uint8_t *pixels = assets->tracker + TRACKER_HEADER + phase * TRACKER_FRAME;
    const uint8_t *blend = assets->tracker + TRACKER_ART;
    for (unsigned row = 0; row < TRACKER_SIZE; ++row) {
        int py = y + (int)row;
        if (py < 0 || py >= c->height) continue;
        volatile uint8_t *dst = c->pixels + py * c->stride;
        for (unsigned col = 0; col < TRACKER_SIZE; ++col) {
            int px = x + (int)col;
            if (px < 0 || px >= c->width) continue;
            unsigned ink = palette_nibble(pixels, row * TRACKER_SIZE + col);
            if (ink) dst[px] = blend[(ink << 8) + dst[px]];
        }
        if (!(row & 3u)) progress(c);
    }
}

static void draw_waypoint(const GameUiCanvas *c, const GameUiAssets *assets, const GameUiWaypoint *goal)
{
    if (!assets->waypoints || !goal->art || goal->art > GAME_UI_WAYPOINT_FRAMES) return;
    const uint8_t *pixels = assets->waypoints + GAME_UI_WAYPOINT_HEADER +
                            (goal->art - 1u) * GAME_UI_WAYPOINT_FRAME_BYTES;
    const uint8_t *blend = assets->waypoints + GAME_UI_WAYPOINT_ART;
    int left = goal->x - GAME_UI_WAYPOINT_SIZE / 2;
    int top = goal->y - GAME_UI_WAYPOINT_SIZE / 2;
    for (int y = 0; y < GAME_UI_WAYPOINT_SIZE; ++y) {
        int py = top + y;
        if (py < 0 || py >= c->height) continue;
        volatile uint8_t *row = c->pixels + py * c->stride;
        for (int x = 0; x < GAME_UI_WAYPOINT_SIZE; ++x) {
            int px = left + x;
            if (px < 0 || px >= c->width) continue;
            unsigned index = (unsigned)(y * GAME_UI_WAYPOINT_SIZE + x);
            unsigned shade = (pixels[index / 4] >> (6 - 2 * (index & 3u))) & 3u;
            if (shade) row[px] = blend[(shade << 8) + row[px]];
        }
    }
    if (goal->art <= GAME_UI_WAYPOINT_ARROWS) return;
    char distance[7];
    unsigned decimeters = goal->distance_tenths;
    for (int i = 4; i >= 0; --i) {
        if (i == 3) distance[i] = '.';
        else {
            distance[i] = (char)('0' + decimeters % 10);
            decimeters /= 10;
        }
    }
    distance[5] = 'm';
    distance[6] = '\0';
    label(c, assets, goal->x + 4, goal->y + 10, distance, GAME_UI_HUD_DIM);
}

static void multiplayer_hud(const GameUiCanvas *c, const GameUiAssets *assets, const GameUiHud *hud)
{
    enum { INK = GAME_UI_HUD_INK, DIM_INK = GAME_UI_HUD_DIM };
    int left = 9, top = 7, shield_x = c->width - 58;
    unsigned shield_color = hud->shield <= 20 ? hud->low_color : INK;
    unsigned health_color = hud->health <= 33 ? hud->low_color : hud->health <= 67 ? hud->warning_color : INK;
    hud_image(c, assets, HUD_SHIELD_FRAME, shield_x, top, DIM_INK, 0);
    hud_image(c, assets, HUD_SHIELD, shield_x + 1, top + 1, shield_color, (hud->shield * 15 + 50) / 100);
    if (hud->overshield) {
        unsigned first = hud->overshield > 100 ? 100 : hud->overshield;
        hud_image(c, assets, HUD_SHIELD, shield_x + 1, top + 1, hud->low_color, (first * 15 + 50) / 100);
        if (hud->overshield > 100)
            hud_image(c, assets, HUD_SHIELD, shield_x + 1, top + 1, hud->overcharge_color,
                      ((hud->overshield - 100) * 15 + 50) / 100);
    }
    hud_image(c, assets, HUD_HEALTH, shield_x + 3, top + 12, DIM_INK, 15);
    hud_image(c, assets, HUD_HEALTH, shield_x + 3, top + 12, health_color, (hud->health * 15 + 50) / 100);
    if (hud->weapon < WEAPON_IMAGES) {
        unsigned meter = HUD_AMMO_METER + hud->weapon;
        hud_image(c, assets, HUD_WEAPON_ICON + hud->weapon, left, top, INK, 0);
        number(c, assets, left + 31, top + 8, hud->charge_weapon ? hud->ammo_fill : hud->reserve, INK);
        if (hud->charge_weapon) label(c, assets, left + 52, top + 8, "%", INK);
        hud_image(c, assets, meter, left + 1, top + 13, DIM_INK, 15);
        unsigned fill = hud->charge_weapon ? hud->heat : hud->ammo_fill;
        unsigned color = hud->overheated ? hud->low_color : INK;
        hud_image(c, assets, meter, left + 1, top + 13, color, (fill * 15 + 50) / 100);
        if (hud->overheated) label(c, assets, left + 44, top + 20, "HOT", hud->low_color);
        else if (hud->charge) {
            hud_image(c, assets, meter, left + 1, top + 22, DIM_INK, 15);
            hud_image(c, assets, meter, left + 1, top + 22, hud->overcharge_color, (hud->charge * 15 + 50) / 100);
            if (hud->charge == 100) label(c, assets, left + 44, top + 28, "Charged", INK);
        } else if (hud->heat_weapon && !hud->charge_weapon && hud->heat) {
            hud_image(c, assets, meter, left + 1, top + 22, DIM_INK, 15);
            hud_image(c, assets, meter, left + 1, top + 22, hud->warning_color, (hud->heat * 15 + 50) / 100);
        }
        if (hud->pistol_mode) label(c, assets, left + 44, top + 20, hud->pistol_mode == 1 ? "AUTO" : "SEMI", INK);
    }
    hud_image(c, assets, hud->grenade ? HUD_PLASMA_GRENADE : HUD_GRENADE, left + 69, top + 2, INK, 0);
    number(c, assets, left + 80, top + 8, hud->grenades, INK);
    int tracker_y = c->height - 38;
    if (assets->tracker) motion_tracker(c, assets, left, tracker_y, hud->tracker_phase);
    else {
        hud_image(c, assets, HUD_TRACKER, left, tracker_y, GAME_UI_HUD_BACK, 0);
        hud_image(c, assets, HUD_TRACKER_CENTER, left, tracker_y, DIM_INK, 0);
    }
    for (unsigned i = 0; i < hud->contact_count && i < GAME_UI_ACTORS - 1; ++i) {
        const GameUiContact *contact = &hud->contacts[i];
        hud_image(c, assets, HUD_BLIP, left + 15 + contact->x, tracker_y + 15 + contact->y,
                  contact->intensity > 2 ? hud->low_color : DIM_INK, 0);
    }
}

void game_ui_draw_hud(const GameUi *ui, const GameUiAssets *assets,
                      const GameUiCanvas *canvas, GameUiViewport view, const GameUiHud *hud)
{
    if (!ui || !assets || !assets->data || !hud || hud->port >= GAME_UI_PORTS || !valid_canvas(canvas) ||
        view.x > canvas->width || view.width > canvas->width - view.x ||
        view.y > canvas->height || view.height > canvas->height - view.y || !view.width || !view.height) return;
    GameUiCanvas c = *canvas;
    c.pixels += view.y * c.stride + view.x;
    c.width = view.width;
    c.height = view.height;
    if (!hud->dead) draw_waypoint(&c, assets, &hud->waypoint);
    if (assets->images == HUD_IMAGES) multiplayer_hud(&c, assets, hud);
    else {
        int right = view.width - 64;
        unsigned shield = hud->shield > 100 ? 100 : hud->shield;
        unsigned health = hud->health > 100 ? 100 : hud->health;
        image(&c, assets, HEALTH, right, 5, GAME_UI_HUD_DIM);
        box(&c, right + 4, 7, 52, 4, GAME_UI_HUD_BACK);
        box(&c, right + 4, 7, (int)((shield * 52 + 50) / 100), 4, GAME_UI_HUD_INK);
        box(&c, right + 4, 13, 52, 3, GAME_UI_HUD_BACK);
        box(&c, right + 4, 13, (int)((health * 52 + 50) / 100), 3, GAME_UI_HUD_INK);
        number(&c, assets, 9, 17, hud->magazine, GAME_UI_HUD_INK);
        label(&c, assets, 36, 17, "/", GAME_UI_HUD_DIM);
        number(&c, assets, 46, 17, hud->reserve, GAME_UI_HUD_INK);
        label(&c, assets, 9, 30, "Grenades", GAME_UI_HUD_DIM);
        number(&c, assets, 71, 30, hud->grenades, GAME_UI_HUD_INK);
    }
    if (hud->dead) centered(&c, assets, view.width / 2, view.height / 2,
                            hud->telefragged ? "You were telefragged" : "Respawning", GAME_UI_HUD_INK);
    else if (hud->has_flag) centered(&c, assets, view.width / 2, 21, "Flag carried", GAME_UI_HUD_INK);
    else if (hud->weapon < WEAPON_IMAGES) {
        unsigned id = assets->images == BASE_IMAGES ? RETICLE : BASE_IMAGES + hud->weapon;
        const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
        image(&c, assets, id, (view.width - (int)u16(item)) / 2,
              (view.height - (int)u16(item + 2)) / 2, GAME_UI_HUD_INK);
    }
    if (hud->teleport_blocked && !hud->dead) {
        int y = c.height - 13;
        const char *notice = "Teleporter is blocked";
        int w = text_width(assets, notice) + 8;
        box(&c, (c.width - w) / 2, y - 11, w, 14, GAME_UI_HUD_BACK);
        centered(&c, assets, c.width / 2, y, notice, GAME_UI_HUD_INK);
    }
    radial(ui, assets, &c, hud);
}
