#ifndef GAME_CONTROLS_H
#define GAME_CONTROLS_H

#include "game_ui.h"
#include "input.h"
#include "match.h"

typedef struct {
    uint8_t start_ticks[2];
    uint8_t armed;
} GameControls;

/* One call per match tick. Returns the physical port asking to pause, or -1. */
int game_controls_step(GameControls *controls, GameUi *ui, const PadPort pads[2],
                       MatchCommand commands[MATCH_ACTORS]);

#endif
