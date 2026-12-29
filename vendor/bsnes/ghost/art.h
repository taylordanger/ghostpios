/* What a Super Nintendo's picture looks like when it's drawn by hand and not lit up. See art.c. */
#ifndef GHOST_ART_H
#define GHOST_ART_H

#include <stdint.h>

#define ART_W 256                            /* what the console shows */
#define ART_H 224
#define ART_PW 480                           /* the biggest page, in the game's dots */
#define ART_PH 300
#define ART_DW 1304                          /* and in ink's */
#define ART_DH 984

enum { ART_FOLLOW, ART_STEPS, ART_PAGES };   /* the camera */
enum { ART_DOTS, ART_COMIC, ART_WOODCUT };   /* the shades */
enum { ART_SPRITE = 4, ART_NOBODY = 5 };     /* who a dot belongs to: 0 to 3 are the chip's four layers of scenery */

typedef struct {
    uint16_t colour;                         /* red in the bottom five bits, then green, then blue */
    uint8_t whose, depth;                    /* and how near the front the chip had it. Only means anything next to its neighbours */
} ArtDot;

/* One picture's worth of how things were arranged, which is cheap to come by, so the artist gets every one */
typedef struct {
    struct {
        uint8_t on, bright;                  /* lit at all, and how brightly, 0 to 15 */
        uint8_t layers;                      /* a bit for each that's there and slides. The one that spins doesn't */
        uint8_t blur;                        /* deliberately blocky */
        uint16_t h[4], v[4];                 /* how far each has slid */
    } line[ART_H];
    uint16_t wide[4], tall[4];               /* the size of each layer's sheet, a power of two. It repeats */
    uint8_t notes;                           /* a bit for each that's only got four colours when the rest have more. That'll be the writing */
    uint8_t steer;                           /* somebody's holding the arrows */
    struct { int16_t x, y; uint16_t what; } thing[128];      /* who's about. Off the bottom means nobody */
} ArtFrame;

typedef struct Art Art;

Art *art_new(int dots_wide, int dots_tall, int zoom_up, int zoom_down);      /* so many dots of ink to so many of the game's */
void art_set(Art *k, int camera, int shades);
void art_start(Art *k);                      /* a clean sheet */
void art_track(Art *k, const ArtFrame *f);   /* after every picture */
/* A picture to draw: the scenery on its own, and the whole thing. False if it isn't one worth drawing (it's on its way to being). */
int art_look(Art *k, const ArtDot under[ART_H][ART_W], const ArtDot over[ART_H][ART_W]);
void art_ink(Art *k, uint8_t *out, int stride);              /* the page as it should be now: bits, 1 for black */
void art_shades(Art *k, uint8_t out[ART_H][ART_W]);          /* the screen itself in four shades, 0 for white */

typedef struct {
    uint32_t scenes, turns, holds;
    int quiet;                               /* pictures since anything changed */
    int wide;                                /* there's more of the world on the page than on the screen */
    int world, x, y, page_x, page_y;         /* which layer it takes for the world, and where the screen and the page are in it */
    char kinds[4][5];                        /* what it makes of each, a quarter of the screen at a time: world, still, far or alone */
    int watching;                            /* the game's moving the camera itself, so it's followed, whatever the camera's set to */
} ArtNews;
void art_news(const Art *k, ArtNews *n);

#endif
