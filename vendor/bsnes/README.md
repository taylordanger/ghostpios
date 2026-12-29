# A Super Nintendo, for a black and white panel

This is [bsnes](https://github.com/bsnes-emu/bsnes) (commit `11fa5e7608b6cc887d900541feef38a5947a8c6f`), by byuu and
others. It's under the GNU General Public License, version 3 or later: see `LICENSE.txt` and `GPLv3.txt`. That covers
everything in this folder, GhostPiOS's additions included, except `libco` and `nall`, which are under the ISC license
(it's in `LICENSE.txt` too).

It's a program of its own. The shell starts it, sends it buttons and time down a pipe, and gets back a page of ink
(`ghost/super.cpp` has the whole conversation at the top). Nothing in here is linked into GhostPiOS.

No games are included, and neither is the inside of any chip that was. A few cartridges had a second processor whose
program has never been given away. bsnes does without it where it can, and the shell says so where it can't.

## What GhostPiOS changed

New files:

- `ghost/super.cpp`: the pipe, the cartridge, the battery, going back in time, and looking ahead
- `ghost/art.c`, `ghost/art.h`: what it looks like in ink

Changed files, each with a note at the top. Files that only other systems need were left out: there's no window, sound
card, debugger or menu in here.

- `sfc/ppu-fast/ppu.hpp`, `sfc/ppu-fast/line.cpp`: as each line's drawn, it's shown to whoever's watching, once with only
  the scenery on it and once with everybody in front. And it needn't be drawn at all, if nobody's going to look
- `sfc/ppu-fast/ppu.cpp`: where every layer had got to is kept even when the sound isn't wanted
- `sfc/sfc.hpp`, `sfc/coprocessor/icd`: no Super Game Boy. Game Boo has a Game Boy already

## Building it by hand

Game Boo does this by itself, the first time you play a Super Nintendo cartridge. It takes 350 MB of memory for the
biggest of them, and about a minute of one processor's time. From somewhere else, so nothing lands in this folder:

    V=/opt/ghostink/vendor/bsnes
    F="-I$V -O3 -DBUILD_PERFORMANCE -DNDEBUG -DLIBCO_MPROTECT -fno-strict-aliasing -fwrapv -w"
    for d in interface system controller cartridge memory cpu smp dsp ppu expansion coprocessor slot; do
      g++ -std=c++17 $F -c $V/sfc/$d/$d.cpp -o $d.o
    done
    g++ -std=c++17 $F -c $V/sfc/ppu-fast/ppu.cpp -o ppu-fast.o
    for d in arm7tdmi spc700 wdc65816; do g++ -std=c++17 $F -c $V/processor/$d/$d.cpp -o $d.o; done
    g++ -std=c++17 $F -c $V/emulator/emulator.cpp -o emulator.o
    g++ -std=c++17 $F -c $V/ghost/super.cpp -o super.o
    gcc -std=gnu17 $F -c $V/libco/libco.c -o libco.o
    gcc -std=gnu17 $F -c $V/ghost/art.c -o art.o
    g++ *.o -o ghostsuper -lm -ldl
