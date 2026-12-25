/*
 * Runs one of the community's test cartridges and says how it went, for tests/test_boo.py.
 *
 *     boo_check cartridge.gb mooneye|blargg|picture pictures [frame:buttons,...] [out.pgm]
 *
 * mooneye ones stop at a particular instruction with their answer in the registers, blargg's write theirs down the
 * cable or into the cartridge, and the rest draw it.
 */
#include "gb.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static GB g;
static char said[4096];
static size_t n;

static uint8_t hear(void *who, uint8_t b)
{
    (void)who;
    if (n < sizeof said - 1)
        said[n++] = b;
    return 0xFF;
}

int main(int argc, char **argv)
{
    int i, most, after = 3, moon, colour;
    uint32_t full = 0x8000;
    uint8_t *rom;
    long size;
    FILE *f;

    if (argc < 4 || !(f = fopen(argv[1], "rb")))
        return 2;
    fseek(f, 0, SEEK_END), size = ftell(f), rewind(f);
    while (full < size)
        full <<= 1;
    rom = calloc(full, 1);
    if (!rom || fread(rom, 1, size, f) != (size_t)size)
        return 2;
    fclose(f);
    moon = !strcmp(argv[2], "mooneye"), most = atoi(argv[3]);
    colour = strstr(argv[1], "cgb") != NULL;
    if (colour)
        rom[0x143] = 0xC0;
    g.link = hear;
    if (!gb_start(&g, rom, full, 0))
        return 2;
    for (i = 0; i < most; i++) {
        const char *p = argc > 4 ? argv[4] : "";
        int keys = 0;
        while (*p) {
            int at = strtol(p, (char **)&p, 10), k = *p == ':' ? strtol(p + 1, (char **)&p, 10) : 0;
            if (i >= at && i < at + 6)
                keys = k;
            if (*p)
                p++;
        }
        gb_frame(&g, keys);
        if (moon && g.broke && !after--)
            break;
        if (g.ram[1] == 0xDE && g.ram[2] == 0xB0 && g.ram[3] == 0x61 && g.ram[0] != 0x80)
            break;
    }
    if (moon)
        puts(g.broke && g.b == 3 && g.c == 5 && g.d == 8 && g.e == 13 && g.h == 21 && g.l == 34 ? "pass" : "fail");
    else if (!strcmp(argv[2], "blargg"))
        puts(g.ram[1] == 0xDE && g.ram[2] == 0xB0 ? (g.ram[0] ? "fail" : "pass") : strstr(said, "Passed") && !strstr(said, "Failed") ? "pass" : "fail");
    if (argc > 5 && (f = fopen(argv[5], "wb"))) {
        fprintf(f, colour ? "P6\n160 144\n255\n" : "P5\n160 144\n255\n");
        for (i = 0; i < GB_W * GB_H; i++) {
            int c = g.cpix[i / GB_W][i % GB_W], k;
            if (!colour)
                fputc(255 - 85 * PIX(g.pix[i / GB_W][i % GB_W]), f);
            for (k = 0; colour && k < 3; k++)
                fputc((c >> 5 * k & 31) << 3 | (c >> 5 * k & 31) >> 2, f);
        }
        fclose(f);
    }
    return 0;
}
