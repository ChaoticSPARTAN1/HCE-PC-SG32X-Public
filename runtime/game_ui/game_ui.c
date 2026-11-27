#include "game_ui.h"
#include "port/registry.h"
#include "waypoint.h"

#if defined(__sh__) && defined(__GNUC__) && !defined(__clang__)
#define HUD_HOT __attribute__((optimize("O2")))
#define HUD_HOT_NOINLINE __attribute__((noinline, optimize("O2")))
#define HUD_COLD __attribute__((noinline, optimize("Os")))
#else
#define HUD_HOT
#define HUD_HOT_NOINLINE
#define HUD_COLD
#endif

enum {
    UP = 1, DOWN = 2, LEFT = 4, RIGHT = 8, B = 16, C = 32, A = 64, START = 128,
    GLYPHS = 95, BASE_IMAGES = 24, WEAPON_IMAGES = 10, MOUNT_IMAGES = 8,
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
    HUD_MOUNT_RETICLE = HUD_IMAGES, HUD_MOUNT_IMAGES = HUD_MOUNT_RETICLE + MOUNT_IMAGES,
    LIGHT = GAME_UI_MENU_BASE + 13, DIM = GAME_UI_MENU_BASE + 14,
    BACK = GAME_UI_MENU_BASE + 15, DISABLED = 223,
    MAP_ROW = 0, BOTS_ROW, SCORE_ROW, TIME_ROW, TEXTURE_ROW, RESOLUTION_ROW, FRAMING_ROW, LOBBY_ROWS,
    CREDITS_ROW = 4
};

static const uint8_t limits[] = {5, 10, 15, 25, 50};
static const uint8_t ctf_limits[] = {1, 3, 5, 10};
static const uint8_t oddball_limits[] = {1, 2, 5, 10, 15};
static const uint8_t time_limits[] = {1, 5, 10, 15};

enum { SLAYER, CAPTURE_THE_FLAG, TEAM_SLAYER, ODDBALL, KING_OF_THE_HILL, WEAPON_TEST, GAME_TYPES };

static unsigned game_ui_type_id(const GameUiSetup *setup)
{
    if (setup->ctf) return CAPTURE_THE_FLAG;
    if (setup->team_slayer) return TEAM_SLAYER;
    if (setup->oddball) return ODDBALL;
    if (setup->koth) return KING_OF_THE_HILL;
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

static void game_ui_enter(GameUi *ui, GameUiScreen screen)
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
    ui->setup.detail = GAME_UI_DETAIL_HIGH;
    ui->setup.color[1] = 1;
    ui->setup.teams[1] = 1;
    return 1;
}

static void game_ui_join(GameUi *ui, unsigned port)
{
    unsigned bit = 1u << port;
    if (ui->setup.humans & bit) return;
    ui->setup.humans |= (uint8_t)bit;
    ui->ready = 0;
    if (ui->setup.bots > GAME_UI_ACTORS - count_humans(ui->setup.humans))
        ui->setup.bots--;
}

static void game_ui_remove_player(GameUi *ui, unsigned port)
{
    unsigned bit = 1u << port;
    ui->setup.humans &= (uint8_t)~bit;
    ui->ready &= (uint8_t)~bit;
    if (port == ui->owner && ui->setup.humans) ui->owner = (uint8_t)(port ^ 1u);
}

static unsigned game_ui_remove_disconnected(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS])
{
    unsigned removed = 0;
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
        if ((ui->setup.humans & (1u << port)) && !pads[port].detected) {
            game_ui_remove_player(ui, port);
            removed = 1;
        }
    }
    return removed;
}

static unsigned game_ui_rotate(unsigned value, unsigned size, int direction)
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
            old = game_ui_rotate(old, GAME_UI_MAPS, direction);
        } while (!(ui->available_maps & (1u << old)));
        ui->setup.map = (uint8_t)old;
        break;
    case BOTS_ROW:
        limit = GAME_UI_ACTORS + 1 - count_humans(ui->setup.humans);
        ui->setup.bots = (uint8_t)game_ui_rotate(ui->setup.bots, limit, direction);
        break;
    case SCORE_ROW: {
        const uint8_t *choices = limits;
        unsigned count = sizeof(limits);
        if (ui->setup.ctf) {
            choices = ctf_limits;
            count = sizeof(ctf_limits);
        } else if (ui->setup.oddball || ui->setup.koth) {
            choices = oddball_limits;
            count = sizeof(oddball_limits);
        }
        for (old = 0; old + 1 < count && choices[old] != ui->setup.score_limit; old++) {}
        ui->setup.score_limit = choices[game_ui_rotate(old, count, direction)];
        break;
    }
    case TIME_ROW:
        for (old = 0; old + 1 < sizeof(time_limits) && time_limits[old] != ui->setup.minutes; old++) {}
        ui->setup.minutes = time_limits[game_ui_rotate(old, sizeof(time_limits), direction)];
        break;
    case TEXTURE_ROW: ui->setup.textures ^= 1u; break;
    case RESOLUTION_ROW:
        ui->setup.detail = (uint8_t)game_ui_rotate(ui->setup.detail, GAME_UI_DETAIL_COUNT, direction);
        break;
    case FRAMING_ROW: ui->setup.narrow_split = (uint8_t)game_ui_rotate(ui->setup.narrow_split, 3, direction); break;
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

static void game_ui_fallback_owner(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS])
{
    if (!pads[ui->owner].detected && pads[ui->owner ^ 1u].detected) ui->owner ^= 1u;
}

static uint8_t game_ui_shell_menu(GameUi *ui, uint16_t key)
{
    int multiplayer = ui->screen == GAME_UI_MULTIPLAYER;
    if (key & B) {
        game_ui_enter(ui, multiplayer ? GAME_UI_MAIN_MENU : GAME_UI_TITLE);
        if (multiplayer) ui->row = 1;
        return GAME_UI_BACK;
    }
    if (key & (UP | DOWN)) {
        ui->row = (uint8_t)game_ui_rotate(ui->row, multiplayer ? 4 : CREDITS_ROW + 1, (key & DOWN) ? 1 : -1);
        ui->error = 0;
        return GAME_UI_CURSOR;
    }
    if (key & (A | START)) {
        if (ui->row == 1) {
            game_ui_enter(ui, multiplayer ? GAME_UI_PROFILES : GAME_UI_MULTIPLAYER);
            return GAME_UI_FORWARD;
        }
        if (!multiplayer && ui->row == CREDITS_ROW) {
            game_ui_enter(ui, GAME_UI_CREDITS);
            return GAME_UI_FORWARD;
        }
        ui->error = 1;
        return GAME_UI_DENIED;
    }
    return GAME_UI_SILENT;
}

static uint8_t game_ui_choose_profiles(GameUi *ui, const GameUiPad pads[GAME_UI_PORTS],
                                                const uint16_t pressed[GAME_UI_PORTS])
{
    uint8_t sound = game_ui_remove_disconnected(ui, pads) ? GAME_UI_BACK : GAME_UI_SILENT;
    unsigned prior_ready = ui->ready;
    unsigned prior_humans = ui->setup.humans;
    unsigned advance = 0;
    if (!prior_humans) game_ui_fallback_owner(ui, pads);
    for (unsigned port = 0; port < GAME_UI_PORTS; ++port) {
        unsigned bit = 1u << port;
        uint16_t key = pressed[port];
        if (!(ui->setup.humans & bit)) {
            if (key & (A | START)) {
                if (!ui->setup.humans) ui->owner = (uint8_t)port;
                game_ui_join(ui, port);
                sound = GAME_UI_FORWARD;
            } else if ((key & B) && !ui->setup.humans && port == ui->owner) {
                game_ui_enter(ui, GAME_UI_MULTIPLAYER);
                ui->row = 1;
                return GAME_UI_BACK;
            }
            continue;
        }
        if (key & B) {
            if (ui->ready & bit) ui->ready &= (uint8_t)~bit;
            else game_ui_remove_player(ui, port);
            sound = GAME_UI_BACK;
        } else if (key & (LEFT | RIGHT | C)) {
            ui->setup.color[port] = (uint8_t)game_ui_rotate(ui->setup.color[port], PROFILES, (key & LEFT) ? -1 : 1);
            ui->ready &= (uint8_t)~bit;
            sound = GAME_UI_CURSOR;
        } else if (key & (A | START)) {
            if (port == ui->owner && (prior_ready & bit)) advance = 1;
            ui->ready |= (uint8_t)bit;
            sound = GAME_UI_FORWARD;
        }
    }
    if (advance && ui->setup.humans == prior_humans && ui->ready == ui->setup.humans) {
        game_ui_enter(ui, GAME_UI_MAP_SELECT);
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
            game_ui_enter(ui, GAME_UI_MAIN_MENU);
            ui->row = 1;
            out.sound = GAME_UI_FORWARD;
            break;
        }
        return out;
    }
    if (ui->screen == GAME_UI_MAIN_MENU || ui->screen == GAME_UI_MULTIPLAYER) {
        game_ui_fallback_owner(ui, pads);
        out.sound = game_ui_shell_menu(ui, pressed[ui->owner]);
        return out;
    }
    if (ui->screen == GAME_UI_CREDITS) {
        game_ui_fallback_owner(ui, pads);
        if (pressed[ui->owner] & (A | B | START)) {
            game_ui_enter(ui, GAME_UI_MAIN_MENU);
            ui->row = CREDITS_ROW;
            out.sound = GAME_UI_BACK;
        }
        return out;
    }
    if (ui->screen == GAME_UI_PROFILES) {
        out.sound = game_ui_choose_profiles(ui, pads, pressed);
        return out;
    }
    if (ui->screen == GAME_UI_MAP_SELECT || ui->screen == GAME_UI_GAME_TYPE || ui->screen == GAME_UI_LOBBY) {
        if (game_ui_remove_disconnected(ui, pads)) {
            if (!ui->setup.humans) game_ui_enter(ui, GAME_UI_PROFILES);
            out.sound = GAME_UI_BACK;
            return out;
        }
    }
    if (ui->screen == GAME_UI_MAP_SELECT || ui->screen == GAME_UI_GAME_TYPE) {
        uint16_t key = pressed[ui->owner];
        int map = ui->screen == GAME_UI_MAP_SELECT;
        if (key & B) {
            game_ui_enter(ui, map ? GAME_UI_PROFILES : GAME_UI_MAP_SELECT);
            out.sound = GAME_UI_BACK;
        } else if (key & (A | START)) {
            game_ui_enter(ui, map ? GAME_UI_GAME_TYPE : GAME_UI_LOBBY);
            ui->ready = ui->setup.humans;
            out.sound = GAME_UI_FORWARD;
        } else if (map && (key & (UP | DOWN | LEFT | RIGHT))) {
            lobby_adjust(ui, (key & (DOWN | RIGHT)) ? 1 : -1);
            ui->ready = ui->setup.humans;
            out.sound = GAME_UI_CURSOR;
        } else if (!map && (key & (UP | DOWN | LEFT | RIGHT))) {
            static const uint8_t defaults[GAME_TYPES] = {25, 3, 50, 2, 2, 25};
            unsigned mode = game_ui_type_id(&ui->setup);
            int direction = (key & (RIGHT | DOWN)) ? 1 : -1;
            do {
                mode = game_ui_rotate(mode, GAME_TYPES, direction);
            } while ((mode == CAPTURE_THE_FLAG && !ui->ctf_available) ||
                     (mode == ODDBALL && !ui->oddball_available) ||
                     (mode == KING_OF_THE_HILL && !ui->koth_available));
            ui->setup.ctf = mode == CAPTURE_THE_FLAG;
            ui->setup.team_slayer = mode == TEAM_SLAYER;
            ui->setup.oddball = mode == ODDBALL;
            ui->setup.koth = mode == KING_OF_THE_HILL;
            ui->setup.weapon_test = mode == WEAPON_TEST;
            ui->setup.score_limit = defaults[mode];
            out.sound = GAME_UI_CURSOR;
        }
        return out;
    }
    if (ui->screen == GAME_UI_LOBBY) {
        if (pressed[ui->owner] & B) {
            game_ui_enter(ui, GAME_UI_GAME_TYPE);
            out.sound = GAME_UI_BACK;
            return out;
        }
        for (port = 0; port < GAME_UI_PORTS; port++) {
            unsigned bit = 1u << port;
            uint16_t key = pressed[port];
            if (ui->setup.humans & bit) {
                if ((key & B) && !(ui->ready & bit)) {
                    game_ui_remove_player(ui, port);
                    out.sound = GAME_UI_BACK;
                } else if (key & (A | B)) {
                    ui->ready ^= (uint8_t)bit;
                    out.sound = (ui->ready & bit) ? GAME_UI_FORWARD : GAME_UI_BACK;
                } else if (key & C) {
                    if (game_ui_team_mode(&ui->setup)) ui->setup.teams[port] ^= 1u;
                    else ui->setup.color[port] = (uint8_t)game_ui_rotate(ui->setup.color[port], PROFILES, 1);
                    ui->ready &= (uint8_t)~bit;
                    out.sound = GAME_UI_CURSOR;
                }
            } else if (key & (A | START)) {
                game_ui_join(ui, port);
                pressed[port] = 0;
                out.sound = GAME_UI_FORWARD;
            }
        }
        if (!ui->setup.humans) {
            game_ui_enter(ui, GAME_UI_PROFILES);
            return out;
        }
        uint16_t key = pressed[ui->owner];
        if (key & (UP | DOWN)) {
            ui->row = (uint8_t)game_ui_rotate(ui->row, LOBBY_ROWS, (key & DOWN) ? 1 : -1);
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
                game_ui_enter(ui, GAME_UI_PLAY);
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
            ui->row = (uint8_t)game_ui_rotate(ui->row, 3, (key & DOWN) ? 1 : -1);
            out.sound = GAME_UI_CURSOR;
        } else if (key & (A | B | START)) {
            static const GameUiCommand commands[] = {GAME_UI_RESUME, GAME_UI_RESTART, GAME_UI_QUIT};
            out.command = (key & (B | START)) ? GAME_UI_RESUME : commands[ui->row];
            out.sound = out.command == GAME_UI_QUIT ? GAME_UI_BACK : GAME_UI_FORWARD;
            game_ui_enter(ui, out.command == GAME_UI_QUIT ? GAME_UI_LOBBY : GAME_UI_PLAY);
            if (out.command == GAME_UI_QUIT) ui->ready = 0;
        }
    } else if (ui->screen == GAME_UI_RESULTS && (key & (A | B | START))) {
        game_ui_enter(ui, GAME_UI_MAP_SELECT);
        out.command = GAME_UI_QUIT;
        out.sound = GAME_UI_BACK;
    }
    return out;
}

void game_ui_pause(GameUi *ui, unsigned port)
{
    if (!ui || ui->screen != GAME_UI_PLAY || port >= GAME_UI_PORTS ||
        !(ui->setup.humans & (1u << port))) return;
    game_ui_enter(ui, GAME_UI_PAUSE);
    ui->pause_owner = (uint8_t)port;
}

void game_ui_results(GameUi *ui, const int16_t scores[GAME_UI_ACTORS])
{
    if (!ui || !scores || ui->screen != GAME_UI_PLAY) return;
    for (unsigned i = 0; i < GAME_UI_ACTORS; i++) ui->scores[i] = scores[i];
    game_ui_enter(ui, GAME_UI_RESULTS);
}

void game_ui_match_failed(GameUi *ui)
{
    if (!ui || ui->screen != GAME_UI_PLAY) return;
    game_ui_enter(ui, GAME_UI_LOBBY);
    ui->ready = 0;
    ui->error = 2;
}

void game_ui_radial_open(GameUi *ui, unsigned port, unsigned actions)
{
    if (!ui || ui->screen != GAME_UI_PLAY || port >= GAME_UI_PORTS ||
        !(ui->setup.humans & (1u << port)) || ui->radial_mask[port]) return;
    unsigned allowed = GAME_UI_GRENADE_SWAP | GAME_UI_RELOAD | GAME_UI_SWAP | GAME_UI_MELEE |
                       GAME_UI_GRENADE | GAME_UI_ZOOM | GAME_UI_CROUCH;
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
    case UP | LEFT: action = GAME_UI_GRENADE_SWAP; break;
    case UP: action = GAME_UI_RELOAD; break;
    case UP | RIGHT: action = GAME_UI_ZOOM; break;
    case RIGHT: action = GAME_UI_SWAP; break;
    case DOWN: action = GAME_UI_MELEE; break;
    case LEFT: action = GAME_UI_GRENADE; break;
    case DOWN | LEFT: action = GAME_UI_CROUCH; break;
    case DOWN | RIGHT:
        action = (ui->radial_mask[port] & GAME_UI_NEXT_WEAPON) ? GAME_UI_NEXT_WEAPON : GAME_UI_CROUCH;
        break;
    default: break;
    }
    if (held & C) {
        if (ui->radial_mask[port] & GAME_UI_NEXT_WEAPON) action = GAME_UI_NEXT_WEAPON;
        else if (ui->radial_mask[port] & GAME_UI_ZOOM) action = GAME_UI_ZOOM;
    }
    if (action & ui->radial_mask[port]) ui->radial_choice[port] = (uint8_t)(action & ui->radial_mask[port]);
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

static int hud_meter(unsigned image)
{
    return image == HUD_SHIELD || image == HUD_HEALTH || (image >= HUD_AMMO_METER && image < HUD_IMAGES);
}

static int game_ui_identity_table(const uint8_t *table)
{
    for (unsigned i = 0; i < 256; ++i)
        if (table[i] != i) return 0;
    return 1;
}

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
    int full_hud = count == HUD_IMAGES || (has_waypoints && count == HUD_MOUNT_IMAGES);
    if (magic == 0x47554933u || has_waypoints) {
        unsigned tail = TRACKER_BYTES + (has_waypoints ? GAME_UI_WAYPOINT_BYTES : 0);
        if (!full_hud || bytes < HEADER + tail) return 0;
        image_end -= tail;
        tracker = p + image_end;
        uint32_t tracker_magic = u32(tracker);
        if (tracker_magic != 0x52445231u && tracker_magic != 0x52445232u &&
            tracker_magic != 0x52445233u) return 0;
        if (!game_ui_identity_table(tracker + TRACKER_ART)) return 0;
        if (has_waypoints) {
            waypoints = tracker + TRACKER_BYTES;
            if (u32(waypoints) != 0x57505431u || u32(waypoints + 4) != GAME_UI_WAYPOINT_BYTES ||
                waypoints[11] != 128 || !game_ui_identity_table(waypoints + GAME_UI_WAYPOINT_ART)) return 0;
        }
    }
    unsigned range = u32(p + 12);
    if (full_hud ? (range < 256 || range > 128u * 256u) :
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
        if (hud_meter(i) || (packed && i < SHELL_IMAGES)) length = (length + 1) >> 1;
        else if (i >= SHELL_IMAGES) length = (length + 7) >> 3;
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
    if (assets->tracker && assets->tracker[3] != '1')
        return (tick % 63u) * GAME_UI_TRACKER_PHASES / 63u;
    return (tick / 3u) % GAME_UI_TRACKER_PHASES;
}

static int game_ui_valid_canvas(const GameUiCanvas *canvas)
{
    return canvas && canvas->pixels && canvas->width && canvas->width <= 320 &&
           canvas->height && canvas->height <= 224 && canvas->stride >= canvas->width;
}

static void progress(const GameUiCanvas *canvas)
{
    if (canvas->progress) canvas->progress(canvas->context);
}

HUD_HOT_NOINLINE static void fill_span(volatile uint8_t *row, unsigned x0, unsigned x1, uint8_t ink)
{
    if (x1 <= x0) return;
    unsigned n = x1 - x0;
    volatile uint8_t *p = row + x0;
    if (n == 1u) {
        *p = ink;
        return;
    }
    uint32_t v32 = (uint32_t)ink * UINT32_C(0x01010101);
    uint16_t v16 = (uint16_t)v32;
    if ((uintptr_t)p & 1u) {
        *p++ = ink;
        if (!--n) return;
    }
    if (n >= 4u) {
        if ((uintptr_t)p & 2u) {
            *(volatile uint16_t *)p = v16;
            p += 2;
            n -= 2u;
        }
        volatile uint32_t *dw = (volatile uint32_t *)p;
        unsigned longs = n >> 2;
        while (longs--) *dw++ = v32;
        p = (volatile uint8_t *)dw;
    }
    if (n & 2u) {
        *(volatile uint16_t *)p = v16;
        p += 2;
    }
    if (n & 1u) *p = ink;
}

static inline void fill_span_1(volatile uint8_t *row, unsigned x0, unsigned x1, uint8_t ink)
{
    unsigned n = x1 - x0;
    if (n == 1u) row[x0] = ink;
    else fill_span(row, x0, x1, ink);
}

typedef struct {
    const GameUiCanvas *c;
    const GameUiAssets *a;
} UiCtx;

static void box(const GameUiCanvas *canvas, int x, int y, int w, int h, uint8_t ink)
{
    int right = x + w, bottom = y + h;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (right > canvas->width) right = canvas->width;
    if (bottom > canvas->height) bottom = canvas->height;
    if (right <= x || bottom <= y) return;
    for (; y < bottom; y++) {
        fill_span(canvas->pixels + y * canvas->stride, (unsigned)x, (unsigned)right, ink);
        if (!(y & 15)) progress(canvas);
    }
}

static inline unsigned palette_nibble(const uint8_t *pixels, unsigned i)
{
    uint8_t byte = pixels[i >> 1];
    return (i & 1u) ? (byte & 15u) : (unsigned)(byte >> 4);
}

HUD_COLD static void game_ui_cold_blit_menu(const GameUiCanvas *canvas, const uint8_t *pixels,
                                            int x, int y, unsigned width,
                                            int row0, int row1, int col0, int col1, unsigned packed)
{
    for (int row = row0; row < row1; row++) {
        volatile uint8_t *dst = canvas->pixels + (y + row) * canvas->stride + x;
        unsigned i = (unsigned)row * width + (unsigned)col0;
        for (int col = col0; col < col1; col++, i++) {
            unsigned value = packed ? palette_nibble(pixels, i) : pixels[i];
            if (value && value < 16) dst[col] = (uint8_t)(GAME_UI_MENU_BASE + value);
        }
        if ((row & 15) == 15) progress(canvas);
    }
}

HUD_HOT_NOINLINE static void blit(const GameUiCanvas *canvas, const uint8_t *pixels, int x, int y,
                                  unsigned width, unsigned height, unsigned ink, unsigned packed)
{
    int row0 = y < 0 ? -y : 0;
    int row1 = y + (int)height > canvas->height ? canvas->height - y : (int)height;
    int col0 = x < 0 ? -x : 0;
    int col1 = x + (int)width > canvas->width ? canvas->width - x : (int)width;
    if (row0 >= row1 || col0 >= col1) return;
    if (!ink) {
        game_ui_cold_blit_menu(canvas, pixels, x, y, width, row0, row1, col0, col1, packed);
        return;
    }
    uint8_t solid = (uint8_t)ink;
    volatile uint8_t *dst_row = canvas->pixels + (y + row0) * canvas->stride;
    unsigned stride = canvas->stride;
    if (!packed) {
        const uint8_t *src_row = pixels + (unsigned)row0 * width + (unsigned)col0;
        for (int row = row0; row < row1; row++, dst_row += stride, src_row += width) {
            const uint8_t *src = src_row;
            int col = col0;
            while (col < col1) {
                while (col < col1 && !*src) { ++src; ++col; }
                if (col >= col1) break;
                int start = x + col;
                do { ++src; ++col; } while (col < col1 && *src);
                fill_span_1(dst_row, (unsigned)start, (unsigned)(x + col), solid);
            }
            if ((row & 15) == 15) progress(canvas);
        }
        return;
    }
    unsigned row_i = (unsigned)row0 * width + (unsigned)col0;
    for (int row = row0; row < row1; row++, dst_row += stride, row_i += width) {
        unsigned i = row_i;
        int col = col0;
        int run_start = -1;
        if (i & 1u) {
            if (pixels[i >> 1] & 0x0fu) run_start = x + col;
            ++col;
            ++i;
        }
        const uint8_t *src = pixels + (i >> 1);
        while (col + 2 <= col1) {
            uint8_t byte = *src++;
            if (!byte) {
                if (run_start >= 0) {
                    fill_span(dst_row, (unsigned)run_start, (unsigned)(x + col), solid);
                    run_start = -1;
                }
            } else if (byte & 0xf0u) {
                if (byte & 0x0fu) {
                    if (run_start < 0) run_start = x + col;
                } else if (run_start < 0) {
                    dst_row[x + col] = solid;
                } else {
                    fill_span(dst_row, (unsigned)run_start, (unsigned)(x + col + 1), solid);
                    run_start = -1;
                }
            } else {
                if (run_start >= 0) fill_span(dst_row, (unsigned)run_start, (unsigned)(x + col), solid);
                run_start = x + col + 1;
            }
            col += 2;
        }
        if (col < col1) {
            if (*src & 0xf0u) {
                if (run_start < 0) run_start = x + col;
            } else if (run_start >= 0) {
                fill_span(dst_row, (unsigned)run_start, (unsigned)(x + col), solid);
                run_start = -1;
            }
            ++col;
        }
        if (run_start >= 0) fill_span(dst_row, (unsigned)run_start, (unsigned)(x + col), solid);
        if ((row & 15) == 15) progress(canvas);
    }
}

static inline const uint8_t *glyph(const GameUiAssets *assets, unsigned c)
{
    if (c < 32 || c > 126) c = '?';
    return assets->data + HEADER + (c - 32) * GLYPH_BYTES;
}

static void label(const UiCtx *u, int x, int y, const char *s, unsigned ink)
{
    const GameUiCanvas *canvas = u->c;
    const GameUiAssets *assets = u->a;
    unsigned body = IMAGE_TABLE + assets->images * IMAGE_BYTES;
    while (*s && x < canvas->width) {
        const uint8_t *g = glyph(assets, (uint8_t)*s++);
        blit(canvas, assets->data + body + u16(g + 6), x + (int8_t)g[0], y + (int8_t)g[1], g[2], g[3], ink, 0);
        x += g[4];
    }
}

static int game_ui_text_width(const GameUiAssets *assets, const char *s)
{
    int width = 0;
    while (*s) width += glyph(assets, (uint8_t)*s++)[4];
    return width;
}

static void game_ui_centered(const UiCtx *u, int x, int y, const char *s, unsigned ink)
{
    label(u, x - game_ui_text_width(u->a, s) / 2, y, s, ink);
}

static void image(const UiCtx *u, unsigned id, int x, int y, unsigned ink)
{
    const GameUiAssets *assets = u->a;
    const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
    blit(u->c, assets->data + u32(item + 4), x, y, u16(item), u16(item + 2), ink, assets->packed_images);
}

static void shell_background(const UiCtx *u)
{
    const GameUiCanvas *canvas = u->c;
    const GameUiAssets *assets = u->a;
    const uint8_t *item = assets->data + IMAGE_TABLE + GRADIENT * IMAGE_BYTES;
    unsigned width = u16(item), height = u16(item + 2);
    const uint8_t *pixels = assets->data + u32(item + 4);
    for (unsigned y = 0; y < canvas->height && y < height; ++y) {
        volatile uint8_t *dst = canvas->pixels + y * canvas->stride;
        unsigned end = 0;
        for (unsigned col = 0; col < width; ++col) {
            unsigned start = end;
            end = canvas->width * (col + 1u) / width;
            unsigned i = y * width + col;
            unsigned pixel = assets->packed_images ? palette_nibble(pixels, i) : pixels[i];
            if (pixel) fill_span(dst, start, end, (uint8_t)(GAME_UI_MENU_BASE + pixel));
        }
        if (!(y & 7u)) progress(canvas);
    }
}

static void number(const UiCtx *u, int x, int y, int value, unsigned ink)
{
    char text[7], *s = text + sizeof(text);
    unsigned magnitude = (unsigned)(value < 0 ? -(int32_t)value : value);
    *--s = 0;
    do {
        *--s = (char)('0' + magnitude % 10);
        magnitude /= 10;
    } while (magnitude);
    if (value < 0) *--s = '-';
    label(u, x, y, s, ink);
}

static const char *map_name(unsigned map_id)
{
    const PortMap *map;
    return port_map_get((uint16_t)map_id, &map) == PORT_OK ? map->label : "Map unavailable";
}

HUD_COLD static void game_ui_panel(const UiCtx *u, int x, int y)
{
    image(u, PANEL, x, y, 0);
    image(u, BORDER, x, y, 0);
}

HUD_COLD static void game_ui_header(const UiCtx *u, unsigned id, const char *fallback)
{
    if (u->a->images >= SHELL_IMAGES) image(u, id, 18, 5, 0);
    else label(u, 18, 25, fallback, LIGHT);
}

static void shell_screen(const GameUi *ui, const UiCtx *u)
{
    static const char *const main_rows[] = {"LOAD CAMPAIGN", "MULTIPLAYER", "SETTINGS", "GAME DEMOS", "CREDITS"};
    static const char *const multiplayer_rows[] = {"COOPERATIVE PLAY", "SPLIT SCREEN", "SYSTEM LINK PLAY", "EDIT GAMETYPES"};
    int main = ui->screen == GAME_UI_MAIN_MENU;
    int art = u->a->images >= SHELL_IMAGES;
    if (main) image(u, LOGO, 24, 18, 0);
    else game_ui_header(u, MULTIPLAYER_HEADER, "MULTIPLAYER");
    for (unsigned i = 0; i < (main ? CREDITS_ROW + 1u : 4u); ++i) {
        int x = main ? 39 : 27;
        int y = main ? 112 + (int)i * 20 : 67 + (int)i * 22;
        int selected = ui->row == i;
        int main_art = art && main && i < CREDITS_ROW;
        if (main_art) {
            image(u, MAIN_ART + i, x + 1, y + 1, BACK);
            image(u, MAIN_ART + i, x, y, i != 1 ? DISABLED : selected ? LIGHT : 0);
        }
        if (art && !main && selected) image(u, MULTIPLAYER_ART, x, y, 0);
        if (selected) label(u, x - 6, y + 12, ">", LIGHT);
        if (!main_art)
            label(u, x + 15, y + 12, (main ? main_rows : multiplayer_rows)[i], selected ? LIGHT : DIM);
    }
    if (ui->error) label(u, 173, 105, "Unavailable", LIGHT);
}

static void credits_screen(const UiCtx *u)
{
    label(u, 24, 39, "CREDITS", LIGHT);
    box(u->c, 24, 58, 272, 1, DIM);
    label(u, 24, 78, "32X Port", DIM);
    label(u, 24, 97, "ChaoticSPARTAN1", LIGHT);
}

static void profile_screen(const GameUi *ui, const UiCtx *u)
{
    game_ui_header(u, PROFILE_HEADER, "SELECT PROFILE");
    for (unsigned slot = 0; slot < GAME_UI_ACTORS; ++slot) {
        int x = 12 + 150 * (slot & 1u), y = 42 + 68 * (slot >> 1);
        game_ui_panel(u, x, y);
        unsigned bit = 1u << slot;
        if (slot < GAME_UI_PORTS && (ui->setup.humans & bit)) {
            image(u, PROFILE + ui->setup.color[slot], x + 4, y + 2, 0);
            label(u, x + 39, y + 15, slot ? "Player 2" : "Player 1", LIGHT);
            label(u, x + 39, y + 30, ui->ready & bit ? "Profile Selected" : "Choose a Profile", DIM);
        } else label(u, x + 12, y + 24, slot < GAME_UI_PORTS ? "Press A to Join" : "Open slot", DIM);
    }
    if (ui->setup.humans && ui->ready == ui->setup.humans) {
        game_ui_centered(u, 160, 179, "Press A when all players", LIGHT);
        game_ui_centered(u, 160, 194, "have selected profiles", LIGHT);
    }
}

static const char *game_type(const GameUiSetup *setup)
{
    static const char *const names[GAME_TYPES] = {
        "Slayer", "Capture the Flag", "Team Slayer", "Oddball", "King of the Hill", "Weapon Test"
    };
    return names[game_ui_type_id(setup)];
}

static void selection_screen(const GameUi *ui, const UiCtx *u, const uint8_t *preview)
{
    int loading = ui->screen == GAME_UI_LOADING;
    int map = loading || ui->screen == GAME_UI_MAP_SELECT;
    if (loading) label(u, 18, 25, "Loading level...", LIGHT);
    else game_ui_header(u, map ? MAP_HEADER : TYPE_HEADER, map ? "SELECT MAP" : "SELECT GAMETYPE");
    int panel_y = preview ? 151 : 83;
    game_ui_panel(u, 87, panel_y);
    game_ui_centered(u, 160, panel_y + 25,
                     map ? map_name(ui->setup.map) : game_type(&ui->setup), LIGHT);
    if (preview && u->c->width >= 224 && u->c->height >= 150) {
        box(u->c, 94, 44, GAME_UI_PREVIEW_WIDTH + 4, GAME_UI_PREVIEW_HEIGHT + 4, DIM);
        const uint8_t *art = preview + GAME_UI_PREVIEW_HEADER;
        for (unsigned y = 0; y < GAME_UI_PREVIEW_HEIGHT; ++y) {
            volatile uint8_t *row = u->c->pixels + (46 + y) * u->c->stride + 96;
            for (unsigned x = 0; x < GAME_UI_PREVIEW_WIDTH; x += 2) {
                unsigned pair = *art++;
                row[x] = (uint8_t)((pair >> 4) + 1);
                row[x + 1] = (uint8_t)((pair & 15) + 1);
            }
            if (!(y & 3)) progress(u->c);
        }
    }
}

static void lobby_screen(const GameUi *ui, const UiCtx *u)
{
    static const char *const labels[LOBBY_ROWS] = {
        "Map", "Bots", "Score limit", "Minutes", "Textures", "Detail", "Split framing"
    };
    unsigned bots = ui->setup.bots;
    int teams = game_ui_team_mode(&ui->setup);
    unsigned members[2] = {0};
    for (unsigned i = 0; i < GAME_UI_PORTS; ++i)
        if (ui->setup.humans & (1u << i)) ++members[ui->setup.teams[i]];
    label(u, 12, 18, "Split Screen", LIGHT);
    const char *type = game_type(&ui->setup);
    label(u, 308 - game_ui_text_width(u->a, type), 18, type, DIM);
    for (unsigned i = 0; i < GAME_UI_ACTORS; i++) {
        int x = 12 + 150 * (i & 1u), y = 24 + 42 * (i >> 1);
        unsigned human = i < 2 && (ui->setup.humans & (1u << i));
        unsigned bot = !human && bots;
        game_ui_panel(u, x, y);
        if (human) {
            unsigned color = teams ? 2 + ui->setup.teams[i] : ui->setup.color[i];
            image(u, PROFILE + color, x + 4, y + 2, 0);
            label(u, x + 37, y + 16, teams ?
                  (ui->setup.teams[i] ? "Blue Team" : "Red Team") : i ? "Player 2" : "Player 1", LIGHT);
            label(u, x + 37, y + 31, ui->ready & (1u << i) ? "Ready" : "A  Ready", DIM);
        } else if (bot) {
            bots--;
            unsigned team = members[0] > members[1];
            ++members[team];
            int tx = x + (teams ? 37 : 10);
            if (teams) image(u, PROFILE + 2 + team, x + 4, y + 2, 0);
            label(u, tx, y + 23, teams ? (team ? "Blue Team Bot" : "Red Team Bot") : "Bot", LIGHT);
            if (i < 2) label(u, tx, y + 36, "Start to join", DIM);
        } else {
            label(u, x + 10, y + 23, i < 2 ? "Start to join" : "Open slot", DIM);
        }
    }
    for (unsigned i = 0; i < LOBBY_ROWS; i++) {
        int y = 119 + (int)i * 13;
        unsigned ink = ui->row == i ? LIGHT : DIM;
        if (ui->row == i) label(u, 8, y, ">", LIGHT);
        label(u, 22, y,
              i == SCORE_ROW && ui->setup.oddball ? "Ball hold minutes" :
              i == SCORE_ROW && ui->setup.koth ? "Hill hold minutes" : labels[i], ink);
        const char *val_str = 0;
        int val_num = 0;
        switch (i) {
        case MAP_ROW: val_str = map_name(ui->setup.map); break;
        case BOTS_ROW: val_num = ui->setup.bots; break;
        case SCORE_ROW: val_num = ui->setup.score_limit; break;
        case TIME_ROW: val_num = ui->setup.minutes; break;
        case TEXTURE_ROW: val_str = ui->setup.textures ? "On" : "Off"; break;
        case RESOLUTION_ROW: {
            static const char *const detail_names[GAME_UI_DETAIL_COUNT] = {"Low", "High", "Fast"};
            val_str = detail_names[ui->setup.detail];
            break;
        }
        case FRAMING_ROW: {
            static const char *const framing[] = {"Full width", "Side borders", "Compact"};
            val_str = framing[ui->setup.narrow_split];
            break;
        }
        }
        if (val_str) label(u, 148, y, val_str, ink);
        else number(u, 148, y, val_num, ink);
    }
    if (ui->error) label(u, 12, 207, ui->error == 3 ? "Both teams need a player" :
                         ui->error == 2 ? "Map load failed" : "Ready all players", LIGHT);
    label(u, 12, 219, teams ? "Start  Play    A  Ready    B  Back    C  Team" :
          "Start  Play    A  Ready    B  Back    C  Color", DIM);
}

HUD_COLD static void draw(const GameUi *ui, const GameUiAssets *assets, const GameUiCanvas *canvas, int backdrop,
                          const uint8_t *preview)
{
    if (!ui || !assets || !assets->data || !game_ui_valid_canvas(canvas) || ui->screen == GAME_UI_PLAY) return;
    UiCtx u = {canvas, assets};
    if (!backdrop) box(canvas, 0, 0, canvas->width, canvas->height, BACK);
    if ((ui->screen >= GAME_UI_MULTIPLAYER || ui->screen == GAME_UI_LOBBY) && assets->images >= SHELL_IMAGES)
        shell_background(&u);
    const char *footer = 0;
    if (ui->screen == GAME_UI_TITLE) {
        image(&u, LOGO, 24, 35, 0);
        if (backdrop) game_ui_centered(&u, 161, 180, "Press Start", BACK);
        game_ui_centered(&u, 160, 179, "Press Start", LIGHT);
    } else if (ui->screen == GAME_UI_MAIN_MENU || ui->screen == GAME_UI_MULTIPLAYER) {
        shell_screen(ui, &u);
        footer = "A  Select     B  Back";
    } else if (ui->screen == GAME_UI_CREDITS) {
        credits_screen(&u);
        footer = "B  Back";
    } else if (ui->screen == GAME_UI_PROFILES) {
        profile_screen(ui, &u);
        footer = "A  Select     B  Back     Left/Right  Color";
    } else if (ui->screen == GAME_UI_MAP_SELECT || ui->screen == GAME_UI_GAME_TYPE || ui->screen == GAME_UI_LOADING) {
        selection_screen(ui, &u, preview);
        if (ui->screen != GAME_UI_LOADING)
            footer = ui->screen == GAME_UI_MAP_SELECT ? "A  Select     B  Back     D-pad  Change"
                                                      : "A  Select     B  Back     Left/Right  Change";
    } else if (ui->screen == GAME_UI_LOBBY) {
        lobby_screen(ui, &u);
    } else if (ui->screen == GAME_UI_PAUSE) {
        static const char *const rows[] = {"Resume Game", "Restart Match", "Quit Match"};
        label(&u, 44, 42, "Game Paused", LIGHT);
        for (unsigned i = 0; i < 3; i++) {
            int y = 86 + (int)i * 26;
            if (i == ui->row) label(&u, 44, y, ">", LIGHT);
            label(&u, 64, y, rows[i], i == ui->row ? LIGHT : DIM);
        }
        label(&u, 44, 206, "A  Select      B  Resume", DIM);
    } else {
        image(&u, CARNAGE, 0, 28, 0);
        unsigned bots = ui->setup.bots;
        int teams = game_ui_team_mode(&ui->setup);
        for (unsigned i = 0; i < (teams ? 2u : GAME_UI_ACTORS); i++) {
            int y = 71 + (int)i * 27;
            if (teams) {
                label(&u, 42, y, i ? "Blue Team" : "Red Team", LIGHT);
            } else if (i < 2 && (ui->setup.humans & (1u << i))) {
                label(&u, 42, y, i ? "Player 2" : "Player 1", LIGHT);
            } else if (bots) {
                label(&u, 42, y, "Bot", LIGHT);
                bots--;
            } else continue;
            number(&u, 224, y, ui->scores[i], LIGHT);
        }
        label(&u, 20, 206, "A  Continue", DIM);
    }
    if (footer) label(&u, 18, 218, footer, DIM);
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

HUD_HOT_NOINLINE static void hud_mask(const UiCtx *u, unsigned id, int x, int y, unsigned ink)
{
    static const uint8_t bit_mask[8] = {0x80u, 0x40u, 0x20u, 0x10u, 0x08u, 0x04u, 0x02u, 0x01u};
    const GameUiCanvas *c = u->c;
    const GameUiAssets *assets = u->a;
    const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
    const uint8_t *pixels = assets->data + u32(item + 4);
    unsigned w = u16(item), h = u16(item + 2);
    int row0 = y < 0 ? -y : 0;
    int row1 = y + (int)h > c->height ? c->height - y : (int)h;
    int col0 = x < 0 ? -x : 0;
    int col1 = x + (int)w > c->width ? c->width - x : (int)w;
    if (row0 >= row1 || col0 >= col1) return;
    uint8_t solid = (uint8_t)ink;
    unsigned stride = c->stride;
    volatile uint8_t *dst = c->pixels + (y + row0) * stride;
    unsigned row_i = (unsigned)row0 * w + (unsigned)col0;
    for (int row = row0; row < row1; ++row, dst += stride, row_i += w) {
        const uint8_t *src = pixels + (row_i >> 3);
        unsigned bit = row_i & 7u;
        int col = col0;
        int run_start = -1;
        while (col < col1) {
            if (!bit && col + 8 <= col1) {
                uint8_t byte = *src++;
                if (!byte) {
                    if (run_start >= 0) {
                        fill_span(dst, (unsigned)run_start, (unsigned)(x + col), solid);
                        run_start = -1;
                    }
                    col += 8;
                    continue;
                }
                if (byte == 0xffu) {
                    if (run_start < 0) run_start = x + col;
                    col += 8;
                    continue;
                }
                for (unsigned m = 0x80u; m; m >>= 1, ++col) {
                    if (byte & m) {
                        if (run_start < 0) run_start = x + col;
                    } else if (run_start >= 0) {
                        fill_span_1(dst, (unsigned)run_start, (unsigned)(x + col), solid);
                        run_start = -1;
                    }
                }
                continue;
            }
            if (*src & bit_mask[bit]) {
                if (run_start < 0) run_start = x + col;
            } else if (run_start >= 0) {
                fill_span(dst, (unsigned)run_start, (unsigned)(x + col), solid);
                run_start = -1;
            }
            if (++bit == 8u) {
                bit = 0;
                ++src;
            }
            ++col;
        }
        if (run_start >= 0) fill_span(dst, (unsigned)run_start, (unsigned)(x + col), solid);
    }
}

HUD_HOT_NOINLINE static void hud_meter_draw(const UiCtx *u, unsigned id, int x, int y,
                                            unsigned fg_ink, unsigned fg_fill, int bg_ink)
{
    const GameUiCanvas *c = u->c;
    const GameUiAssets *assets = u->a;
    if (!fg_fill && bg_ink < 0) return;
    if (fg_fill >= 15u) bg_ink = -1;
    const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
    const uint8_t *pixels = assets->data + u32(item + 4);
    unsigned w = u16(item), h = u16(item + 2);
    int row0 = y < 0 ? -y : 0;
    int row1 = y + (int)h > c->height ? c->height - y : (int)h;
    int col0 = x < 0 ? -x : 0;
    int col1 = x + (int)w > c->width ? c->width - x : (int)w;
    if (row0 >= row1 || col0 >= col1) return;
    int16_t lut[16];
    lut[0] = -1;
    int16_t fg = (int16_t)(uint8_t)fg_ink;
    int16_t bg = bg_ink >= 0 ? (int16_t)(uint8_t)bg_ink : -1;
    for (unsigned k = 1u; k < 16u; ++k) lut[k] = k <= fg_fill ? fg : bg;
    unsigned stride = c->stride;
    volatile uint8_t *dst = c->pixels + (y + row0) * stride;
    unsigned row_i = (unsigned)row0 * w + (unsigned)col0;
    for (int row = row0; row < row1; ++row, dst += stride, row_i += w) {
        unsigned i = row_i;
        int col = col0;
        int run_start = -1;
        int run_ink = -1;
        if (i & 1u) {
            int px = lut[pixels[i >> 1] & 15u];
            if (px >= 0) {
                run_ink = px;
                run_start = x + col;
            }
            ++col;
            ++i;
        }
        const uint8_t *src = pixels + (i >> 1);
        while (col + 2 <= col1) {
            uint8_t byte = *src++;
            if (!byte) {
                if (run_start >= 0) {
                    fill_span(dst, (unsigned)run_start, (unsigned)(x + col), (uint8_t)run_ink);
                    run_start = -1;
                    run_ink = -1;
                }
                col += 2;
                continue;
            }
            int px0 = lut[byte >> 4];
            int px1 = lut[byte & 15u];
            if (px0 == run_ink && px1 == run_ink) {
                col += 2;
                continue;
            }
            if (px0 != run_ink) {
                if (run_start >= 0) fill_span(dst, (unsigned)run_start, (unsigned)(x + col), (uint8_t)run_ink);
                run_ink = px0;
                run_start = px0 >= 0 ? x + col : -1;
            }
            if (px1 != run_ink) {
                if (run_start >= 0) fill_span(dst, (unsigned)run_start, (unsigned)(x + col + 1), (uint8_t)run_ink);
                run_ink = px1;
                run_start = px1 >= 0 ? x + col + 1 : -1;
            }
            col += 2;
        }
        if (col < col1) {
            int px = lut[*src >> 4];
            if (px != run_ink) {
                if (run_start >= 0) fill_span(dst, (unsigned)run_start, (unsigned)(x + col), (uint8_t)run_ink);
                run_ink = px;
                run_start = px >= 0 ? x + col : -1;
            }
            ++col;
        }
        if (run_start >= 0) fill_span(dst, (unsigned)run_start, (unsigned)(x + col), (uint8_t)run_ink);
    }
}

HUD_COLD static void game_ui_cold_radial(const GameUi *ui, const UiCtx *u, const GameUiHud *hud)
{
    unsigned mask = ui->radial_mask[hud->port];
    if (!mask) return;
    enum { INK = GAME_UI_HUD_INK, EDGE = GAME_UI_HUD_DIM, BG = GAME_UI_HUD_BACK };
    static const char *const names[8] = {
        "G.Swap", "Reload", "Swap", "Melee", "Throw", "Cycle", "Zoom", "Crouch"
    };
    static const char *const arrows[8] = {"UL", "^", ">", "v", "<", "C", "UR", "DL"};
    static const char *const weapons[WEAPON_IMAGES] = {
        "Pistol", "Assault Rifle", "Sniper Rifle", "Rocket Launcher", "Needler",
        "Plasma Rifle", "Shotgun", "Plasma Pistol", "Fuel Rod Gun", "Flamethrower"
    };
    static const int8_t dx[8] = {-60, 0, 60, 0, -60, 60, 60, -60};
    static const int8_t dy[8] = {-22, -22, -6, 10, -6, 10, -22, 10};
    const GameUiCanvas *canvas = u->c;
    int cx = canvas->width / 2, cy = canvas->height / 2;
    int test = (mask & GAME_UI_NEXT_WEAPON) != 0;
    int half_width = 94, half_height = 38;
    box(canvas, cx - half_width, cy - half_height, 2 * half_width, 2 * half_height, EDGE);
    box(canvas, cx - half_width + 1, cy - half_height + 1, 2 * half_width - 2, 2 * half_height - 2, BG);
    game_ui_centered(u, cx, cy - half_height + 12,
                     test && hud->weapon < WEAPON_IMAGES ? weapons[hud->weapon] : "Actions", INK);
    for (unsigned i = 0; i < 8; ++i) {
        unsigned bit = 1u << i;
        if (!(mask & bit)) continue;
        int x = cx + dx[i], y = cy + dy[i];
        int selected = ui->radial_choice[hud->port] == bit;
        unsigned ink = selected ? BG : INK;
        box(canvas, x - 29, y, 58, 14, selected ? INK : EDGE);
        if (!selected) box(canvas, x - 28, y + 1, 56, 12, BG);
        label(u, x - 27, y + 11, arrows[i], ink);
        int text_x = arrows[i][1] ? x - 12 : x - 18;
        if (i == 4 && hud->mounted_secondary) {
            label(u, text_x, y + 11, "Sec", ink);
        } else {
            label(u, text_x, y + 11, names[i], ink);
            if (i == 4) number(u, x + 20, y + 11, hud->grenades, ink);
        }
    }
    game_ui_centered(u, cx, cy + half_height - 2, "A OK   B Cancel", INK);
}

HUD_COLD static void game_ui_cold_screen_flash(const GameUiCanvas *c, const GameUiHud *hud)
{
    if (!hud->screen_flash_ticks || hud->screen_flash_kind == GAME_UI_FLASH_NONE) return;
    unsigned ink = hud->low_color ? hud->low_color : GAME_UI_HUD_INK;
    int thickness = 4;
    if (hud->screen_flash_kind == GAME_UI_FLASH_SHIELD_POP) {
        ink = (hud->screen_flash_ticks & 2u) && hud->warning_color ? hud->warning_color : ink;
        thickness = 6;
    } else if (hud->screen_flash_kind == GAME_UI_FLASH_RECHARGE) {
        ink = GAME_UI_HUD_INK;
        thickness = 4;
    } else if (hud->screen_flash_kind == GAME_UI_FLASH_OVERSHIELD) {
        ink = (hud->screen_flash_ticks & 2u) && hud->overcharge_color ? hud->overcharge_color
              : (hud->warning_color ? hud->warning_color : GAME_UI_HUD_INK);
        thickness = 5;
    } else if (hud->screen_flash_kind == GAME_UI_FLASH_STUCK) {
        unsigned bright = (hud->screen_flash_ticks & 2u) != 0;
        ink = bright ? GAME_UI_HUD_INK : GAME_UI_HUD_DIM;
        thickness = bright ? 8 : 6;
    }
    /* Crisp solid inner border + checkerboard translucent outer feather so shield FX reads clearly. */
    int solid = thickness >> 1;
    box(c, 0, 0, c->width, solid, (uint8_t)ink);
    box(c, 0, c->height - solid, c->width, solid, (uint8_t)ink);
    box(c, 0, solid, solid, c->height - 2 * solid, (uint8_t)ink);
    box(c, c->width - solid, solid, solid, c->height - 2 * solid, (uint8_t)ink);
    for (int y = solid; y < thickness && y < c->height; ++y) {
        volatile uint8_t *top_row = c->pixels + y * c->stride;
        volatile uint8_t *bot_row = c->pixels + (c->height - 1 - y) * c->stride;
        for (int x = (y & 1); x < c->width; x += 2) {
            top_row[x] = (uint8_t)ink;
            bot_row[x] = (uint8_t)ink;
        }
    }
    for (int y = thickness; y < c->height - thickness; ++y) {
        volatile uint8_t *row = c->pixels + y * c->stride;
        for (int x = solid + (y & 1); x < thickness && x < c->width; x += 2) {
            row[x] = (uint8_t)ink;
            row[c->width - 1 - x] = (uint8_t)ink;
        }
    }
}

HUD_COLD static unsigned game_ui_hud_pct(unsigned value, unsigned scale)
{
    return (value * scale + 50u) / 100u;
}

HUD_COLD static void game_ui_cold_damage_chevrons(const GameUiCanvas *c, const GameUiHud *hud)
{
    if (!hud->damage_dir_mask) return;
    unsigned ink = hud->enemy_color ? hud->enemy_color :
                   hud->low_color ? hud->low_color : GAME_UI_HUD_INK;
    int cx = c->width / 2, cy = c->height / 2;
    /* 0=front(top), 1=right, 2=back(bottom), 3=left */
    for (unsigned dir = 0; dir < 4u; ++dir) {
        if (!(hud->damage_dir_mask & (1u << dir))) continue;
        int t = hud->damage_dir_ticks[dir] > 12 ? 2 : 1;
        for (int k = 0; k < 3; ++k) {
            int half = 5 - 2 * k;
            int len = 11 - 4 * k;
            int d = 19 + 2 * k;
            if (dir == 0u) box(c, cx - half, cy - d, len, t, (uint8_t)ink);
            else if (dir == 1u) box(c, cx + d, cy - half, t, len, (uint8_t)ink);
            else if (dir == 2u) box(c, cx - half, cy + d, len, t, (uint8_t)ink);
            else box(c, cx - d - t, cy - half, t, len, (uint8_t)ink);
        }
    }
}

static inline void game_ui_plot(const GameUiCanvas *c, int x, int y, uint8_t ink)
{
    if ((unsigned)x < c->width && (unsigned)y < c->height)
        c->pixels[y * c->stride + x] = ink;
}

HUD_COLD static void game_ui_cold_hitmarker(const GameUiCanvas *c, const GameUiHud *hud)
{
    if (!hud->hit_confirm_ticks || !hud->hit_confirm_kind) return;
    int cx = c->width / 2, cy = c->height / 2;
    int inner = c->height >= 160 ? 4 : 3;
    int outer = c->height >= 160 ? 7 : 5;
    unsigned ink = GAME_UI_HUD_INK;
    if (hud->hit_confirm_kind == GAME_UI_HIT_KILL) {
        ink = hud->enemy_color ? hud->enemy_color : hud->low_color ? hud->low_color : GAME_UI_HUD_INK;
        ++outer;
    }
    unsigned passes = hud->hit_confirm_kind == GAME_UI_HIT_STICK ? 2u : 1u;
    for (unsigned pass = 0; pass < passes; ++pass) {
        int pad = pass ? 2 : 0;
        uint8_t col = (uint8_t)ink;
        if (pass) {
            unsigned gold = hud->warning_color ? hud->warning_color : GAME_UI_HUD_INK;
            col = (uint8_t)((hud->pulse_tick & 2u) ? GAME_UI_HUD_INK : gold);
        }
        for (int d = inner; d <= outer; ++d) {
            int dx = d + pad;
            game_ui_plot(c, cx - dx, cy - d, col);
            game_ui_plot(c, cx + dx, cy - d, col);
            game_ui_plot(c, cx - dx, cy + d, col);
            game_ui_plot(c, cx + dx, cy + d, col);
        }
    }
}

static inline unsigned hud_reticle_ink(const GameUiHud *hud)
{
    if (hud->reticle_state == GAME_UI_RETICLE_ENEMY)
        return hud->enemy_color ? hud->enemy_color : hud->low_color ? hud->low_color : GAME_UI_HUD_INK;
    if (hud->reticle_state == GAME_UI_RETICLE_ALLY)
        return hud->ally_color ? hud->ally_color : hud->overcharge_color ? hud->overcharge_color : GAME_UI_HUD_INK;
    return GAME_UI_HUD_INK;
}

HUD_HOT_NOINLINE static void motion_tracker(const GameUiCanvas *c, const GameUiAssets *assets,
                                            int x, int y, unsigned phase)
{
    if (phase >= GAME_UI_TRACKER_PHASES) phase = 0;
    const uint8_t *pixels = assets->tracker + TRACKER_HEADER + phase * TRACKER_FRAME;
    const uint8_t *blend = assets->tracker + TRACKER_ART;
    unsigned end_x = (unsigned)(x + TRACKER_SIZE + 3) & ~3u;
    int fast = x >= 0 && end_x <= (unsigned)c->width && !((uintptr_t)c->pixels & 3u) && !(c->stride & 3u);
    unsigned base_x = (unsigned)x & ~3u;
    unsigned lead = (unsigned)x - base_x;
    int row0 = y < 0 ? -y : 0;
    int row1 = y + TRACKER_SIZE > c->height ? c->height - y : TRACKER_SIZE;
    if (row0 >= row1) return;
    unsigned stride = c->stride;
    volatile uint8_t *dst = c->pixels + (y + row0) * stride;
    const uint8_t *src = pixels + (unsigned)row0 * (TRACKER_SIZE / 2);
    unsigned prev_key = 0xffffu;
    uint8_t prev_val = 0;
    for (int row = row0; row < row1; ++row, dst += stride, src += TRACKER_SIZE / 2) {
        if (fast) {
            union { uint8_t b[36]; uint32_t w[9]; } tmp;
            unsigned first = 0;
            while (first < TRACKER_SIZE / 2 && !src[first]) ++first;
            if (first >= TRACKER_SIZE / 2) continue;
            unsigned last = (TRACKER_SIZE / 2) - 1u;
            while (last > first && !src[last]) --last;
            unsigned w0 = (lead + first * 2u) >> 2;
            unsigned w1 = (lead + last * 2u + 1u) >> 2;
            volatile uint32_t *dw = (volatile uint32_t *)(dst + base_x);
            for (unsigned w = w0; w <= w1; ++w) tmp.w[w] = dw[w];
            uint8_t *p = tmp.b + lead + first * 2u;
            const uint8_t *sp = src + first;
            const uint8_t *se = src + last;
            for (; sp <= se; ++sp, p += 2) {
                uint8_t pair = *sp;
                if (!pair) continue;
                unsigned hi = (unsigned)(pair & 0xf0u) << 4;
                if (__builtin_expect(hi != 0, 1)) {
                    unsigned key = hi | p[0];
                    if (key != prev_key) {
                        prev_key = key;
                        prev_val = blend[key];
                    }
                    p[0] = prev_val;
                }
                unsigned lo = pair & 0x0fu;
                if (__builtin_expect(lo != 0, 1)) {
                    unsigned key = (lo << 8) | p[1];
                    if (key != prev_key) {
                        prev_key = key;
                        prev_val = blend[key];
                    }
                    p[1] = prev_val;
                }
            }
            for (unsigned w = w0; w <= w1; ++w) dw[w] = tmp.w[w];
        } else {
            for (unsigned col = 0; col < TRACKER_SIZE; ++col) {
                int px = x + (int)col;
                if (px < 0 || px >= c->width) continue;
                unsigned ink = palette_nibble(pixels, (unsigned)row * TRACKER_SIZE + col);
                if (ink) dst[px] = blend[(ink << 8) + dst[px]];
            }
        }
    }
}

HUD_COLD static void game_ui_cold_waypoint(const UiCtx *u, const GameUiWaypoint *goal)
{
    const GameUiCanvas *c = u->c;
    const GameUiAssets *assets = u->a;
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
    label(u, goal->x + 4, goal->y + 10, distance, GAME_UI_HUD_DIM);
}

#ifndef __sh__
HUD_COLD static void game_ui_cold_legacy_hud(const UiCtx *u, const GameUiHud *hud)
{
    const GameUiCanvas *c = u->c;
    int right = c->width - 64, bx = right + 4;
    unsigned shield = hud->shield > 100 ? 100 : hud->shield;
    unsigned trail = hud->shield_trail > 100 ? 100 : hud->shield_trail;
    unsigned health = hud->health > 100 ? 100 : hud->health;
    int low_pulse = shield <= 20 && (hud->pulse_tick & 4u);
    unsigned s_ink = shield <= 20 && hud->low_color ? (low_pulse ? GAME_UI_HUD_DIM : hud->low_color) : GAME_UI_HUD_INK;
    image(u, HEALTH, right, 5, low_pulse && hud->low_color ? hud->low_color : GAME_UI_HUD_DIM);
    box(c, bx, 7, 52, 4, GAME_UI_HUD_BACK);
    if (trail > shield)
        box(c, bx, 7, (int)game_ui_hud_pct(trail, 52u), 4,
            hud->warning_color ? hud->warning_color : GAME_UI_HUD_DIM);
    box(c, bx, 7, (int)game_ui_hud_pct(shield, 52u), 4, (uint8_t)s_ink);
    if (hud->overshield) {
        unsigned ov = hud->overshield > 100 ? 100 : hud->overshield;
        box(c, bx, 7, (int)game_ui_hud_pct(ov, 52u), 2,
            hud->overcharge_color ? hud->overcharge_color : GAME_UI_HUD_INK);
    }
    box(c, bx, 13, 52, 3, GAME_UI_HUD_BACK);
    box(c, bx, 13, (int)game_ui_hud_pct(health, 52u), 3, GAME_UI_HUD_INK);
    if (hud->weapon_context == GAME_UI_WEAPON_HANDHELD) {
        number(u, 9, 17, hud->magazine, GAME_UI_HUD_INK);
        label(u, 36, 17, "/", GAME_UI_HUD_DIM);
        number(u, 46, 17, hud->reserve, GAME_UI_HUD_INK);
        label(u, 9, 30, "Grenades", GAME_UI_HUD_DIM);
        number(u, 71, 30, hud->grenades, GAME_UI_HUD_INK);
        if (hud->other_grenades || c->height >= 160)
            number(u, 85, 30, hud->other_grenades, GAME_UI_HUD_DIM);
    }
}
#endif

HUD_COLD static void game_ui_cold_scope(const GameUiCanvas *c, const GameUiHud *hud)
{
    int w = (int)c->width, h = (int)c->height, cx = w / 2, cy = h / 2, full = h >= 160;
    int sniper = hud->weapon == 2u;
    int x0 = full ? 38 : 12, x1 = w - 1 - x0, y0 = full ? 5 : 20, y1 = h - 1 - y0, r = full ? 6 : 3;
    int rad = full ? 104 : 38, r2 = rad * rad, dx = 0;
    /* Unified outer mask + bright inner rim: sniper_scope_mask2 (rounded rect) or pistol_scope_mask (circle). */
    for (int y = 0; y < h; ++y) {
        volatile uint8_t *row = c->pixels + (unsigned)y * c->stride;
        int lx, rx, solid_rim = 0;
        if (sniper) {
            if (y < y0 || y > y1) {
                fill_span(row, 0, (unsigned)w, GAME_UI_HUD_BACK);
                continue;
            }
            int k = y - y0 < y1 - y ? y - y0 : y1 - y;
            int in = k < r ? r - k : 0;
            lx = x0 + in;
            rx = x1 - in;
            solid_rim = (y == y0 || y == y1);
        } else {
            int dy = y - cy, rem = r2 - dy * dy;
            if (rem <= 0) {
                fill_span(row, 0, (unsigned)w, GAME_UI_HUD_BACK);
                dx = 0;
                continue;
            }
            while ((dx + 1) * (dx + 1) <= rem) ++dx;
            while (dx * dx > rem) --dx;
            lx = cx - dx;
            rx = cx + dx;
        }
        if (lx > 0) fill_span(row, 0, (unsigned)lx, GAME_UI_HUD_BACK);
        if (rx + 1 < w) fill_span(row, (unsigned)(rx + 1), (unsigned)w, GAME_UI_HUD_BACK);
        if (solid_rim) {
            fill_span(row, (unsigned)lx, (unsigned)(rx + 1), GAME_UI_HUD_INK);
        } else {
            if ((unsigned)lx < (unsigned)w) row[lx] = GAME_UI_HUD_INK;
            if ((unsigned)rx < (unsigned)w) row[rx] = GAME_UI_HUD_INK;
        }
    }
    if (!sniper) return;
    /* Source Halo CE sniper_scope_crosshairs2: stepped horizontal stadia, bottom-only post, side elevation ticks. */
    static const int8_t stadia[2][5][4] = {
        {{12, 0, 16, 1}, {28, -1, 20, 3}, {53, -20, 2, 41}, {0, 6, 1, 13}, {-1, 19, 3, 15}},
        {{32, 0, 24, 1}, {56, -1, 22, 3}, {87, -42, 2, 85}, {0, 9, 1, 22}, {-1, 31, 3, 24}},
    };
    for (int i = 0; i < 5; ++i) {
        const int8_t *s = stadia[full][i];
        box(c, cx + s[0], cy + s[1], s[2], s[3], GAME_UI_HUD_BACK);
        if (s[0] > 0) box(c, cx - s[0] - s[2] + 1, cy + s[1], s[2], s[3], GAME_UI_HUD_BACK);
    }
    int bx = full ? 88 : 54, bh = full ? 42 : 20;
    for (int ty = -bh + 4; ty < bh; ty += 4) {
        int tl = (ty & 15) == 0 ? 4 : 2;
        volatile uint8_t *row = c->pixels + (unsigned)(cy + ty) * c->stride;
        fill_span(row, (unsigned)(cx - bx + 3), (unsigned)(cx - bx + 3 + tl), GAME_UI_HUD_DIM);
        fill_span(row, (unsigned)(cx + bx - 2 - tl), (unsigned)(cx + bx - 2), GAME_UI_HUD_DIM);
    }
}

HUD_COLD static void game_ui_cold_hud_status(const UiCtx *u, const GameUiHud *hud)
{
    const GameUiCanvas *c = u->c;
    int cx = c->width / 2, cy = c->height / 2;
    if (hud->dead) {
        char msg[13] = "Respawn in 0";
        const char *text = "Respawning";
        if (hud->telefragged) text = "You were telefragged";
        else if (hud->respawn_seconds > 0 && hud->respawn_seconds <= 9) {
            msg[11] = (char)('0' + hud->respawn_seconds);
            text = msg;
        }
        game_ui_centered(u, cx, cy, text, GAME_UI_HUD_INK);
        return;
    }
    const char *banner = 0;
    unsigned bink = GAME_UI_HUD_INK;
    if (hud->has_flag) banner = "Flag carried";
    else if (hud->koth_state == GAME_UI_KOTH_CONTESTED) {
        banner = "Hill Contested";
        if ((hud->pulse_tick & 4u) && hud->low_color) bink = hud->low_color;
    } else if (hud->koth_state == GAME_UI_KOTH_CONTROLLED) banner = "Hill Controlled";
    if (banner) game_ui_centered(u, cx, 21, banner, bink);
    if (hud->zoom_level && hud->weapon_context == GAME_UI_WEAPON_HANDHELD && hud->weapon < WEAPON_IMAGES) {
        int full = c->height >= 160;
        int zx = cx + (hud->weapon == 2u ? (full ? 68 : 44) : (full ? 48 : 28));
        int zy = cy + (hud->weapon == 2u ? (full ? 48 : 26) : (full ? 46 : 22));
        label(u, zx, zy, hud->zoom_level >= 2 ? "10X" : "2X", GAME_UI_HUD_INK);
    }
    if (hud->teleport_blocked) {
        int y = c->height - 13;
        const char *notice = "Teleporter is blocked";
        int w = game_ui_text_width(u->a, notice) + 8;
        box(c, (c->width - w) / 2, y - 11, w, 14, GAME_UI_HUD_BACK);
        game_ui_centered(u, cx, y, notice, GAME_UI_HUD_INK);
    }
}

HUD_COLD static void game_ui_hud_slave_parts(const UiCtx *u, const GameUiHud *hud)
{
    enum { INK = GAME_UI_HUD_INK, DIM_INK = GAME_UI_HUD_DIM };
    const GameUiCanvas *c = u->c;
    const GameUiAssets *assets = u->a;
    int left = 9, top = 7, shield_x = c->width - 58;
    int empty_pulse = hud->shield == 0 && (hud->pulse_tick & 4u);
    int low_pulse = hud->shield <= 25 && (hud->pulse_tick & 4u);
    int hit_flash = hud->shield_hit_ticks > 0 && (hud->pulse_tick & 2u);
    unsigned warn_ink = hud->warning_color ? hud->warning_color : INK;
    unsigned frame_color = (low_pulse && hud->low_color) ? hud->low_color :
                           (hit_flash && hud->warning_color) ? hud->warning_color : DIM_INK;
    unsigned shield_color = hit_flash && !hud->overshield ? warn_ink :
                            hud->shield <= 25 ? (low_pulse ? DIM_INK : hud->low_color) : INK;
    unsigned health_color = hud->health <= 33 ? hud->low_color : hud->health <= 67 ? hud->warning_color : INK;
    hud_mask(u, HUD_SHIELD_FRAME, shield_x, top, frame_color);
    int sx = shield_x + 1, sy = top + 1;
    if (hud->overshield < 100u) {
        if (hud->shield_trail > hud->shield) {
            unsigned trail = hud->shield_trail > 100 ? 100 : hud->shield_trail;
            unsigned trail_ink = hud->warning_color ? hud->warning_color : hud->low_color;
            hud_meter_draw(u, HUD_SHIELD, sx, sy, trail_ink, game_ui_hud_pct(trail, 15u), -1);
        }
        unsigned base_ink = (empty_pulse && !hud->overshield)
                            ? (hud->low_color ? hud->low_color : DIM_INK) : shield_color;
        unsigned base_fill = (empty_pulse && !hud->overshield) ? 15u : game_ui_hud_pct(hud->shield, 15u);
        hud_meter_draw(u, HUD_SHIELD, sx, sy, base_ink, base_fill, -1);
        /* Animated UI recharge shimmer sweep strictly inside the base shield bar. */
        if (hud->shield_recharge_ticks && hud->shield_recharge_ticks <= 24u && !hud->overshield) {
            int bar_w = (int)((hud->shield * 42u) / 100u);
            if (bar_w >= 4) {
                int wave_x = shield_x + 4 + (int)((hud->pulse_tick * 3u) % (unsigned)bar_w);
                box(c, wave_x, top + 2, 3, 3, (uint8_t)warn_ink);
            }
        }
    }
    /* Stacked Overshield layers matching Halo CE hud_unit.c:
       Layer 1 (1..100%): bright green (overcharge_color); Layer 2 (>100%): bright gold (warning_color). */
    if (hud->overshield) {
        unsigned first = hud->overshield > 100 ? 100 : hud->overshield;
        unsigned os1 = hud->overcharge_color ? hud->overcharge_color : INK;
        int over = hud->overshield > 100;
        hud_meter_draw(u, HUD_SHIELD, sx, sy, over ? warn_ink : os1,
                       game_ui_hud_pct(over ? (unsigned)(hud->overshield - 100u) : first, 15u), over ? (int)os1 : -1);
        /* Animated Overshield UI shimmer glint sweeping across active Overshield bar. */
        int os_w = (int)((first * 44u) / 100u);
        if (os_w >= 4) {
            int gx = shield_x + 3 + (int)((hud->pulse_tick * 2u) % (unsigned)os_w);
            box(c, gx, top + 2, 3, 2, (uint8_t)((hud->pulse_tick & 2u) ? warn_ink : INK));
        }
    }
    hud_meter_draw(u, HUD_HEALTH, shield_x + 3, top + 12, health_color,
                   game_ui_hud_pct(hud->health, 15u), DIM_INK);
    int tracker_y = c->height - 38;
    if (assets->tracker) motion_tracker(c, assets, left, tracker_y, hud->tracker_phase);
    else {
        hud_mask(u, HUD_TRACKER, left, tracker_y, GAME_UI_HUD_BACK);
        hud_mask(u, HUD_TRACKER_CENTER, left, tracker_y, DIM_INK);
    }
    if (hud->contact_count) {
        const uint8_t *blip = assets->data + IMAGE_TABLE + HUD_BLIP * IMAGE_BYTES;
        int blip_x = left + TRACKER_SIZE / 2 - (int)u16(blip) / 2;
        int blip_y = tracker_y + TRACKER_SIZE / 2 - (int)u16(blip + 2) / 2;
        unsigned enemy_ink = hud->enemy_color ? hud->enemy_color : hud->low_color;
        for (unsigned i = 0; i < hud->contact_count && i < GAME_UI_ACTORS - 1; ++i) {
            const GameUiContact *contact = &hud->contacts[i];
            unsigned blip_ink = contact->friendly ? warn_ink : (contact->intensity > 2 ? enemy_ink : DIM_INK);
            hud_mask(u, HUD_BLIP, blip_x + contact->x, blip_y + contact->y, blip_ink);
        }
    }
}

HUD_COLD static void game_ui_hud_master_parts(const UiCtx *u, const GameUiHud *hud)
{
    enum { INK = GAME_UI_HUD_INK, DIM_INK = GAME_UI_HUD_DIM };
    int left = 9, top = 7;
    if (hud->weapon_context == GAME_UI_WEAPON_HANDHELD && hud->weapon < WEAPON_IMAGES) {
        unsigned meter = HUD_AMMO_METER + hud->weapon;
        hud_mask(u, HUD_WEAPON_ICON + hud->weapon, left, top, INK);
        number(u, left + 31, top + 8, hud->charge_weapon ? hud->ammo_fill : hud->reserve, INK);
        if (hud->charge_weapon) label(u, left + 52, top + 8, "%", INK);
        unsigned fill = hud->charge_weapon ? hud->heat : hud->ammo_fill;
        unsigned color = hud->overheated ? ((hud->pulse_tick & 4u) ? hud->warning_color : hud->low_color)
                         : (hud->charge_weapon && hud->heat >= 80) ? hud->low_color
                         : (hud->charge_weapon && hud->heat >= 50) ? hud->warning_color : INK;
        hud_meter_draw(u, meter, left + 1, top + 13, color, game_ui_hud_pct(fill, 15u), DIM_INK);
        if (hud->overheated) {
            label(u, left + 44, top + 20, "OVERHEAT",
                  (hud->pulse_tick & 4u) ? hud->warning_color : hud->low_color);
        } else {
            unsigned m2_val = hud->charge ? hud->charge
                              : (hud->heat_weapon && !hud->charge_weapon ? hud->heat : 0u);
            if (m2_val) {
                unsigned m2_col = hud->charge ? hud->overcharge_color
                                  : (hud->heat >= 80 ? hud->low_color : hud->warning_color);
                hud_meter_draw(u, meter, left + 1, top + 22, m2_col, game_ui_hud_pct(m2_val, 15u), DIM_INK);
                if (hud->charge == 100) label(u, left + 44, top + 28, "CHARGED", hud->overcharge_color);
            }
        }
        if (hud->pistol_mode) label(u, left + 44, top + 20, hud->pistol_mode == 1 ? "AUTO" : "SEMI", INK);
    }
    if (hud->weapon_context == GAME_UI_WEAPON_HANDHELD) {
        hud_mask(u, hud->grenade ? HUD_PLASMA_GRENADE : HUD_GRENADE, left + 69, top + 2, INK);
        number(u, left + 80, top + 8, hud->grenades, INK);
        if (hud->other_grenades || u->c->height >= 160) {
            hud_mask(u, hud->grenade ? HUD_GRENADE : HUD_PLASMA_GRENADE, left + 94, top + 2, DIM_INK);
            number(u, left + 105, top + 8, hud->other_grenades, DIM_INK);
        }
    }
}

HUD_COLD static void game_ui_hud_center_parts(const UiCtx *u, const GameUiHud *hud)
{
    const GameUiCanvas *c = u->c;
    const GameUiAssets *assets = u->a;
    if (hud->dead) {
        game_ui_cold_hud_status(u, hud);
        return;
    }
    unsigned r_ink = hud_reticle_ink(hud);
    int mounted = hud->weapon_context == GAME_UI_WEAPON_MOUNTED && assets->images == HUD_MOUNT_IMAGES &&
                  hud->mount_kind < MOUNT_IMAGES;
    int handheld = !mounted && hud->weapon_context == GAME_UI_WEAPON_HANDHELD && hud->weapon < WEAPON_IMAGES;
    if (mounted || handheld) {
        unsigned id = mounted ? (HUD_MOUNT_RETICLE + hud->mount_kind)
                              : (assets->images == BASE_IMAGES ? RETICLE : BASE_IMAGES + hud->weapon);
        const uint8_t *item = assets->data + IMAGE_TABLE + id * IMAGE_BYTES;
        int rx = ((int)c->width - (int)u16(item)) / 2;
        int ry = ((int)c->height - (int)u16(item + 2)) / 2;
        if (mounted) hud_mask(u, id, rx, ry, r_ink);
        else image(u, id, rx, ry, r_ink);
    }
    if (hud->has_flag || hud->koth_state == GAME_UI_KOTH_CONTESTED ||
        hud->koth_state == GAME_UI_KOTH_CONTROLLED || hud->zoom_level || hud->teleport_blocked)
        game_ui_cold_hud_status(u, hud);
    if (hud->damage_dir_mask) game_ui_cold_damage_chevrons(c, hud);
    if (hud->hit_confirm_ticks && hud->hit_confirm_kind) game_ui_cold_hitmarker(c, hud);
}

HUD_COLD void game_ui_draw_hud_split(const GameUi *ui, const GameUiAssets *assets,
                                     const GameUiCanvas *canvas, GameUiViewport view,
                                     const GameUiHud *hud, unsigned pass);

HUD_COLD void game_ui_draw_hud_split(const GameUi *ui, const GameUiAssets *assets,
                                     const GameUiCanvas *canvas, GameUiViewport view,
                                     const GameUiHud *hud, unsigned pass)
{
    if (!ui || !assets || !assets->data || !hud || hud->port >= GAME_UI_PORTS || !game_ui_valid_canvas(canvas) ||
        view.x > canvas->width || view.width > canvas->width - view.x ||
        view.y > canvas->height || view.height > canvas->height - view.y || !view.width || !view.height) return;
    GameUiCanvas c = *canvas;
    c.pixels += view.y * c.stride + view.x;
    c.width = view.width;
    c.height = view.height;
    UiCtx u = {&c, assets};
    if (pass == 0u) {
        if (!hud->dead) {
            if (hud->zoom_level && hud->weapon_context == GAME_UI_WEAPON_HANDHELD && hud->weapon < WEAPON_IMAGES)
                game_ui_cold_scope(&c, hud);
            if (hud->screen_flash_ticks && hud->screen_flash_kind != GAME_UI_FLASH_NONE)
                game_ui_cold_screen_flash(&c, hud);
            if (assets->waypoints && hud->waypoint.art && hud->waypoint.art <= GAME_UI_WAYPOINT_FRAMES)
                game_ui_cold_waypoint(&u, &hud->waypoint);
        }
    } else if (pass == 1u) {
        if (assets->images >= HUD_IMAGES) game_ui_hud_slave_parts(&u, hud);
    } else if (pass == 2u) {
        if (assets->images >= HUD_IMAGES) game_ui_hud_master_parts(&u, hud);
#ifndef __sh__
        else game_ui_cold_legacy_hud(&u, hud);
#endif
        game_ui_hud_center_parts(&u, hud);
    } else {
        if (ui->radial_mask[hud->port]) game_ui_cold_radial(ui, &u, hud);
        progress(&c);
    }
}

void game_ui_draw_hud(const GameUi *ui, const GameUiAssets *assets,
                      const GameUiCanvas *canvas, GameUiViewport view, const GameUiHud *hud)
{
    for (unsigned pass = 0; pass < 4u; ++pass)
        game_ui_draw_hud_split(ui, assets, canvas, view, hud, pass);
}
