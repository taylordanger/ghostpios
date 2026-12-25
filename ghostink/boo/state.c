/*
 * The whole machine, written down, and back again.
 *
 * Every part goes in with its name and its size. So a save from before an
 * update still opens after it: a part that isn't in there keeps the value it
 * has, and one nobody's heard of is stepped over.
 */
#include "state.h"

#include <string.h>

static const char MAGIC[8] = "BOOSAVE1";

typedef struct {
    uint8_t *at, *end;
    int bad;
} Out;

static void out(Out *o, const void *p, uint32_t n)
{
    if ((uint32_t)(o->end - o->at) < n) {
        o->bad = 1;
        return;
    }
    memcpy(o->at, p, n);
    o->at += n;
}

static void name_out(Out *o, const char *name, const void *p, uint32_t n)
{
    uint8_t len = strlen(name);

    out(o, &len, 1);
    out(o, name, len);
    out(o, &n, 4);
    out(o, p, n);
}

/* (name, where, how much of it) for everything that matters. The biggest parts are cut down to what this machine and
 * this cartridge have. */
#define PARTS(X) \
    X(af) X(bc) X(de) X(hl) X(sp) X(pc) X(ime) X(ei) X(halted) X(halt_bug) X(stuck) X(cgb) X(dbl) X(key1) X(oam) X(hram) \
    X(vbk) X(svbk) X(ie) X(ifl) X(p1) X(keys) X(div) X(tima) X(tma) X(tac) X(tima_state) X(late) X(sb) X(sc) X(sbits) X(sclk) \
    X(dma) X(dma_wait) X(dma_on) X(dma_i) X(dma_next) X(dma_src) X(dots) X(lcdc) X(stat) X(scy) X(scx) X(ly) X(lyc) X(bgp) \
    X(obp0) X(obp1) X(wy) X(wx) X(mode) X(int_mode) X(step) X(line) X(first) X(lyc_line) X(stat_line) X(wy_hit) X(wline) \
    X(in_win) X(lx) X(win_from) X(vram_shut) X(oam_shut) X(cmp) X(wait) X(draw_len) X(objs) X(obj_n) X(obj_seen) X(oline) \
    X(oattr) X(bcps) X(ocps) X(bgpal) X(objpal) X(opri) X(hdma_src) X(hdma_dst) X(hdma_len) X(hdma_on) X(ff72) X(ff73) \
    X(ff74) X(ff75) X(snd_on) X(seq) X(nr50) X(nr51) X(nr10) X(sweep_t) X(sweep_on) X(sweep_neg) X(wave_vol) X(wave_buf) \
    X(nr43) X(wave_fresh) X(regs) X(wave) X(sweep_f) X(lfsr) X(snd_dots) X(cart_ram_on) X(cart_mode) X(cart_hi) X(cart_lo) \
    X(rtc) X(rtc_was) X(rtc_sel) X(rtc_latch) X(rtc_dots)
#define VOICE(X) X(on) X(dac) X(len_on) X(duty) X(pos) X(vol) X(env_t) X(env_up) X(env_n) X(vol0) X(len) X(freq) X(t)

uint32_t state_save(GB *g, uint8_t *to, uint32_t room)
{
    Out o = {to, to + room, 0};
    char voice[16];
    int i;

    out(&o, MAGIC, 8);
    out(&o, g->rom + 0x134, 0x1C);           /* whose it is */
#define X(f) name_out(&o, #f, &g->f, sizeof g->f);
    PARTS(X)
#undef X
#define X(f) voice[1] = 0; strcat(voice, "." #f); name_out(&o, voice, &g->v[i].f, sizeof g->v[i].f);
    for (i = 0; i < 4; i++) {
        voice[0] = '0' + i;
        VOICE(X)
    }
#undef X
    name_out(&o, "vram", g->vram, g->cgb ? 0x4000 : 0x2000);
    name_out(&o, "wram", g->wram, g->cgb ? 0x8000 : 0x2000);
    if (g->ram_size)
        name_out(&o, "ram", g->ram, g->ram_size);
    out(&o, "", 1);
    return o.bad ? 0 : o.at - to;
}

static int take(const char *name, uint8_t len, const uint8_t *from, uint32_t n, const char *mine, void *to, uint32_t room)
{
    if (len != strlen(mine) || memcmp(name, mine, len))
        return 0;
    memcpy(to, from, n < room ? n : room);
    return 1;
}

int state_load(GB *g, const uint8_t *from, uint32_t size)
{
    const uint8_t *p = from, *end = from + size;
    char voice[16];

    if (size < 8 + 0x1C + 1 || memcmp(p, MAGIC, 8) || memcmp(p + 8, g->rom + 0x134, 0x1C))
        return 0;
    /* Look right through it before touching anything: half a save is worse than none. */
    for (p += 8 + 0x1C; p < end && *p;) {
        uint32_t n;
        if (end - p < 1 + *p + 4)
            return 0;
        memcpy(&n, p + 1 + *p, 4);
        p += 1 + *p + 4;
        if ((uint32_t)(end - p) < n)
            return 0;
        p += n;
    }
    if (p >= end)
        return 0;
    for (p = from + 8 + 0x1C; *p;) {
        uint8_t len = *p;
        const char *name = (const char *)p + 1;
        uint32_t n;
        memcpy(&n, p + 1 + len, 4);
        p += 1 + len + 4;
#define X(f) if (take(name, len, p, n, #f, &g->f, sizeof g->f)) goto next;
        PARTS(X)
#undef X
        if (len > 2 && name[0] >= '0' && name[0] < '4' && len < sizeof voice) {
            GBVoice *v = &g->v[name[0] - '0'];
#define X(f) if (take(name + 2, len - 2, p, n, #f, &v->f, sizeof v->f)) goto next;
            VOICE(X)
#undef X
        }
        if (take(name, len, p, n, "vram", g->vram, sizeof g->vram) || take(name, len, p, n, "wram", g->wram, sizeof g->wram))
            goto next;
        take(name, len, p, n, "ram", g->ram, g->ram_size);
    next:
        p += n;
    }
    /* A save from somewhere else could say anything. These are used to find our way round, so they have to make sense. */
    g->line = g->line > 153 ? 0 : g->line;
    g->lx = g->lx > GB_W ? GB_W : g->lx;
    g->step = g->step > 13 ? 0 : g->step;
    g->obj_n = g->obj_n > 40 ? 40 : g->obj_n;
    g->dma_i = g->dma_i > 159 ? 0 : g->dma_i;
    g->svbk &= 7, g->vbk &= 1, g->bcps &= 0xBF, g->ocps &= 0xBF, g->seq &= 7;
    for (int i = 0; i < 40; i++)
        g->objs[i] = g->objs[i] > 39 ? 0 : g->objs[i];
    for (int i = 0; i < 4; i++)
        g->v[i].pos &= 31, g->v[i].duty &= 3, g->v[i].freq &= 2047;
    gb_rewire(g);
    return 1;
}
