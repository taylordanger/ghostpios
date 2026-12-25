/*
 * The processor, the memory, the timers and the cartridge. See gb.h.
 *
 * Everything in the machine moves in steps of four dots, one for each time the
 * processor touches memory or stops to think. So nothing here counts cycles in
 * a table: `cycle` is called where the real one spends a step, and the timers,
 * the picture and the sound come along with it.
 */
#include "gb.h"

#include <string.h>

#define ZF 0x80
#define NF 0x40
#define HF 0x20
#define CF 0x10

/* ------------------------------------------------------------------ the cartridge */

static void cart_wire(GB *g)                 /* where the switchable parts are showing */
{
    uint32_t banks = g->rom_size >> 14, lo = 0, hi = 1, ram = 0;

    switch (g->cart) {
    case CART_PLAIN:
    case CART_UNKNOWN:
        break;
    case CART_MBC1:
        hi = (g->cart_lo & 31 ? g->cart_lo & 31 : 1) | g->cart_hi << 5;
        if (g->cart_mode)
            lo = g->cart_hi << 5, ram = g->cart_hi;
        break;
    case CART_MBC1M:                         /* several games in one box */
        hi = ((g->cart_lo & 31 ? g->cart_lo : 1) & 15) | g->cart_hi << 4;
        if (g->cart_mode)
            lo = g->cart_hi << 4;
        break;
    case CART_MBC2:
        hi = g->cart_lo & 15 ? g->cart_lo & 15 : 1;
        break;
    case CART_MBC3:
        hi = g->cart_lo ? g->cart_lo : 1;
        ram = g->cart_hi & 7;
        break;
    case CART_MBC5:
        hi = g->cart_lo;
        ram = g->cart_hi & 15;
        break;
    case CART_HUC1:
        hi = g->cart_lo & 63 ? g->cart_lo & 63 : 1;
        ram = g->cart_hi & 3;
        break;
    }
    g->rom0 = (lo & (banks - 1)) << 14;
    g->romx = (hi & (banks - 1)) << 14;
    g->ram_at = g->ram_size ? (ram << 13) & (g->ram_size - 1) : 0;
}

static void rtc_second(GB *g)
{
    uint8_t *r = g->rtc;

    if (r[0] != 59) { r[0] = (r[0] + 1) & 63; return; }
    r[0] = 0;
    if (r[1] != 59) { r[1] = (r[1] + 1) & 63; return; }
    r[1] = 0;
    if (r[2] != 23) { r[2] = (r[2] + 1) & 31; return; }
    r[2] = 0;
    if (++r[3])
        return;
    if (r[4] & 1)
        r[4] = (r[4] & 0xFE) | 0x80;         /* 512 days. It gives up counting and says so */
    else
        r[4] |= 1;
}

void gb_clock_skip(GB *g, uint32_t seconds)
{
    if (!g->cart_rtc || g->rtc[4] & 0x40)
        return;
    while (seconds >= 86400) {               /* a day at a time, if it's been a while */
        uint8_t s = g->rtc[0], m = g->rtc[1], h = g->rtc[2];
        g->rtc[0] = g->rtc[1] = 59, g->rtc[2] = 23;
        rtc_second(g);
        g->rtc[0] = s, g->rtc[1] = m, g->rtc[2] = h;
        seconds -= 86400;
    }
    while (seconds--)
        rtc_second(g);
}

static uint8_t ram_rd(GB *g, uint16_t a)
{
    if (g->cart == CART_HUC1 && !g->cart_ram_on)
        return 0xC0;                         /* its infrared eye, which sees nothing */
    if (!g->cart_ram_on)
        return 0xFF;
    if (g->cart == CART_MBC2)
        return g->ram[a & 0x1FF] | 0xF0;
    if (g->cart == CART_MBC3 && g->cart_hi >= 8)
        return g->cart_rtc && g->cart_hi <= 12 ? g->rtc_was[g->cart_hi - 8] : 0xFF;
    if (!g->ram_size)
        return 0xFF;
    return g->ram[(g->ram_at | (a & 0x1FFF)) & (g->ram_size - 1)];
}

static void ram_wr(GB *g, uint16_t a, uint8_t v)
{
    static const uint8_t mask[5] = {63, 63, 31, 255, 0xC1};
    uint8_t *at;

    if (!g->cart_ram_on)
        return;
    if (g->cart == CART_MBC3 && g->cart_hi >= 8) {
        if (g->cart_rtc && g->cart_hi <= 12) {
            if (g->cart_hi == 8)
                g->rtc_dots = 0;
            g->rtc[g->cart_hi - 8] = g->rtc_was[g->cart_hi - 8] = v & mask[g->cart_hi - 8];
            g->cart_dirty = 1;
        }
        return;
    }
    if (g->cart == CART_MBC2)
        at = &g->ram[a & 0x1FF], v &= 15;
    else if (g->ram_size)
        at = &g->ram[(g->ram_at | (a & 0x1FFF)) & (g->ram_size - 1)];
    else
        return;
    if (*at != v)
        *at = v, g->cart_dirty = 1;
}

static void cart_wr(GB *g, uint16_t a, uint8_t v)
{
    switch (g->cart) {
    case CART_PLAIN:
    case CART_UNKNOWN:
        return;
    case CART_MBC1:
    case CART_MBC1M:
        if (a < 0x2000)
            g->cart_ram_on = (v & 15) == 10;
        else if (a < 0x4000)
            g->cart_lo = v & 31;
        else if (a < 0x6000)
            g->cart_hi = v & 3;
        else
            g->cart_mode = v & 1;
        break;
    case CART_MBC2:
        if (a >= 0x4000)
            return;
        if (a & 0x100)
            g->cart_lo = v & 15;
        else
            g->cart_ram_on = (v & 15) == 10;
        break;
    case CART_MBC3:
        if (a < 0x2000)
            g->cart_ram_on = (v & 15) == 10;
        else if (a < 0x4000)
            g->cart_lo = g->rom_size > 0x200000 ? v : v & 127;
        else if (a < 0x6000)
            g->cart_hi = v & 15;
        else {
            if (g->rtc_latch == 0 && v == 1)
                memcpy(g->rtc_was, g->rtc, 5);
            g->rtc_latch = v;
        }
        break;
    case CART_MBC5:
        if (a < 0x2000)
            g->cart_ram_on = v == 10;
        else if (a < 0x3000)
            g->cart_lo = (g->cart_lo & 0x100) | v;
        else if (a < 0x4000)
            g->cart_lo = (g->cart_lo & 0xFF) | (v & 1) << 8;
        else if (a < 0x6000)
            g->cart_hi = v & 15;
        break;
    case CART_HUC1:
        if (a < 0x2000)
            g->cart_ram_on = (v & 15) != 14;
        else if (a < 0x4000)
            g->cart_lo = v & 63;
        else if (a < 0x6000)
            g->cart_hi = v & 3;
        break;
    }
    cart_wire(g);
}

/* ------------------------------------------------------------------ the clocks */

static void tima_up(GB *g)
{
    if (!++g->tima)
        g->tima_state = 1;                   /* it reads 0 for one step before it's topped up */
}

static const uint16_t TIMA_BIT[4] = {1 << 9, 1 << 3, 1 << 5, 1 << 7};

static void div_set(GB *g, uint16_t v)       /* the one counter everything slow hangs off, by a bit of it going from 1 to 0 */
{
    uint16_t fell = g->div & ~v;

    g->div = v;
    if (g->tac & 4 && fell & TIMA_BIT[g->tac & 3])
        tima_up(g);
    if (fell & (g->dbl ? 0x2000 : 0x1000))
        apu_tick(g);
}

static void serial_run(GB *g)
{
    if (!g->sbits)
        return;
    g->sclk += 4;
    if (g->sclk < (g->cgb && g->sc & 2 ? 16 : 512))
        return;
    g->sclk = 0;
    if (--g->sbits)
        return;
    g->sb = g->link ? g->link(g->who, g->sb) : 0xFF;
    g->sc &= 0x7F;
    g->ifl |= 8;
    g->late |= 8;
}

static uint8_t bus_rd(GB *g, uint16_t a);

static void dma_run(GB *g)
{
    if (g->dma_on) {
        uint16_t s = g->dma_src + g->dma_i;
        if (s >= 0xE000)
            s -= 0x2000;
        g->oam[g->dma_i] = s >= 0x8000 && s < 0xA000 ? g->vram[(s & 0x1FFF) | g->vbk << 13] : bus_rd(g, s);
        if (++g->dma_i == 160)
            g->dma_on = 0;
    }
    if (g->dma_wait && !--g->dma_wait)
        g->dma_on = 1, g->dma_i = 0, g->dma_src = g->dma_next << 8;
}

static void cycle(GB *g)
{
    int dots = g->dbl ? 2 : 4;

    g->late = 0;
    if (g->tima_state) {
        if (g->tima_state == 1)
            g->tima = g->tma, g->ifl |= 4, g->late |= 4, g->tima_state = 2;
        else
            g->tima_state = 0;
    }
    div_set(g, g->div + 4);
    serial_run(g);
    if (g->dma_on | g->dma_wait)
        dma_run(g);
    g->dots += dots;
    g->snd_dots += dots;
    if (g->cart_rtc && !(g->rtc[4] & 0x40) && (g->rtc_dots += dots) >= GB_CLOCK) {
        g->rtc_dots -= GB_CLOCK;
        rtc_second(g);
    }
    if (g->lcdc & 0x80 && (g->wait -= dots) <= 0)
        ppu_run(g);
}

/* ------------------------------------------------------------------ memory */

static uint8_t joy(GB *g)
{
    uint8_t low = 0;

    if (!(g->p1 & 0x10))
        low |= g->keys & 15;
    if (!(g->p1 & 0x20))
        low |= g->keys >> 4;
    return 0xC0 | g->p1 | (~low & 15);
}

static void hdma_block(GB *g)
{
    int i;

    for (i = 0; i < 16; i++) {
        uint16_t s = g->hdma_src++;
        g->vram[(g->hdma_dst++ & 0x1FFF) | g->vbk << 13] = s >= 0x8000 && s < 0xA000 ? 0xFF : bus_rd(g, s);
    }
    for (i = 0; i < (g->dbl ? 16 : 8); i++)
        cycle(g);
    g->hdma_len = (g->hdma_len - 1) & 0x7F;
    if (g->hdma_len == 0x7F)
        g->hdma_on = 0;
}

void gb_hblank(GB *g)                        /* the picture's between lines: a good moment to slip some more in */
{
    if (g->hdma_on && !g->halted)
        g->hdma_on = 2;
}

static uint8_t io_rd(GB *g, uint8_t r)
{
    if (r >= 0x10 && r < 0x40)
        return apu_rd(g, r);
    switch (r) {
    case 0x00: return joy(g);
    case 0x01: return g->sb;
    case 0x02: return g->sc | (g->cgb ? 0x7C : 0x7E);
    case 0x04: return g->div >> 8;
    case 0x05: return g->tima;
    case 0x06: return g->tma;
    case 0x07: return g->tac | 0xF8;
    case 0x0F: return g->ifl | 0xE0;
    case 0x40: return g->lcdc;
    case 0x41: return g->stat | 0x80 | (g->lcdc & 0x80 ? g->mode : 0);
    case 0x42: return g->scy;
    case 0x43: return g->scx;
    case 0x44: return g->ly;
    case 0x45: return g->lyc;
    case 0x46: return g->dma;
    case 0x47: return g->bgp;
    case 0x48: return g->obp0;
    case 0x49: return g->obp1;
    case 0x4A: return g->wy;
    case 0x4B: return g->wx;
    }
    if (g->cgb)
        switch (r) {
        case 0x4D: return g->key1 | (g->dbl ? 0x80 : 0) | 0x7E;
        case 0x4F: return g->vbk | 0xFE;
        case 0x55: return g->hdma_on ? g->hdma_len : g->hdma_len | 0x80;
        case 0x56: return 0x3E;              /* infrared: dark */
        case 0x68: return g->bcps | 0x40;
        case 0x69: return g->vram_shut & TO_READ ? 0xFF : g->bgpal[g->bcps & 63];
        case 0x6A: return g->ocps | 0x40;
        case 0x6B: return g->vram_shut & TO_READ ? 0xFF : g->objpal[g->ocps & 63];
        case 0x6C: return g->opri | 0xFE;
        case 0x70: return g->svbk | 0xF8;
        case 0x72: return g->ff72;
        case 0x73: return g->ff73;
        case 0x74: return g->ff74;
        case 0x75: return g->ff75 | 0x8F;
        case 0x76:
        case 0x77: return 0;
        }
    return 0xFF;
}

static void io_wr(GB *g, uint8_t r, uint8_t v)
{
    uint8_t was;

    if (r >= 0x10 && r < 0x40) {
        apu_wr(g, r, v);
        return;
    }
    if (g->mode == 3 && r >= 0x40 && r <= 0x4B)
        ppu_sync(g);                         /* draw what's gone past before changing how it's drawn */
    switch (r) {
    case 0x00:
        was = joy(g);
        g->p1 = v & 0x30;
        if (was & ~joy(g) & 15)
            g->ifl |= 16;
        break;
    case 0x01: g->sb = v; break;
    case 0x02:
        g->sc = v & (g->cgb ? 0x83 : 0x81);
        g->sbits = (v & 0x81) == 0x81 ? 8 : 0;                       /* on someone else's clock, nobody ever calls */
        g->sclk = g->div & 0xFF;             /* its clock's been ticking since you switched on, not since you asked */
        break;
    case 0x04: div_set(g, 0); break;
    case 0x05:
        if (g->tima_state != 2)
            g->tima = v, g->tima_state = 0;
        break;
    case 0x06:
        g->tma = v;
        if (g->tima_state == 2)
            g->tima = v;
        break;
    case 0x07:
        was = g->tac & 4 && g->div & TIMA_BIT[g->tac & 3];
        g->tac = v & 7;
        if (was && !(g->tac & 4 && g->div & TIMA_BIT[g->tac & 3]))
            tima_up(g);
        break;
    case 0x0F: g->ifl = v & 31; break;
    case 0x40:
        was = g->lcdc;
        g->lcdc = v;
        if ((was ^ v) & 0x80)
            ppu_power(g);
        break;
    case 0x41:
        if (!g->cgb && g->lcdc & 0x80) {     /* writing here looks, for a moment, like asking about everything at once */
            was = g->stat;
            g->stat |= 0x78;
            if (g->int_mode == 2)
                g->stat = (g->stat & ~0x20) | (was & 0x20);
            ppu_stat(g);
            g->stat = was;
        }
        g->stat = (g->stat & 7) | (v & 0x78);
        ppu_stat(g);
        break;
    case 0x42: g->scy = v; break;
    case 0x43: g->scx = v; break;
    case 0x45: g->lyc = v; ppu_stat(g); break;
    case 0x46:
        g->dma = v;
        g->dma_next = v;
        g->dma_wait = 2;
        break;
    case 0x47: g->bgp = v; break;
    case 0x48: g->obp0 = v; break;
    case 0x49: g->obp1 = v; break;
    case 0x4A: g->wy = v; break;
    case 0x4B: g->wx = v; break;
    }
    if (!g->cgb)
        return;
    switch (r) {
    case 0x4D: g->key1 = v & 1; break;
    case 0x4F: g->vbk = v & 1; break;
    case 0x51: g->hdma_src = (g->hdma_src & 0xF0) | v << 8; break;
    case 0x52: g->hdma_src = (g->hdma_src & 0xFF00) | (v & 0xF0); break;
    case 0x53: g->hdma_dst = (g->hdma_dst & 0xF0) | (v & 0x1F) << 8; break;
    case 0x54: g->hdma_dst = (g->hdma_dst & 0x1F00) | (v & 0xF0); break;
    case 0x55:
        g->hdma_len = v & 0x7F;
        if (v & 0x80) {
            g->hdma_on = !(g->lcdc & 0x80) || g->mode == 0 ? 2 : 1;
        } else if (g->hdma_on) {
            g->hdma_on = 0;                  /* that was "stop", not "go" */
        } else {
            g->hdma_on = 1;
            while (g->hdma_on)
                hdma_block(g);
        }
        break;
    case 0x68: g->bcps = v & 0xBF; break;
    case 0x69:
        if (!(g->vram_shut & TO_WRITE))
            g->bgpal[g->bcps & 63] = v, g->pal_dirty = 1;
        if (g->bcps & 0x80)
            g->bcps = 0x80 | ((g->bcps + 1) & 63);
        break;
    case 0x6A: g->ocps = v & 0xBF; break;
    case 0x6B:
        if (!(g->vram_shut & TO_WRITE))
            g->objpal[g->ocps & 63] = v, g->pal_dirty = 1;
        if (g->ocps & 0x80)
            g->ocps = 0x80 | ((g->ocps + 1) & 63);
        break;
    case 0x6C: g->opri = v & 1; break;
    case 0x70: g->svbk = v & 7; break;
    case 0x72: g->ff72 = v; break;
    case 0x73: g->ff73 = v; break;
    case 0x74: g->ff74 = v; break;
    case 0x75: g->ff75 = v & 0x70; break;
    }
}

static uint8_t bus_rd(GB *g, uint16_t a)
{
    if (a < 0x4000)
        return g->rom[g->rom0 + a];
    if (a < 0x8000)
        return g->rom[g->romx + (a & 0x3FFF)];
    if (a < 0xA000)
        return g->vram_shut & TO_READ ? 0xFF : g->vram[(a & 0x1FFF) | g->vbk << 13];
    if (a < 0xC000)
        return ram_rd(g, a);
    if (a < 0xFE00) {
        if (!(a & 0x1000))
            return g->wram[a & 0xFFF];
        return g->wram[(a & 0xFFF) | (g->svbk ? g->svbk : 1) << 12];
    }
    if (a < 0xFEA0)
        return g->oam_shut & TO_READ || g->dma_on ? 0xFF : g->oam[a & 0xFF];
    if (a < 0xFF00)
        return g->oam_shut & TO_READ ? 0xFF : 0;
    if (a < 0xFF80)
        return io_rd(g, a & 0x7F);
    if (a < 0xFFFF)
        return g->hram[a & 0x7F];
    return g->ie;
}

static void bus_wr(GB *g, uint16_t a, uint8_t v)
{
    if (a < 0x8000)
        cart_wr(g, a, v);
    else if (a < 0xA000) {
        if (!(g->vram_shut & TO_WRITE))
            g->vram[(a & 0x1FFF) | g->vbk << 13] = v;
    } else if (a < 0xC000)
        ram_wr(g, a, v);
    else if (a < 0xFE00) {
        if (!(a & 0x1000))
            g->wram[a & 0xFFF] = v;
        else
            g->wram[(a & 0xFFF) | (g->svbk ? g->svbk : 1) << 12] = v;
    } else if (a < 0xFEA0) {
        if (!(g->oam_shut & TO_WRITE) && !g->dma_on)
            g->oam[a & 0xFF] = v;
    } else if (a < 0xFF00)
        ;
    else if (a < 0xFF80)
        io_wr(g, a & 0x7F, v);
    else if (a < 0xFFFF)
        g->hram[a & 0x7F] = v;
    else
        g->ie = v;
}

/* ------------------------------------------------------------------ the processor */

static uint8_t rd(GB *g, uint16_t a)
{
    cycle(g);
    return bus_rd(g, a);
}

static void wr(GB *g, uint16_t a, uint8_t v)
{
    cycle(g);
    bus_wr(g, a, v);
}

static uint8_t next(GB *g) { return rd(g, g->pc++); }

static uint16_t next16(GB *g)
{
    uint16_t lo = next(g);

    return lo | next(g) << 8;
}

static void push(GB *g, uint16_t v)
{
    wr(g, --g->sp, v >> 8);
    wr(g, --g->sp, v);
}

static uint16_t pop(GB *g)
{
    uint16_t lo = rd(g, g->sp++);

    return lo | rd(g, g->sp++) << 8;
}

static const uint8_t WHERE[8] = {3, 2, 5, 4, 7, 6, 0, 1};             /* b c d e h l (hl) a, in the struct's order */

static uint8_t get(GB *g, int i) { return i == 6 ? rd(g, g->hl) : g->r[WHERE[i]]; }

static void put(GB *g, int i, uint8_t v)
{
    if (i == 6)
        wr(g, g->hl, v);
    else
        g->r[WHERE[i]] = v;
}

static int cond(GB *g, int i) { return !(g->f & (i & 2 ? CF : ZF)) == !(i & 1); }

static void alu(GB *g, int op, uint8_t v)
{
    int a = g->a, c = g->f >> 4 & 1, r;

    switch (op) {
    case 0:
        c = 0;
        /* fall through */
    case 1:
        r = a + v + c;
        g->f = (r & 255 ? 0 : ZF) | ((a & 15) + (v & 15) + c > 15 ? HF : 0) | (r > 255 ? CF : 0);
        g->a = r;
        return;
    case 2:
    case 7:
        c = 0;
        /* fall through */
    case 3:
        r = a - v - c;
        g->f = (r & 255 ? 0 : ZF) | NF | ((a & 15) - (v & 15) - c < 0 ? HF : 0) | (r < 0 ? CF : 0);
        if (op != 7)
            g->a = r;
        return;
    case 4: g->a &= v; g->f = HF; break;
    case 5: g->a ^= v; g->f = 0; break;
    case 6: g->a |= v; g->f = 0; break;
    }
    if (!g->a)
        g->f |= ZF;
}

static uint8_t turn(GB *g, int op, uint8_t v)                           /* rlc rrc rl rr sla sra swap srl */
{
    int c = g->f >> 4 & 1, out = 0;

    switch (op) {
    case 0: out = v >> 7; v = v << 1 | out; break;
    case 1: out = v & 1; v = v >> 1 | out << 7; break;
    case 2: out = v >> 7; v = v << 1 | c; break;
    case 3: out = v & 1; v = v >> 1 | c << 7; break;
    case 4: out = v >> 7; v <<= 1; break;
    case 5: out = v & 1; v = v >> 1 | (v & 0x80); break;
    case 6: v = v >> 4 | v << 4; break;
    case 7: out = v & 1; v >>= 1; break;
    }
    g->f = (v ? 0 : ZF) | (out ? CF : 0);
    return v;
}

static void cb(GB *g)
{
    uint8_t op = next(g), i = op & 7, n = op >> 3 & 7, v = get(g, i);

    switch (op >> 6) {
    case 0: put(g, i, turn(g, n, v)); break;
    case 1: g->f = (g->f & CF) | HF | (v >> n & 1 ? 0 : ZF); break;
    case 2: put(g, i, v & ~(1 << n)); break;
    case 3: put(g, i, v | 1 << n); break;
    }
}

static uint16_t sp_plus(GB *g)
{
    uint8_t v = next(g);

    g->f = ((g->sp & 15) + (v & 15) > 15 ? HF : 0) | ((g->sp & 255) + v > 255 ? CF : 0);
    return g->sp + (int8_t)v;
}

static void daa(GB *g)
{
    int a = g->a, fix = 0, c = g->f & CF;

    if (g->f & HF || (!(g->f & NF) && (a & 15) > 9))
        fix = 6;
    if (c || (!(g->f & NF) && a > 0x99))
        fix |= 0x60, c = CF;
    g->a = g->f & NF ? a - fix : a + fix;
    g->f = (g->a ? 0 : ZF) | (g->f & NF) | c;
}

static void interrupt(GB *g)
{
    uint8_t due;
    int i;

    g->ime = 0;
    cycle(g);
    wr(g, --g->sp, g->pc >> 8);
    due = g->ie & g->ifl & 31;               /* that write can land on `ie` itself, and change its mind */
    wr(g, --g->sp, g->pc);
    for (i = 0; i < 5 && !(due >> i & 1); i++)
        ;
    g->pc = due ? 0x40 + i * 8 : 0;
    if (due)
        g->ifl &= ~(1 << i);
    cycle(g);
}

static void stop(GB *g)
{
    int i;

    next(g);
    if (g->cgb && g->key1) {                 /* a colour machine changing gear */
        g->key1 = 0;
        div_set(g, 0);
        apu_run(g);
        g->dbl = !g->dbl;
        for (i = 0; i < 2050; i++)
            cycle(g);
        return;
    }
    div_set(g, 0);
    g->halted = 2;                           /* asleep until somebody presses something */
}

static void step(GB *g)
{
    uint16_t v16, *rp[4] = {&g->bc, &g->de, &g->hl, &g->sp};
    uint8_t op, x, y, z, p, v, due;

    if (g->hdma_on == 2) {
        g->hdma_on = 1;
        hdma_block(g);
    }
    if (g->halted) {
        cycle(g);
        if (g->halted == 2 ? (joy(g) & 15) == 15 : !(g->ie & g->ifl & 31))
            return;
        g->halted = 0;
    }
    due = g->ime && g->ie & g->ifl & 31;
    cycle(g);
    /* The clocks can cut in even as the next instruction's being fetched. Nothing else is that quick. */
    if (due || (g->ime && g->late & g->ie)) {
        interrupt(g);
        return;
    }
    op = bus_rd(g, g->pc);
    if (g->halt_bug)
        g->halt_bug = 0;
    else
        g->pc++;
    x = op >> 6, y = op >> 3 & 7, z = op & 7, p = y >> 1;

    if (x == 1) {
        if (op == 0x76) {
            if (g->ie & g->ifl & 31 && !g->ime) {
                if (g->ei)
                    g->pc--;                 /* `ei` right before it: the interrupt comes, and then it halts again */
                else
                    g->halt_bug = 1;         /* it doesn't, and it reads the next byte twice */
            } else
                g->halted = 1;
        } else {
            if (op == 0x40)
                g->broke = 1;
            put(g, y, get(g, z));
        }
    } else if (x == 2) {
        alu(g, y, get(g, z));
    } else if (x == 0) {
        switch (z) {
        case 0:
            if (y == 0)
                ;
            else if (y == 1) {
                v16 = next16(g);
                wr(g, v16, g->sp);
                wr(g, v16 + 1, g->sp >> 8);
            } else if (y == 2)
                stop(g);
            else {
                v = next(g);
                if (y == 3 || cond(g, y - 4)) {
                    g->pc += (int8_t)v;
                    cycle(g);
                }
            }
            break;
        case 1:
            if (!(y & 1))
                *rp[p] = next16(g);
            else {
                v16 = *rp[p];
                g->f = (g->f & ZF) | ((g->hl & 0xFFF) + (v16 & 0xFFF) > 0xFFF ? HF : 0) | (g->hl + v16 > 0xFFFF ? CF : 0);
                g->hl += v16;
                cycle(g);
            }
            break;
        case 2:
            v16 = p == 0 ? g->bc : p == 1 ? g->de : g->hl;
            if (y & 1)
                g->a = rd(g, v16);
            else
                wr(g, v16, g->a);
            g->hl += p == 2 ? 1 : p == 3 ? -1 : 0;
            break;
        case 3:
            *rp[p] += y & 1 ? -1 : 1;
            cycle(g);
            break;
        case 4:
            v = get(g, y) + 1;
            g->f = (g->f & CF) | (v ? 0 : ZF) | (v & 15 ? 0 : HF);
            put(g, y, v);
            break;
        case 5:
            v = get(g, y) - 1;
            g->f = (g->f & CF) | NF | (v ? 0 : ZF) | ((v & 15) == 15 ? HF : 0);
            put(g, y, v);
            break;
        case 6:
            v = next(g);
            put(g, y, v);
            break;
        case 7:
            if (y < 4) {
                g->a = turn(g, y, g->a);
                g->f &= CF;
            } else if (y == 4)
                daa(g);
            else if (y == 5)
                g->a = ~g->a, g->f |= NF | HF;
            else
                g->f = (g->f & ZF) | (y == 6 ? CF : ~g->f & CF);
            break;
        }
    } else {
        switch (z) {
        case 0:
            if (y < 4) {
                cycle(g);
                if (cond(g, y)) {
                    g->pc = pop(g);
                    cycle(g);
                }
            } else if (y == 4)
                wr(g, 0xFF00 | next(g), g->a);
            else if (y == 5) {
                g->sp = sp_plus(g);
                cycle(g);
                cycle(g);
            } else if (y == 6)
                g->a = rd(g, 0xFF00 | next(g));
            else {
                g->hl = sp_plus(g);
                cycle(g);
            }
            break;
        case 1:
            if (!(y & 1)) {
                v16 = pop(g);
                if (p == 3)
                    g->af = v16 & 0xFFF0;
                else
                    *rp[p] = v16;
            } else if (p < 2) {
                g->pc = pop(g);
                cycle(g);
                if (p == 1)
                    g->ime = 1, g->ei = 0;
            } else if (p == 2)
                g->pc = g->hl;
            else {
                g->sp = g->hl;
                cycle(g);
            }
            break;
        case 2:
            if (y < 4) {
                v16 = next16(g);
                if (cond(g, y)) {
                    g->pc = v16;
                    cycle(g);
                }
            } else {
                v16 = y & 1 ? next16(g) : 0xFF00 | g->c;
                if (y < 6)
                    wr(g, v16, g->a);
                else
                    g->a = rd(g, v16);
            }
            break;
        case 3:
            if (y == 0) {
                g->pc = next16(g);
                cycle(g);
            } else if (y == 1)
                cb(g);
            else if (y == 6)
                g->ime = g->ei = 0;
            else if (y == 7) {
                if (!g->ime && !g->ei)
                    g->ei = 2;
            } else
                g->stuck = 1;
            break;
        case 4:
        case 5:
            if (z == 5 && !(y & 1)) {
                cycle(g);
                push(g, p == 3 ? g->af : *rp[p]);
            } else if ((z == 4 && y < 4) || (z == 5 && y == 1)) {
                v16 = next16(g);
                if (z == 5 || cond(g, y)) {
                    cycle(g);
                    push(g, g->pc);
                    g->pc = v16;
                }
            } else
                g->stuck = 1;
            break;
        case 6:
            alu(g, y, next(g));
            break;
        case 7:
            cycle(g);
            push(g, g->pc);
            g->pc = y * 8;
            break;
        }
    }
    if (g->stuck)                            /* there's no such instruction, and a real one never wakes up again either */
        g->pc--, g->ime = 0;
    if (g->ei && !--g->ei)
        g->ime = 1;
}

/* ------------------------------------------------------------------ switching on */

void gb_title(const uint8_t *rom, char out[17])
{
    int i, n = 0, most = rom[0x143] & 0x80 ? 15 : 16;

    for (i = 0; i < most; i++) {
        uint8_t c = rom[0x134 + i];
        if (!c)
            break;
        out[n++] = c >= 32 && c < 127 ? c : ' ';
    }
    while (n && out[n - 1] == ' ')
        n--;
    out[n] = 0;
}

static int which_cart(GB *g)
{
    static const uint32_t sizes[6] = {0, 0x800, 0x2000, 0x8000, 0x20000, 0x10000};
    uint8_t t = g->rom[0x147];

    g->ram_size = g->rom[0x149] < 6 ? sizes[g->rom[0x149]] : 0;
    g->cart_battery = t == 0x03 || t == 0x06 || t == 0x09 || t == 0x0F || t == 0x10 || t == 0x13 || t == 0x1B || t == 0x1E || t == 0xFF;
    g->cart_rtc = t == 0x0F || t == 0x10;
    if (t == 0x00 || t == 0x08 || t == 0x09)
        return g->rom_size > 0x8000 ? CART_MBC1 : CART_PLAIN;          /* homebrew that forgot to say */
    if (t <= 0x03)
        return g->rom_size == 0x100000 && !memcmp(g->rom + 0x104, g->rom + 0x40104, 48) ? CART_MBC1M : CART_MBC1;
    if (t == 0x05 || t == 0x06) {
        g->ram_size = 0x200;
        return CART_MBC2;
    }
    if (t >= 0x0F && t <= 0x13)
        return CART_MBC3;
    if (t >= 0x19 && t <= 0x1E)
        return CART_MBC5;
    if (t == 0xFF)
        return CART_HUC1;
    return CART_UNKNOWN;
}

void gb_rewire(GB *g)
{
    cart_wire(g);
    g->pal_dirty = 1;
}

int gb_start(GB *g, const uint8_t *rom, uint32_t size, int force_mono)
{
    static const uint8_t WAVE[16] = {0x84, 0x40, 0x43, 0xAA, 0x2D, 0x78, 0x92, 0x3C, 0x60, 0x59, 0x59, 0xB0, 0x34, 0xB8, 0x2E, 0xDA};
    uint8_t sum = 0, crowd = g->crowd;
    int32_t rate = g->snd_rate;
    uint8_t (*link)(void *, uint8_t) = g->link;
    void *who = g->who;
    int i;

    if (size < 0x8000 || size & (size - 1))
        return 0;
    memset(g, 0, sizeof *g);
    g->crowd = crowd, g->snd_rate = rate, g->link = link, g->who = who;
    g->rom = rom, g->rom_size = size;
    g->cart = which_cart(g);
    memset(g->ram, 0xFF, sizeof g->ram);
    g->cart_lo = 1;
    /* Only the cartridges that insist on a colour machine get one. The rest were drawn for four shades, and so is ink. */
    g->cgb = rom[0x143] == 0xC0 && !force_mono;

    /* How a real one leaves things once it's shown you its logo. */
    for (i = 0x134; i < 0x14D; i++)
        sum = sum - rom[i] - 1;
    if (g->cgb) {
        g->af = 0x1180, g->bc = 0, g->de = 0xFF56, g->hl = 0x000D, g->div = 0x1EA0;
        memset(g->bgpal, 0xFF, 64);
    } else {
        g->af = 0x0100 | (sum ? ZF | HF | CF : ZF), g->bc = 0x0013, g->de = 0x00D8, g->hl = 0x014D, g->div = 0xABC8;
        g->svbk = 0;
    }
    g->sp = 0xFFFE, g->pc = 0x100;
    g->p1 = 0, g->ifl = 1, g->bgp = 0xFC, g->dma = g->cgb ? 0 : 0xFF;
    g->opri = 0;
    memcpy(g->wave, WAVE, 16);
    g->snd_on = 1, g->nr50 = 0x77, g->nr51 = 0xF3, g->lfsr = 0x7FFF;
    g->regs[0] = 0x80, g->regs[1] = 0xBF, g->regs[2] = 0xF3;
    g->v[0].on = g->v[0].dac = 1, g->v[0].vol0 = 15, g->v[0].env_n = 3, g->v[0].duty = 2;
    g->lcdc = 0x91;
    g->first = 0, g->line = 0, g->mode = 1, g->int_mode = 1;
    ppu_power(g);
    gb_rewire(g);
    return 1;
}

int gb_frame(GB *g, uint8_t keys)
{
    uint8_t was = joy(g);
    uint32_t had = g->pictures;
    uint64_t end = g->dots + GB_FRAME;

    g->keys = keys;
    if (was & ~joy(g) & 15)
        g->ifl |= 16;
    while (g->pictures == had && g->dots < end)
        step(g);
    apu_run(g);
    g->dark = !(g->lcdc & 0x80);
    return g->pictures != had;
}
