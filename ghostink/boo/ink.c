/*
 * From a Game Boy's picture to a page of ink.
 *
 * A screen redraws everything sixty times a second and thinks nothing of it.
 * Ink minds. Every dot that changes takes a quarter of a second to get there,
 * so the thing to do is not change them, and a Game Boy gives a lot away about
 * what it's drawing:
 *
 *  the camera   The scenery is one big sheet that the game slides about behind
 *               the screen. So the page holds still, and you walk across it.
 *               What's scrolled past is remembered, what's new gets drawn in
 *               as you reach it, and the page turns when you run out of it.
 *               Unless the game's moving its own camera (the world goes by and
 *               nobody's holding the arrows: a story, a title). Then the page
 *               goes with it, until you walk somewhere yourself.
 *  fades        Eight screens of everything changing, to say "next room". The
 *               old room stays until the new one's ready.
 *  flicker      Things that blink because the chip can't draw more than ten in
 *               a row, or because you've been hurt, are just there.
 *  shades       Four of them, as 0, 1, 2 and 4 dots of 4. The pattern belongs
 *               to the page, so a grey wall that slides past doesn't change.
 */
#include "ink.h"

#include <string.h>

#define HOLD_MOST 90                         /* pictures to go without showing one, however good the reason */
#define STILL_FIXED 30
#define FLICKER 5                            /* pictures something can be missing for and still count as there */
#define HANDS_OFF 45                         /* pictures since the arrows were let go: whatever moves the world now, it isn't you */
#define COASTING 12                          /* but for this long it's still going where you sent it */
#define TAKEN 16                             /* how far you have to walk to have the camera back */
#define WANDERED 48                          /* and how far the world has to go without you for the game to have it */

void ink_start(Ink *k)
{
    uint8_t camera = k->camera, tone = k->tone, yours = k->yours, ever = k->ever;
    int pw = k->pw, ph = k->ph, idle = k->idle, steered = k->steered, wandered = k->wandered;

    memset(k, 0, sizeof *k);
    k->camera = camera, k->tone = tone, k->pw = pw ? pw : GB_W, k->ph = ph ? ph : GB_H;
    k->yours = yours, k->steered = steered, k->wandered = wandered;
    k->idle = ever ? idle : HANDS_OFF + 1, k->ever = 1;          /* (it's just been switched on: nobody's walking anywhere yet) */
    memset(k->page, UNSEEN, sizeof k->page);
}

/* ------------------------------------------------------------------ the page */

static void shift(Ink *k, int dx, int dy)    /* the page's corner moves by this much. What's still on it stays put in the world */
{
    static uint8_t was[PAGE_H][PAGE_W];
    int y, x0 = dx > 0 ? 0 : -dx, n = k->pw - (dx > 0 ? dx : -dx);

    k->px += dx, k->py += dy;
    memcpy(was, k->page, sizeof was);
    memset(k->page, UNSEEN, sizeof k->page);
    for (y = 0; y < k->ph && n > 0; y++)
        if (y + dy >= 0 && y + dy < k->ph)
            memcpy(k->page[y] + x0, was[y + dy] + x0 + dx, n);
}

static void centre(Ink *k) { k->px = k->wx - (k->pw - GB_W) / 2, k->py = k->wy - (k->ph - GB_H) / 2; }

static void new_scene(Ink *k)
{
    memset(k->page, UNSEEN, sizeof k->page);
    memset(k->fixed, 0, sizeof k->fixed);
    centre(k);
    k->roamed = k->wide = 0;
    k->scenes++;
}

static int camera(const Ink *k) { return k->yours ? k->camera : CAM_FOLLOW; }      /* what the page does just now */

/* Who's moving the camera: you, or the game? */
static void who_steers(Ink *k, int steer, int moved)
{
    k->idle = steer ? 0 : (k->idle < 100000 ? k->idle + 1 : k->idle);
    if (k->idle <= COASTING) {
        k->wandered = 0;
        if ((k->steered += moved) >= TAKEN)
            k->yours = 1;
    } else if (k->idle > HANDS_OFF) {
        k->steered = 0;
        if ((k->wandered += moved) >= WANDERED)
            k->yours = 0;
    }
}

/* Along one axis: `at` is where the screen starts on the page, `room` how much longer the page is than the screen,
 * `went` which way it last moved. How far to move the page, if it's time. */
static int turn_by(Ink *k, int at, int room, int went)
{
    int ahead, behind, back;

    if (camera(k) == CAM_FOLLOW)
        return at - room / 2;
    if (camera(k) == CAM_STEPS)              /* as long as (nearly) everything the game shows is on the page */
        ahead = behind = room > 16 ? 0 : 8, back = behind;
    else                                     /* a bit of what's behind you can go, and a bit of what's ahead, for a while */
        ahead = 24, behind = 24, back = 40;
    if (went == 1) {                         /* rightwards or down */
        if (at > room + ahead || at < -back)
            return at > room + ahead ? at + behind : at - room - behind;
    } else if (went == 2) {
        if (at < -ahead || at > room + back)
            return at < -ahead ? at - room - behind : at + behind;
    } else if (at < -back || at > room + back)
        return at - room / 2;
    return 0;
}

/* ------------------------------------------------------------------ reading the picture */

/* Which lines slide together. That's the world, and what doesn't go along with it (a score, a row of hearts) is fixed.
 * They can be scrolled alike for a moment by accident, so a line stays fixed for a little after it last looked it. */
static void sort_lines(Ink *k, GB *g)
{
    int y;

    for (y = 0; y < GB_H; y++) {
        const GBLine *l = &g->lines[y];
        if (l->scx != k->main_x || l->scy != k->main_y || k->lost) {
            if (!k->fixed[y]) {              /* and it's been taken for scenery until now */
                int at = y + k->wy - k->py;
                if (at >= 0 && at < k->ph)
                    memset(k->page[at], UNSEEN, PAGE_W);
            }
            k->fixed[y] = STILL_FIXED;
            k->fix_x[y] = l->scx, k->fix_y[y] = l->scy;
        } else if (k->fixed[y]) {
            if (l->scx != k->fix_x[y] || l->scy != k->fix_y[y])
                k->fixed[y] = 0;
            else
                k->fixed[y]--;
        }
    }
}

static void find_scroll(Ink *k, GB *g)
{
    uint8_t xs[16], ys[16];
    int count[16], n = 0, y, i, best = 0;

    for (y = 0; y < GB_H; y++) {
        const GBLine *l = &g->lines[y];
        if (g->pix[y][0] & g->pix[y][GB_W - 1] & PIX_WINDOW)
            continue;
        for (i = 0; i < n && (xs[i] != l->scx || ys[i] != l->scy); i++)
            ;
        if (i == n) {
            if (n == 16)
                continue;
            xs[n] = l->scx, ys[n] = l->scy, count[n++] = 0;
        }
        count[i]++;
    }
    for (i = 1; i < n; i++)
        if (count[i] > count[best])
            best = i;
    k->lost = !n || count[best] < 40;        /* water, heat, a road: every line for itself. Show it as it is */
    if (k->lost)
        return;
    if (!k->started) {
        k->started = 1;
        k->wx = xs[best], k->wy = ys[best];
        centre(k);
    } else {
        int dx = (int8_t)(xs[best] - k->main_x), dy = (int8_t)(ys[best] - k->main_y);
        k->wx += dx, k->wy += dy;
        k->still_x = dx ? 0 : k->still_x + 1, k->still_y = dy ? 0 : k->still_y + 1;
        if (dx)
            k->went_x = dx > 0 ? 1 : 2;
        if (dy)
            k->went_y = dy > 0 ? 1 : 2;
        k->roamed += dx < 0 ? -dx : dx;
        if (dx > 40 || dx < -40 || dy > 40 || dy < -40)
            new_scene(k);                    /* that's not walking */
        else
            k->moved = (dx < 0 ? -dx : dx) + (dy < 0 ? -dy : dy);
    }
    k->main_x = xs[best], k->main_y = ys[best];
}

static uint32_t palette(GB *g)               /* a number that's different when the colours are */
{
    uint32_t h = 2166136261u;
    int i;

    if (!g->cgb)
        return (uint32_t)(g->lines[72].lcdc & 1) << 24 | g->bgp << 16 | g->obp0 << 8 | g->obp1;
    for (i = 0; i < 64; i++)
        h = (h ^ g->bgpal[i]) * 16777619u;
    for (i = 0; i < 64; i++)
        h = (h ^ g->objpal[i]) * 16777619u;
    return h;
}

static int strength(GB *g)                   /* how much there is to see: nothing at all is 0, black on white is a lot */
{
    int n[4] = {0}, x, y, i, lo = 4, hi = 0, many = 0;

    for (y = 0; y < GB_H; y += 2)
        for (x = 0; x < GB_W; x++)
            n[PIX(g->pix[y][x])]++;
    for (i = 0; i < 4; i++)
        if (n[i] > 40) {
            many++, hi = i;
            if (lo == 4)
                lo = i;
        }
    return many < 2 ? 0 : (hi - lo) * 4 + many;
}

static void remember_things(Ink *k, GB *g)   /* who's about, whether or not they're blinking */
{
    int i, j, n = 0;
    Seen now[40];

    for (i = 0; i < 40; i++) {
        const uint8_t *o = g->oam_shown + i * 4;
        if (o[0] && o[0] < 160 && o[1] && o[1] < 168 && g->lines[o[0] < 16 ? 0 : o[0] - 16 < GB_H ? o[0] - 16 : 143].lcdc & 2) {
            now[n].y = o[0], now[n].x = o[1], now[n].tile = o[2], now[n].attr = o[3], now[n].age = 0;
            n++;
        }
    }
    for (i = 0; i < k->seen_n && n < 40; i++) {
        Seen *s = &k->seen[i];
        if (++s->age > FLICKER)
            continue;
        for (j = 0; j < n; j++) {
            int dx = now[j].x - s->x, dy = now[j].y - s->y;
            if (!now[j].age && dx > -9 && dx < 9 && dy > -9 && dy < 9)
                break;                       /* it's moved, not gone */
        }
        if (j == n)
            now[n++] = *s;
    }
    memcpy(k->seen, now, sizeof now);
    k->seen_n = n;
}

static int under(Ink *k, GB *g, int x, int y)                   /* is there something laid over this part of the page? */
{
    return y >= 0 && y < GB_H && (k->fixed[y] || (x >= 0 && x < GB_W && g->pix[y][x] & PIX_WINDOW));
}

void ink_look(Ink *k, GB *g)
{
    uint32_t pal = palette(g);
    int x, y, n, known = 0, wrong = 0, dx, dy, ok, seen = 0, lost_x = 0, lost_y = 0;
    const int mx = (k->pw - GB_W) / 2, my = (k->ph - GB_H) / 2;

    remember_things(k, g);

    /* Is this a picture, or something on the way to one? A fade is a run of paler and paler ones, or darker and darker,
     * then nothing, then the same backwards. A picture that's as strong as the last is fine as soon as it's stopped
     * changing colour, or never mind that if it won't. One that's weaker has to stay that way for a bit first. */
    k->steady = pal == k->pal ? k->steady + 1 : 0;
    k->pal = pal;
    n = strength(g);
    if (!n)
        ok = 0;
    else if (n >= k->strong)
        ok = pal == k->shown_pal || k->steady > 1 || k->held > 3;
    else
        ok = pal == k->shown_pal || k->steady > 11;
    if (!ok && k->held < HOLD_MOST) {
        k->held++;
        k->holds++;
        who_steers(k, g->keys & 15, 0);
        return;
    }
    k->held = 0;
    k->shown_pal = pal;
    k->strong = n;

    k->moved = 0;
    find_scroll(k, g);
    who_steers(k, g->keys & 15, k->moved);
    sort_lines(k, g);
    dx = k->wx - k->px, dy = k->wy - k->py;  /* where the screen is on the page */

    /* Does what's there agree with what we remember? */
    for (y = 0; y < GB_H; y++) {
        const uint8_t *now = g->pix[y], *was = k->pix[y];
        int py = y + dy;
        for (x = 0; x < GB_W; x++) {
            int px = x + dx, then = PIX_BG(was[x]);
            if (now[x] & PIX_WINDOW)
                continue;
            if (!k->fixed[y]) {
                seen++;
                int news = then != PIX_BG(now[x]) || now[x] & PIX_HAS_OBJ;
                if (px < 0 || px >= k->pw)
                    lost_x += news;
                if (py < 0 || py >= k->ph || under(k, g, px - mx, py - my))
                    lost_y += news;
                if (px < 0 || px >= k->pw || py < 0 || py >= k->ph)
                    continue;
                if ((then = k->page[py][px]) == UNSEEN)
                    continue;
            }
            known++;
            wrong += then != PIX_BG(now[x]);
        }
    }
    k->covered = seen < GB_W * GB_H / 10;
    if (known > 2000 && wrong * 5 > known * 2) {
        new_scene(k);
        sort_lines(k, g);
    }

    dx = turn_by(k, k->wx - k->px, k->pw - GB_W, k->went_x);
    dy = turn_by(k, k->wy - k->py, k->ph - GB_H, k->went_y);
    /* Somebody's off the page, or behind the score, or something's changing there, and the game's camera isn't going that
     * way to bring the page along: it's at the edge of the world, or you've stopped to talk. Then have the whole screen on. */
    if (lost_x > 20 && k->still_x > 2)
        dx = k->wx - k->px - mx;
    if (lost_y > 20 && k->still_y > 2)
        dy = k->wy - k->py - my;
    if (dx || dy) {
        shift(k, dx, dy);
        k->turns++;
    }
    if (k->roamed >= 8)
        k->wide = camera(k) != CAM_FOLLOW;

    dx = k->wx - k->px, dy = k->wy - k->py;
    for (y = 0; y < GB_H; y++) {
        int py = y + dy;
        if (k->fixed[y] || py < 0 || py >= k->ph)
            continue;
        for (x = 0; x < GB_W; x++) {
            int px = x + dx;
            if (px >= 0 && px < k->pw && !(g->pix[y][x] & PIX_WINDOW))
                k->page[py][px] = PIX_BG(g->pix[y][x]);
        }
    }
    memcpy(k->pix, g->pix, sizeof k->pix);
}

/* ------------------------------------------------------------------ drawing the page */

static void put_things(Ink *k, GB *g, uint8_t out[PAGE_H][PAGE_W], int dx, int dy)     /* the ones that are blinking and happen to be off */
{
    int i, r, c, tall = g->lines[72].lcdc & 4 ? 16 : 8;

    for (i = 0; i < k->seen_n; i++) {
        const Seen *s = &k->seen[i];
        if (!s->age)
            continue;
        for (r = 0; r < tall; r++) {
            int row = s->attr & 0x40 ? tall - 1 - r : r, tile = tall == 16 ? (s->tile & 0xFE) | row >> 3 : s->tile, y = s->y - 16 + r;
            const uint8_t *t = g->vram + tile * 16 + (row & 7) * 2 + (g->cgb && s->attr & 8 ? 0x2000 : 0);
            for (c = 0; c < 8; c++) {
                int bit = s->attr & 0x20 ? c : 7 - c, v = (t[0] >> bit & 1) | (t[1] >> bit & 1) << 1, x = s->x - 8 + c;
                int fix = y >= 0 && y < GB_H && x >= 0 && x < GB_W && (k->fixed[y] || k->pix[y][x] & PIX_WINDOW);
                int px = x + (fix ? (k->pw - GB_W) / 2 : dx), py = y + (fix ? (k->ph - GB_H) / 2 : dy);
                if (!v || px < 0 || px >= k->pw || py < 0 || py >= k->ph)
                    continue;
                if (s->attr & 0x80 && out[py][px] != UNSEEN && out[py][px])
                    continue;
                out[py][px] = g->cgb ? g->shade[64 + (s->attr & 7) * 4 + v] : (s->attr & 0x10 ? g->obp1 : g->obp0) >> v * 2 & 3;
            }
        }
    }
}

void ink_page(Ink *k, GB *g, uint8_t out[PAGE_H][PAGE_W])
{
    static const uint8_t BOLD[4] = {0, 0, 2, 3}, PURE[4] = {0, 0, 3, 3};
    const uint8_t *tone = k->tone == TONE_BOLD ? BOLD : k->tone == TONE_PURE ? PURE : NULL;
    int x, y, dx = k->wx - k->px, dy = k->wy - k->py, mx = (k->pw - GB_W) / 2, my = (k->ph - GB_H) / 2;

    if (k->covered)
        memset(out, UNSEEN, sizeof k->page);
    else
        memcpy(out, k->page, sizeof k->page);
    if (tone)
        for (y = 0; y < k->ph; y++)
            for (x = 0; x < k->pw; x++)
                if (out[y][x] != UNSEEN)
                    out[y][x] = tone[out[y][x]];
    for (y = 0; y < GB_H; y++) {             /* who's standing on it */
        int py = y + dy;
        if (k->fixed[y] || py < 0 || py >= k->ph)
            continue;
        for (x = 0; x < GB_W; x++) {
            uint8_t p = k->pix[y][x];
            if (p & PIX_HAS_OBJ && !(p & PIX_WINDOW) && x + dx >= 0 && x + dx < k->pw)
                out[py][x + dx] = k->tone == TONE_PURE ? PURE[PIX_OBJ(p)] : PIX_OBJ(p);
        }
    }
    for (y = 0; y < GB_H; y++) {             /* and what's laid over the top: always in the same place */
        for (x = 0; x < GB_W; x++) {
            uint8_t p = k->pix[y][x], v = PIX(p);
            if (!k->fixed[y] && !(p & PIX_WINDOW))
                continue;
            out[y + my][x + mx] = tone && !(p & PIX_HAS_OBJ && k->tone == TONE_BOLD) ? tone[v] : v;
        }
        if (!k->wide || k->covered)
            continue;
        if (k->fixed[y] || k->pix[y][0] & PIX_WINDOW)                 /* and right out to the edges, if there's scenery there */
            memset(out[y + my], out[y + my][mx], mx);
        if (k->fixed[y] || k->pix[y][GB_W - 1] & PIX_WINDOW)
            memset(out[y + my] + mx + GB_W, out[y + my][mx + GB_W - 1], k->pw - mx - GB_W);
    }
    for (y = 0; y < my && !k->covered; y++) {                         /* above and below, too */
        if (k->fixed[0] || k->pix[0][0] & k->pix[0][GB_W - 1] & PIX_WINDOW)
            memcpy(out[y], out[my], k->pw);
        if (k->fixed[GB_H - 1] || k->pix[GB_H - 1][0] & k->pix[GB_H - 1][GB_W - 1] & PIX_WINDOW)
            memcpy(out[my + GB_H + y], out[my + GB_H - 1], k->pw);
    }
    put_things(k, g, out, dx, dy);
}

void ink_dots(Ink *k, GB *g, int scale, uint8_t *out, int stride)
{
    static const uint8_t ON[4][2][2] = {{{0, 0}, {0, 0}}, {{1, 0}, {0, 0}}, {{1, 0}, {0, 1}}, {{1, 1}, {1, 1}}};
    static uint8_t page[PAGE_H][PAGE_W];
    int x, y, i, j;

    ink_page(k, g, page);
    memset(out, 0, stride * k->ph * scale);
    for (y = 0; y < k->ph; y++)
        for (j = 0; j < scale; j++) {
            int Y = y * scale + j;
            uint8_t *row = out + Y * stride;
            for (x = 0; x < k->pw; x++) {
                uint8_t v = page[y][x];
                if (!v)
                    continue;
                for (i = 0; i < scale; i++) {
                    int X = x * scale + i;
                    int on = v == UNSEEN ? !(X % 16) && !(Y % 16) : ON[v][Y & 1][X & 1];       /* paper with a dot grid on it */
                    if (on)
                        row[X >> 3] |= 0x80 >> (X & 7);
                }
            }
        }
}
