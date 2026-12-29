/*
 * ghostboo: a Game Boy at the other end of a pipe.
 *
 *     ghostboo cartridge.gb cartridge.sav folder width height scale
 *
 * `width` and `height` are the page, in the game's own dots (160 by 144, or as
 * much as 200 by 150), and `scale` how many dots of ink to one of those. Time
 * only passes in here when it's told to. A command is a letter and its bytes:
 *
 *   T n keys       n pictures' worth of time, with these keys held
 *   G n keys after ahead      the same, but draw the page as it'll be `ahead` pictures from now, if `after` are the keys
 *                  that stay held. Nothing's any different for having looked
 *   U n keys most  the same, then let go and carry on until the page settles, up to `most` tens of pictures in all
 *   O what value   0 the camera, 1 the shades
 *   S slot         write everything down (folder/slot0.state and so on)
 *   L slot         and go back to it
 *   R n            go back n half seconds, as far as they're remembered
 *   X              switch it off and on again
 *   B              put the cartridge's own save on the card now
 *   P              the picture as it is: 160 by 144 shades, a byte each
 *   M lo hi        a byte of its memory, in `spare`. For the tests
 *   Q              stop
 *
 * Every answer starts with a Reply. Then, for everything but P, comes the page:
 * rows of bits, 1 for black, padded to whole bytes.
 */
#include "gb.h"
#include "ink.h"
#include "printer.h"
#include "state.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define REWIND 120                           /* half seconds */

typedef struct __attribute__((packed)) {
    char magic[2];
    uint8_t flags;                           /* 1 wide, 2 dark, 4 stuck, 8 colour, 16 can save, 32 a cartridge we don't know, 64 the game's got the camera */
    uint8_t quiet;                           /* pictures since anything changed, up to 255 */
    uint32_t pictures, prints, turns, scenes, holds, ran;
    uint8_t ok, behind, saves, spare;        /* did that work, half seconds you can go back, times the card's been written to */
    char title[17];
    uint8_t pad[15];
} Reply;

static GB g;
static Ink ink;
static Printer printer;
static uint8_t *bits, *rom;
static int width, height, scale, stride;
static const char *save_path, *folder;
static uint8_t quiet, saves, ok = 1, peeked;
static uint32_t ran, dirty_at;
static int dirty;
static double wall, owed;                    /* the clock in the cartridge, and how far behind ours it is */

static struct { uint8_t *at; uint32_t n; } past[REWIND];
static int past_at, past_n, since;

static uint32_t at, looked;                  /* pictures' worth of time gone by, and how much of it the page has been shown */
static GB kept;                              /* how things are, while the page is being shown how they're going to be */
static uint32_t kept_at;
static int ahead;

static double now(void)
{
    struct timespec t;

    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* ------------------------------------------------------------------ files */

static int write_file(const char *path, const void *a, size_t n, const void *b, size_t m)       /* all of it or none of it */
{
    char tmp[4096];
    FILE *f;
    int good;

    if ((size_t)snprintf(tmp, sizeof tmp, "%s.part", path) >= sizeof tmp || !(f = fopen(tmp, "wb")))
        return 0;
    good = fwrite(a, 1, n, f) == n && (!m || fwrite(b, 1, m, f) == m) && !fflush(f) && !fsync(fileno(f));
    good = !fclose(f) && good;
    if (good && !rename(tmp, path))
        return 1;
    unlink(tmp);
    return 0;
}

static uint8_t *read_file(const char *path, long *size)
{
    FILE *f = fopen(path, "rb");
    uint8_t *p = NULL;

    if (!f)
        return NULL;
    if (!fseek(f, 0, SEEK_END) && (*size = ftell(f)) >= 0 && *size <= 0x2000000 && !fseek(f, 0, SEEK_SET) && (p = malloc(*size + 1)))
        if (fread(p, 1, *size, f) != (size_t)*size) {
            free(p);
            p = NULL;
        }
    fclose(f);
    return p;
}

/* The cartridge's own memory, as every other emulator keeps it: just the bytes, and after them, if it has a clock, the
 * clock as ten numbers and when that was. */
static void put_battery(void)
{
    uint32_t c[12] = {0};
    int64_t t = time(NULL);
    int i;

    if (!g.cart_battery || !dirty)
        return;
    for (i = 0; i < 5; i++)
        c[i] = g.rtc[i], c[i + 5] = g.rtc_was[i];
    memcpy(c + 10, &t, 8);
    if (write_file(save_path, g.ram, g.ram_size, c, g.cart_rtc ? 48 : 0))
        dirty = 0, saves++;
    else
        ok = 0;
}

static void get_battery(void)
{
    long n;
    uint8_t *p = g.cart_battery ? read_file(save_path, &n) : NULL;
    uint32_t c[12] = {0};
    int64_t t;
    int i;

    if (!p)
        return;
    memcpy(g.ram, p, n < (long)g.ram_size ? n : (long)g.ram_size);
    if (g.cart_rtc && n >= (long)g.ram_size + 44) {
        memcpy(c, p + g.ram_size, n - g.ram_size < 48 ? n - g.ram_size : 48);
        for (i = 0; i < 5; i++)
            g.rtc[i] = c[i], g.rtc_was[i] = c[i + 5];
        memcpy(&t, c + 10, 8);
        t = time(NULL) - t;
        if (t > 0 && t < 86400LL * 3660)
            gb_clock_skip(&g, t);
    }
    free(p);
}

static uint8_t scratch[STATE_MOST];

static int put_state(int slot)
{
    char path[4096];
    int64_t t = time(NULL);
    uint32_t n = state_save(&g, scratch, sizeof scratch);

    snprintf(path, sizeof path, "%s/slot%d.state", folder, slot);
    return n && write_file(path, &t, 8, scratch, n);
}

static int get_state(int slot)
{
    char path[4096];
    long n;
    uint8_t *p;
    int64_t t;
    int good;

    snprintf(path, sizeof path, "%s/slot%d.state", folder, slot);
    if (!(p = read_file(path, &n)))
        return 0;
    good = n > 8 && state_load(&g, p + 8, n - 8);
    if (good) {
        memcpy(&t, p, 8);
        t = time(NULL) - t;
        if (t > 0 && t < 86400LL * 3660)
            gb_clock_skip(&g, t);
        dirty = 1, dirty_at = g.pictures;    /* the cartridge's memory has gone back too */
    }
    free(p);
    return good;
}

/* ------------------------------------------------------------------ time */

static void remember(void)
{
    uint32_t n = state_save(&g, scratch, sizeof scratch);
    uint8_t *p = n ? realloc(past[past_at].at, n) : NULL;

    since = 0;
    if (!p)
        return;
    memcpy(p, scratch, n);
    past[past_at].at = p, past[past_at].n = n;
    past_at = (past_at + 1) % REWIND;
    if (past_n < REWIND)
        past_n++;
}

static int go_back(int n)
{
    if (n > past_n)
        n = past_n;
    if (!n)
        return 0;
    past_at = (past_at - n + REWIND) % REWIND;
    past_n -= n;
    since = 0;
    dirty = 1, dirty_at = g.pictures;
    return state_load(&g, past[past_at].at, past[past_at].n);
}

static void look(void)                       /* a new picture */
{
    static uint8_t was[GB_H][GB_W];
    int32_t x = ink.wx, y = ink.wy;

    ink_look(&ink, &g);
    if (memcmp(was, ink.pix, sizeof was) || x != ink.wx || y != ink.wy)
        quiet = 0;
    else if (quiet < 255)
        quiet++;
    memcpy(was, ink.pix, sizeof was);
}

static void one(uint8_t keys)                /* The page wants to see every picture once, and it may have seen this one before it happened */
{
    int whole = gb_frame(&g, keys);

    if (++at <= looked)
        return;
    looked = at;
    if (whole)
        look();
    else if (quiet < 255)
        quiet++;                             /* the screen's off */
}

/* Ink takes a moment to get where it's going, so a picture of now is a picture of a moment ago by the time it's there.
 * Better to draw the one that'll be right by then: carry on a little with the same keys held, look, and come back
 * (`answer` does that part, when the page is drawn). If you let go in the meantime it was a guess, and only just wrong. */
static void look_ahead(int n, uint8_t keys)
{
    kept = g, kept_at = at, ahead = 1;
    g.link = NULL;                           /* nobody prints anything that hasn't happened */
    while (n-- > 0 && !g.stuck)
        one(keys);
}

static void run(int n, uint8_t keys)
{
    double t = now();

    owed += t - wall;
    wall = t;
    while (n-- > 0 && !g.stuck) {
        one(keys);
        ran++;
        owed -= (double)GB_FRAME / GB_CLOCK;
        if (++since >= 30)
            remember();
        if (g.cart_dirty)
            dirty = 1, dirty_at = g.pictures, g.cart_dirty = 0;
    }
    if (owed >= 1) {                         /* it's been standing still, or running slow */
        gb_clock_skip(&g, (uint32_t)owed);
        owed -= (uint32_t)owed;
    }
    if (dirty && g.pictures - dirty_at > 40)
        put_battery();
}

static void again(void)                      /* the picture's jumped: start the page afresh */
{
    ink_start(&ink);
    quiet = 0;
    looked = at;
}

/* ------------------------------------------------------------------ the pipe */

static void answer(int raw)
{
    Reply r;
    static uint32_t printed;
    int x, y;

    if (!raw)
        ink_dots(&ink, &g, scale, bits, stride);
    if (ahead)
        g = kept, at = kept_at, ahead = 0;   /* that hasn't happened yet */
    memset(&r, 0, sizeof r);
    memcpy(r.magic, "Bo", 2);
    r.flags = (ink.wide && !ink.covered) | (g.lcdc & 0x80 ? 0 : 2) | g.stuck << 2 | g.cgb << 3 | g.cart_battery << 4 | (g.cart == CART_UNKNOWN) << 5 | !ink.yours << 6;
    r.quiet = quiet;
    r.pictures = g.pictures, r.turns = ink.turns, r.scenes = ink.scenes, r.holds = ink.holds, r.ran = ran;
    r.ok = ok, r.behind = past_n, r.saves = saves, r.spare = peeked;
    gb_title(rom, r.title);
    if (printer.prints != printed) {
        char path[4096], head[40];
        printed = printer.prints;
        for (x = 0; x < printer.done * PRINT_W; x++)
            printer.out[x] = 255 - 85 * printer.out[x];
        snprintf(path, sizeof path, "%s/print.pgm", folder);
        snprintf(head, sizeof head, "P5\n%d %d\n255\n", PRINT_W, printer.done);
        write_file(path, head, strlen(head), printer.out, (size_t)printer.done * PRINT_W);
    }
    r.prints = printer.prints;
    fwrite(&r, sizeof r, 1, stdout);
    if (raw)
        for (y = 0; y < GB_H; y++)
            for (x = 0; x < GB_W; x++)
                putchar(PIX(ink.pix[y][x]));
    else
        fwrite(bits, 1, (size_t)stride * height * scale, stdout);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    long size;
    uint32_t full = 0x8000;
    uint8_t *file;
    int c, n, keys, most;

    if (argc != 7) {
        fprintf(stderr, "ghostboo cartridge.gb cartridge.sav folder width height scale\n");
        return 2;
    }
    save_path = argv[2], folder = argv[3];
    width = atoi(argv[4]), height = atoi(argv[5]), scale = atoi(argv[6]);
    if (width < GB_W || width > PAGE_W || height < GB_H || height > PAGE_H || scale < 1 || scale > 8) {
        fprintf(stderr, "that isn't a page\n");
        return 2;
    }
    if (!(file = read_file(argv[1], &size)) || size < 0x150) {
        fprintf(stderr, "couldn't read the cartridge\n");
        return 1;
    }
    while (full < size && full < 0x1000000)
        full <<= 1;
    if (!(rom = malloc(full))) {
        fprintf(stderr, "no room\n");
        return 1;
    }
    memset(rom, 0xFF, full);
    memcpy(rom, file, size < (long)full ? (size_t)size : full);
    free(file);
    stride = (width * scale + 7) / 8;
    bits = malloc((size_t)stride * height * scale);
    g.crowd = 1;
    g.link = printer_byte, g.who = &printer;
    if (!bits || !gb_start(&g, rom, full, 0)) {
        fprintf(stderr, "that isn't a cartridge\n");
        return 1;
    }
    get_battery();
    ink.pw = width, ink.ph = height;
    ink_start(&ink);
    wall = now();
    answer(0);
    while ((c = getchar()) != EOF) {
        ok = 1, ran = 0;
        switch (c) {
        case 'T':
            n = getchar(), keys = getchar();
            run(n, keys);
            break;
        case 'G':
            n = getchar(), keys = getchar(), most = getchar();
            run(n, keys);
            look_ahead(getchar(), most);
            break;
        case 'U':
            n = getchar(), keys = getchar(), most = getchar() * 10;
            run(n, keys);
            for (most -= n; most > 0 && quiet < 12; most--)
                run(1, 0);
            break;
        case 'O':
            n = getchar(), keys = getchar();
            if (n == 0)
                ink.camera = keys;
            else if (n == 1)
                ink.tone = keys;
            break;
        case 'S': ok = put_state(getchar()); break;
        case 'L':
            if ((ok = get_state(getchar())))
                again();
            break;
        case 'R':
            if ((ok = go_back(getchar()))) {
                again();
                run(1, 0);
            }
            break;
        case 'X':
            put_battery();
            {
                static uint8_t ram[sizeof g.ram], rtc[5];
                memcpy(ram, g.ram, sizeof ram), memcpy(rtc, g.rtc, 5);
                gb_start(&g, rom, full, 0);
                memcpy(g.ram, ram, sizeof ram), memcpy(g.rtc, rtc, 5);
            }
            again();
            break;
        case 'B': put_battery(); break;
        case 'M':
            n = getchar(), n |= getchar() << 8;
            peeked = n >= 0xFF80 && n < 0xFFFF ? g.hram[n - 0xFF80] : n >= 0xC000 && n < 0xE000 ? g.wram[n - 0xC000] : 0;
            break;
        case 'P': answer(1); continue;
        case 'Q': put_battery(); return 0;
        default: ok = 0;
        }
        answer(0);
    }
    put_battery();                           /* whoever was at the other end has gone, but the game isn't lost */
    return 0;
}
