# Doom's engine, for a black and white panel

This is [doomgeneric](https://github.com/ozkl/doomgeneric) (commit `e257a09527062bfb986b6e5e0780839b6cbd5b71`), which is
Chocolate Doom, which is the source code id Software released. It's under the GNU General Public License, version 2 or
later: see `COPYING`. That covers everything in this folder, GhostPiOS's additions included.

It's a program of its own. The shell starts it, sends it keys and time down a pipe, and gets back a page of ink and the
state of the game (`ghost.c` has the whole conversation at the top). Nothing in here is linked into GhostPiOS.

No game data is included. The app fetches [Freedoom](https://freedoom.github.io), or plays a WAD of yours.

## What GhostPiOS changed

New files:

- `ghost.c`: the pipe, the keys, the clock, what would have been heard, and who's in the sights
- `ink.c`, `ink.h`: the black and white picture

Changed files, each with a note at the top. Files that only other systems need were left out.

- `r_draw.c`, `r_segs.c`, `r_plane.c`, `r_things.c`: as each pixel is drawn, write down what it belongs to
- `r_main.c`, `p_spec.c`: no muzzle flash on the walls, no flickering lights, no moving textures. Every one of those
  would flip half a panel of ink for nothing
- `p_user.c`, `p_pspr.c`: you don't bob and the gun doesn't sway, which used to redraw every edge at every step
- `p_pspr.c`: a shot that nearly lines up does, because what you see is a moment old
- `s_sound.c`: there's no sound, so `ghost.c` is told what would have been heard
- `d_main.c`, `am_map.c`: no status bar or messages. The shell draws those
- `i_video.c`: no colour frame
- `r_defs.h`, `r_plane.c`, `r_things.h`: roomier limits

## Building it by hand

The Doom app does this by itself the first time. From somewhere else, so nothing lands in this folder:

    gcc -std=gnu17 -O2 -w -fsigned-char -DNORMALUNIX -DLINUX -DSNDSERV -D_DEFAULT_SOURCE vendor/doom/*.c -o ghostdoom -lm
