/* The whole machine in one block of bytes. See state.c. */
#ifndef GHOSTINK_STATE_H
#define GHOSTINK_STATE_H

#include "gb.h"

#define STATE_MOST 0x34000                   /* room enough for the biggest */

uint32_t state_save(GB *g, uint8_t *to, uint32_t room);     /* how long it came to, or 0 if there wasn't room */
int state_load(GB *g, const uint8_t *from, uint32_t size);  /* false, and nothing changed, if it's not one of this cartridge's */

#endif
