/* A Game Boy Printer that prints on whatever you like. See printer.c. */
#ifndef GHOSTINK_PRINTER_H
#define GHOSTINK_PRINTER_H

#include <stdint.h>

#define PRINT_W 160
#define PRINT_ROWS 1152

typedef struct {
    uint8_t at, cmd, squash, status, busy, args[4];
    uint16_t len, got, sum, want;
    int same, plain;
    uint8_t ram[0x2000];
    uint32_t n;
    int rows;
    uint8_t paper[PRINT_ROWS * PRINT_W];     /* what's come out so far, a shade a byte */
    uint8_t out[PRINT_ROWS * PRINT_W];       /* and the last one that was torn off: `done` rows of it */
    int done;
    uint32_t prints;
} Printer;

uint8_t printer_byte(void *who, uint8_t b);  /* one byte along the cable: fits GB.link */

#endif
