#include "controls.h"

static int8_t axis(uint16_t held, uint16_t positive, uint16_t negative)
{
    return (int8_t)((!!(held & positive)) - (!!(held & negative)));
}

static uint16_t radial_action(unsigned choice)
{
    switch (choice) {
    case GAME_UI_RELOAD: return MATCH_RELOAD;
    case GAME_UI_SWAP: return MATCH_SWAP;
    case GAME_UI_MELEE: return MATCH_MELEE;
    case GAME_UI_GRENADE: return MATCH_GRENADE;
    case GAME_UI_NEXT_WEAPON: return MATCH_NEXT_WEAPON;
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
            controls->start_ticks[port] = 0;
            game_ui_radial_close(ui, port, 0);
            return (int)port;
        }
        if (!(controls->armed & bit)) {
            if (!pad->held) controls->armed |= (uint8_t)bit;
            continue;
        }
        if (pad->held & PAD_START) {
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
            if (ui->radial_mask[port]) command->pressed = radial_action(game_ui_radial_close(ui, port, 1));
            else game_ui_radial_open(ui, port, pad->effective == 6 ? GAME_UI_GRENADE :
                 GAME_UI_RELOAD | GAME_UI_SWAP | GAME_UI_MELEE | GAME_UI_GRENADE);
            continue;
        }
        if (ui->radial_mask[port]) {
            game_ui_radial_select(ui, port, pad->held);
            if (pad->pressed & PAD_A) {
                command->pressed = radial_action(game_ui_radial_close(ui, port, 1));
                controls->armed &= (uint8_t)~bit;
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
        if (pad->held & PAD_A) command->held |= MATCH_FIRE;
        if (pad->pressed & PAD_A) command->pressed |= MATCH_FIRE;
        if (pad->held & PAD_C) {
            if (pad->held & PAD_A) command->held |= MATCH_SECONDARY;
            if (pad->pressed & PAD_A) command->pressed |= MATCH_FIRE_MODE | MATCH_SECONDARY;
        }
        if (pad->pressed & PAD_B)
            command->pressed |= (pad->held & PAD_C) ? MATCH_GRENADE_SWAP : MATCH_PICKUP | MATCH_VEHICLE;
        if (pad->effective == 6) {
            if (pad->pressed & PAD_X) command->pressed |= MATCH_RELOAD;
            if (pad->pressed & PAD_Y) command->pressed |= MATCH_SWAP;
            if (pad->pressed & PAD_Z) command->pressed |= MATCH_MELEE;
        }
    }
    return -1;
}
