/*
 * From a Super Nintendo's picture to a page of ink.
 *
 * Sixty times a second it slides three or four sheets of scenery about at
 * different speeds, in thirty-two thousand colours, and ink would like none of
 * that. But the chip that does it has to be told where every sheet is, so
 * there's no need to guess:
 *
 *  the world    One sheet is the ground you walk on. The page holds that one
 *               still and you walk across it. What's scrolled past is
 *               remembered, what's new gets drawn in as you reach it, and the
 *               page turns when you run out.
 *  the score    What's in front and doesn't slide when the world does is laid
 *               over the top, and stays where it is on the page. If it's
 *               writing it gets a strip of paper to itself, and it's black on
 *               that, whatever colour it was.
 *  far away     Hills that slide by at half speed don't, while you're moving.
 *               They're drawn in once, and pale, as far off things are, and
 *               put right when you stop.
 *  colours      become how light they are. Whatever most of it is, the sky as
 *               a rule, is left as paper. What's got a lot in it (bricks,
 *               leaves, a face) is a line drawing, black on white, and the
 *               quiet places between get one of three patterns, which belong
 *               to the page, so nothing shimmers.
 *  people       have a black edge and a white line round that, so they stand
 *               out from whatever they're standing in front of.
 *  fades        don't happen. The old room stays until the new one's ready.
 *  showing you  If the world goes by while nobody's holding the arrows, that's
 *               the game moving its own camera: a story, a title, a fly-past.
 *               Then the page goes with it, whatever the camera's set to,
 *               until you walk somewhere yourself.
 *
 * No library, no files, and it only asks for memory once. It knows nothing
 * about the emulator: super.cpp is what brings the two together.
 */
#include "art.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { WORLD, STILL, FAR, ALONE };           /* what a layer's up to */

#define UNSEEN 255                           /* nobody's drawn on this bit of the page */
#define FAR_OFF 0x10                         /* and whoever did, it was in the distance */
#define HOLD_MOST 90                         /* pictures to go without drawing one, however good the reason */
#define AT_REST 30                           /* pictures without moving, to be standing still */
#define SETTLED 16                           /* and to have stopped for a moment, at least */
#define LOOKING 60                           /* and to be having a look round */
#define HALO 3                               /* how far round it a dot looks to see if it's light or dark */
#define BUSY 26                              /* and how much they have to differ round there before it's no place for a pattern */
#define HANDS_OFF 45                         /* pictures since the arrows were let go: whatever moves the world now, it isn't you */
#define COASTING 12                          /* but for this long it's still going where you sent it */
#define TAKEN 16                             /* how far you have to walk to have the camera back */
#define WANDERED 48                          /* and how far the world has to go without you for the game to have it */

struct Art {
    int camera, shades;
    int dw, dh, up, down;                    /* the page in ink, and `up` dots of that to `down` of the game's */
    int pw, ph, mx, my;                      /* the page in the game's dots, and where the screen goes when it's in the middle */

    /* the world, as it's been drawn */
    uint8_t light[ART_PH][ART_PW], whose[ART_PH][ART_PW];
    int32_t wx, wy, px, py;                  /* where the screen's corner is in the world, and the page's */
    int went_x, went_y;                      /* which way it last moved: 1 right or down, 2 left or up */
    int far_x, far_y;                        /* and how far, since it last changed its mind */
    int rest, still_x, still_y;              /* pictures since it did */
    int32_t roamed;
    int idle, steered, wandered, watching;   /* pictures since the arrows were held; how far the world's gone with and without them */

    /* what each layer's doing, a line at a time */
    int world, started;
    uint16_t h[4][ART_H], v[4][ART_H];
    int16_t sx[4][ART_H], sy[4][ART_H];      /* how far each has slid since they were last sorted out */
    int walked_x, walked_y;                  /* and the world */
    uint8_t kind[4][ART_H], doubt[4][ART_H], alone[4][ART_H], there[ART_H];
    uint8_t shows[4][ART_H];                 /* how much of it there was to be seen, in 256ths */
    float travel[4], votes[4];
    struct { int16_t x, y; uint16_t what; int still; } thing[128];

    /* is it a picture, or on the way to being one? */
    int lit, bright, steady, blur, held, waiting, jumped;
    int strong, last_strength, same;

    /* the picture */
    uint8_t pic[ART_H][ART_W];               /* how light, everybody included */
    uint8_t mask[ART_H][ART_W];              /* 1 somebody, 2 something laid over the top */
    int covered, wide, drawn;

    /* how light is light? */
    uint8_t curve[256];
    int lo, paper, hi, drift;                /* what's black, what's left as bare paper (0 if nothing is), and what's white */
    int notes;                               /* a bit for each layer that's only got room for writing on */
    int floor;                               /* how deep the ground is */

    uint32_t scenes, turns, holds;
    int quiet;
    uint8_t lum[32768];
};

/* ------------------------------------------------------------------ odds and ends */

static int least(int a, int b) { return a < b ? a : b; }
static int most(int a, int b) { return a > b ? a : b; }
static int clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
static int size_of(int v) { return v < 0 ? -v : v; }

static int slid(int now, int was, int sheet) /* the short way round: a sheet repeats, so there's no knowing about the long way */
{
    int d = (now - was) & (sheet - 1);

    return d >= sheet / 2 ? d - sheet : d;
}

Art *art_new(int dots_wide, int dots_tall, int up, int down)
{
    Art *k;
    int i;

    if (up < 1 || down < 1 || dots_wide > ART_DW || dots_tall > ART_DH || dots_wide * down / up < ART_W || dots_tall * down / up < ART_H
        || !(k = calloc(1, sizeof *k)))
        return NULL;
    k->dw = dots_wide, k->dh = dots_tall, k->up = up, k->down = down;
    k->pw = least(ART_PW, (dots_wide * down + up - 1) / up), k->ph = least(ART_PH, (dots_tall * down + up - 1) / up);
    k->camera = ART_PAGES;
    for (i = 0; i < 32768; i++)              /* greens and reds of the same strength shouldn't look alike, so not quite the usual weights */
        k->lum[i] = ((i & 31) * 34 + (i >> 5 & 31) * 52 + (i >> 10 & 31) * 14) * 255 / 3100;
    k->watching = 1, k->idle = HANDS_OFF + 1;                    /* it's switched on: nobody's walking anywhere yet */
    k->mx = (k->pw - ART_W) / 2, k->my = (k->ph - ART_H) / 2;
    art_start(k);
    return k;
}

/* Until it's seen to do otherwise, everything's part of the ground but the layer that's only fit for writing on. */
static void guess(Art *k, int which)
{
    int l;

    for (l = 0; l < 4; l++)
        if (which >> l & 1) {
            memset(k->kind[l], k->notes >> l & 1 && l != k->world ? STILL : WORLD, sizeof k->kind[l]);
            memset(k->doubt[l], 0, sizeof k->doubt[l]), memset(k->alone[l], 0, sizeof k->alone[l]);
        }
}

static void wipe(Art *k) { memset(k->whose, UNSEEN, sizeof k->whose); }
static void centre(Art *k) { k->px = k->wx - k->mx, k->py = k->wy - k->my; }

void art_start(Art *k)
{
    int l;

    guess(k, 15);
    memset(k->there, 0, sizeof k->there);
    memset(k->shows, 0, sizeof k->shows);
    memset(k->sx, 0, sizeof k->sx), memset(k->sy, 0, sizeof k->sy);
    memset(k->mask, 0, sizeof k->mask);
    for (l = 0; l < 4; l++)
        k->travel[l] = k->votes[l] = 0;
    k->walked_x = k->walked_y = 0;
    k->started = k->drawn = k->jumped = k->held = k->waiting = k->strong = 0;
    k->roamed = k->wide = k->covered = k->far_x = k->far_y = 0;
    k->rest = k->still_x = k->still_y = AT_REST;
    wipe(k);
    centre(k);
}

void art_set(Art *k, int camera, int shades) { k->camera = camera, k->shades = shades; }

static int camera(const Art *k) { return k->watching ? ART_FOLLOW : k->camera; }     /* what the page does just now */

/* Who's moving the camera: you, or the game? */
static void who_steers(Art *k, int steer, int moved)
{
    k->idle = steer ? 0 : least(k->idle + 1, 100000);
    if (k->idle <= COASTING) {
        k->wandered = 0;
        if ((k->steered += moved) >= TAKEN)
            k->watching = 0;
    } else if (k->idle > HANDS_OFF) {
        k->steered = 0;
        if ((k->wandered += moved) >= WANDERED)
            k->watching = 1;
    }
}

/* ------------------------------------------------------------------ who's sliding, and with whom */

static void forget(Art *k, int layer, int y) /* it isn't what we took it for, so what's drawn of it is in the wrong place */
{
    int at = y + k->wy - k->py, x;

    for (x = 0; at >= 0 && at < k->ph && x < k->pw; x++)
        if (k->whose[at][x] != UNSEEN && (k->whose[at][x] & 7) == layer)
            k->whose[at][x] = UNSEEN;
}

/* Once the world's gone a little way, see who went along with it. */
static void sort_out(Art *k)
{
    int l, y;

    if (size_of(k->walked_x) + size_of(k->walked_y) < 4)
        return;
    for (l = 0; l < 4; l++)
        for (y = 0; y < ART_H; y++) {
            int now;
            if (!(k->there[y] >> l & 1))
                continue;
            now = k->sx[l][y] == k->walked_x && k->sy[l][y] == k->walked_y ? WORLD : !k->sx[l][y] && !k->sy[l][y] ? STILL : FAR;
            if (now == k->kind[l][y])
                k->doubt[l][y] = 0;
            else if (++k->doubt[l][y] >= (k->kind[l][y] == WORLD ? 1 : 3)) {
                if (k->kind[l][y] == WORLD)
                    forget(k, l, y);
                k->kind[l][y] = now, k->doubt[l][y] = 0;
            }
        }
    memset(k->sx, 0, sizeof k->sx), memset(k->sy, 0, sizeof k->sy);
    k->walked_x = k->walked_y = 0;
}

typedef struct { int x, y; } Step;

/* How far a layer went, going by what most of it did. */
static Step layer_step(const Art *k, const Step d[4][ART_H], const uint8_t there[ART_H], int l)
{
    Step found[24];
    int weight[24], n = 0, i, y, best = 0;

    for (y = 0; y < ART_H; y++) {
        if (!(there[y] >> l & 1))
            continue;
        for (i = 0; i < n && (found[i].x != d[l][y].x || found[i].y != d[l][y].y); i++)
            ;
        if (i == n) {
            if (n == 24)
                continue;
            found[n] = d[l][y], weight[n++] = 0;
        }
        weight[i] += 4 + k->shows[l][y];
    }
    for (i = 1; i < n; i++)
        if (weight[i] > weight[best])
            best = i;
    return n ? found[best] : (Step){0, 0};
}

static int area(const Art *k, int l)         /* in thousandths of the screen */
{
    int y, n = 0;

    for (y = 0; y < ART_H; y++)
        n += k->shows[l][y];
    return n * 1000 / (ART_H * 255);
}

/* Which layer is the ground? The one that's moving fastest, out of the ones there's something to see of, because what's
 * nearer goes by quicker. And things that aren't going anywhere, a coin, a chest, somebody waiting for you, are standing on
 * it, so they go by at exactly the same speed. */
static int find_world(const Art *k)
{
    float best = -1, mine = 0;
    int l, to = k->world;

    for (l = 0; l < 4; l++) {
        float score = area(k, l) < 80 ? -1 : k->travel[l] + 3 * k->votes[l];
        if (l == k->world)
            mine = most(0, score);
        if (score > best)
            best = score, to = l;
    }
    return best > mine * 1.3f + 8 ? to : k->world;
}

void art_track(Art *k, const ArtFrame *f)
{
    static Step d[4][ART_H];
    uint8_t there[ART_H];
    Step went[4], w;
    int l, y, i, lit = 0, bright = 0, blur = 0;

    for (y = 0; y < ART_H; y++) {
        there[y] = f->line[y].on ? f->line[y].layers : 0;
        lit += f->line[y].on, bright += f->line[y].on ? f->line[y].bright : 0;
        blur |= f->line[y].on && f->line[y].blur;
        for (l = 0; l < 4; l++) {
            d[l][y] = (Step){0, 0};
            if (!(there[y] >> l & 1))
                continue;
            if (k->started && k->there[y] >> l & 1)
                d[l][y] = (Step){slid(f->line[y].h[l], k->h[l][y], f->wide[l]), slid(f->line[y].v[l], k->v[l][y], f->tall[l])};
            k->h[l][y] = f->line[y].h[l], k->v[l][y] = f->line[y].v[l];
        }
    }
    bright = lit ? (bright + lit / 2) / lit : 0;
    k->steady = lit == k->lit && bright == k->bright ? k->steady + 1 : 0;
    k->lit = lit, k->bright = bright, k->blur = blur;
    k->held += k->waiting;
    if (lit < ART_H / 4) {
        who_steers(k, f->steer, 0);
        return;                              /* the lights are off. Whatever's moving about is stage hands */
    }
    k->started = 1;
    memcpy(k->there, there, sizeof there);

    for (l = 0; l < 4; l++) {
        went[l] = layer_step(k, d, there, l);
        k->travel[l] = k->travel[l] * 0.985f + (size_of(went[l].x) < 40 && size_of(went[l].y) < 40 ? size_of(went[l].x) + size_of(went[l].y) : 0);
        k->votes[l] *= 0.985f;
    }
    w = went[k->world];
    if (size_of(w.x) > 40 || size_of(w.y) > 40)
        k->jumped = 1;                       /* that's not walking */
    k->wx += w.x, k->wy += w.y;
    k->walked_x += w.x, k->walked_y += w.y;
    k->still_x = w.x ? 0 : k->still_x + 1, k->still_y = w.y ? 0 : k->still_y + 1;
    k->rest = w.x || w.y ? 0 : k->rest + 1;
    if (w.x) {
        k->far_x = (k->went_x == (w.x > 0 ? 1 : 2) ? k->far_x : 0) + size_of(w.x);
        k->went_x = w.x > 0 ? 1 : 2;
    }
    if (w.y) {
        k->far_y = (k->went_y == (w.y > 0 ? 1 : 2) ? k->far_y : 0) + size_of(w.y);
        k->went_y = w.y > 0 ? 1 : 2;
    }
    k->roamed += size_of(w.x) + size_of(w.y);
    who_steers(k, f->steer, k->jumped ? 0 : size_of(w.x) + size_of(w.y));

    for (l = 0; l < 4; l++)
        for (y = 0; y < ART_H; y++) {
            if (!(there[y] >> l & 1))
                continue;
            k->sx[l][y] = clamp(k->sx[l][y] + d[l][y].x, -9999, 9999), k->sy[l][y] = clamp(k->sy[l][y] + d[l][y].y, -9999, 9999);
            if (l != k->world && !w.x && !w.y && (d[l][y].x || d[l][y].y))          /* going somewhere all by itself */
                k->alone[l][y] = least(120, k->alone[l][y] + 6);
            else if (k->alone[l][y])
                k->alone[l][y]--;
        }

    for (i = 0; i < 128; i++) {
        int same = f->thing[i].what == k->thing[i].what, x = f->thing[i].x - k->thing[i].x, z = f->thing[i].y - k->thing[i].y;
        if (same && (x || z) && f->thing[i].y < ART_H)
            for (l = 0; l < 4; l++)
                if ((went[l].x || went[l].y) && x == -went[l].x && z == -went[l].y)
                    k->votes[l] = k->votes[l] < 200 ? k->votes[l] + 1 : 200;
        k->thing[i].still = same && !x && !z ? k->thing[i].still + size_of(w.x) + size_of(w.y) : 0;
        k->thing[i].x = f->thing[i].x, k->thing[i].y = f->thing[i].y, k->thing[i].what = f->thing[i].what;
    }
    if ((l = k->notes ^ f->notes)) {
        k->notes = f->notes;
        guess(k, l);
    }
    sort_out(k);
    if (k->quiet < 100000)
        k->quiet++;
}

/* ------------------------------------------------------------------ how light is light */

typedef struct { int lo, paper, hi; } Tones;

#define SKY 12                               /* how much lighter or darker than itself a sky can be and still be sky */

/* `n` is how much of the picture's how light, and `flat` how much of that is in big plain patches. `paper` is what's been
 * left as paper so far, if anything has. It goes on being while there's much of it, because somebody's bound to stand a
 * house in front of it. */
static Tones measure(const int n[256], const int flat[256], int total, int paper)
{
    Tones t = {-1, 0, 255};
    int i, j, sum = 0, best = 0, most_of = 0, still = 0;

    for (i = 0; i < 256; i++) {
        sum += n[i];
        if (t.lo < 0 && sum * 100 >= total * 3)
            t.lo = i;
        if (sum * 100 >= total * 97) {
            t.hi = i;
            break;
        }
    }
    if (t.hi - t.lo < 56) {                  /* hardly anything between them: don't make mountains of it */
        i = (t.hi + t.lo) / 2;
        t.lo = clamp(i - 28, 0, 199), t.hi = t.lo + 56;
    }
    for (i = SKY; i < 256 - SKY; i++) {
        for (j = -SKY, sum = 0; j <= SKY; j++)
            sum += flat[i + j];
        if (sum > most_of || (sum == most_of && best >= 0 && flat[i] > flat[best]))
            most_of = sum, best = i;
        if (i == clamp(paper, SKY, 255 - SKY))
            still = sum;
    }
    if (paper && still * 100 >= total * 5 && still * 3 > most_of && paper - t.lo > 40)
        t.paper = paper;
    else if (most_of * 100 >= total * 12 && best >= 56 && best - t.lo > 40)
        t.paper = best;
    return t;
}

/* You don't draw the sky, you leave it. So whatever most of the picture is (sky, sand, a floor), if it's anything but dark,
 * is the paper, and what's darker than that is so much ink. In the dark it's the other way round: black, and what's lit. */
static void expose(Art *k, Tones t)
{
    int i;

    for (i = 0; i < 256; i++) {
        double v = (i - t.lo) / (double)(t.hi - t.lo), top = 1;
        if (t.paper) {
            top = t.paper >= 96 ? 0.95 : 0.76;                   /* or if it's darkish, a light tone of it */
            v = i >= t.paper ? top + (1 - top) * (i - t.paper) / most(8, t.hi - t.paper) : top * (i - t.lo) / (t.paper - t.lo);
        } else if (v > 0)
            v = pow(v, 0.75);                /* a dark room should still be a room */
        k->curve[i] = v <= 0 ? 0 : v >= 1 ? 255 : (int)(255 * v + 0.5);
    }
    k->lo = t.lo, k->paper = t.paper, k->hi = t.hi, k->drift = 0;
}

static int off_by(const Art *k, Tones t)     /* how far has the light changed since then? */
{
    return most(most(size_of(t.lo - k->lo), size_of(t.hi - k->hi)), size_of(t.paper - k->paper));
}

/* ------------------------------------------------------------------ the page */

static void new_scene(Art *k)
{
    wipe(k);
    centre(k);
    k->roamed = k->wide = 0;
    k->jumped = 0;
    k->scenes++;
}

static void shift(Art *k, int dx, int dy)    /* the page's corner moves by this much. What's still on it stays put in the world */
{
    static uint8_t a[ART_PH][ART_PW], b[ART_PH][ART_PW];
    int y, x0 = dx > 0 ? 0 : -dx, n = k->pw - size_of(dx);

    k->px += dx, k->py += dy;
    memcpy(a, k->light, sizeof a), memcpy(b, k->whose, sizeof b);
    wipe(k);
    for (y = 0; y < k->ph && n > 0; y++)
        if (y + dy >= 0 && y + dy < k->ph) {
            memcpy(k->light[y] + x0, a[y + dy] + x0 + dx, n);
            memcpy(k->whose[y] + x0, b[y + dy] + x0 + dx, n);
        }
    k->turns++;
}

/* Along one axis: `at` is where the screen starts on the page, `room` how much longer the page is than the screen, `went`
 * which way it last moved, and for how far. How far to move the page, if it's time. Somewhere to go is left ahead of you, but
 * only if you're going somewhere: plenty of games just nod up and down a bit. */
static int turn_by(const Art *k, int at, int room, int went, int far)
{
    const int see = 32;                      /* how much of the screen can go off the end ahead of you before you'd miss it */
    int ahead, behind, back;

    if (camera(k) == ART_FOLLOW)
        return at - room / 2;
    if (camera(k) == ART_STEPS)
        ahead = behind = back = room > 16 ? 0 : 12;
    else
        ahead = see, behind = clamp(far - see, 0, see * 3 / 2), back = see * 2;
    if (went == 1) {
        if (at > room + ahead || at < -back)
            return at > room + ahead ? at + behind : at - room - behind;
    } else if (went == 2) {
        if (at < -ahead || at > room + back)
            return at < -ahead ? at - room - behind : at + behind;
    } else if (at < -back || at > room + back)
        return at - room / 2;
    return 0;
}

static int kind_of(const Art *k, int l, int y, int depth)
{
    if (l > 3)
        return FAR;                          /* whatever colour's behind everything */
    if (k->alone[l][y] > 24 && k->kind[l][y] != WORLD)
        return ALONE;
    if (k->kind[l][y] == STILL && l != k->world && depth < k->floor)
        return FAR;                          /* a sky that never moves is still a sky */
    return k->kind[l][y];
}

int art_look(Art *k, const ArtDot under[ART_H][ART_W], const ArtDot over[ART_H][ART_W])
{
    static uint8_t was[ART_H][ART_W];
    Tones light_now;
    int n[256] = {0}, flat[256] = {0}, x, y, l, i, dx, dy, ok, strength, lo, hi, sum, known = 0, wrong = 0, laid = 0, lost_x = 0, lost_y = 0, total = 0, to;

    /* Is this a picture, or something on the way to one? */
    for (y = 0; y < ART_H; y++)
        if (k->there[y] || k->lit)
            for (x = 0; x < ART_W; x++)
                n[k->lum[over[y][x].colour & 32767]]++, total++;
    for (i = sum = 0, lo = 0; i < 256 && (sum += n[i]) < 48; i++)
        lo = i;
    for (i = 255, sum = 0, hi = 255; i > 0 && (sum += n[i]) < 48; i--)
        hi = i;
    strength = most(0, hi - lo);
    k->same = size_of(strength - k->last_strength) < 5 ? k->same + 1 : 0;
    k->last_strength = strength;
    ok = k->lit >= ART_H / 4 && !k->blur && (k->bright > 13 || k->steady > 12) && strength > 24
        && (strength * 10 >= k->strong * 7 || k->same > 3);
    if (!ok && k->held < HOLD_MOST) {
        k->holds++;
        k->waiting = 1;
        return 0;
    }
    k->held = k->waiting = 0;
    k->strong = strength;

    /* Is the ground still the ground? */
    if ((to = find_world(k)) != k->world) {
        k->world = to;
        guess(k, 15);
        memset(k->sx, 0, sizeof k->sx), memset(k->sy, 0, sizeof k->sy);
        k->walked_x = k->walked_y = 0;
        k->jumped = 1;
    }

    memset(n, 0, sizeof n);
    for (y = 0; y < ART_H; y++)
        for (x = 0; x < ART_W; x++)
            if (under[y][x].whose == k->world)
                n[under[y][x].depth]++;
    for (k->floor = 0; k->floor < 255 && n[k->floor] < 100; k->floor++)
        ;
    if (k->floor == 255)
        k->floor = 0;

    /* How light is it? What's laid over the top doesn't count: it comes and goes, and the sky's no darker for it. */
    memset(n, 0, sizeof n);
    for (y = total = 0; y < ART_H; y++)
        for (x = 0; x < ART_W; x++) {
            int c = k->lum[under[y][x].colour & 32767];
            if (kind_of(k, under[y][x].whose, y, under[y][x].depth) == STILL)
                continue;
            n[c]++, total++;
            if (!(x & 1) && !(y & 1) && x < ART_W - 2 && y < ART_H - 2 && size_of(c - k->lum[under[y][x + 2].colour & 32767]) < 4
                && size_of(c - k->lum[under[y + 2][x].colour & 32767]) < 4)
                flat[c] += 4;
        }
    light_now = (Tones){k->lo, k->paper, k->hi};
    if (total > ART_W * ART_H / 12 || !k->drawn)
        light_now = measure(n, flat, most(1, total), k->paper);

    /* Does what's there agree with what we remember? */
    dx = k->wx - k->px, dy = k->wy - k->py;
    memset(k->shows, 0, sizeof k->shows);
    {
        int count[4] = {0};
        for (y = 0; y < ART_H; y++) {
            memset(count, 0, sizeof count);
            for (x = 0; x < ART_W; x++) {
                int light = k->lum[under[y][x].colour & 32767], X = x + dx, Y = y + dy, kind;
                l = under[y][x].whose;
                if (l < 4)
                    count[l]++;
                kind = kind_of(k, l, y, under[y][x].depth);
                if (kind == STILL) {
                    laid++;
                    continue;
                }
                if (over[y][x].whose == ART_SPRITE || kind == WORLD) {
                    int news = over[y][x].whose == ART_SPRITE;
                    if (X < 0 || X >= k->pw)
                        lost_x += news;
                    if (Y < 0 || Y >= k->ph)
                        lost_y += news;
                }
                if (X < 0 || X >= k->pw || Y < 0 || Y >= k->ph || k->whose[Y][X] == UNSEEN)
                    continue;
                if ((k->whose[Y][X] & 7) != l)
                    known++, wrong++;
                else if (kind == WORLD)
                    known++, wrong += size_of(light - k->light[Y][X]) > 36;
            }
            for (l = 0; l < 4; l++)
                k->shows[l][y] = count[l] > 255 ? 255 : count[l];
        }
    }
    k->covered = laid > ART_W * ART_H * 9 / 10;
    if (!k->drawn || (k->jumped && wrong * 4 > known) || (known > 6000 && wrong * 5 > known * 2)) {
        new_scene(k);
        expose(k, measure(n, flat, most(1, total), 0));
        light_now = (Tones){k->lo, k->paper, k->hi};
        k->drawn = 1;
    }
    k->jumped = 0;

    /* Is it time to turn the page? */
    dx = turn_by(k, k->wx - k->px, k->pw - ART_W, k->went_x, k->far_x);
    dy = turn_by(k, k->wy - k->py, k->ph - ART_H, k->went_y, k->far_y);
    /* Somebody's off the edge of it and the game's camera isn't going to them: then have the whole screen on, with what
     * room there is left over on the side you were going. */
    if (lost_x > 40 && k->still_x > SETTLED)
        dx = k->wx - k->px - (k->went_x == 1 ? 0 : k->went_x == 2 ? k->pw - ART_W : k->mx);
    if (lost_y > 40 && k->still_y > SETTLED)
        dy = k->wy - k->py - (k->went_y == 1 ? 0 : k->went_y == 2 ? k->ph - ART_H : k->my);
    if (k->rest > LOOKING && camera(k) == ART_PAGES) {           /* or you've stopped for a look round */
        dx = least(0, k->wx - k->px) + most(0, k->wx - k->px - k->pw + ART_W);
        dy = least(0, k->wy - k->py) + most(0, k->wy - k->py - k->ph + ART_H);
    }
    if (dx || dy)
        shift(k, dx, dy);
    if (off_by(k, light_now) > 40) {         /* somebody's put a light on, or out */
        if (++k->drift > 12 || dx || dy)
            expose(k, light_now);
    } else
        k->drift = 0;
    if (k->roamed >= 8)
        k->wide = camera(k) != ART_FOLLOW && k->pw > ART_W;

    /* Draw in what's new. */
    dx = k->wx - k->px, dy = k->wy - k->py;
    memset(k->mask, 0, sizeof k->mask);
    for (y = 0; y < ART_H; y++)
        for (x = 0; x < ART_W; x++) {
            int light = k->lum[under[y][x].colour & 32767], X = x + dx, Y = y + dy, kind;
            l = under[y][x].whose;
            kind = kind_of(k, l, y, under[y][x].depth);
            k->pic[y][x] = k->lum[over[y][x].colour & 32767];
            if (over[y][x].whose == ART_SPRITE)
                k->mask[y][x] = 1;
            else if (kind == STILL)
                k->mask[y][x] = 2;
            if (kind == STILL || X < 0 || X >= k->pw || Y < 0 || Y >= k->ph)
                continue;
            if (kind == FAR) {
                int mine = l | FAR_OFF;
                if (k->whose[Y][X] == mine && k->rest < AT_REST)
                    continue;                /* it's gone by at its own pace. Leave it */
                k->whose[Y][X] = mine;
            } else
                k->whose[Y][X] = l;
            k->light[Y][X] = light;
        }
    /* A score made of people: they never move, however far you walk, and they keep to the edges. */
    for (i = 0; i < 128; i++)
        if (k->thing[i].still > 24 && k->thing[i].y < ART_H) {
            int x0 = k->thing[i].x, y0 = k->thing[i].y, size = 8 << (k->thing[i].what >> 14);
            if (y0 + size <= 48 || y0 >= 200 || x0 + size <= 40 || x0 >= 216)
                for (y = most(0, y0); y < least(ART_H, y0 + size); y++)
                    for (x = most(0, x0); x < least(ART_W, x0 + size); x++)
                        if (k->mask[y][x] == 1)
                            k->mask[y][x] = 2;
        }
    if (memcmp(was, k->pic, sizeof was)) {
        memcpy(was, k->pic, sizeof was);
        k->quiet = 0;
    }
    return 1;
}

/* ------------------------------------------------------------------ the ink itself */

typedef uint32_t Sums[ART_PH + 1][ART_PW + 1];

static void add_up(const int16_t v[ART_PH][ART_PW], const uint8_t *on, int w, int h, int stride, Sums sum)
{
    int x, y;

    for (y = 0; y < h; y++) {
        uint32_t s = 0;
        for (x = 0; x < w; x++) {
            if (on[y * stride + x])
                s += v[y][x];
            sum[y + 1][x + 1] = sum[y][x + 1] + s;               /* it may wrap, and it doesn't matter */
        }
    }
}

/* How dark each dot is, from 0 for white to 4 for black. `on` says which dots count, and `raw` is how light they were before
 * anybody decided what's paper.
 *
 * A dot of the game's is hardly bigger than one of ink, so there's no room in it for a pattern. Wherever there's a lot going
 * on (bricks, leaves, faces, writing) everything's black or white, whichever it is next to what's round it, and it's a line
 * drawing. Patterns are for the quiet places in between, where there's room. And where two of those meet that come out alike,
 * though they weren't, there's a line between them. */
static void tones(const uint8_t *light, const uint8_t *raw, const uint8_t *on, int w, int h, int stride, uint8_t *level)
{
    static Sums sum, many, busy;
    static int16_t one[ART_PH][ART_PW], v[ART_PH][ART_PW], c[ART_PH][ART_PW], t[ART_PH][ART_PW];
    static uint8_t quiet[ART_PH][ART_PW], plain[ART_PH][ART_PW];
    int x, y;

    for (y = 0; y < h; y++)
        for (x = 0; x < w; x++)
            one[y][x] = 1, v[y][x] = light[y * stride + x];
    add_up(one, on, w, h, stride, many);
    add_up(v, on, w, h, stride, sum);
#define ROUND(S) ((int)(S[y1][x1] - S[y0][x1] - S[y1][x0] + S[y0][x0]))
#define EACH for (y = 0; y < h; y++) { const int y0 = most(0, y - HALO), y1 = least(h, y + HALO + 1); for (x = 0; x < w; x++) { \
        const int x0 = most(0, x - HALO), x1 = least(w, x + HALO + 1); int n; if (!on[y * stride + x]) continue; n = most(1, ROUND(many));
    EACH
            int d = v[y][x] - ROUND(sum) / n;
            c[y][x] = v[y][x] + d * 5 / 8;
            t[y][x] = size_of(d);
    }}
    add_up(t, on, w, h, stride, busy);
    EACH
            quiet[y][x] = ROUND(busy) <= n * BUSY;
            plain[y][x] = clamp((255 - c[y][x] + 32) / 64, 0, 4);
            if (!quiet[y][x])
                plain[y][x] = c[y][x] > 127 ? 0 : 4;
    }}
#undef EACH
#undef ROUND
    for (y = 0; y < h; y++)
        for (x = 0; x < w; x++) {
            const uint8_t *o = on + y * stride + x, *r = raw + y * stride + x, *l = light + y * stride + x;
            int to = plain[y][x], me = *r + 21;
            const int lt = x > 0 && o[-1], rt = x < w - 1 && o[1], up = y > 0 && o[-stride], dn = y < h - 1 && o[stride];
            if (!*o)
                continue;
            if (to > 0 && to < 4 && (lt && plain[y][x - 1] == to) + (rt && plain[y][x + 1] == to) + (up && plain[y - 1][x] == to) + (dn && plain[y + 1][x] == to) < 2)
                to = c[y][x] > 127 ? 0 : 4;  /* a scrap of a pattern's only a speck */
            if (to < 2 && quiet[y][x] && ((lt && r[-1] > me && l[-1] > 159) || (rt && r[1] > me && l[1] > 159)
                || (up && r[-stride] > me && l[-stride] > 159) || (dn && r[stride] > me && l[stride] > 159)))
                to = 4;
            level[y * stride + x] = to;
        }
}

/* Writing that's just floating there: which of the 8 by 8 squares it's in, and which of those have pale letters in them. A
 * square that's full is a box, or a picture, and it'll do as it is, and so will whatever carries on from one: the edge of it,
 * and the corners. Letters have gaps between them. In the dark, only what's pale can be read. */
enum { PLATE = 1, PALE = 2, FULL = 4 };

static void find_writing(const Art *k, int dark, uint8_t plate[ART_H / 8 + 2][ART_W / 8 + 2])
{
    uint8_t right[ART_H / 8 + 2][ART_W / 8 + 2], down[ART_H / 8 + 2][ART_W / 8 + 2];
    int x, y, i, j, more, many = 0;

    memset(plate, 0, (ART_H / 8 + 2) * (ART_W / 8 + 2));
    memset(right, 0, sizeof right), memset(down, 0, sizeof down);
    for (y = 0; y < ART_H / 8; y++)
        for (x = 0; x < ART_W / 8; x++) {
            int n = 0, pale = 0;
            for (i = 0; i < 8; i++)
                for (j = 0; j < 8; j++)
                    if (k->mask[y * 8 + i][x * 8 + j] == 2)
                        n++, pale += k->curve[k->pic[y * 8 + i][x * 8 + j]] > 160;
            for (i = 0; i < 8; i++) {
                right[y + 1][x + 1] += x < ART_W / 8 - 1 && k->mask[y * 8 + i][x * 8 + 7] == 2 && k->mask[y * 8 + i][x * 8 + 8] == 2;
                down[y + 1][x + 1] += y < ART_H / 8 - 1 && k->mask[y * 8 + 7][x * 8 + i] == 2 && k->mask[y * 8 + 8][x * 8 + i] == 2;
            }
            if (n)
                plate[y + 1][x + 1] = n > 52 ? FULL : PLATE | (pale * 100 >= n * 35 ? PALE : 0);
        }
    do                                       /* what touches a box is more box */
        for (more = 0, y = 1; y <= ART_H / 8; y++)
            for (x = 1; x <= ART_W / 8; x++)
                if (plate[y][x] & PLATE && ((plate[y][x - 1] & FULL && right[y][x - 1] > 2) || (plate[y][x + 1] & FULL && right[y][x] > 2)
                    || (plate[y - 1][x] & FULL && down[y - 1][x] > 2) || (plate[y + 1][x] & FULL && down[y][x] > 2)))
                    plate[y][x] = FULL, more = 1;
    while (more);
    for (y = 1; y <= ART_H / 8; y++)
        for (x = 1; x <= ART_W / 8; x++) {
            if (plate[y][x] & FULL || (dark && !(plate[y][x] & PALE)))
                plate[y][x] = 0;
            many += plate[y][x] != 0;
        }
    if (many * 100 > ART_H / 8 * ART_W / 8 * 35)                 /* that's not writing, it's weather */
        memset(plate, 0, (ART_H / 8 + 2) * (ART_W / 8 + 2));
}

static const uint8_t INK[5][2][2] = {{{0, 0}, {0, 0}}, {{1, 0}, {0, 0}}, {{1, 0}, {0, 1}}, {{1, 1}, {0, 1}}, {{1, 1}, {1, 1}}};

void art_ink(Art *k, uint8_t *out, int stride)
{
    static uint8_t light[ART_PH][ART_PW], on[ART_PH][ART_PW], level[ART_PH][ART_PW];
    static uint8_t mine[ART_H][ART_W], mlight[ART_H][ART_W], mlevel[ART_H][ART_W], olevel[ART_H][ART_W], laid[ART_H][ART_W];
    static uint8_t dot[ART_DH + 2][ART_DW + 2], who[ART_DH + 2][ART_DW + 2];
    uint8_t plate[ART_H / 8 + 2][ART_W / 8 + 2];
    static const uint8_t SHADE[3][5] = {{0, 1, 2, 3, 4}, {0, 0, 1, 3, 4}, {0, 0, 0, 4, 4}};
    const uint8_t *shade = SHADE[k->shades];
    int x, y, dx = k->covered ? k->mx : k->wx - k->px, dy = k->covered ? k->my : k->wy - k->py, dark = !k->paper;

    for (y = 0; y < k->ph; y++)
        for (x = 0; x < k->pw; x++) {
            int who = k->whose[y][x], v;
            on[y][x] = who != UNSEEN && !k->covered;
            if (!on[y][x])
                continue;
            v = k->curve[k->light[y][x]];
            if (who & FAR_OFF && !dark && v > 20)
                v = 255 - (255 - v) * 7 / 16;
            light[y][x] = v;
        }
    tones(light[0], k->light[0], on[0], k->pw, k->ph, ART_PW, level[0]);
    for (y = 0; y < ART_H; y++)
        for (x = 0; x < ART_W; x++) {
            mlight[y][x] = k->curve[k->pic[y][x]];
            mine[y][x] = k->mask[y][x] == 1;
            laid[y][x] = k->mask[y][x] == 2 || (k->covered && !mine[y][x]);            /* a menu over everything is all there is */
        }
    tones(mlight[0], k->pic[0], mine[0], ART_W, ART_H, ART_W, mlevel[0]);
    tones(mlight[0], k->pic[0], laid[0], ART_W, ART_H, ART_W, olevel[0]);

    for (y = 0; y < ART_H; y++)              /* everybody gets an edge */
        for (x = 0; x < ART_W; x++)
            if (mine[y][x] && mlevel[y][x] < 3 && ((x && !k->mask[y][x - 1]) || (x < ART_W - 1 && !k->mask[y][x + 1]) || (y && !k->mask[y - 1][x])
                || (y < ART_H - 1 && !k->mask[y + 1][x])))
                mlevel[y][x] = 4;
    find_writing(k, dark, plate);

    /* In dots of ink now: first the page, then who's on it, then what's laid over both */
    memset(who, 0, sizeof who);
    for (y = 0; y < k->dh; y++) {
        int py = y * k->down / k->up, sy = py - dy, oy = py - k->my;
        uint8_t *d = dot[y + 1] + 1, *w = who[y + 1] + 1;
        for (x = 0; x < k->dw; x++) {
            int px = x * k->down / k->up, sx = px - dx, ox = px - k->mx, v;
            if (px >= k->pw || py >= k->ph || !on[py][px])
                d[x] = !(x % 16) && !(y % 16);                       /* paper, with a dot grid on it */
            else
                d[x] = INK[shade[level[py][px]]][y & 1][x & 1];
            if (sy >= 0 && sy < ART_H && sx >= 0 && sx < ART_W && mine[sy][sx]) {
                v = mlevel[sy][sx];
                d[x] = k->shades == ART_WOODCUT ? v > 2 : INK[v == 1 ? 0 : v][y & 1][x & 1], w[x] = 1;
            }
            if (oy < 0 || oy >= ART_H || ox < 0 || ox >= ART_W)
                continue;
            if ((v = plate[oy / 8 + 1][ox / 8 + 1]))             /* black on white, or in the dark white on black */
                w[x] = dark ? 0 : 2;
            if (v & PALE)
                d[x] = (laid[oy][ox] && k->curve[k->pic[oy][ox]] > 160) != dark;
            else if (laid[oy][ox])
                d[x] = INK[shade[olevel[oy][ox]]][y & 1][x & 1], w[x] = v && dark ? 0 : 2;
            else if (v)
                d[x] = 0;
        }
    }
    for (y = 0; y < k->dh; y++) {
        const uint8_t *w = who[y + 1] + 1, *up = who[y] + 1, *dn = who[y + 2] + 1, *d = dot[y + 1] + 1;
        uint8_t *row = out + y * stride;
        memset(row, 0, stride);
        for (x = 0; x < k->dw; x++) {
            int v = d[x];
            if (!w[x] && (w[x - 1] | w[x + 1] | up[x] | dn[x]))
                v = 0;                       /* the white line round them */
            if (v)
                row[x >> 3] |= 0x80 >> (x & 7);
        }
    }
}

void art_shades(Art *k, uint8_t out[ART_H][ART_W])
{
    int x, y;

    for (y = 0; y < ART_H; y++)
        for (x = 0; x < ART_W; x++)
            out[y][x] = (255 - k->curve[k->pic[y][x]] + 42) / 85;
}

void art_news(const Art *k, ArtNews *n)
{
    int l, i;

    memset(n, 0, sizeof *n);
    n->scenes = k->scenes, n->turns = k->turns, n->holds = k->holds;
    n->quiet = k->quiet, n->wide = k->wide && !k->covered, n->watching = k->watching;
    n->world = k->world, n->x = k->wx, n->y = k->wy, n->page_x = k->px, n->page_y = k->py;
    for (l = 0; l < 4; l++)
        for (i = 0; i < 4; i++) {
            int y = i * ART_H / 4 + ART_H / 8;
            n->kinds[l][i] = k->there[y] >> l & 1 ? "wsfa"[kind_of(k, l, y, 255)] : '-';
        }
}
