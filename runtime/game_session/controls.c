#include "controls.h"

static int8_t axis(uint16_t held, uint16_t positive, uint16_t negative)
{
    return (int8_t)((!!(held & positive)) - (!!(held & negative)));
}

static uint16_t radial_action(unsigned choice)
{
    switch (choice) {
    case GAME_UI_GRENADE_SWAP: return MATCH_GRENADE_SWAP;
    case GAME_UI_RELOAD: return MATCH_RELOAD;
    case GAME_UI_SWAP: return MATCH_SWAP;
    case GAME_UI_MELEE: return MATCH_MELEE;
    case GAME_UI_GRENADE: return MATCH_GRENADE;
    case GAME_UI_NEXT_WEAPON: return MATCH_NEXT_WEAPON;
    case GAME_UI_ZOOM: return MATCH_ZOOM;
    case GAME_UI_CROUCH: return MATCH_CROUCH;
    default: return 0;
    }
}

int game_controls_step(GameControls *controls, GameUi *ui, const PadPort pads[2],
                       MatchCommand commands[MATCH_ACTORS])
{
    enum { PAUSE_HOLD_TICKS = 18 };
    for (unsigned i = 0; i < MATCH_ACTORS; ++i) commands[i] = (MatchCommand){0};
    for (unsigned port = 0; port < 2; ++port) {
        unsigned bit = 1u << port;
        const PadPort *pad = &pads[port];
        MatchCommand *command = &commands[port];
        if (!(ui->setup.humans & bit)) continue;
        if (!pad->detected) {
            controls->armed &= (uint8_t)~bit;
            controls->suppress_a &= (uint8_t)~bit;
            controls->start_ticks[port] = 0;
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
            game_ui_radial_close(ui, port, 0);
            return (int)port;
        }
        if (!(controls->armed & bit)) {
            if (!pad->held) controls->armed |= (uint8_t)bit;
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
            continue;
        }
        if (pad->held & PAD_START) {
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
            if (++controls->start_ticks[port] == PAUSE_HOLD_TICKS) {
                game_ui_radial_close(ui, port, 0);
                return (int)port;
            }
            continue;
        }
        bool radial_toggle = controls->start_ticks[port] || (pad->pressed & PAD_START) ||
                             (pad->effective == 6 && (pad->pressed & PAD_MODE));
        controls->start_ticks[port] = 0;
        if (radial_toggle) {
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
            if (ui->radial_mask[port]) command->pressed = radial_action(game_ui_radial_close(ui, port, 1));
            else game_ui_radial_open(ui, port, pad->effective == 6 ?
                 (GAME_UI_GRENADE | GAME_UI_GRENADE_SWAP | GAME_UI_ZOOM | GAME_UI_CROUCH) :
                 (GAME_UI_GRENADE_SWAP | GAME_UI_RELOAD | GAME_UI_SWAP | GAME_UI_MELEE |
                  GAME_UI_GRENADE | GAME_UI_ZOOM | GAME_UI_CROUCH));
            continue;
        }
        if (ui->radial_mask[port]) {
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
            game_ui_radial_select(ui, port, pad->held);
            if (pad->pressed & PAD_A) {
                command->pressed = radial_action(game_ui_radial_close(ui, port, 1));
                controls->suppress_a |= (uint8_t)bit;
            }
            else if (pad->pressed & PAD_B) game_ui_radial_close(ui, port, 0);
            continue;
        }
        if (pad->held & PAD_C) {
            command->move.strafe = axis(pad->held, PAD_RIGHT, PAD_LEFT);
            command->move.pitch = axis(pad->held, PAD_UP, PAD_DOWN);
        } else {
            command->move.forward = axis(pad->held, PAD_UP, PAD_DOWN);
            command->move.yaw = axis(pad->held, PAD_RIGHT, PAD_LEFT);
        }
        if (command->move.yaw || command->move.pitch) {
            if (controls->turn_hold_ticks[port] < 16u) controls->turn_hold_ticks[port]++;
            if (!command->move.yaw && command->move.pitch) controls->turn_pitch_only |= (uint8_t)bit;
            else controls->turn_pitch_only &= (uint8_t)~bit;
        } else {
            controls->turn_hold_ticks[port] = 0;
            controls->turn_pitch_only &= (uint8_t)~bit;
        }
        if ((controls->suppress_a & bit) && !(pad->held & PAD_A))
            controls->suppress_a &= (uint8_t)~bit;
        if (!(controls->suppress_a & bit)) {
            if (pad->held & PAD_A) command->held |= MATCH_FIRE;
            if (pad->pressed & PAD_A) command->pressed |= MATCH_FIRE;
            if (pad->held & PAD_C) {
                if (pad->held & PAD_A) command->held |= MATCH_SECONDARY;
                if (pad->pressed & PAD_A) command->pressed |= MATCH_SECONDARY;
            }
        }
        if ((pad->held & PAD_B) && !(pad->held & PAD_C)) command->held |= MATCH_JUMP;
        if (pad->pressed & PAD_B)
            command->pressed |= (pad->held & PAD_C) ? MATCH_GRENADE_SWAP :
                                (MATCH_PICKUP | MATCH_VEHICLE | MATCH_JUMP);
        if (pad->effective == 6) {
            bool mod = (pad->held & PAD_C) != 0;
            if (mod && (pad->held & PAD_Y)) command->held |= MATCH_CROUCH;
            if (pad->pressed & PAD_X) command->pressed |= mod ? MATCH_ZOOM : MATCH_RELOAD;
            if (pad->pressed & PAD_Y) command->pressed |= mod ? MATCH_CROUCH : MATCH_SWAP;
            if (pad->pressed & PAD_Z) command->pressed |= mod ? MATCH_GRENADE : MATCH_MELEE;
        }
    }
    return -1;
}

uint32_t game_controls_angular_rate(const GameControls *controls, unsigned port,
                                    uint8_t zoom_level, uint8_t reticle_enemy,
                                    uint32_t base_turn32)
{
    if (!base_turn32) return 0;
    unsigned hold = (controls && port < 2u) ? controls->turn_hold_ticks[port] : 0u;
    unsigned pitch_only = (controls && port < 2u) ? ((controls->turn_pitch_only >> port) & 1u) : 0u;
    unsigned num = hold <= 3u ? 11u : (hold >= 12u ? 29u : 11u + (hold - 3u) * 2u);
    if (pitch_only && num > 17u) num = 17u;
    uint32_t q = base_turn32 / 9u;
    uint32_t rem = base_turn32 - q * 9u;
    uint64_t scaled = (uint64_t)q * num + (rem * num) / 9u;
    uint32_t rate = scaled > UINT32_MAX ? UINT32_MAX : (uint32_t)scaled;
    if (zoom_level == 1u) rate >>= 1;
    else if (zoom_level >= 2u) rate /= 6u;
    if (reticle_enemy) rate >>= 1;
    return rate >= 2u ? rate : 2u;
}
