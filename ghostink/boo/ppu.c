/*
 * The picture. See gb.h.
 *
 * A line takes 456 dots: a look round for what's standing on it (80), drawing
 * it (169 or more), and a breather. `phase` is called at each corner and says
 * how long until the next. A line is drawn all at once when it's done, or a
 * piece at a time if the game changes something halfway along it (`ppu_sync`).
 *
 * The corners aren't sharp. Memory shuts for reading a moment before it shuts
 * for writing, and the interrupt for "finished" goes out a moment before the
 * chip says so if you ask. Games lean on all of that without knowing it.
 */
#include "gb.h"

#include <string.h>

enum { LINE, LOOK, NEARLY, DRAW, DONE, BREATHER, REST, REST_4, REST_LINE, REST_LINE_4, LAST, LAST_4, LAST_8, LAST_12 };

#define NO_MODE 255

void ppu_stat(GB *g)                         /* one wire for four reasons to interrupt: it only counts when the wire goes up */
{
    int on;

    if (!(g->lcdc & 0x80))
        return;
    if (g->cmp >= 0)
        g->lyc_line = g->cmp == g->lyc;
    g->stat = (g->stat & ~4) | (g->cmp == g->lyc ? 4 : 0);
    on = (g->lyc_line && g->stat & 0x40) || (g->int_mode == 0 && g->stat & 8) || (g->int_mode == 1 && g->stat & 16) ||
         (g->int_mode == 2 && g->stat & 32);
    if (on && !g->stat_line)
        g->ifl |= 2;
    g->stat_line = on;
}

/* ------------------------------------------------------------------ things in front */

static void look_round(GB *g)                /* the first ten things that touch this line, or all of them for `crowd` */
{
    int i, tall = g->lcdc & 4 ? 16 : 8, y = g->line + 16;

    g->obj_n = g->obj_seen = 0;
    for (i = 0; i < 40; i++) {
        uint8_t oy = g->oam[i * 4];
        if (y < oy || y >= oy + tall)
            continue;
        if (g->obj_seen < 10)
            g->obj_seen++;
        else if (!g->crowd)
            break;
        g->objs[g->obj_n++] = i;
    }
}

static int before(GB *g, int a, int b)       /* does `a` stand in front of `b`? */
{
    uint8_t ax = g->oam[a * 4 + 1], bx = g->oam[b * 4 + 1];

    if ((!g->cgb || g->opri) && ax != bx)
        return ax < bx;
    return a < b;
}

static void line_up(GB *g)                   /* draw them into a line of their own, nearest last */
{
    int i, j, x, tall = g->lcdc & 4 ? 16 : 8;
    uint8_t order[40];

    memset(g->oline, 0, sizeof g->oline);
    for (i = 0; i < g->obj_n; i++) {
        for (j = i; j && before(g, order[j - 1], g->objs[i]); j--)
            order[j] = order[j - 1];
        order[j] = g->objs[i];
    }
    for (i = 0; i < g->obj_n; i++) {
        const uint8_t *o = g->oam + order[i] * 4;
        int row = g->line + 16 - o[0], tile = o[2];
        const uint8_t *t;

        if (row < 0 || row >= tall)
            continue;
        if (o[3] & 0x40)
            row = tall - 1 - row;
        if (tall == 16)
            tile = (tile & 0xFE) | row >> 3, row &= 7;
        t = g->vram + tile * 16 + row * 2 + (g->cgb && o[3] & 8 ? 0x2000 : 0);
        for (j = 0; j < 8; j++) {
            int bit = o[3] & 0x20 ? j : 7 - j, c = (t[0] >> bit & 1) | (t[1] >> bit & 1) << 1;
            x = o[1] - 8 + j;
            if (c && x >= 0 && x < GB_W)
                g->oline[x] = c, g->oattr[x] = o[3];
        }
    }
}

static int dawdle(GB *g)                     /* how much longer than usual this line takes to draw */
{
    int i, extra = g->scx & 7, last = -1, x;
    uint8_t done[40] = {0};

    if (g->lcdc & 0x20 && g->wy_hit && g->wx < 167)
        extra += 6;
    if (!(g->lcdc & 2))
        return extra;
    for (x = 0; x < 168; x++)
        for (i = 0; i < g->obj_n && i < g->obj_seen; i++) {
            const uint8_t *o = g->oam + g->objs[i] * 4;
            int at, tile, left;

            if (o[1] != x || done[i])
                continue;
            done[i] = 1;
            if (!x) {
                extra += last == -2 ? 6 : 11;
                last = -2;
                continue;
            }
            at = x - 8 + (g->scx & 7) + 8;   /* from the left edge of the first tile fetched */
            tile = at >> 3, left = 7 - (at & 7) - 2;
            if (tile != last && left > 0)
                extra += left;
            last = tile;
            extra += 6;
        }
    return extra;
}

/* ------------------------------------------------------------------ dots */

void ppu_shades(GB *g)                       /* fifteen bits of colour, seen by something that has four shades */
{
    int i;

    for (i = 0; i < 64; i++) {
        const uint8_t *p = (i < 32 ? g->bgpal : g->objpal) + (i & 31) * 2;
        int c = p[0] | p[1] << 8, light = (c & 31) * 10 + (c >> 5 & 31) * 19 + (c >> 10 & 31) * 3;       /* 0 to 992 */
        g->shade[(i & 31) + (i < 32 ? 0 : 64)] = light > 780 ? 0 : light > 480 ? 1 : light > 200 ? 2 : 3;
    }
    g->pal_dirty = 0;
}

static void draw_to(GB *g, int end)
{
    uint8_t *out = g->work[g->line], lo = 0, hi = 0, attr = 0;
    uint16_t *col = g->cwork[g->line];
    int x, was = -1;

    if (end > GB_W)
        end = GB_W;
    if (g->cgb && g->pal_dirty)
        ppu_shades(g);
    for (x = g->lx; x < end; x++) {
        int tx, ty, key, i = 0, o = g->lcdc & 2 ? g->oline[x] : 0, oa = g->oattr[x], front = 0, px;

        if (!g->in_win && g->lcdc & 0x20 && g->wy_hit && x + 7 >= g->wx && g->wx < 167)
            g->in_win = 1, g->win_from = x;
        if (g->in_win && g->lcdc & 0x20) {
            tx = x - g->win_from + (g->wx < 7 ? 7 - g->wx : 0);
            ty = g->wline;
        } else {
            tx = (x + g->scx) & 255;
            ty = (g->line + g->scy) & 255;
        }
        key = (tx >> 3) | (g->in_win ? 64 : 0);
        if (key != was) {
            int map = (g->lcdc & (g->in_win && g->lcdc & 0x20 ? 0x40 : 8) ? 0x1C00 : 0x1800) + (ty >> 3) * 32 + (tx >> 3 & 31);
            int tile = g->vram[map], row = ty & 7, at;
            attr = g->cgb ? g->vram[map + 0x2000] : 0;
            if (attr & 0x40)
                row = 7 - row;
            at = (g->lcdc & 0x10 ? tile * 16 : 0x1000 + (int8_t)tile * 16) + row * 2 + (attr & 8 ? 0x2000 : 0);
            lo = g->vram[at], hi = g->vram[at + 1];
            was = key;
        }
        if (g->cgb || g->lcdc & 1) {
            int bit = attr & 0x20 ? tx & 7 : 7 - (tx & 7);
            i = (lo >> bit & 1) | (hi >> bit & 1) << 1;
        }
        if (o) {
            if (g->cgb)
                front = !(g->lcdc & 1) || !i || !((attr | oa) & 0x80);
            else
                front = !(oa & 0x80) || !i;
        }
        if (g->cgb) {
            int b = (attr & 7) * 4 + i, f = (oa & 7) * 4 + o;
            px = g->shade[b];
            col[x] = g->bgpal[b * 2] | g->bgpal[b * 2 + 1] << 8;
            if (front) {
                px |= g->shade[64 + f] << 2 | PIX_HAS_OBJ;
                col[x] = g->objpal[f * 2] | g->objpal[f * 2 + 1] << 8;
            }
        } else {
            px = g->lcdc & 1 ? g->bgp >> i * 2 & 3 : 0;
            if (front)
                px |= ((oa & 0x10 ? g->obp1 : g->obp0) >> o * 2 & 3) << 2 | PIX_HAS_OBJ;
        }
        if (g->in_win)
            px |= PIX_WINDOW;
        out[x] = px;
    }
    if (end > g->lx)
        g->lx = end;
}

void ppu_sync(GB *g)
{
    int gone = g->draw_len - g->wait - (g->step == DONE) - 8 - (g->scx & 7);

    if (gone > g->lx)
        draw_to(g, gone);
}

/* ------------------------------------------------------------------ time */

static void window_due(GB *g)
{
    if (g->lcdc & 0x20 && g->wy == g->line)
        g->wy_hit = 1;
}

static void phase(GB *g)
{
    switch (g->step) {
    case LINE:
        g->ly = g->line;
        g->mode = 0;
        g->oam_shut = g->line ? TO_READ : 0;
        g->cmp = g->line ? -1 : 0;
        g->int_mode = g->line ? 2 : NO_MODE;
        ppu_stat(g);
        g->wait += 4;
        g->step = LOOK;
        break;
    case LOOK:
        g->mode = 2;
        g->oam_shut = TO_READ | TO_WRITE;
        g->cmp = g->line;
        g->int_mode = 2;
        ppu_stat(g);
        g->int_mode = NO_MODE;
        ppu_stat(g);
        window_due(g);
        g->wait += 76;
        g->step = NEARLY;
        break;
    case NEARLY:
        g->vram_shut = g->oam_shut = TO_READ;
        g->wait += 4;
        g->step = DRAW;
        break;
    case DRAW:
        g->mode = 3;
        g->vram_shut = g->oam_shut = TO_READ | TO_WRITE;
        g->int_mode = NO_MODE;
        ppu_stat(g);
        window_due(g);
        if (g->first)
            g->obj_n = g->obj_seen = 0;
        else
            look_round(g);
        line_up(g);
        g->lx = g->in_win = 0;
        g->lwork[g->line].scx = g->scx, g->lwork[g->line].scy = g->scy;
        g->lwork[g->line].lcdc = g->lcdc, g->lwork[g->line].wx = g->wy_hit ? g->wx : 255;
        g->draw_len = 169 + dawdle(g);
        g->wait += g->draw_len - 1;
        g->step = DONE;
        break;
    case DONE:
        g->int_mode = 0;
        ppu_stat(g);
        g->wait += 1;
        g->step = BREATHER;
        break;
    case BREATHER:
        draw_to(g, GB_W);
        if (g->in_win)
            g->wline++;
        g->mode = 0;
        g->vram_shut = g->oam_shut = 0;
        gb_hblank(g);
        g->wait += 372 - g->draw_len;
        g->first = 0;
        g->step = ++g->line == 144 ? REST : LINE;
        break;
    case REST:
        g->ly = 144;
        g->cmp = -1;
        ppu_stat(g);
        g->wait += 4;
        g->step = REST_4;
        break;
    case REST_4:
        if (g->stat & 0x20 && !g->stat_line)
            g->ifl |= 2;                     /* this counts as looking round for a line that isn't there */
        g->ifl |= 1;
        g->mode = g->int_mode = 1;
        g->cmp = 144;
        ppu_stat(g);
        memcpy(g->pix, g->work, sizeof g->pix);
        if (g->cgb)
            memcpy(g->cpix, g->cwork, sizeof g->cpix);
        memcpy(g->lines, g->lwork, sizeof g->lines);
        memcpy(g->oam_shown, g->oam, sizeof g->oam);
        g->pictures++;
        g->wait += 452;
        g->line = 145;
        g->step = REST_LINE;
        break;
    case REST_LINE:
        g->ly = g->line;
        g->cmp = -1;
        ppu_stat(g);
        g->wait += 4;
        g->step = REST_LINE_4;
        break;
    case REST_LINE_4:
        g->cmp = g->line;
        ppu_stat(g);
        g->wait += 452;
        g->step = ++g->line == 153 ? LAST : REST_LINE;
        break;
    case LAST:
        g->ly = 153;
        g->cmp = -1;
        ppu_stat(g);
        g->wait += 4;
        g->step = LAST_4;
        break;
    case LAST_4:                             /* the last line says it's the first one for nearly all of it */
        g->ly = 0;
        g->cmp = 153;
        ppu_stat(g);
        g->wait += 4;
        g->step = LAST_8;
        break;
    case LAST_8:
        g->cmp = -1;
        ppu_stat(g);
        g->wait += 4;
        g->step = LAST_12;
        break;
    case LAST_12:
        g->cmp = 0;
        ppu_stat(g);
        g->wait += 444;
        g->line = g->wline = g->wy_hit = 0;
        g->step = LINE;
        break;
    }
}

void ppu_run(GB *g)
{
    while (g->wait <= 0)
        phase(g);
}

void ppu_power(GB *g)                        /* the screen's just been switched on, or off */
{
    g->ly = g->line = g->wline = g->wy_hit = g->mode = g->lx = 0;
    g->vram_shut = g->oam_shut = 0;
    g->int_mode = NO_MODE;
    if (!(g->lcdc & 0x80))
        return;
    g->first = 1;                            /* a short line, and nobody looks round for it */
    g->cmp = 0;
    g->step = DRAW;
    g->wait = 80;
    ppu_stat(g);
}
