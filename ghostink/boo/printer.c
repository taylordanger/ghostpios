/*
 * The little printer that plugged into the side. See printer.h.
 *
 * It listens for two particular bytes and then a packet: what to do, how much
 * is coming, the thing itself, a sum to check it by. It answers "I'm here" and
 * how it's getting on. Until it hears those two bytes it says what an empty
 * socket says, so games looking for a friend at the other end of the cable
 * aren't led on.
 */
#include "printer.h"

#include <string.h>

enum { WAKE_1, WAKE_2, COMMAND, SQUASHED, LENGTH_LO, LENGTH_HI, DATA, SUM_LO, SUM_HI, HERE, HOW };

static void keep(Printer *p, uint8_t b)
{
    if (p->n < sizeof p->ram)
        p->ram[p->n++] = b;
}

static void data(Printer *p, uint8_t b)
{
    if (!p->squash)
        keep(p, b);
    else if (p->same) {                      /* one byte, so many times */
        while (p->same--)
            keep(p, b);
        p->same = 0;
    } else if (p->plain) {
        keep(p, b);
        p->plain--;
    } else if (b & 0x80)
        p->same = (b & 0x7F) + 2;
    else
        p->plain = b + 1;
}

static void cut(Printer *p)
{
    if (!p->rows)
        return;
    p->done = p->rows;
    memcpy(p->out, p->paper, (size_t)p->rows * PRINT_W);
    p->rows = 0;
    p->prints++;
}

static void print(Printer *p)
{
    uint8_t pal = p->args[2] ? p->args[2] : 0xE4;
    uint32_t t, tiles = p->n / 16;

    if (p->args[0])
        for (t = 0; t < tiles; t++) {
            int row = p->rows + t / 20 * 8, col = t % 20 * 8, y, x;
            if (row + 8 > PRINT_ROWS)
                break;
            for (y = 0; y < 8; y++) {
                uint8_t lo = p->ram[t * 16 + y * 2], hi = p->ram[t * 16 + y * 2 + 1];
                for (x = 0; x < 8; x++) {
                    int c = (lo >> (7 - x) & 1) | (hi >> (7 - x) & 1) << 1;
                    p->paper[(row + y) * PRINT_W + col + x] = pal >> c * 2 & 3;
                }
            }
        }
    if (p->args[0])
        p->rows += (tiles + 19) / 20 * 8;
    if (p->rows > PRINT_ROWS)
        p->rows = PRINT_ROWS;
    p->n = 0;
    p->busy = 4;
    if (p->args[1] & 15 || p->rows > PRINT_ROWS - 160)
        cut(p);
}

static void obey(Printer *p)
{
    if (p->sum != p->want) {
        p->status |= 1;
        return;
    }
    p->status &= ~1;
    switch (p->cmd) {
    case 1:
        cut(p);                              /* a game that never asked for a margin, starting again */
        p->n = 0, p->status = 0, p->busy = 0;
        break;
    case 2:
        print(p);
        p->status = 4;
        break;
    case 4:
        if (p->len)
            p->status |= 8;
        break;
    }
}

uint8_t printer_byte(void *who, uint8_t b)
{
    Printer *p = who;

    if (p->at >= COMMAND && p->at < SUM_LO)
        p->sum += b;
    switch (p->at) {
    case WAKE_1:
        p->at = b == 0x88 ? WAKE_2 : WAKE_1;
        return 0xFF;
    case WAKE_2:
        p->at = b == 0x33 ? COMMAND : b == 0x88 ? WAKE_2 : WAKE_1;
        p->sum = p->got = p->same = p->plain = 0;
        return 0xFF;
    case COMMAND: p->cmd = b; break;
    case SQUASHED: p->squash = b & 1; break;
    case LENGTH_LO: p->len = b; break;
    case LENGTH_HI:
        p->len |= b << 8;
        p->at = p->len ? DATA : SUM_LO;
        return 0;
    case DATA:
        if (p->cmd == 4)
            data(p, b);
        else if (p->got < 4)
            p->args[p->got] = b;
        if (++p->got == p->len)
            p->at = SUM_LO;
        return 0;
    case SUM_LO: p->want = b; break;
    case SUM_HI:
        p->want |= b << 8;
        obey(p);
        break;
    case HERE:
        p->at = HOW;
        return 0x81;
    case HOW:
        p->at = WAKE_1;
        if (p->busy) {
            p->busy--;
            return 6;                        /* printing */
        }
        return p->status;
    }
    p->at++;
    return 0;
}
