/*
 * A Game Boy, from scratch, for GhostPiOS.
 *
 * gb.c   the processor, the memory, the timers, the cartridge
 * ppu.c  the picture
 * apu.c  the sound
 *
 * These three know nothing about files, windows, clocks on the wall or
 * e-paper. They want no library, ask for no memory and keep everything in one
 * struct of about 330K, two thirds of which only the colour machine and the
 * biggest cartridges use. What makes the picture fit for ink is in ink.c, and
 * main.c is the part that talks to GhostPiOS.
 *
 * Written from the hardware notes at https://gbdev.io/pandocs and checked
 * against the community's test cartridges (tests/test_boo.py).
 */
#ifndef GHOSTINK_GB_H
#define GHOSTINK_GB_H

#include <stddef.h>
#include <stdint.h>

#define GB_W 160
#define GB_H 144
#define GB_CLOCK 4194304                     /* dots a second */
#define GB_FRAME 70224                       /* dots a picture: 59.7 of them a second */

enum { GB_RIGHT = 1, GB_LEFT = 2, GB_UP = 4, GB_DOWN = 8, GB_A = 16, GB_B = 32, GB_SELECT = 64, GB_START = 128 };

/* A dot of the picture is a byte: the shade behind, the shade of whatever's in
 * front of it, whether there is anything in front, and whether what's behind is
 * the window (a panel laid over the scenery) and not the scenery. */
#define PIX_BG(p) ((p) & 3)
#define PIX_OBJ(p) ((p) >> 2 & 3)
#define PIX_HAS_OBJ 0x10
#define PIX_WINDOW 0x20
#define PIX(p) ((p) & PIX_HAS_OBJ ? PIX_OBJ(p) : PIX_BG(p))

enum { TO_READ = 1, TO_WRITE = 2 };

enum { CART_PLAIN, CART_MBC1, CART_MBC1M, CART_MBC2, CART_MBC3, CART_MBC5, CART_HUC1, CART_UNKNOWN };

typedef struct {                             /* how a line was scrolled as it was drawn */
    uint8_t scx, scy, lcdc, wx;
} GBLine;

typedef struct {                             /* one of the four voices */
    uint8_t on, dac, len_on, duty, pos, vol, env_t, env_up, env_n, vol0;
    uint16_t len, freq;
    int32_t t;
} GBVoice;

typedef struct GB {
    /* the processor. Little-endian only, which is everything this will meet */
    union {
        struct { uint8_t f, a, c, b, e, d, l, h; };
        struct { uint16_t af, bc, de, hl; };
        uint8_t r[8];
    };
    uint16_t sp, pc;
    uint8_t ime, ei, halted, halt_bug, stuck;
    uint8_t cgb, dbl, key1;                  /* a colour machine, running at double speed, thinking about it */

    /* memory */
    uint8_t vram[0x4000], wram[0x8000], oam[0xA0], hram[0x7F];
    uint8_t vbk, svbk;
    uint8_t ie, ifl;
    uint8_t p1, keys;

    /* clocks */
    uint16_t div;
    uint8_t tima, tma, tac, tima_state, late;
    uint8_t sb, sc, sbits;
    uint16_t sclk;
    uint8_t dma, dma_wait, dma_on, dma_i, dma_next;
    uint16_t dma_src;
    uint64_t dots;                           /* since switching on */

    /* the picture */
    uint8_t lcdc, stat, scy, scx, ly, lyc, bgp, obp0, obp1, wy, wx;
    uint8_t mode, int_mode, step, line, first, lyc_line, stat_line, wy_hit, wline, in_win, lx, win_from;
    uint8_t vram_shut, oam_shut;             /* TO_READ, TO_WRITE */
    int16_t cmp;                             /* the line number the chip is comparing with, or -1 */
    int32_t wait, draw_len;
    uint8_t objs[40], obj_n, obj_seen;       /* what's standing on this line */
    uint8_t oline[GB_W], oattr[GB_W];
    uint8_t bcps, ocps, bgpal[64], objpal[64], opri;
    uint8_t shade[128];                      /* colour machine: which of the four shades each palette entry is, scenery first */
    uint8_t pal_dirty;
    uint16_t hdma_src, hdma_dst;
    uint8_t hdma_len, hdma_on;
    uint8_t ff72, ff73, ff74, ff75;

    /* the sound */
    GBVoice v[4];
    uint8_t snd_on, seq, nr50, nr51, nr10, sweep_t, sweep_on, sweep_neg, wave_vol, wave_buf, nr43, wave_fresh;
    uint8_t regs[0x17], wave[16];
    uint16_t sweep_f, lfsr;
    int32_t snd_dots;

    /* the cartridge */
    uint8_t cart, cart_ram_on, cart_mode, cart_hi, cart_battery, cart_rtc, cart_dirty;
    uint16_t cart_lo;
    uint32_t ram_size;
    uint8_t rtc[5], rtc_was[5], rtc_sel, rtc_latch;
    uint32_t rtc_dots;
    uint8_t ram[0x20000];

    /* ---- from here on it's either the outside world or can be worked out again: not part of a save ---- */
    char state_ends_here;
    const uint8_t *rom;
    uint32_t rom_size, rom0, romx, ram_at;
    uint8_t crowd;                           /* draw more than ten things on a line, which a real one can't */
    uint8_t work[GB_H][GB_W], pix[GB_H][GB_W];               /* the picture being drawn, and the last whole one */
    uint16_t cwork[GB_H][GB_W], cpix[GB_H][GB_W];            /* the same in colour, on the colour machine */
    GBLine lwork[GB_H], lines[GB_H];
    uint8_t oam_shown[0xA0];                 /* the things that were in that picture */
    uint32_t pictures;                       /* how many whole ones there have been */
    uint8_t dark;                            /* the screen's switched off */

    int32_t snd_rate, snd_acc, snd_l, snd_r, snd_w;          /* sample making, if snd_rate isn't 0 */
    float cap_l, cap_r;
    int16_t snd[4096];                       /* left, right, left, right */
    uint32_t snd_n;

    uint8_t (*link)(void *who, uint8_t out);                 /* whatever's on the end of the cable, or nothing */
    void *who;
    uint8_t broke;                           /* a test cartridge has hit its breakpoint (ld b, b) */
} GB;

/* Put a cartridge in and switch on. `rom` has to stay where it is. False if it isn't a cartridge. */
int gb_start(GB *g, const uint8_t *rom, uint32_t size, int force_mono);
/* Run for one picture's worth of time. `keys` are the ones being held. True if there's a new whole picture. */
int gb_frame(GB *g, uint8_t keys);
void gb_title(const uint8_t *rom, char out[17]);
/* The clock on some cartridges ran while you were away. */
void gb_clock_skip(GB *g, uint32_t seconds);
/* After loading a save: work out again what isn't in one. */
void gb_rewire(GB *g);

/* between the parts */
void ppu_run(GB *g);
void ppu_power(GB *g);
void ppu_stat(GB *g);
void ppu_sync(GB *g);
void ppu_shades(GB *g);
void apu_run(GB *g);
void apu_tick(GB *g);
uint8_t apu_rd(GB *g, uint8_t reg);
void apu_wr(GB *g, uint8_t reg, uint8_t v);
void gb_hblank(GB *g);

#endif
