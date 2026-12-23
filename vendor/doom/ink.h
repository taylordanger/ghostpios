// GhostPiOS: what every pixel on the screen belongs to.
//
// Doom draws in 256 colours and an e-paper panel has two. Turning the finished picture into black
// and white makes mud, so the drawing loops also write down what they were drawing: a wall, a
// floor, a monster, how far away, whether it's in the dark. ink.c draws the page from that.
//
// Copyright (C) 2026 taylordanger. GNU General Public License, version 2 or later; see COPYING.

#ifndef __INK_H__
#define __INK_H__

enum { INK_NONE, INK_SKY, INK_FLOOR, INK_CEILING, INK_WALL, INK_GRATE,
       INK_THING, INK_CORPSE, INK_MONSTER, INK_SHOT, INK_GUN };

typedef struct
{
    unsigned char	kind;
    unsigned char	dark;		// 1 when this surface is black with white lines on it
    unsigned char	tone;		// how bright the texture is here, before any lighting
    unsigned char	detail;		// 1 where the texture has a line worth drawing
    unsigned short	key;		// changes where one surface ends and the next begins
    unsigned short	far;		// distance in map units
} inkpix_t;

extern inkpix_t		ink_now;
extern inkpix_t*	ink_buf;
extern unsigned char	ink_luma[256];
extern unsigned char*	ink_src;
extern int		ink_flat;
extern int		ink_lines;	// on walls and floors: 2 all, 1 not on busy floors, 0 none

#define INK_FAR(scale)	((unsigned short) ((scale) < 164 ? 65535 : (160 << 16) / (scale)))

unsigned char*	Ink_Column (int texture, int column, unsigned int iscale);
unsigned char*	Ink_Flat (int flat, int distance);
void		Ink_Sprite (vissprite_t* vis);
void		Ink_Target (mobj_t* thing);		// who a shot fired now would hit, or NULL
void		Ink_Frame (unsigned char* out);		// 320x200, one bit a pixel, 1 is white

#endif
