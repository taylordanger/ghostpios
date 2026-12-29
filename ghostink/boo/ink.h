/* What a Game Boy's picture looks like when it's drawn by hand and not lit up. See ink.c. */
#ifndef GHOSTINK_INK_H
#define GHOSTINK_INK_H

#include "gb.h"

#define PAGE_W 200                           /* the biggest page, in the game's dots */
#define PAGE_H 150
#define UNSEEN 255

enum { CAM_FOLLOW, CAM_STEPS, CAM_PAGES };
enum { TONE_FOUR, TONE_BOLD, TONE_PURE };

typedef struct {
    uint8_t y, x, tile, attr, age;
} Seen;

typedef struct {
    /* what's wanted */
    uint8_t camera, tone;
    int pw, ph;                              /* the page, in the game's dots: 160 by 144, up to PAGE_W by PAGE_H */

    /* the scenery */
    uint8_t page[PAGE_H][PAGE_W];            /* shades, or UNSEEN */
    int32_t wx, wy;                          /* where the screen's corner is in the world */
    int32_t px, py;                          /* and the page's */
    uint8_t main_x, main_y, started, lost, went_x, went_y;
    uint8_t wide, covered;                   /* there's scenery past the edges of the screen; there's hardly any to be seen on it */
    uint8_t fixed[GB_H], fix_x[GB_H], fix_y[GB_H];           /* lines that don't move with the world, and what they were scrolled to */
    int32_t roamed;                          /* how far it's moved sideways since this scene began */
    int still_x, still_y;                    /* and how many pictures since it last did, either way */
    int moved;                               /* how far it went this time */

    /* who's moving the camera */
    uint8_t yours, ever;                     /* you are, you've walked somewhere; and it's been switched on */
    int idle, steered, wandered;             /* pictures since the arrows were held, and how far the world's gone with and without */

    /* the picture on show */
    uint8_t pix[GB_H][GB_W];
    Seen seen[40];
    int seen_n;
    uint32_t pal, shown_pal;
    int steady, held, strong;

    uint32_t scenes, turns, holds;           /* for the curious */
} Ink;

void ink_start(Ink *k);
/* After every picture the game finishes. */
void ink_look(Ink *k, GB *g);
/* The page as it should be now: shades, `pw` by `ph`, a byte each, into rows of PAGE_W. UNSEEN where there's nothing yet. */
void ink_page(Ink *k, GB *g, uint8_t out[PAGE_H][PAGE_W]);
/* The same in black and white dots, `scale` to one of the game's, a bit each, 1 for black. */
void ink_dots(Ink *k, GB *g, int scale, uint8_t *out, int stride);

#endif
