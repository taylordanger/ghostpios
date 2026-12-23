// GhostPiOS: Doom for a host that owns the screen, the keys and the clock.
//
// Commands come in on stdin, a letter and its arguments, and each is answered on stdout with the
// state of the game and a 320x200 page of ink. Time only passes when the host asks for it, so the
// game runs exactly as fast as the panel can show it.
//
//   T tics nkeys (down key)*	let that much time pass with these keys pressed or let go
//   N skill episode map	start a game
//   S slot			save it
//   L slot			load it
//   A steps			how far either side a shot looks for something to hit, 0 to 6
//   V size			how much of the page to use: 3 (96x48) to 10 (320x168), 11 for all of it
//   D how			lines on walls and floors: 0 none, 1 few, 2 all, 3 all but while it's turning
//   X				leave the level, as if by its exit (the tests are in a hurry)
//   Q				stop
//
// Copyright (C) 2026 taylordanger. GNU General Public License, version 2 or later; see COPYING.

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "doomdef.h"
#include "doomgeneric.h"
#include "doomstat.h"
#include "d_items.h"
#include "d_loop.h"
#include "g_game.h"
#include "i_video.h"
#include "p_local.h"
#include "p_saveg.h"
#include "r_local.h"
#include "sounds.h"
#include "ink.h"

#define KEYS	64

extern int	    showMessages;
extern char*	    savegamedir;
void		    R_SetViewSize (int blocks, int detail);

int		    ghost_aim = 3;
extern mobj_t*	    linetarget;

static int	    wire;			// where the answers go; stdout itself goes to stderr
static unsigned	    clock_ms;
static struct { unsigned char down, key; } keys[KEYS];
static int	    key_at, key_count;
static unsigned char fresh[256];		// keys that went down in this very tic
static char	    message[64];
static unsigned	    heard;			// a bit for each kind of noise since the last answer
static int	    loudest, loudest_from;
static int	    draw_lines = 3;

// ---------------------------------------------------------------- what the engine asks of us

void DG_Init (void) {}
void DG_DrawFrame (void) {}
void DG_SetWindowTitle (const char* title) {}
void DG_SleepMs (uint32_t ms)	{ clock_ms += ms; }
uint32_t DG_GetTicksMs (void)	{ return clock_ms; }

int DG_GetKey (int* down, unsigned char* key)
{
    if (key_at >= key_count)
	return 0;
    // a tap shorter than a tic still has to count: its release waits for the next one
    if (!keys[key_at].down && fresh[keys[key_at].key])
	return 0;
    *down = keys[key_at].down;
    *key = keys[key_at].key;
    if (*down)
	fresh[*key] = 1;
    key_at++;
    return 1;
}

// Noises, by how much you'd want to know about them.
enum { QUIET, H_ITEM, H_SWITCH, H_DEATH, H_GROWL, H_LIFT, H_DOOR, H_TELEPORT, H_SHOT, H_BANG, H_WOKE };

static int Noise (int sfx)
{
    if ((sfx >= sfx_posit1 && sfx <= sfx_pesit) || sfx == sfx_bossit || sfx == sfx_sssit || sfx == sfx_skesit)
	return H_WOKE;
    if (sfx >= sfx_podth1 && sfx <= sfx_skedth)
	return H_DEATH;
    if (sfx >= sfx_posact && sfx <= sfx_vilact)
	return H_GROWL;

    switch (sfx)
    {
      case sfx_hoof: case sfx_metal: case sfx_skeact:			return H_GROWL;
      case sfx_doropn: case sfx_dorcls: case sfx_bdopn: case sfx_bdcls:	return H_DOOR;
      case sfx_pstart: case sfx_stnmov:					return H_LIFT;
      case sfx_barexp: case sfx_rxplod:					return H_BANG;
      case sfx_telept:							return H_TELEPORT;
      case sfx_swtchn: case sfx_swtchx:					return H_SWITCH;
      case sfx_itemup: case sfx_wpnup: case sfx_getpow:			return H_ITEM;
      case sfx_pistol: case sfx_shotgn: case sfx_firsht: case sfx_plasma:
      case sfx_rlaunc: case sfx_skeatk: case sfx_chgun:			return H_SHOT;
    }
    return QUIET;
}

static int Quarter (fixed_t x, fixed_t y)
{
    // 0 ahead, 1 to the right, 2 behind, 3 to the left
    mobj_t* me = players[consoleplayer].mo;
    angle_t a = R_PointToAngle2(me->x, me->y, x, y) - me->angle + ANG45;

    return (4 - (a >> 30)) & 3;
}

void Ghost_Heard (mobj_t* origin, int sfx)
{
    mobj_t* me = players[consoleplayer].mo;
    int	    kind = Noise(sfx);

    if (!kind || !me || gamestate != GS_LEVEL)
	return;
    if (kind == H_SHOT && (!origin || origin == me || origin->type == MT_PLAYER))
	return;
    if (origin && origin != me && P_AproxDistance(origin->x - me->x, origin->y - me->y) > 1200 * FRACUNIT)
	return;
    heard |= 1 << kind;
    if (kind > loudest)
    {
	loudest = kind;
	loudest_from = origin && origin != me ? Quarter(origin->x, origin->y) : 0;
    }
}

// ---------------------------------------------------------------- the wire

static void Get (void* to, int n)
{
    unsigned char* p = to;

    while (n)
    {
	int got = read(0, p, n);

	if (got < 0 && errno == EINTR)
	    continue;
	if (got <= 0)
	    _exit(0);				// the host has gone
	p += got;
	n -= got;
    }
}

static int Byte (void)
{
    unsigned char b;

    Get(&b, 1);
    return b;
}

static void Put (const void* from, int n)
{
    const unsigned char* p = from;

    while (n)
    {
	int put = write(wire, p, n);

	if (put < 0 && errno == EINTR)
	    continue;
	if (put <= 0)
	    _exit(0);
	p += put;
	n -= put;
    }
}

static unsigned char	answer[160 + SCREENWIDTH * SCREENHEIGHT / 8];
static int		at;

static void B (int v)	{ answer[at++] = v < 0 ? 0 : v > 255 ? 255 : v; }
static void S (int v)	{ v = v < -32768 ? -32768 : v > 32767 ? 32767 : v; answer[at++] = v & 255; answer[at++] = (v >> 8) & 255; }

static mobj_t* Lined_Up (void)
{
    // who would a shot fired now hit? (p_pspr.c looks the same way when it matters)
    mobj_t* me = players[consoleplayer].mo;
    int	    i;

    if (gamestate != GS_LEVEL || !me || players[consoleplayer].playerstate != PST_LIVE)
	return NULL;
    for (i = 1; i <= ghost_aim * 2 + 1; i++)
    {
	P_AimLineAttack(me, me->angle + ((i / 2) << 25) * ((i & 1) ? -1 : 1), 16 * 64 * FRACUNIT);
	if (linetarget)
	    return linetarget;
    }
    return NULL;
}

static void Answer (void)
{
    player_t*	p = &players[consoleplayer];
    int		i, bits, live = gamestate == GS_LEVEL && p->mo;
    ammotype_t	ammo = weaponinfo[p->readyweapon].ammo;
    mobj_t*	target;

    at = 0;
    target = Lined_Up();
    Ink_Target(target);
    memset(answer, 0, 160);
    memcpy(answer, "INK1", 4);
    at = 4;
    B(gamestate);				// 0 playing, 1 the tally after a level, 2 the ending, 3 nothing yet
    B(gamemode);				// 0 shareware, 1 registered, 2 commercial (Doom II), 3 retail
    B(gameskill);
    B(gameepisode);
    B(gamemap);
    B(live && p->playerstate == PST_DEAD);
    B(automapactive);
    B(p->readyweapon);
    S(live ? p->mo->health : p->health);
    S(p->armorpoints);
    B(p->armortype);
    S(ammo == am_noammo ? -1 : p->ammo[ammo]);
    S(ammo == am_noammo ? -1 : p->maxammo[ammo]);
    for (i = 0; i < NUMAMMO; i++)
	S(p->ammo[i]);
    for (i = bits = 0; i < NUMCARDS; i++)
	bits |= p->cards[i] << i;
    B(bits);					// blue, yellow and red cards, then the skulls
    for (i = bits = 0; i < NUMWEAPONS; i++)
	bits |= p->weaponowned[i] << i;
    S(bits);
    for (i = bits = 0; i < NUMPOWERS; i++)
	bits |= (p->powers[i] != 0) << i;
    B(bits);					// invulnerable, berserk, unseen, suit, map, visor
    B(p->damagecount);
    B(live && p->attacker && p->attacker != p->mo ? Quarter(p->attacker->x, p->attacker->y) : 0);
    B(loudest);
    B(loudest_from);
    S(heard);
    S(p->killcount);
    S(totalkills);
    S(p->itemcount);
    S(totalitems);
    S(p->secretcount);
    S(totalsecret);
    S(leveltime / TICRATE);
    B(target != NULL);				// something's in the sights
    memcpy(answer + 96, message, sizeof(message));
    at = 160;

    if (gamestate == GS_LEVEL && gametic)
	Ink_Frame(answer + at);
    else
	memset(answer + at, 255, sizeof(answer) - at);
    Put(answer, sizeof(answer));
    loudest = loudest_from = heard = 0;
    memset(message, 0, sizeof(message));
}

// ---------------------------------------------------------------- time

static void Lines (void)
{
    // Ink can't keep up with fine lines sliding past, and smears them. So they go when you've
    // been turning for a moment, and come back when the picture holds still. A quick nudge of
    // the aim isn't worth redrawing every brick for.
    static angle_t  was;
    static int	    turning, steady;
    mobj_t*	    me = players[consoleplayer].mo;
    int		    turned;

    if (draw_lines < 3 || !me)
    {
	ink_lines = draw_lines < 3 ? draw_lines : 2;
	return;
    }
    turned = abs((int) (me->angle - was)) > ANG45 / 45;
    was = me->angle;
    turning = turned ? turning + 1 : 0;
    steady = turned ? 0 : steady + 1;
    if (turning > 2)
	ink_lines = 0;
    else if (steady > 1)
	ink_lines = P_AproxDistance(me->momx, me->momy) > 2 * FRACUNIT ? 1 : 2;
}

static void Run (int tics)
{
    while (tics-- > 0)
    {
	player_t* p = &players[consoleplayer];

	nodrawers = tics > 0;			// only the last one is going to be seen
	wipegamestate = gamestate;		// and nothing melts
	memset(fresh, 0, sizeof(fresh));
	if (!nodrawers)
	    Lines();
	if (!nodrawers)
	    memset(ink_buf, 0, SCREENWIDTH * SCREENHEIGHT * sizeof(*ink_buf));
	doomgeneric_Tick();
	clock_ms += 1000 / TICRATE;
	if (p->message)
	{
	    strncpy(message, p->message, sizeof(message) - 1);
	    p->message = NULL;
	}
    }
}

int main (int argc, char** argv)
{
    static char dir[] = "saves/";
    int		c, a, b;

    setvbuf(stdout, NULL, _IOLBF, 0);		// so the log ends with whatever went wrong
    wire = dup(1);
    dup2(2, 1);					// the engine likes to chat, and that isn't for the host
    mkdir("saves", 0755);
    singletics = true;
    doomgeneric_Create(argc, argv);
    savegamedir = dir;
    showMessages = 0;				// left where we can read them
    vanilla_savegame_limit = 0;
    R_SetViewSize(11, 0);
    Run(1);
    Answer();

    for (;;)
    {
	c = Byte();
	switch (c)
	{
	  case 'T':
	    a = Byte();
	    b = Byte();
	    if (key_at)
	    {
		memmove(keys, keys + key_at, (key_count - key_at) * sizeof(*keys));
		key_count -= key_at;
		key_at = 0;
	    }
	    while (b--)
	    {
		unsigned char k[2];

		Get(k, 2);
		if (key_count < KEYS)
		{
		    keys[key_count].down = k[0];
		    keys[key_count++].key = k[1];
		}
	    }
	    Run(a < 1 ? 1 : a > 35 ? 35 : a);
	    break;

	  case 'N':
	    a = Byte();
	    b = Byte();
	    G_DeferedInitNew(a > sk_nightmare ? sk_nightmare : a, b, Byte());
	    Run(2);
	    break;

	  case 'S':
	    a = Byte();
	    if (gamestate == GS_LEVEL && players[consoleplayer].playerstate == PST_LIVE)
	    {
		G_SaveGame(a, "ghostpios");
		Run(3);
	    }
	    break;

	  case 'L':
	    a = Byte();
	    G_LoadGame(P_SaveGameFile(a));
	    Run(2);
	    break;

	  case 'A':
	    a = Byte();
	    ghost_aim = a > 6 ? 6 : a;
	    break;

	  case 'V':
	    a = Byte();
	    R_SetViewSize(a < 3 ? 3 : a > 11 ? 11 : a, 0);
	    if (gamestate == GS_LEVEL)
		Run(1);
	    break;

	  case 'D':
	    draw_lines = Byte();
	    break;

	  case 'X':
	    if (gamestate == GS_LEVEL)
		G_ExitLevel();
	    Run(2);
	    break;

	  case 'Q':
	    _exit(0);

	  default:
	    fprintf(stderr, "ghostdoom: no such command, %d\n", c);
	    _exit(2);
	}
	Answer();
    }
}
