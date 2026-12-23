// GhostPiOS: Doom in black ink.
//
// Copyright (C) 2026 taylordanger. GNU General Public License, version 2 or later; see COPYING.

#include <stdlib.h>
#include <string.h>

#include "doomdef.h"
#include "doomstat.h"
#include "i_swap.h"
#include "i_video.h"
#include "r_local.h"
#include "r_sky.h"
#include "w_wad.h"
#include "z_zone.h"
#include "ink.h"

#define W	SCREENWIDTH
#define H	SCREENHEIGHT

inkpix_t		ink_now;
static inkpix_t		store[W * H];
inkpix_t*		ink_buf = store;
unsigned char		ink_luma[256];
unsigned char*		ink_src;
int			ink_flat;
int			ink_lines = 2;
static int		box[4];			// round whoever's in the sights, if box[2] isn't 0

int			ink_wall_cut = 52;	// a wall dimmer than this is drawn black
int			ink_floor_cut = 26;

extern int		numtextures;
extern int		numflats;
extern int		numspritelumps;
extern int		firstspritelump;
extern int		firstflat;
extern int*		texturewidthmask;
extern fixed_t*		textureheight;
extern fixed_t		planeheight;

// ---------------------------------------------------------------- the lines worth drawing in a texture

#define LEVELS	3

typedef struct
{
    int			w;			// columns, a power of two
    int			mean;
    int			busy;			// a lot of lines
    unsigned char*	level[LEVELS];		// w columns of 128, coarser as it gets further away
} mask_t;

typedef struct { unsigned char item, body, alive, gun; } cut_t;

static mask_t**		wall_masks;
static mask_t**		flat_masks;
static cut_t*		cuts;			// where each sprite splits into black and white

static void Ready (void)
{
    byte*	pal;
    int		i;

    if (wall_masks)
	return;
    pal = W_CacheLumpName("PLAYPAL", PU_CACHE);
    for (i = 0; i < 256; i++)
	ink_luma[i] = (pal[i * 3] * 36 + pal[i * 3 + 1] * 50 + pal[i * 3 + 2] * 14) / 100;
    wall_masks = calloc(numtextures, sizeof(*wall_masks));
    flat_masks = calloc(numflats, sizeof(*flat_masks));
    cuts = calloc(numspritelumps, sizeof(*cuts));
}

static int Blot (unsigned char* m, int w, int h, int first, short* cells)
{
    // every cell of the blot of ink that `first` is part of, marked 3 as they're found
    int n = 0, at, i, j;

    m[first] = 3;
    cells[n++] = first;
    for (at = 0; at < n; at++)
	for (i = -1; i <= 1; i++)
	    for (j = -1; j <= 1; j++)
	    {
		int o = ((cells[at] / h + i + w) % w) * h + (cells[at] % h + j + h) % h;

		if (m[o] == 1)
		{
		    m[o] = 3;
		    cells[n++] = o;
		}
	    }
    return n;
}

static mask_t* MakeMask (unsigned char* tone, int w, int h, int percent, int most)
{
    // Ink goes where a texture is a good deal darker than what's around it: seams, cracks, vents.
    // `most` is how much of it, in percent, may end up as ink before we ask for darker lines.
    static const int	least[LEVELS] = { 7, 4, 2 };
    static short	cells[256 * 128];
    int			x, y, i, j, l, sum = 0, inked;
    mask_t*		m = calloc(1, sizeof(*m));
    unsigned char*	raw = calloc(w * h, 1);
    short*		local = malloc(w * h * sizeof(*local));

    m->w = w;
    for (i = 0; i < w * h; i++)
	sum += tone[i];
    m->mean = sum / (w * h);

    for (x = 0; x < w; x++)
	for (y = 0; y < h; y++)
	{
	    int total = 0;

	    for (i = -8; i <= 8; i += 2)
		for (j = -8; j <= 8; j += 2)
		    total += tone[((x + i + w * 4) % w) * h + (y + j + h * 4) % h];
	    local[x * h + y] = total / 81;
	}
    do
    {
	for (i = inked = 0; i < w * h; i++)
	    inked += raw[i] = tone[i] * 100 < local[i] * percent - 300 || tone[i] * 100 < m->mean * (percent - 24);
	percent -= 4;
    } while (inked * 100 > w * h * most && percent > 30);
    m->busy = inked * 100 > w * h * 6;
    free(local);

    for (l = 0; l < LEVELS; l++)
    {
	int b = 1 << l, need = l == 0 ? 1 : l == 1 ? 2 : 7;
	int bw = w / b, bh = h / b;
	unsigned char* small = calloc(bw * bh, 1);
	unsigned char* out = m->level[l] = calloc(w, 128);

	for (x = 0; x < bw; x++)
	    for (y = 0; y < bh; y++)
	    {
		int n = 0;

		for (i = 0; i < b; i++)
		    for (j = 0; j < b; j++)
			n += raw[(x * b + i) * h + y * b + j];
		small[x * bh + y] = n >= need;
	    }
	// specks only make the walls crawl
	for (i = 0; i < bw * bh; i++)
	    if (small[i] == 1 && (j = Blot(small, bw, bh, i, cells)) < least[l])
		while (j--)
		    small[cells[j]] = 0;
	for (x = 0; x < w; x++)
	    for (y = 0; y < 128; y++)
	    {
		int by = (y % h) / b;

		out[x * 128 + y] = small[(x / b) * bh + (by < bh ? by : bh - 1)] == 3;
	    }
	free(small);
    }
    free(raw);
    return m;
}

static int Dim (int mean, lighttable_t* map)
{
    int light = (map - colormaps) >> 8;

    return light > 31 ? 0 : mean * (32 - light) / 32;
}

unsigned char* Ink_Column (int texture, int column, unsigned int iscale)
{
    mask_t* m;

    Ready();
    m = wall_masks[texture];
    if (!m)
    {
	int w = texturewidthmask[texture] + 1, h = textureheight[texture] >> FRACBITS, x, y;
	unsigned char* tone;

	if (h > 128)
	    h = 128;
	tone = malloc(w * h);
	for (x = 0; x < w; x++)
	{
	    byte* c = R_GetColumn(texture, x);
	    for (y = 0; y < h; y++)
		tone[x * h + y] = ink_luma[c[y]];
	}
	m = wall_masks[texture] = MakeMask(tone, w, h, 66, 22);
	free(tone);
    }
    ink_now.dark = Dim(m->mean, dc_colormap) < ink_wall_cut;
    // doors and switches sit flat in a wall, so a change of texture is an edge too
    ink_now.key = (curline->angle >> 24) | (texture & 255) << 8;
    if (iscale >= FRACUNIT * 5 || !ink_lines)
	return NULL;
    return m->level[iscale < FRACUNIT * 5 / 4 ? 0 : iscale < FRACUNIT * 5 / 2 ? 1 : 2] + (column & (m->w - 1)) * 128;
}

unsigned char* Ink_Flat (int flat, int distance)
{
    mask_t* m;
    int	    far = distance >> FRACBITS, high = abs(planeheight) >> FRACBITS, squash;

    Ready();
    m = flat_masks[flat];
    if (!m)
    {
	unsigned char tone[4096];
	byte* t = W_CacheLumpNum(firstflat + flat, PU_CACHE);
	int i, l;

	for (i = 0; i < 4096; i++)
	    tone[i] = ink_luma[t[i]];
	m = flat_masks[flat] = MakeMask(tone, 64, 64, 60, 12);
	// a flat is 64 to a row where a wall is 128 to a column
	for (l = 0; l < LEVELS; l++)
	    for (i = 1; i < 64; i++)
		memmove(m->level[l] + i * 64, m->level[l] + i * 128, 64);
    }
    ink_now.dark = ink_now.kind == INK_CEILING || Dim(m->mean, ds_colormap) < ink_floor_cut;
    if (ink_now.kind == INK_CEILING || !high || !ink_lines || (ink_lines < 2 && m->busy))
	return NULL;
    squash = far * far / (high * 16);		// tenths of a texel to a row
    return squash > 60 ? NULL : m->level[squash < 15 ? 0 : squash < 30 ? 1 : 2];
}

static void Cuts (int lump)
{
    patch_t*	p = W_CacheLumpNum(lump + firstspritelump, PU_CACHE);
    int		hist[256] = { 0 }, x, i, n = 0, seen = 0;
    double	all = 0, below = 0, count = 0, best = -1;
    cut_t*	c = cuts + lump;

    for (x = 0; x < SHORT(p->width); x++)
    {
	column_t* post = (column_t*) ((byte*) p + LONG(p->columnofs[x]));

	while (post->topdelta != 0xff)
	{
	    for (i = 0; i < post->length; i++)
	    {
		int t = ink_luma[((byte*) post + 3)[i]];
		hist[t]++;
		n++;
		all += t;
	    }
	    post = (column_t*) ((byte*) post + post->length + 4);
	}
    }
    c->item = c->body = c->alive = c->gun = 1;
    for (i = 0; i < 255; i++)
    {
	double a, b, between;

	seen += hist[i];
	if (seen * 100 < n * 64)
	    c->alive = i + 1;		// the living are mostly black
	if (seen * 100 < n * 22)
	    c->body = i + 1;		// and the dead are mostly paper
	if (seen * 100 < n * 40)
	    c->gun = i + 1;
	count += hist[i];
	below += (double) i * hist[i];
	if (!count || count == n)
	    continue;
	// Otsu's method: the split that leaves the two sides as different as it can
	a = below / count;
	b = (all - below) / (n - count);
	between = count * (n - count) * (a - b) * (a - b);
	if (between > best)
	{
	    best = between;
	    c->item = i + 1;
	}
    }
}

void Ink_Sprite (vissprite_t* vis)
{
    cut_t* c;

    Ready();
    c = cuts + vis->patch;
    if (!c->item)
	Cuts(vis->patch);
    ink_src = NULL;
    ink_now.far = INK_FAR(vis->scale);
    ink_now.key = c->item;
    ink_now.dark = 0;
    if (!vis->mobjflags)
    {
	ink_now.kind = INK_GUN;
	ink_now.key = c->gun;
	ink_now.far = 0;
    }
    else if (vis->mobjflags & MF_MISSILE)
    {
	ink_now.kind = INK_SHOT;
	ink_now.key = c->body;
    }
    else if (vis->mobjflags & MF_CORPSE)
    {
	ink_now.kind = INK_CORPSE;
	ink_now.key = c->body;
    }
    else if (vis->mobjflags & MF_SHOOTABLE)
    {
	ink_now.kind = INK_MONSTER;
	ink_now.key = c->alive;
    }
    else
	ink_now.kind = INK_THING;
}

// ---------------------------------------------------------------- the page

#define SPRITE(p)	((p)->kind >= INK_THING)
#define SURFACE(p)	((p)->kind < INK_GRATE)

static unsigned char	page[W * H];		// 1 is ink

static int Edge (inkpix_t* a, inkpix_t* b)
{
    int near, gap;

    if (a->kind != b->kind || a->key != b->key)
	return 1;
    if (a->kind != INK_WALL)
	return 0;
    near = a->far < b->far ? a->far : b->far;
    gap = abs(a->far - b->far);
    return gap > 16 && gap > near / 5;
}

static int Tone (inkpix_t* p)
{
    // the average of what this thing looks like around here, so a face reads as a face
    int dx, dy, sum = p->tone * 2, n = 2;

    for (dy = -1; dy <= 1; dy++)
	for (dx = -1; dx <= 1; dx++)
	{
	    inkpix_t* o = p + dy * W + dx;

	    if (o >= ink_buf && o < ink_buf + W * H && o->kind == p->kind && o->key == p->key)
	    {
		sum += o->tone;
		n++;
	    }
	}
    return sum / n;
}

void Ink_Target (mobj_t* thing)
{
    // where the renderer last put this thing (the same sums as R_ProjectSprite)
    fixed_t x, y, tz, scale;
    int	    mid, high, cx, cy;

    box[2] = 0;
    if (!thing)
	return;
    x = thing->x - viewx;
    y = thing->y - viewy;
    tz = FixedMul(x, viewcos) + FixedMul(y, viewsin);
    if (tz < 16 * FRACUNIT)
	return;
    scale = FixedDiv(projection, tz);
    cx = viewwindowx + ((centerxfrac + FixedMul(FixedMul(x, viewsin) - FixedMul(y, viewcos), scale)) >> FRACBITS);
    mid = thing->z + thing->height / 2 - viewz;
    cy = viewwindowy + ((centeryfrac - FixedMul(mid, scale)) >> FRACBITS);
    high = FixedMul(thing->height / 2, scale) >> FRACBITS;
    high = high < 6 ? 6 : high > 70 ? 70 : high;
    box[0] = cx - high * 3 / 4 - 3;
    box[1] = cy - high - 3;
    box[2] = cx + high * 3 / 4 + 3;
    box[3] = cy + high + 3;
}

static void Dots (const int* dots, int n, int ink)
{
    int i, dx, dy, r = ink ? 0 : 1;

    for (i = 0; i < n; i++)
	for (dy = -r; dy <= r; dy++)
	    for (dx = -r; dx <= r; dx++)
	    {
		int x = dots[i * 2] + dx, y = dots[i * 2 + 1] + dy;

		if (x >= 0 && x < W && y >= 0 && y < H)
		    page[y * W + x] = ink;
	    }
}

static void Sights (void)
{
    // A small cross, and corners round whoever a shot would hit. Paper goes down round every
    // dot before any of the ink does, so they show up on black as well.
    static const int	arms[] = { -5,0, -4,0, -3,0, 3,0, 4,0, 5,0, 0,-5, 0,-4, 0,-3, 0,3, 0,4, 0,5 };
    int			cross[24];
    int			dots[2 * 4 * 24], n = 0, i, j, k, in;

    for (i = 0; i < 12; i++)
    {
	cross[i * 2] = viewwindowx + viewwidth / 2 + arms[i * 2];
	cross[i * 2 + 1] = viewwindowy + viewheight / 2 - 2 + arms[i * 2 + 1];
    }
    if (box[2])
    {
	int leg = (box[2] - box[0]) / 4;

	leg = leg > 6 ? 6 : leg;
	for (i = 0; i < 4; i += 2)
	    for (j = 1; j < 4; j += 2)
		for (k = 0; k < leg; k++)
		    for (in = 0; in < 2; in++)		// two dots thick, the second one inside
		    {
			dots[n * 2] = box[i] + (i ? -k : k);
			dots[n++ * 2 + 1] = box[j] + (j > 1 ? -in : in);
			dots[n * 2] = box[i] + (i ? -in : in);
			dots[n++ * 2 + 1] = box[j] + (j > 1 ? -k : k);
		    }
    }
    Dots(cross, 12, 0);
    Dots(dots, n, 0);
    Dots(cross, 12, 1);
    Dots(dots, n, 1);
}

static void Pack (unsigned char* out, int flip)
{
    int i;

    memset(out, 0, W * H / 8);
    for (i = 0; i < W * H; i++)
	if (page[i] == flip)
	    out[i >> 3] |= 0x80 >> (i & 7);
}

static void Map (void)
{
    // the engine draws its map in colour on black: walls in reds, steps in browns and yellows
    int x, y;

    memset(page, 0, sizeof(page));
    for (y = 0; y < H - 1; y++)
	for (x = 0; x < W - 1; x++)
	{
	    byte c = I_VideoBuffer[y * W + x];

	    if (!c)
		continue;
	    page[y * W + x] = 1;
	    if ((c >= 176 && c < 192) || c >= 208)
		page[y * W + x + 1] = page[y * W + x + W] = 1;
	}
}

void Ink_Frame (unsigned char* out)
{
    int		    x, y, i, dx, dy;
    inkpix_t*	    p = ink_buf;
    unsigned char*  q = page;

    if (automapactive)
    {
	Map();
	Pack(out, 0);
	return;
    }

    // what each surface is made of
    for (i = 0; i < W * H; i++, p++, q++)
	if (SPRITE(p))
	    *q = (p->kind == INK_GUN ? p->tone : Tone(p)) < p->key;
	else if (p->kind == INK_GRATE)
	    *q = 1;
	else
	    *q = p->dark ^ p->detail;

    // where one stops and the next starts, heavier up close
    for (y = 0; y < H - 1; y++)
	for (x = 0; x < W - 1; x++)
	{
	    int side, under;

	    p = ink_buf + (i = y * W + x);
	    if (!SURFACE(p))
		continue;
	    // an upright line is somewhere else entirely by the next picture when you turn, and leaves a
	    // trail; one along the floor or the ceiling mostly slides along itself
	    side = ink_lines && SURFACE(p + 1) && p->dark == p[1].dark && Edge(p, p + 1);
	    under = SURFACE(p + W) && p->dark == p[W].dark && Edge(p, p + W);
	    if (side || under)
	    {
		page[i] = !p->dark;
		if (p->far < 200)
		{
		    if (side)
			page[i + 1] = !p->dark;
		    if (under)
			page[i + W] = !p->dark;
		}
	    }
	}

    // things stand out from whatever is behind them: a black rim, then a white halo
    for (y = 1; y < H - 1; y++)
	for (x = 1; x < W - 1; x++)
	{
	    int rim = 0, halo = 0;

	    p = ink_buf + (i = y * W + x);
	    for (dy = -1; dy <= 1; dy++)
		for (dx = -1; dx <= 1; dx++)
		{
		    inkpix_t* o = p + dy * W + dx;

		    if (SPRITE(p) && !(dx && dy) && (!SPRITE(o) || o->far > p->far + 24))
			rim = 1;
		    if (SPRITE(o) && (!SPRITE(p) || p->far > o->far + 24))
			halo = 1;
		}
	    if (halo)
		page[i] = 0;
	    else if (rim)
		page[i] = 1;
	    else if (p->kind != INK_GUN && y > 1 && x > 1 && y < H - 2 && x < W - 2
		     && ((p + 2)->kind == INK_GUN || (p - 2)->kind == INK_GUN || (p + W + W)->kind == INK_GUN))
		page[i] = 0;			// the gun gets a wider one
	}

    Sights();

    // untouchable: the world turns inside out, once, and stays that way until it wears off
    Pack(out, players[displayplayer].powers[pw_invulnerability] > 0);
}
