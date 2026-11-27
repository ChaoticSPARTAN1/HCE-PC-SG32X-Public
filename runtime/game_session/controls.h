#ifndef GAME_CONTROLS_H
#define GAME_CONTROLS_H

#include "game_ui.h"
#include "input.h"
#include "match.h"

typedef struct {
    uint8_t start_ticks[2];
    uint8_t armed;
    uint8_t suppress_a;
    uint8_t turn_hold_ticks[2];
    uint8_t turn_pitch_only;
} GameControls;

/* One call per match tick. Returns the physical port asking to pause, or -1. */
int game_controls_step(GameControls *controls, GameUi *ui, const PadPort pads[2],
                       MatchCommand commands[MATCH_ACTORS]);

/* Computes ramped angular rate (turn32/s) with zoom scaling and enemy reticle friction. */
uint32_t game_controls_angular_rate(const GameControls *controls, unsigned port,
                                    uint8_t zoom_level, uint8_t reticle_enemy,
                                    uint32_t base_turn32);

#endif
