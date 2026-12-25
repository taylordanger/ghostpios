/*
 * The sound: two square waves, a wavetable and some noise. See gb.h.
 *
 * Games look at these registers whether or not anybody's listening, so this
 * runs even with no speaker. With `snd_rate` set it leaves samples in `snd`.
 */
#include "gb.h"

#include <string.h>

static const uint8_t DUTY[4] = {0x01, 0x81, 0x87, 0x7E};
static const uint8_t UNREAD[0x17] = {0x80, 0x3F, 0x00, 0xFF, 0xBF, 0xFF, 0x3F, 0x00, 0xFF, 0xBF, 0x7F, 0xFF,
                                     0x9F, 0xFF, 0xBF, 0xFF, 0xFF, 0x00, 0x00, 0xBF, 0x00, 0x00, 0x70};

static int period(GB *g, int i)
{
    static const uint8_t DIV[8] = {8, 16, 32, 48, 64, 80, 96, 112};

    if (i < 2)
        return (2048 - g->v[i].freq) * 4;
    if (i == 2)
        return (2048 - g->v[2].freq) * 2;
    return DIV[g->nr43 & 7] << (g->nr43 >> 4);
}

static void beat(GB *g, int i)               /* a voice's timer has run out: on to the next step of its wave */
{
    GBVoice *v = &g->v[i];

    v->t += period(g, i);
    if (i < 2)
        v->pos = (v->pos + 1) & 7;
    else if (i == 2) {
        v->pos = (v->pos + 1) & 31;
        g->wave_buf = g->wave[v->pos >> 1];
        g->wave_fresh = 1;
    } else if (g->nr43 >> 4 < 14) {
        int bit = (g->lfsr ^ g->lfsr >> 1) & 1;
        g->lfsr = g->lfsr >> 1 | bit << 14;
        if (g->nr43 & 8)
            g->lfsr = (g->lfsr & ~0x40) | bit << 6;
    }
}

static int level(GB *g, int i)
{
    GBVoice *v = &g->v[i];

    if (!v->on)
        return 0;
    if (i < 2)
        return DUTY[v->duty] >> (7 - v->pos) & 1 ? v->vol : 0;
    if (i == 2)
        return g->wave_vol ? (v->pos & 1 ? g->wave_buf & 15 : g->wave_buf >> 4) >> (g->wave_vol - 1) : 0;
    return g->lfsr & 1 ? 0 : v->vol;
}

static void mix(GB *g, int dots)             /* add up what's sounding for so many dots, and pour out samples as they fill */
{
    int i, l = 0, r = 0;

    for (i = 0; i < 4; i++)
        if (g->v[i].dac) {
            int a = 15 - 2 * level(g, i);
            if (g->nr51 >> (4 + i) & 1)
                l += a;
            if (g->nr51 >> i & 1)
                r += a;
        }
    l *= (g->nr50 >> 4 & 7) + 1;
    r *= (g->nr50 & 7) + 1;
    while (dots > 0) {
        int64_t left = (int64_t)GB_CLOCK - g->snd_acc;
        int n = (int)((left + g->snd_rate - 1) / g->snd_rate);
        if (n > dots)
            n = dots;
        g->snd_l += l * n, g->snd_r += r * n, g->snd_w += n;
        g->snd_acc += n * g->snd_rate;
        dots -= n;
        if (g->snd_acc >= GB_CLOCK) {
            float a = (float)g->snd_l / g->snd_w, b = (float)g->snd_r / g->snd_w, x, y;
            g->snd_acc -= GB_CLOCK;
            g->snd_l = g->snd_r = g->snd_w = 0;
            x = a - g->cap_l, y = b - g->cap_r;                         /* a real one has a capacitor on the way out */
            g->cap_l = a - x * 0.996f, g->cap_r = b - y * 0.996f;
            if (g->snd_n + 2 <= sizeof g->snd / sizeof g->snd[0]) {
                g->snd[g->snd_n++] = (int16_t)(x * 48);
                g->snd[g->snd_n++] = (int16_t)(y * 48);
            }
        }
    }
}

void apu_run(GB *g)
{
    int i, n = g->snd_dots;

    g->snd_dots = 0;
    if (!g->snd_on) {
        if (g->snd_rate)
            mix(g, n);
        return;
    }
    while (n > 0) {
        int d = n;
        if (g->snd_rate)                     /* a voice at a time won't do if they're to be heard together */
            for (i = 0; i < 4; i++)
                if (g->v[i].on && g->v[i].t < d)
                    d = g->v[i].t > 0 ? g->v[i].t : 1;
        if (g->snd_rate)
            mix(g, d);
        g->wave_fresh = 0;
        for (i = 0; i < 4; i++)
            if (g->v[i].on) {
                g->v[i].t -= d;
                while (g->v[i].t <= 0) {
                    beat(g, i);
                    if (i == 2 && g->v[2].t < period(g, 2) - 1)
                        g->wave_fresh = 0;   /* long enough ago that it's put the byte down again */
                }
            }
        n -= d;
    }
}

/* ------------------------------------------------------------------ 512 times a second */

static int swept(GB *g)
{
    int by = g->sweep_f >> (g->nr10 & 7), f;

    if (g->nr10 & 8)
        g->sweep_neg = 1;
    f = g->nr10 & 8 ? g->sweep_f - by : g->sweep_f + by;
    if (f > 2047)
        g->v[0].on = 0;
    return f;
}

static void count_down(GB *g, int i)
{
    GBVoice *v = &g->v[i];

    if (v->len_on && v->len && !--v->len)
        v->on = 0;
}

void apu_tick(GB *g)
{
    int i;

    apu_run(g);
    if (!g->snd_on)
        return;
    if (!(g->seq & 1))
        for (i = 0; i < 4; i++)
            count_down(g, i);
    if ((g->seq & 3) == 2 && !--g->sweep_t) {
        g->sweep_t = g->nr10 >> 4 & 7 ? g->nr10 >> 4 & 7 : 8;
        if (g->sweep_on && g->nr10 >> 4 & 7) {
            int f = swept(g);
            if (f < 2048 && g->nr10 & 7) {
                g->sweep_f = g->v[0].freq = f;
                swept(g);
            }
        }
    }
    if (g->seq == 7)
        for (i = 0; i < 4; i++) {
            GBVoice *v = &g->v[i];
            if (i == 2 || !v->env_n || --v->env_t)
                continue;
            v->env_t = v->env_n;
            if (v->env_up ? v->vol < 15 : v->vol > 0)
                v->vol += v->env_up ? 1 : -1;
        }
    g->seq = (g->seq + 1) & 7;
}

/* ------------------------------------------------------------------ registers */

uint8_t apu_rd(GB *g, uint8_t r)
{
    int i;
    uint8_t v;

    apu_run(g);
    if (r >= 0x30) {
        if (!g->v[2].on)
            return g->wave[r - 0x30];
        return g->cgb || g->wave_fresh ? g->wave[g->v[2].pos >> 1] : 0xFF;
    }
    if (r >= 0x27)
        return 0xFF;
    if (r == 0x26) {
        v = g->snd_on << 7 | 0x70;
        for (i = 0; i < 4; i++)
            v |= g->v[i].on << i;
        return v;
    }
    return (r == 0x24 ? g->nr50 : r == 0x25 ? g->nr51 : g->regs[r - 0x10]) | UNREAD[r - 0x10];
}

static void go(GB *g, int i, uint8_t val)    /* the last register of a voice: how high, how long, and "now" */
{
    static const uint16_t FULL[4] = {64, 64, 256, 64};
    GBVoice *v = &g->v[i];
    int half = g->seq & 1;                   /* the next tick isn't one that counts lengths down */

    if (i < 3)
        v->freq = (v->freq & 255) | (val & 7) << 8;
    if (val & 0x40 && !v->len_on && half && v->len && !--v->len && !(val & 0x80))
        v->on = 0;
    v->len_on = val >> 6 & 1;
    if (!(val & 0x80))
        return;
    if (i == 2 && v->on && !g->cgb && v->t <= 2 && v->t > 0) {          /* starting it again just as it reads spoils the first bytes */
        int at = ((v->pos + 1) & 31) >> 1;
        if (at < 4)
            g->wave[0] = g->wave[at];
        else
            memmove(g->wave, g->wave + (at & ~3), 4);
    }
    v->on = v->dac;
    if (!v->len) {
        v->len = FULL[i];
        if (v->len_on && half)
            v->len--;
    }
    v->vol = v->vol0;
    v->env_t = v->env_n ? v->env_n : 8;
    if (i < 2)
        v->t = (v->t & 3) + period(g, i);
    else if (i == 2)
        v->t = period(g, i) + 6, v->pos = 0;
    else
        v->t = period(g, i), g->lfsr = 0x7FFF;
    if (i == 0) {
        g->sweep_f = v->freq;
        g->sweep_t = g->nr10 >> 4 & 7 ? g->nr10 >> 4 & 7 : 8;
        g->sweep_on = (g->nr10 & 0x77) != 0;
        g->sweep_neg = 0;
        if (g->nr10 & 7)
            swept(g);
    }
}

void apu_wr(GB *g, uint8_t r, uint8_t val)
{
    int i, n;
    GBVoice *v;

    apu_run(g);
    if (r >= 0x30) {
        if (!g->v[2].on)
            g->wave[r - 0x30] = val;
        else if (g->cgb || g->wave_fresh)
            g->wave[g->v[2].pos >> 1] = val;
        return;
    }
    if (r > 0x26)
        return;
    if (r == 0x26) {
        if (g->snd_on && !(val & 0x80)) {    /* off: everything's forgotten, bar the lengths on the older machine */
            uint16_t len[4];
            for (i = 0; i < 4; i++)
                len[i] = g->v[i].len;
            memset(g->v, 0, sizeof g->v);
            memset(g->regs, 0, sizeof g->regs);
            for (i = 0; i < 4 && !g->cgb; i++)
                g->v[i].len = len[i];
            g->nr10 = g->nr43 = g->nr50 = g->nr51 = g->wave_vol = 0;
        } else if (!g->snd_on && val & 0x80) {
            g->seq = 0;
            g->wave_buf = 0;
        }
        g->snd_on = val >> 7;
        return;
    }
    i = (r - 0x10) / 5, n = (r - 0x10) % 5;
    v = &g->v[i < 4 ? i : 0];
    if (!g->snd_on) {
        if (!g->cgb && i < 4 && n == 1)
            v->len = i == 2 ? 256 - val : 64 - (val & 63);
        return;
    }
    if (r == 0x24) { g->nr50 = val; return; }
    if (r == 0x25) { g->nr51 = val; return; }
    g->regs[r - 0x10] = val;
    switch (n) {
    case 0:
        if (i == 0) {
            if (g->nr10 & 8 && !(val & 8) && g->sweep_neg)
                v->on = 0;
            g->nr10 = val;
        } else if (i == 2) {
            v->dac = val >> 7;
            if (!v->dac)
                v->on = 0;
        }
        break;
    case 1:
        v->len = i == 2 ? 256 - val : 64 - (val & 63);
        v->duty = val >> 6;
        break;
    case 2:
        if (i == 2) {
            g->wave_vol = val >> 5 & 3;
            break;
        }
        v->vol0 = val >> 4, v->env_up = val >> 3 & 1, v->env_n = val & 7;
        v->dac = (val & 0xF8) != 0;
        if (!v->dac)
            v->on = 0;
        break;
    case 3:
        if (i == 3)
            g->nr43 = val;
        else
            v->freq = (v->freq & 0x700) | val;
        break;
    case 4:
        go(g, i, val);
        break;
    }
}
