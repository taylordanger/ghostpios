<div align="center">

# GhostPiOS

**A Haunted Pocket Computer OS**

A 1-bit e-paper desktop for Raspberry Pi. Wire up a panel, plug in a keyboard, and meet Ghostie.

[Flash and boot](#flash-and-boot) · [Install on Pi OS](#install-ghostink-on-raspberry-pi-os) · [Supported panels](#supported-panels) · [Build the image](#build-the-image)

<img src="docs/shell-simulated.png" alt="GhostPiOS shell on a simulated 400 by 300 e-paper panel" width="560">

<sub>GhostPiOS shell · 400 × 300 panel simulation</sub>

</div>

## Choose your mode

**GhostPiOS** is the flashable Raspberry Pi OS image. **Ghostink** drives the panel and can also be installed on an existing Raspberry Pi OS system. It manages the faint traces that partial refreshes leave on e-paper, which is where Ghostie gets its name.

| Mode | What appears on the panel |
|---|---|
| **Shell** · default | The 1-bit GhostPiOS desktop with Terminal, Notes, Files, Reader, Web, Stats, and Ghostie. Runs on Raspberry Pi OS Lite. |
| **Desktop** | The regular Raspberry Pi desktop mirrored onto e-paper. |
| **Terminal** | A full-screen login shell that works on panels as small as 1.54 inches. |

> **Hardware status in v0.5:** First boot and the shell have run on a Pi 5 with a Waveshare 4.2-inch V2. Two-panel support (new in v0.5), mouse input, the Apps launcher, and GUI windows were tested in simulation, including keyboard and mouse input to a real X11 program and two panels driven through Waveshare's real driver code with simulated GPIO and SPI. The other panel profiles were checked against Waveshare’s driver code the same way.

## Flash and boot

1. Get a `ghostpios-*.img.xz` (see [Build the image](#build-the-image)).
2. Flash it with **Raspberry Pi Imager**: *Choose OS → Use custom*. Imager 2 skips its customisation step for custom images. That's expected: ghostpios asks on the panel instead.
3. Wire the panel using the [Waveshare pinout](#wiring), plug in a USB keyboard, put the card in, power on.
4. The first boot takes a few minutes, because Pi OS resizes the card and reboots before ghostink starts. Then the panel asks for a **name and password**. That becomes the Pi's account, and the shell comes up. `sudo` asks for that password, as it does on any new Raspberry Pi OS. The shell can shut the Pi down and do [a few other things](#what-the-shell-may-do-as-root) without it.

If the image wasn't built with `--panel`, the panel can't draw anything until it knows what it is: open `http://raspberrypi.local:8080` on your phone (same network, so plug in Ethernet the first time), click **Try** until the panel says **IT WORKS**, then click **Use this panel**.

**Or let Imager fetch it.** In Raspberry Pi Imager 2, click **App Options**, then **Edit** beside *Content Repository*. Choose **Use custom URL**, paste `https://taylordanger.github.io/ghostpios/rpi-imager.json`, and click **Apply & Restart**. Choose **Raspberry Pi 5**, and the operating systems are GhostPiOS's, from the newest release. Imager keeps that list until you choose **Raspberry Pi (default)** the same way. From a terminal: `rpi-imager --repo https://taylordanger.github.io/ghostpios/rpi-imager.json`.

Wi-Fi: open the terminal (Ctrl+Alt+T) and run `sudo nmtui`. SSH: `sudo systemctl enable --now ssh`.

There are two images: **shell** (Pi OS Lite plus the ghostpios shell, the small one) and **desktop** (Pi OS with desktop, mirrored). Shell is the default.

## The shell

ghostink draws every frame of the shell itself, in pure black and white, sized to the panel. Nothing animates, nothing blinks, so the panel only refreshes when something you did changed the picture. Most actions are a single fast partial refresh.

A keyboard is all you need. A game controller works too, USB or Bluetooth: the pad is the arrows, the bottom button is Enter and the right one Esc. So does a mouse: click icons, tabs and menu items, a window's **[x]** to close it or **[_]** to tuck it away and go home; right-click outside a window for the ghost menu; the wheel scrolls lists and turns reader pages. In lists, click once to pick and again to open (e-paper is too slow for double-clicks). The pointer hides while you type. On the 4.2" V2 it [keeps up with your hand](#the-pointer); on other panels each move costs a quick partial refresh, so it hops. `mouse_speed` in `ghostink.txt` sets how far.

**No keyboard yet?** Click **BT** at the top of any screen and pair one without typing a thing. [More below](#bluetooth).

**Home opens on the launcher.** Each chip holds a different app symbol. Press ↑ or ↓ to choose an app and Enter to open it. Press ← or → to turn pages, or click a page arrow. The wheel moves through the list. A single click opens a row. The After Hours portrait stays still as the selection moves.

The rows carry live readings: to-dos due, how far into your book you are, disk space, Wi-Fi strength, humidity, a GPS fix, your Signal in Dead Air. The line under the portrait says more about the one you're on. The portrait picks itself: rain when it's raining where you are, the lamp room at dusk, the cinema roof at midnight. `home_art` in `ghostink.txt` pins one you like. The rail down the right-hand side is the day, midnight to midnight.

**Black is the machine, white is the paper.** Lists, gauges, maps, card duels and the terminal are white on black, like the launcher. Books, notes, drafts and web pages are paper. An app gets the whole screen: one bar on top, and a dock underneath with what's open on the left and what the keys do on the right. Going from home into a black screen is a quick refresh rather than a flash. `terminal = paper` turns the terminal back if you'd rather.

<div align="center">
<img src="docs/cockpit-simulated.png" alt="Four GhostPiOS screens: Stats with a wireframe Ghostie and four dials, the Apps parts bay, Ghostie's room, and a card duel" width="820">
</div>

Open F1 to change the home style. Choose *Switch to town* for Port Signal, where buildings open apps and the lights reflect Wi-Fi, GPS and to-dos. From town, *Switch to icons* brings up the grid. From the grid, *Switch to launcher* brings back the portrait. An explicit `home` setting in the boot file takes priority on restart.

### Keyboard shortcuts

| Key | Does |
|---|---|
| **F1** (or Super / Menu, or right-click) | the ghost menu: apps, exorcise, sleep, restart, shut down |
| arrows + **Enter** | choose an app on the home screen and open it |
| **Ctrl+Alt+T / N / F** | open Terminal / Notes / Files |
| **Ctrl+Alt+A** | open Apps |
| **Ctrl+Alt+W** | open Web |
| **Ctrl+Alt+-** and **Ctrl+Alt+=** | in a program's window (Chromium, NetSurf...): [zoom out and in](#zooming-out-of-a-program), the program's own bars and all |
| **Ctrl+Alt+Enter** | give that program the whole panel, and take it back |
| **Ctrl+Alt+D** | in a program's window: sharp letters, pictures in dots, or both |
| **Alt+1…9**, **Alt+Tab** | switch between open apps |
| **Alt+0** or **Ctrl+Alt+H** | home |
| **Alt+S** | split view (two apps side by side), **Alt+←/→** moves focus |
| **Esc** | back: closes the shell's own apps (Apps, Files, Notes, Reader, Web, Stats, Ghostie). In the terminal and in programs, Esc belongs to the program; use Alt+W there |
| **Alt+W** | close the app |
| **Ctrl+Alt+R** | exorcise: a full refresh that wipes the ghosting |
| **Ctrl+Alt+S** | put the panel to sleep (any key wakes it) |
| **Alt+M** | with [two panels](#two-panels): move the app to the other screen; in the Reader or Web, open the page as a two-page book |

### Built-in apps

- **Terminal**: a real login shell (bash, with the panel's size as its window size). `htop`, `vim` and friends work, in 1-bit.
- **Notes**: one plain text file, `~/.local/share/ghostink/notes.txt`. Lines starting `[ ]` become checkboxes, **Alt+X** ticks them, and Ghostie counts what's left on the home screen.
- **Files**: browse your home folder. Enter opens a folder, or opens a text file in the reader. Backspace goes up.
- **Reader**: EPUB and plain-text books from `~/books`. [More below](#the-reader).
- **Web**: the internet as pages you turn. [More below](#the-web).
- **Stats** (in the F1 menu): Ghostie as a ship's schematic, with CPU, memory, heat and disk wired in as dials. Updates every 10 s.
- **Ghostie**: your pet. Feed it, pet it, lose at hide and seek. [More below](#ghostie).
- **Settings**: Raspberry Pi OS's own `raspi-config`, in a window: Wi-Fi country, SSH, interfaces, localisation, boot options, the lot.
- **Navigator**, **Airwaves** and **Sensors**: the field kit. [More below](#the-field-kit).
- **Apps**: everything else, as a parts bay of cards. Arrows walk between them, **Tab** goes to the next bay.
  - *GhostPiOS*: the shell's other apps: Web, Feeds, Tides & weather, Send to Ghostie, Writer, Bench, Gallery, Timer, Shelf, Time & date and Stats. [More below](#more-apps).
  - *Raspberry Pi*: [Bluetooth](#bluetooth), Settings, Wi-Fi & network (`nmtui`), **Update ghostpios** ([what's new, and the way back](#updates)), Update everything (`apt full-upgrade`).
  - *Games*: Dead Air Trading Club, The Sixth Light (its story), [Game Boo](#game-boo) (Game Boy and Super Nintendo cartridges), [Doom](#doom) and Adventures. [More below](#games).
  - *Programs*: every installed program with a menu entry. Text ones (htop, w3m, Lynx...) open in a terminal window. **GUI ones open in a window too**: each gets its own invisible X screen the size of the window, turned 1-bit, with your keys and mouse passed in. Browsers get crisp letters with pictures and video in dots, editors are **sharp** all over, and everything else is in dots all over (smoother shading). **Ctrl+Alt+D** goes round the three.
  - *Add programs*: one-click `apt install` for Thonny, Chromium, NetSurf, w3m, Lynx, Mousepad, a calculator, PCManFM, htop and frotz. Anything else: `sudo apt install` in the terminal, then it shows up here.

### Zooming out of a program

A browser on a 4.2" panel has 381 by 254 dots to live in, and its own tabs and toolbar take a third of that. Zooming the page out (**Ctrl+-**) doesn't help, because they stay the size they are. So the whole program zooms out: it's given a bigger screen, and that's made smaller to fit. At 50% Chromium thinks it's on a screen of about 760 by 510.

- **With a mouse**: the **-** and **+** at the bottom right of any program's window. **FULL**, next to them, gives it the whole panel, with none of our bars, and in Chromium none of its own either. To get them back, push the pointer against the top edge and click **BARS**.
- **With a keyboard**: **Ctrl+Alt+-**, **Ctrl+Alt+=** and **Ctrl+Alt+Enter**.

For a video: **FULL**, and then the player's own full screen button (**F** on YouTube). While one's playing, the panel's kept as busy as it can be, which is a little over two pictures a second on the 4.2" V2. Each program remembers its zoom. Chromium starts at 67% on a small panel, since it cuts bits off itself any narrower than that. **Ctrl** and the wheel still zooms the page and nothing else.

Pictures and video get the most out of black and white: whatever greys there are get spread from black to white, dark scenes get their shadows lifted, edges get sharpened, and it's all put down in very fine, even dots. Letters on the same page stay crisp.

Plug in a mouse or keyboard and Ghostie says so (F1 → About lists what's connected). The dock always shows how to get back out of what you're in.

### Bluetooth

What you're pairing is usually the keyboard, so none of this needs one. A mouse does all of it.

<div align="center">
<img src="docs/bluetooth-simulated.png" alt="Pairing a keyboard with only a mouse, on a simulated 400 by 300 panel: home offering to pair one, the list of what's nearby, a code to type on the new keyboard, and Ghostie in hand once it's linked" width="820">
</div>

- **Getting there**: click **BT** in the top bar, on any screen. It's an outline while Bluetooth's on, solid while something's connected, and struck out while it's off. It's also in the ghost menu (right-click), on the launcher's second page, and in Apps → Raspberry Pi. With a mouse and no keyboard, the strip at the foot of the home screen offers to take you.
- **Pairing**: it's already looking when it opens. Put the thing in pairing mode, and click its name when it turns up. If there's a code, it comes up a key at a time: type it on the new keyboard, then Enter. For anything that wants a yes, a no or a number, there's a button for each. Whatever's under the pointer lights up before you click it.
- **Afterwards**: it finds its own way back. Click a connected one for its card, to disconnect it or forget it. One that's wandered off gets called back with a click. If you're about to let go of your only mouse or keyboard, it asks first.
- **What works**: keyboards, mice and game controllers. Phones and computers pair, but there's nothing for them to do here yet, and the Lite system has nothing that plays sound to headphones.

It talks to BlueZ, the Bluetooth service that Raspberry Pi OS already runs, over the system's message bus. The shell's user joins the `bluetooth` group for that.

### The reader

Drop `.epub` or `.txt` files into `~/books` (over `scp`, a USB stick and Files, whatever gets them there). The library lists them, most recently read first.

- **EPUB**: chapters, headings, scene breaks and verse come through. No DRM, no images; it's 1-bit and it's honest about it.
- **Plain text**: Project Gutenberg-style `CHAPTER I` headings and Markdown `#` headings become chapters. Poetry keeps its line breaks.
- Every book reopens where you left it, even if you change the font size or move it to a bigger panel. The footer shows the chapter, page and how far in you are.

| Key | Does |
|---|---|
| Space, →, ↓, Enter | next page |
| ←, ↑, Backspace | previous page |
| `[` `]` | previous / next chapter |
| **T** | table of contents |
| **B** | bookmark this page (it gets a dog-ear) |
| **M** | your bookmarks; **D** deletes one |
| Esc | back to the library |

A click on the right half of the page turns forward, the left half goes back. With [two panels](#two-panels), **Alt+M** opens the book across both.

### The web

![The Web app: the start page, an article, a photo dithered for the panel, and Ghostie standing in for a picture that's too big](docs/web-simulated.png)

The Web app reads the internet the way the Reader reads books. It fetches a page, keeps the article and leaves out the menus, sidebars, ads and footers ([readability-lxml](https://github.com/buriy/python-readability) does the finding when it's installed, as it is on the image; otherwise a simpler guess), then lays it out in the shell's own font, a page at a time. No scrolling, so no smear of partial refreshes.

- **Links** are underlined and numbered: type the number and press Enter, press Tab to step through the ones on the page, or click. **Backspace** goes back, to the same spot.
- **g** (or Ctrl+L) goes to an address; type words instead and it searches. **/** searches straight away, on DuckDuckGo's plain HTML page (`web_search` in `ghostink.txt` changes that).
- **Pictures** get a fixed slot, so the text never jumps when they arrive, and they're dithered as photos. One that's too big (over `web_image_kb`, 1.5 MB by default), broken, or switched off (`web_images = off`) gets Ghostie instead, eating it, hiding it or napping on it, with the picture's description. Click the card or press **i** to load it anyway. Tracking pixels and icons are left out entirely.
- **f** swaps between the article and the whole page (for front pages and forums where the guess is wrong).
- **b** bookmarks the page, **m** lists bookmarks, **h** history, **s** the start page, **r** reloads.
- **o** opens the page in a real browser (NetSurf, Chromium or Firefox, whichever is installed) for sites that need JavaScript; **w** opens it in w3m or Lynx for forms and logins.
- Downloads: an EPUB goes into `~/books` with a link to read it now; anything else goes to `~/Downloads`.
- With two panels, **Alt+M** spreads a long read across both.

It's a reader, not a full browser: no JavaScript, no forms, no logins. Bookmarks and history live in `~/.local/share/ghostink/web.json`.

### More apps

![Tides & weather, Send to Ghostie, Bench, Writer, Timer and Shelf, in the simulator](docs/apps-simulated.png)

All in **Apps**, under GhostPiOS (Adventures is under Games). Everything they keep stays on the Pi, as plain files you can get at.

- **Tides & weather** (US places): today's tide as a curve with the highs and lows, from NOAA's nearest prediction station; the National Weather Service's forecast and any alerts. The first time, type a town, a ZIP code or `lat,lon` (looked up on OpenStreetMap); it's kept in `~/.local/share/ghostink/place.json`. Tides are fetched once a day, the forecast every half hour, and the next tide shows on screen 2's status screen too. **p** changes the place, **r** refreshes. `place` and `tide_station` in `ghostink.txt` set them ahead of time.
- **Feeds**: RSS and Atom (Hackaday to start with). **a** adds one; a site's own address is fine, its feed is found. Posts open in Web, straight from the feed when it carries the whole post (so they read offline). **m** marks a feed read, **d d** removes it.
- **Send to Ghostie**: on your phone, open `http://<the Pi's name>.local:8475` (the app shows the address and a six-digit code). A phone only has to type the code once. Send a link and it opens in Web; send text and **n** puts it in Notes; send a file and it lands in `~/books` (EPUB, .txt), `~/Pictures`, `~/games` (story files), `~/gameboy` or `~/snes` ([cartridges](#game-boo)) or `~/Downloads`. Ghostie tells you when something arrives. Nothing gets in without the code. Ten wrong ones, from anywhere, and no new phone gets to try for a minute, then two, then four, up to an hour; phones it already knows aren't kept waiting. Click the code (or press **c**) for a new one, which forgets every phone. It stops taking files before the card's full. `inbox = off` turns it off.
- **Writer**: a quiet place to type, files in `~/writing`. 16px text (Ctrl+- for 12px), words counted, saved as you go. The page jumps half a screen at the bottom instead of scrolling line by line. **Ctrl+E** turns it into an EPUB in `~/books` (lines starting `#` become chapters); `writer_author` names you in it.
- **Bench**: a serial monitor for ESP32s, Arduinos and Picos on USB. Redraws at most once a second, so a chatty board doesn't keep the panel flashing; everything is logged to `~/bench`. **b** baud rate, **space** pause, **Enter** send a line, **r** reset the board (the ESP32 DTR/RTS dance).
- **Adventures**: interactive fiction (.z3/.z5/.z8 story files) in `~/games`, played with frotz in a terminal window. **f** opens the IF Archive in Web; download a story there and it lands in `~/games`.
- **Gallery**: pictures in `~/Pictures`, dithered for the panel. **s** runs a slideshow, one picture every `gallery_every` minutes: a photo frame that costs nothing between changes.
- **Timer**: **p** Pomodoro (25 on, 5 off, a long break every fourth), **n** a countdown, **a** an alarm at a time. They go off with the app closed and survive a restart; the bottom bar shows the next one, and an alert comes up when it's time.
- **Time & date** (or click the time in the top bar): the zone, whether the clock is synced with internet time, and the 12- or 24-hour clock (**h**). Raspberry Pi OS starts on UTC/London time, so once the Pi is online the shell works out your zone by itself: from your place in Tides & weather if you've set one, otherwise from your network's public address (ipapi.co, then ip-api.com). It sets the Pi's own zone too, so the terminal agrees. **z** picks one by hand (type a city), **a** works it out again. `timezone = America/Los_Angeles` in `ghostink.txt` names it outright; `timezone = off` leaves the Pi's alone.
- **Shelf**: catalogues of what you collect (films, LaserDiscs, books, records), one CSV file per shelf in `~/shelf`, so a spreadsheet opens them too. **a** add, **e** edit, **/** find, **s** sort, **d d** remove.

### Games

**Dead Air Trading Club** (Apps → Games): card duels in Port Signal, after midnight. 354 cards from six packs, eight prints of each: **2,832 to collect**, and every pack you add multiplies in.

- **Duel in town.** Twenty-four rivals in six leagues: June, Kit and Wren of Port Signal; a boss for each of Strange Signal's six sets; Midnight Court's six departments, each enforcing an ordinance; the four stops of The Night Ferry; the four buildings of After the Last Showing; and the three claimants of Three Suns. Each league after the Court opens once you've beaten a rival from the one before. Each turn you **Strike**, or swap in a card from reserve and the card going out sets off its Echo (Spark, Shield, Mend, Recall or Peek). The rival's next move is on screen before you choose. Inspecting a card shows every way to make the move (plain, on Appeal, with a Night Ferry ability), what each would declare and what could stop it, and costs nothing. Win and the rematch heats up: every Heat level gives their cards +1 HP, and from Heat 2 they bring more cards. Rewards go up with it.
- **Midnight Court** adds ordinances with seals, **Contest** (spend your move taking a seal) and **Appeal** (earned by Peek; ignore an ordinance once). **The Night Ferry**, **After the Last Showing** and **Three Suns** add once-per-duel abilities: Check Out, Claim Tag, Surface, Crosspatch, Apogee, Proof, Tacet, Wake-up Call, Callout, Impress and Dawn Passage. Moves that take the whole turn, and where Apogee sends a replacement, are under MORE in a duel. The rules are in the game's How to play, and in each pack's own notes in `ghostink/art/dead_air/packs`.
- **Prints.** Every card comes in Clear, Static, Broadcast, Misprint, Halftone, Negative, Ghost and Night Print. Each looks different on the panel, and each rarer print bends the rules a little.
- **Signal** buys packs (100 for five cards from a set; the fifth is never Clear). You earn it by using GhostPiOS: pages in Reader and on the Web, words in Writer, finished timers, checking the tides, looking after Ghostie, and winning. Each has a daily cap. **Cards hide around the OS** too: between book pages, in web pages and feed posts, behind pictures in Gallery, on the Shelf, in your Writer drafts. One find per place a day; Ghostie tells you when you've found one.
- **Your cards** (every set and department, silhouettes for the ones you haven't found), **your deck** (up to five, one of each card; the first leads), **Signal & finds**, and June's trade, which still works as before.
- **The Club (online)**: a ladder, your deck as a **ghost** that fights challengers while you're away, **live duels** taking turns (find someone, or challenge by name), and **trades**. The top 10 each week get a prize card. The club is a small Cloudflare Worker in `server/`: see [server/README.md](server/README.md) to put it on the air, then set `dead_air_club` in `ghostink.txt`.

Up/Down (or the pocket buttons) move, Enter picks, Esc goes back; Esc in a duel offers Keep playing, Save & leave, or Forfeit. Offline duels are saved after every move. On a 400×300 panel or bigger the screens show big portraits; on smaller ones, the card you've picked with the numbers beside it, and an ordinance's rule and counterplay on a second page.

Your collection is in `~/.local/share/ghostink/dead-air/` (readable only by you: it holds your club card). More packs can go in `~/.local/share/ghostink/dead-air/packs/<name>/` (a `cards.json` and its sheets); a card whose number is already taken is skipped.

**The Sixth Light** (Apps → Games, or *The Sixth Light* in the Dead Air hub): Dead Air's story. Your class falls asleep on the ferry home and wakes inside something huge and lost. Make a kid (boy or girl, one of six faces, a name, a jacket patch), wake on the beach and pay the Fare Gull, then work through it:

- **An island seen from above.** Every place is a building with a lamp for each person left to beat. The one the story wants next has a flag on it, and a sign along the bottom of every map says what to do next, in words.
- **Rooms you walk around in.** Arrows walk, Enter talks to whoever you're facing, and **Tab** walks you straight to whoever has the **!** over them. Step off the mat at the bottom to leave.
- **Five districts**, any order. Three small-time duelists hang around each one, two or three cards apiece, quick to beat and paid in Signal. Then two lieutenants. Each one you beat lights a lamp over the boss's door, and when they're all lit it opens. Beat the boss and a friend signs out: Nell, Milo, Inez, Dev, Luz. Each comes back to camp with a field note, a corner of the class photo and something to offer by the fire: routes, a replay reel, rival rosters, the lens, deck and trades.
- **Seven pieces of lens glass** once the photo's turned over, each held by a keeper, any order. Then light the tower. What's behind the eyelid stays off the maps until you do.
- **Five states** of the dream, each with two more small fry in it, the last one after the other four, then the ending at the Beam Cradle. After it the save stays finished and open: rematches, and **binder contracts** (name a card you don't have, beat a boss for it).

It's the town's duel engine and duel screen, so every rule applies. Each rival plays one readable habit, its next move is on screen before yours, and under each of your moves is what it'll do to both of you. Wardens, keepers and the dream's lieutenants get +1 HP a card, the dream's five states +2. A loss costs nothing and offers a retry, the deck, or camp. A first win over a lieutenant or better pays the rival's card plus a pick of three you don't own (the offer is saved before it's shown, so a restart brings back the same three); a rematch pays one of the rival's cards. Cards go into your one collection, each exactly once. The story keeps its own deck (five different cards, starting with Ghostie, Fog Hound, Marquee Moth, Ticket Phantom and Low Tide) and its own save, `~/.local/share/ghostink/dead-air/sixth-light.json`; a new story never touches your cards. The maps are drawn at their own size from 400×300 up; small panels, and panels with only GPIO buttons, step from person to person instead of walking. The design, maps and art are in `ghostink/art/dead_air/sixth_light`, with its own checker (`tools/check_campaign.py`).

<div align="center">
<img src="docs/sixth-light-simulated.png" alt="Four Sixth Light screens: the island from above, a room to walk around in, camp with the rescued friends, and a room in the dream" width="820">
</div>

The classic game runs in a plain terminal: `python3 /opt/ghostink/ghostink/dead_air.py` (or from the Terminal app). June, Kit and Wren play exactly as they do on the panel, and the two share June's trade.

**Adventures**: [above](#more-apps).

### Game Boo

Apps → Games → *Game Boo*. Game Boy and Super Nintendo cartridges, on paper. There's a machine in there for each. The Game Boy is our own, written from scratch for ink. The Super Nintendo is [bsnes](https://github.com/bsnes-emu/bsnes), with an artist of ours looking over its shoulder and drawing what it sees. The Pi builds each one the first time it's wanted: a few seconds for the first, more like half a minute for the second. It says how far along it is at the bottom of the shelf, and then your game starts by itself. You can go and do something else in the meantime.

#### Putting your own cartridges in

**There's a folder for them on the SD card.** Put the card in any computer, open the drive called `bootfs`, and next to `ghostink.txt` there's a folder called **`roms`**. Drop in **.gb**, **.gbc**, **.sfc** or **.smc** files, or zips of them, in folders of their own if you like. Eject the card, put it back in the Pi, and they're on the shelf. (*Update ghostpios* makes the folder on a card that hasn't got one. There's about 400 MB of room on that part of the card.)

If something in there can't be read, the bottom of the shelf says which file and why. If the machine itself is what's broken (the plug came out while it was being saved, say), it's thrown out and built again.

They can also come from your phone, with [Send to Ghostie](#more-apps), or go in `~/roms`, `~/gameboy` or `~/snes` on the Pi itself.

The Pi reads that folder and never writes to it, so your saves are kept at home, in `~/.local/share/ghostink`. If you're bringing one from another emulator (**.sav** or **.srm**, with the same name as its game), put it next to the game and that's where it starts from. (For a cartridge in a folder at home, the save goes right next to it, where any other emulator would look.) No commercial games come with this, and it won't find you any.

There are two cartridges in it already, both ours. In **Lights Out**, on the Game Boy, Ghostie has views about lamps. In **Lights On**, on the Super Nintendo, he's been made to go round and light them again. After those there's a shelf of nine free Game Boy games (puzzles, a platformer, a whole city), fetched one at a time.

<div align="center">
<img src="docs/gameboo-simulated.png" alt="Game Boo on a simulated 400 by 300 panel: the shelf of headstones, two moments in Lights Out, another game as a comic and as a woodcut, and the pause page" width="820">
</div>

<div align="center"><sub>Also in the picture: Big2Small by mdsteele, and Tobu Tobu Girl by Tangram Games (art CC BY 4.0).</sub></div>

#### What ink does to them

They redraw everything sixty times a second and think nothing of it. Ink minds. So:

- **The page holds still, and you walk across it.** The real ones slide the whole world along every time you take a step. These know what's scenery and what's you, so the scenery stays put, new ground gets inked in as you reach it, and the page turns when you run out. It remembers what's gone past, so you see further than you ever could. In Lights Out that's a quarter of the ink the sliding way takes, for the same walk. **C** goes through the other ways: *in steps*, and *slides*, like the real thing. That's only while you're the one moving. When the game moves its own camera with nobody at the controls (an intro, a story, a fly-past), the page goes with it, whichever way **C** is set, so the screen stays in the middle with the keys down the sides. Walk somewhere and it holds still again.
- **It looks ahead.** Ink takes a moment to get where it's going, so a picture of now is a picture of a moment ago by the time it's dry. So before each push the game's run on a few pictures with whatever you're holding down, the page is drawn from that, and then the game's put back where it was. With a simulated panel that keeps time like the real one, what you see trails your thumb by 45 ms on the Game Boy (it was 93) and 36 on the Super Nintendo (it would have been 102). If you let go in the meantime it guessed wrong, and the next push puts it right.
- **Fades don't happen.** The old room stays until the new one's ready.
- **Nothing flickers.** Things that blink because the old chip could only draw so many in a row are just there.
- **Shades**, on **V**: all of them, as dots; *comic*, where pale things go white; or *woodcut*, black and white and nothing else.
- **R takes it back.** Hold it and time runs backwards, for up to a minute. Ink's slower than glass, so it's only fair.
- **P takes a photograph**, in the panel's own four greys, which take a few seconds and look it. There's a copy in `~/Pictures/gameboo`. Game Boy games that used the little printer print the same way.

A Super Nintendo has more to say for itself: thirty-two thousand colours, and three or four sheets of scenery all sliding at different speeds. So there's a bit more to that one. It works out which sheet is the ground and holds that still. Far-off hills are drawn once, pale, and put right when you stop. The score stays where it is and gets a strip of paper to itself. Whatever most of the picture is (the sky, as a rule) is left as bare paper, anywhere busy becomes a line drawing, and everybody gets a black edge with a white line round it, so they don't get lost in the bricks.

<div align="center">
<img src="docs/superboo-simulated.png" alt="The Super Nintendo on a simulated 400 by 300 panel: the shelf, and Lights On: its title page with the keys down either side, what Ghostie's told at the start, two lamps being lit, and the end" width="820">
</div>

| Key | Game Boy | Super Nintendo | On a controller |
|---|---|---|---|
| arrows | the pad (so are **W A S D**) | the pad | pad or stick |
| **X** and **Z** | A and B (so are Space and J, K) | A and B (Space is B too) | the right and bottom buttons |
| **S** and **A** | | X and Y | the other two |
| **Q** and **W** | | L and R | the shoulder buttons |
| **Enter** and **Tab** | Start and Select | Start and Select | Start and Select |
| hold **R**, hold **F** | take it back, get on with it | the same | the shoulders, or the triggers on the Super Nintendo |
| **C**, **V**, **P** | how the page moves, the shades, a photograph | the same | |
| **-** and **=** | quicker or cleaner ink | the same | |
| **Esc** | pause, and everything else | the same | the middle button |

When the scenery doesn't reach the edges of the page, the keys are written down the sides.

Your place is kept when you pause, when you leave and every minute or so. On the Waveshare 4.2" V2 (landscape) it plays live, on the same quick pushes as Doom and with the same scrub now and then. Other panels get it a move at a time: press something, and the game carries on until the page settles. That needs room for 160 by 144 dots, or 192 by 168 for a Super Nintendo.

#### What works

**Game Boy**: ordinary and colour cartridges (colour ones in four shades), with the usual chips inside: MBC1, 2, 3 with its clock, 5 and HuC1. It passes the 94 [Mooneye tests](https://github.com/c-sp/game-boy-test-roms) of what an ordinary Game Boy's chips do and exactly when, and Blargg's for the processor and the sound, and draws the test pictures dot for dot. On its first real panel, v0.16.0 came out in negative and in patches. That was how the panel was being driven and not the emulator, so Doom had it too: [what went wrong](#panel-speed-test-42-v2-only). v0.16.1 fixes it: worked out on a simulated panel with the same two faults, then seen to on that real one.

**Super Nintendo**: whatever bsnes can do, which is very nearly everything, including the cartridges with a second processor in them (Super FX, SA-1, the DSP-1 and the rest). A few of those need a copy of what was inside the chip, which nobody's allowed to give away, and it says so. New in v0.17.0, and so far only played on a simulated panel. It's been built for the Pi's processor and draws the same pages there, dot for dot, but nobody's timed it on a real Pi yet. If a game's too much for yours, the world slows down rather than leaving you behind.

There's no sound, because there's no speaker, and no link cable yet.

The Game Boy is in `ghostink/boo`, in plain C with no libraries and nothing to allocate, so it could move to an ESP32 with PSRAM one day. The Super Nintendo is a program of its own, under the GPL, in [`vendor/bsnes`](vendor/bsnes/README.md), with a list of everything that was changed; the artist is `ghost/art.c` in there, and knows nothing about the rest. Lights Out is in `extras/lights-out`, with its art as text and an assembler small enough to read. Lights On is in `extras/lights-on`, and wants `sudo apt install cc65` if you'd like to build it yourself.

### Doom

Apps → Games → *Doom*. Yes, that one. The first time, Enter builds the engine on the Pi (a few seconds) and fetches the levels: [Freedoom](https://freedoom.github.io), 68 of them, free in every sense, 24 MB. If you own a `doom.wad` or `doom2.wad`, put it in a folder called `doom` in your home folder and it turns up under *Levels*.

<div align="center">
<img src="docs/doom-simulated.png" alt="Doom on a simulated 400 by 300 panel: the title page, two moments in the first level with Ghostie in the cockpit, and the pause page" width="820">
</div>

It isn't a dithered screenshot of Doom. The engine draws in ink: walls are black or white with their seams drawn in, the living are mostly black, the dead are mostly paper, and corners close round whoever a shot would hit. Lights don't flicker, guns don't flash the walls and you glide rather than bob, because every one of those would redraw half a panel for nothing. There's no speaker, so what you'd have heard is written underneath, with an arrow for where it came from. Ghostie sits where the face goes, and feels all of it.

- **Live**, on the Waveshare 4.2" V2 (landscape). The panel's drive stays switched on and the ink gets small pushes, as in the [speed test](#panel-speed-test-42-v2-only); the first time, it asks which way an arrow points. The world slows down rather than leaving you behind. **-** and **=** change how long each push is while you play: shorter is quicker, longer is cleaner. Esc pauses, and has the same dial (*Ink*). *Time* can be set to move only when you do, and *Steady aim* turns a shot that nearly lines up into one that does, since what you see is a moment old. Seams and cracks in the walls go while you're turning, because they'd only smear, and come back when you stop (*Fine lines* keeps them on). After ten minutes the panel gets a scrub, and leaving puts it back on its own settings. (On the one real panel it's been played on, it smeared. v0.15.1 blamed pushes that stopped before the ink had finished moving. That was worth fixing, but it wasn't the smear, which had [two other causes](#panel-speed-test-42-v2-only), fixed in v0.16.1 and still to be looked at on a real panel.)
- **Still**, on every other panel. Each move is one ordinary refresh and nothing happens until you make it.

| Key | Does |
|---|---|
| arrows, or **W A S D** | walk and turn (A and D step sideways) |
| **Ctrl** or **F** | shoot |
| **Space** or **E** | open doors, press switches |
| **Enter** | whichever makes sense: shoots if there's something in the sights, opens if there isn't |
| **Shift** | run |
| **1**…**7**, **Tab** | weapons, the map |
| **-** and **=** | quicker or cleaner ink (on the map: zoom) |
| **Esc** | pause (on the still kind: stop) |

Your place is kept when you pause, when you leave, about once a minute, and at the start of every level. Saves are in `~/.local/share/ghostink/doom/`. The engine is its own program, under the GPL, in [`vendor/doom`](vendor/doom/README.md), with a list of everything that was changed.

### After Hours

![The boot reel: TUNING . .. ... then SIGNAL FOUND](docs/after-hours-startup.gif)

When the shell starts it tunes in first: four frames, *TUNING .* to *SIGNAL FOUND*, each held for at least ¾ s once the panel has finished drawing it, then the shell. The first frame is a full refresh and the next three quick partials, so the whole reel costs a few seconds on a 4.2". Any key skips it. `boot_reel = no` goes straight to the shell.

Leave it alone for 5 minutes (`after_hours`) and the night shift takes over: *First Contact*, *Midnight Matinee*, *Rain Check* and *Whale Frequency*, 90 s each (`after_hours_every`), carrying on next time where they left off. The panel sleeps between scenes, so a scene costs one refresh and nothing while it's up. The first key, click, button or nudge of the mouse puts back exactly what was there and does nothing else. A timer going off ends the scenes so you see it; a running slideshow or a Bench session with a board talking keeps them away. `after_hours = 0` turns them off.

The pictures are 400×300. Smaller panels get them shrunk to fit, bigger ones the largest whole-number enlargement that fits, both nearest-neighbour so the pixels stay hard-edged, with black around the edges. They're in `ghostink/art/after_hours`.

### Ghostie

Ghostie lives on the home screen and it keeps count. Hunger creeps up about 4 points an hour, so two meals a day keep it civil. Joy fades while you're gone and comes back while you use the Pi, and faster when you pet it. Neither stops when the Pi is switched off: leave it in a drawer for a week and you'll hear about it.

Moods, worst first: **glitched**, then **spooked** (you just exorcised it), **mischievous** (it just got you), **worried** (the battery's low), **hungry**, **sleepy** (11 pm to 6 am, or when you've gone quiet), **sad**, then **content** or **happy**. You can read them off its face on the home screen and the status screen, and it shifts to the next frame of its animation once a minute.

Open the Ghostie app to look after it:

- **Feed**: an inventory of Ghost cookie, Ectoplasm (filling), Candle wax, Battery can and Moonbeam (barely food, pure joy), each with how many it's eaten. It refuses when it's full.
- **Pet**: works. Works less if you do it every few seconds.
- **Play**: hide and seek. It hides behind the curtain, in the wardrobe or in the mirror. Guess wrong and it gets you.
- **Talk**: it has opinions about e-paper, and about you.

Its state lives in `~/.local/share/ghostink/ghostie.json`. Delete that and you get a new ghost (the old one will not know).

![Ghostie's moods on e-paper, left to right: glitched, spooked, mischievous, worried, hungry, sleepy, sad, happy, content, eating, hiding](docs/ghostie-moods.png)

**The art** is Ghostie OS's: 38 frames cut from its sprite sheet, in colour, in `ghostink/shell/sprites/ghostie/`. On the panel dark lines go black, mid tones like the cookie and the tears become a checker, the pink goes white, and a black outline goes round the shape.

To swap in your own, put PNGs named `<mood>_<n>.png` in `~/.local/share/ghostink/sprites/ghostie/`, or point `pet_sprites` in `ghostink.txt` at a folder. Moods: `happy`, `content`, `sleepy`, `hungry`, `sad`, `spooked`, `glitched`, `mischievous`, `worried`, `eating`, `hiding` (the sheet's names `idle`, `blink`, `surprised`, `sweat` and `back` work too). Make every frame the same size, with the ghost standing at the bottom middle and about a fifth of the height free above its head for z's and sparks. Missing moods borrow the nearest one. `pet_sprites = builtin` brings back the original 16×20 pixel ghost.

## The field kit

Three apps for taking a Pi outside, each run by somebody from Dead Air's story. All of it is optional, and all of it can be tried first with nothing plugged in: **p** in Sensors pretends, and *Demo walk* in Navigator strolls round Port Signal, a town that's on no real map.

<div align="center">
<img src="docs/field-kit-simulated.png" alt="Four GhostPiOS screens: the launcher, Navigator's map, Airwaves' skyline and Sensors' humidity graph" width="820">
</div>

### Navigator

Where you are, on a map that works with no signal.

- **Map**: you, your trail, the streets, and which way to turn for the place you're headed. **+ -** zoom, arrows look around, **space** comes back to you, **m** marks the spot, **h** turns the map to face the way you're going, **b** heads back to where you started, **x** saves the trail as GPX in `~/trails`, **w** colours the trail by how good the Wi-Fi was.
- **Stars**: the satellites overhead, joined into a constellation. Bigger star, clearer voice.
- **Places**: your marks and what's on the map, nearest first. Enter goes there.
- **Maps**: fetch an area once over Wi-Fi (1.5, 4 or 10 km around you, or around the town set in Tides & weather) and it stays on the card. Map data © OpenStreetMap contributors.
- **Plug in**: which GPS to listen to. The choice is remembered.

Your trail, marks and maps never leave the card. The trail file is readable only by you.

| GPS | How |
|---|---|
| A module on the Pi's pins (GT-U7, NEO-6M...) | module TX → GPIO 15 (pin 10), VCC → 3.3 V, GND. Found on its own on a Pi 5; reboot once after updating, so the port turns on. On older Pis, turn the port on and its login shell off in `raspi-config` → Interface → Serial Port |
| USB, or a board that talks NMEA over USB | plug it in, then pick it in *Plug in*. Ones that call themselves a GPS are found on their own |
| [Starlight Navigator](https://hackaday.io/project/207568-starlight-navigator-gps-epaper-map) | `extras/starlight_bridge/code.py` passes the GT-U7 through the RP2040's USB cable, with the DHT11's readings alongside. `extras/starlight_bridge/esp32_wifi` does it over Wi-Fi from an ESP32 |
| Over the network | anything that sends NMEA to UDP port 10110. Phone apps can too |
| `gpsd` | used if it's running |

### Airwaves

Who's on the air, and how good your own signal is.

- **Skyline**: every network in range as a tower. Where it stands is its channel, how tall it is is how loud, so a crowded channel looks crowded.
- **Hunt**: one network, warmer or colder as you walk about. Good for finding the dead spot in the kitchen.
- **Link**: your own connection tested a hop at a time (router, internet, names), and which one's to blame.
- **Home**: what's on your own network, and what's new since last time. **n** names things.
- **Share**: a QR code that lets a phone join your Wi-Fi. It takes itself off the glass after two minutes, with a full refresh so it leaves no ghost.

It listens, and looks after your own network. It doesn't join, jam or break into anybody else's.

### Sensors

- **Air**: temperature, humidity and dew point, with a day or a week on a graph, and a warning when it's damp enough to worry about.
- **Level**: a spirit level. **c** teaches it which way up the chip is mounted, in two poses.
- **Seismo**: a seismograph, for tables, trains and earthquakes.
- **Wiring**: which pins are free, and what's been found on them.

| Sensor | Wiring |
|---|---|
| Accelerometer: LIS3DH, ADXL345, MPU-6050, LSM6DS3/DSO or MMA8451 | I2C: SDA → GPIO 2 (pin 3), SCL → GPIO 3 (pin 5), 3.3 V, GND. Found on its own |
| Humidity: SHT4x, SHT3x, AHT20 or BME280 | the same four wires. Found on its own |
| DHT11 or DHT22 | data → GPIO 4 (pin 7), 3.3 V, GND, then `dht_pin = 4` in `ghostink.txt` |

### It knows how it's being held

With an accelerometer, the whole shell answers to it:

| Do this | It does this |
|---|---|
| **shake** it | exorcise: wipes the ghosting |
| lay it **face down** | goes to sleep |
| **pick it up** | wakes |
| turn it **upside down** | the picture turns over |
| **tilt** it right or left, and back | turn pages in the Reader or launcher, or move along the street in town |

`gestures` in `ghostink.txt` picks which ones you want.

## Pocket mode

The haunted pocket computer: a battery, a few buttons, no keyboard.

### Battery

Shell mode finds these on its own (`battery = auto`) and puts a gauge in the top bar:

| Board | How it's read |
|---|---|
| PiSugar 2 / 3 (with `pisugar-server`) | the server, on port 8423 |
| PiSugar 3 (without the server) | I2C at 0x57 |
| Geekworm X1200-series, other MAX17040/48 fuel gauges | I2C at 0x36; mains detection on GPIO 6 |
| Waveshare UPS HAT (E) | I2C at 0x2D |
| Waveshare UPS HATs built on an INA219, and similar boards | I2C at 0x42 or 0x43, judged by voltage |
| Anything with a Linux battery driver | `/sys/class/power_supply` |

At 20% Ghostie starts to worry, and again at 10%. At 5% on battery the shell says goodnight, leaves **LIGHTS OUT** on the panel and shuts the Pi down cleanly, before the battery pulls the plug mid-write. The thresholds are `battery_warn` and `battery_shutdown` (0 = never shut down). The image turns I2C on; on your own Pi OS, `install.sh` does.

### Buttons

Wire buttons from any free GPIO to ground and name them in `ghostink.txt`:

```ini
buttons = menu:5 prev:6 next:13 select:19
```

| Button | Press | Hold |
|---|---|---|
| `next` | next page, down | switch window |
| `prev` | previous page, up | |
| `select` | Enter | Esc |
| `menu` | ghost menu (F1) | exorcise |
| `back` | Esc | home |

Also: `home`, `exorcise`, `sleep`, `book`, `tab`. Pick your own hold with a slash: `select:19/sleep`. The four keys on Waveshare's 2.7" HAT are `buttons = waveshare-2in7`. Pins that a panel is using are refused.

The look comes from the Ghostie OS sprite sheet, cut down to 1-bit: black title bars with caution tape on the window you're in, bevelled buttons and tabs, and its icons on the desktop.

- **Top bar**: where you are, then Ghostie's joy in hearts (click them to visit), the battery if there is one, temperature, network, the time, and **≡** for the ghost menu.
- **Bottom bar**: a status prompt (`> READY_`, `> ASLEEP_`, `> LOW BATT_`), CPU and memory, uptime, and the **EXO** gauge, which fills as partial refreshes pile up. When it's full, the next refresh is a full one.
- **Alerts**: low battery, About, confirmations and errors come up as Ghostie OS alert panels. Any key or click puts them away.

When ghostink stops (shutdown, reboot, `systemctl stop ghostink`) it leaves a resting card on the panel. E-paper keeps it with the power off.

![The card left on the panel at shutdown](docs/shell-resting.png)

## How desktop mode works

Keyboard and mouse events go straight to the Raspberry Pi desktop through libinput. Ghostink captures the desktop through a local VNC connection, converts the frame to 1-bit, and chooses how to refresh the panel.


- lightdm auto-logs in to a **ghostink** session instead of the normal one. That session starts the Pi's own labwc desktop with two wlroots backends: *headless*, an invisible screen in memory, and *libinput*, the real keyboard, mouse and touch devices. `wlr-randr` sizes the invisible screen to the panel.
- A private **wayvnc**, bound to localhost, exposes the pixels. It already sends only the areas that changed. ghostink reads them, converts them to 1-bit and picks a refresh. The pointer is drawn into the picture, so you can see where it is.
- **Ordered (Bayer) dithering** gives grays a fixed pattern, so icons and shading read as gray. A change only alters the pixels it touches, which keeps partial refreshes small. Near-white and near-black snap to solid, so text and light backgrounds stay clean.
- Blinking cursors and animations are switched off for the desktop user, because on e-paper every blink would cost a refresh.

`sudo bash install.sh --normal` (or `python3 -m ghostink.setup_desktop disable`) switches lightdm back to the normal desktop.

### Display size and pointer response

- The Pi desktop is designed for 800×480 or larger. On a 4.2" (400×300) panel the taskbar and menus fit, but most app windows are bigger than the screen. A 7.5" (800×480) panel is where it feels like a desktop.
- Each mouse movement costs a partial refresh (about 0.3–0.6 s), so the pointer jumps rather than glides. Keyboard-driven use is much smoother.

![Desktop mode on a simulated 400x300 panel](docs/desktop-simulated.png)

## Terminal mode

A login shell (or any X program) on a hidden Xvfb screen, mirrored the same way. The keyboard is read directly (USB or Bluetooth, hot-plugged), and Ctrl+Alt+R forces a full refresh. Good for tiny panels, or for running one program of your own full screen (`session =` in the config).

![Terminal mode and the setup test card](docs/simulated.png)

## Install Ghostink on Raspberry Pi OS

From the repository root, choose the command for the mode you want.

| Mode | Command |
|---|---|
| Shell (Pi OS Lite or Desktop) | `sudo bash install.sh` |
| Terminal | `sudo bash install.sh --terminal` |
| Mirrored desktop (Pi OS Desktop) | `sudo bash install.sh --desktop` |
| Restore the HDMI desktop | `sudo bash install.sh --normal` |

Then run `sudo reboot`.

Shell and terminal mode run as the `ghostink` system service, as your user. You can switch between those two with `mode =` in `ghostink.txt`, no reinstall needed. Switching to or from desktop mode goes through `install.sh`, because it changes what lightdm logs in to.

Desktop mode relies on desktop auto-login, which is on by default in Pi OS. If you've turned it off: `sudo raspi-config` → System Options → Boot / Auto Login → Desktop Autologin.

### Where it all goes

| | |
|---|---|
| `/opt/ghostink` | the version in use: the code, the panel drivers, how it's started |
| `/opt/ghostink.old` | the one before, to go back to |
| `/usr/local/bin/ghostink` | the [command](#commands) |
| `/usr/local/bin/ghostink-launch` | what the `ghostink` service runs. It looks after the versions |
| `/usr/local/sbin/ghostink-helper`, `/etc/sudoers.d/020_ghostink` | [what the shell may do as root](#what-the-shell-may-do-as-root) |
| `/var/lib/ghostink` | how the last few starts went |
| `ghostink.txt` and `roms`, on the boot partition | your [settings](#config) and [cartridges](#putting-your-own-cartridges-in) |
| `~/.config/ghostink`, `~/.local/share/ghostink` | what you've picked in the shell; saves, bookmarks, to-dos |

An update leaves the last two alone.

### What the shell may do as root

Raspberry Pi OS asks for your password before anything's done as root, and ghostpios leaves that alone. There's nobody to type one when a battery's running out, though, so the shell has one small program it may run without: `system/ghostink-helper`. It can shut down, restart, set the time zone, look for Wi-Fi networks, read the password of the network you're on (for the QR code that shares it), start Bluetooth, and set up a DHT sensor's pin. It checks what it's given, and that's the whole list. Installing and updating aren't on it.

A card flashed with ghostpios 0.17 or earlier let your account do anything without a password, and updating doesn't change that. To have `sudo` ask from now on: `sudo rm /etc/sudoers.d/010_ghostink-nopasswd`

## Updates

**Apps → Update ghostpios**, in the Raspberry Pi bay. Or right-click, **About ghostpios**, **UPDATES**. It shows the version you have, the one there is and what's new in it, with a button to fetch it. That opens a terminal window, which asks for your password if your Pi does. The shell starts again as the new version when it's done. Your files, saves and settings stay as they are.

**RELEASES** are versions that have been looked over. **EVERYTHING, AS IT LANDS** is whatever's on GitHub's `main` right now, which may be half an idea. It's `updates = releases` or `updates = main` in `ghostink.txt`. (Until there's been a release, it's `main` either way.)

It's careful about it:

1. A release's download is compared with its checksum. One that's been cut short, or isn't what was asked for, goes no further.
2. The new version's put together next to the one in use, and has to pass its own self-test on your Pi, on a pretend panel. If it doesn't, nothing's been changed.
3. They swap in one step, and the old one's kept. Pull the plug at any point and you come up with one or the other, whole.
4. If the new one can't get a picture up in three goes, the old one's put back by itself, and it tells you why.

**GO BACK TO...** in the same window swaps them round whenever you like. So does `ghostink update --back`, over SSH. Doing it again brings you forward. An update wants 150 MB free on the card while it works, and gives most of it back.

If it's the updater itself that's broken, this does the same thing without it. (v0.18.0's was, on Raspberry Pi OS Bookworm.)

```sh
curl -fsSL https://github.com/taylordanger/ghostpios/archive/refs/heads/main.tar.gz | tar xz && sudo bash ghostpios-main/install.sh && touch /tmp/ghostink-restart
```

## When something's wrong

The idea is that there's always a picture, and that it says what to do.

<div align="center">
<img src="docs/safe-mode-simulated.png" alt="Safe mode on a simulated 400 by 300 panel: a bandaged Ghostie, what went wrong, and five buttons" width="400">
</div>

- **Safe mode.** Three bad starts in a row, and this comes up instead. It says what went wrong. **TRY AGAIN** is for when you've put it right. **WITHOUT MY SETTINGS AND SAVES** starts the shell as if it were new, just this once (they're left alone). **GO BACK** is there if there's an older version. **JUST A TERMINAL** gives you a shell to mend things in. Click them, use the arrows, or press the number. Left to itself, it tries again every five minutes.
- **A setting that makes no sense** in `ghostink.txt` is skipped, and the rest still count. An alert says which line it was. It's in **About ghostpios** until it's put right.
- **An app that can't draw itself** gets a page saying so, and nothing else is bothered. If what it saved is the trouble, **START IT AFRESH** puts that save aside (it's renamed, not deleted) and opens it as new. Your notes, writing, books and shelves are never on offer.
- **A card that's full, or on its way out**, doesn't stop anything starting, and it tells you. (Linux makes a card read-only when it starts making mistakes. That's the time to copy it.)
- **A panel that stops answering** gives up after a while and starts again. If that panel's never worked, the setup page comes up instead: `http://<the Pi's name>.local:8080`, from your phone.
- **Nothing at all on the panel?** The setup page may be waiting for you to say which one it is. If it isn't, the log says why: `journalctl -u ghostink -b`, over SSH or on an HDMI screen.

## Build the image

`image/build-ghostpios.sh` downloads the latest official Raspberry Pi OS (64-bit: Lite for the shell image, with desktop for the desktop image), checks its checksum, and grows the root partition. It then installs the few extra packages inside the image, puts ghostink where [`install.sh` would](#where-it-all-goes), turns on SPI, sets it to start at boot (the service for shell mode, the auto-login session for desktop mode), and writes `ghostpios-YYYY-MM-DD-MODE.img.xz` with a `.sha256`.

It has to run as root on arm64 Linux. Two easy places to do that:

**On a Pi 4/5** running Pi OS. It needs about 10 GB free:
```sh
sudo apt install -y parted xz-utils
sudo bash image/build-ghostpios.sh --panel waveshare-4in2-v2               # shell image
sudo bash image/build-ghostpios.sh --mode desktop --panel waveshare-4in2-v2
```

**On GitHub, with no Pi needed.** Push this folder to a public GitHub repo, open *Actions → Build ghostpios image → Run workflow*, pick the mode, and download the image from the run. The workflow uses GitHub's free arm64 runners, so nothing is emulated.

**To make a release**, push a tag with the version in it, like `v0.18.0`. It has to match `ghostink/__init__.py`. That runs [every test](#tests), builds both images, and only then makes the release, with the images, the update that Pis fetch (`image/bundle.sh` makes it) and their checksums. From then on every Pi set to RELEASES is offered it. The notes come from the tagged commit's message, and you can change them on GitHub. A tag with a dash in it, like `v1.0.0-beta1`, makes a pre-release, which Pis aren't offered.

The release also gets `rpi-imager.json`: the two images as Raspberry Pi Imager lists them, with their sizes and checksums (`image/imager-list.py` makes it). `docs/rpi-imager.json`, on the website, is what Imager is pointed at. It names the Pis to choose from, and its one entry opens `releases/latest/download/rpi-imager.json`, so it never has to change. If GhostPiOS joins Raspberry Pi's own list, that's the address their list would open too. `python3 image/imager-list.py --repository` writes the website's file, and a test checks the two agree.

Options: `--mode shell|desktop` (default shell). `--panel NAME` preselects the panel (leave it out and the setup page appears on first boot). `--base FILE` starts from a Pi OS image you already have. `--out DIR` sets the output folder.

## Wiring

| Panel | Pi GPIO (BCM) | Header pin |
|---|---|---|
| VCC | 3.3 V | 1 |
| GND | GND | 6 |
| DIN | GPIO 10 (MOSI) | 19 |
| CLK | GPIO 11 (SCLK) | 23 |
| CS | GPIO 8 (CE0) | 24 |
| DC | GPIO 25 | 22 |
| RST | GPIO 17 | 11 |
| BUSY | GPIO 24 | 18 |
| PWR | GPIO 18 | 12 (newer modules only) |

Waveshare HATs already plug into these pins. You can move RST/DC/BUSY/PWR in the config, and CS to CE1 with `cs = 1`.

## Two panels

Shell mode can drive a second panel: a second monitor, a status screen, and a two-page book when you read.

![Two simulated 4.2-inch panels: home and the status screen, then a book across both](docs/dual-simulated.png)

### Wiring the second panel

The Pi's SPI bus has two chip selects, so both panels share power, ground, DIN and CLK, and the second one gets its own CS, DC, RST and BUSY. The shared wires need a Y-splitter jumper or a small breadboard, because two wires won't fit one header pin.

| Panel 2 | Pi GPIO (BCM) | Header pin |
|---|---|---|
| VCC, GND | 3.3 V, GND | 17, 20 (shared with panel 1) |
| DIN, CLK | GPIO 10, GPIO 11 | 19, 23 (shared with panel 1) |
| CS | GPIO 7 (CE1) | 26 |
| DC | GPIO 22 | 15 |
| RST | GPIO 27 | 13 |
| BUSY | GPIO 23 | 16 |
| PWR | GPIO 26 | 37 (newer modules only; or tie it to 3.3 V) |

Check it before turning it on: `ghostink testcard --second --panel waveshare-4in2-v2` (use your panel's name). Then add to `ghostink.txt` and restart:

```ini
panel2 = waveshare-4in2-v2
screen2_side = right       # where it sits, for the mouse (right or left)
screen2 = monitor          # or: status, to keep it a status screen always
```

### Using two screens

- With nothing on it, screen 2 is a **status screen**: big clock, Ghostie with its hunger and joy, your open to-dos from Notes, CPU, memory and uptime. It only refreshes when something on it changes, about once a minute.
- **Alt+M** sends the focused app to the other screen and back. Apps open on whichever screen has the focus, and **Alt+←/→** moves the focus between screens.
- **Alt+M in the Reader** opens the book across both panels: left page, right page, two pages per turn. Space or a click on the right-hand panel turns forward; a click on the left one goes back. Esc closes the book and keeps reading on one screen.
- The mouse pointer crosses from one panel to the other at the edge where they meet.
- Exorcise and sleep act on both panels. When the Pi shuts down, the main panel rests and the second one says THE END?
- The panels can be different sizes, and each refreshes on its own: typing on one never flashes the other.

Each panel gets its own private copy of Waveshare's driver with its own pins, so the two never trip over each other.

## Supported panels

| `panel =` | Size | Partial refresh |
|---|---|---|
| `waveshare-4in2-v2` | 400×300 | yes |
| `waveshare-4in2` (V1) | 400×300 | no (full only) |
| `waveshare-2in9-v2` / `-v3` | 296×128 | yes |
| `waveshare-2in13-v4` / `-v3` | 250×122 | yes |
| `waveshare-1in54-v2` | 200×200 | yes |
| `waveshare-2in7-v2` | 264×176 | yes |
| `waveshare-4in26` | 800×480 | yes |
| `waveshare-7in5-v2` | 800×480 | yes |
| `mock` | any | writes PNGs (for development) |

**Adding a panel** takes one entry in `ghostink/panels/waveshare.py`: which method does a full refresh, which does a partial, and anything special about entering partial mode. Copy that sequence from Waveshare's example for the model, then run `python3 tests/test_panels.py`.

## Refresh rules

- **partial** (fast, little flash): the normal case
- **full** (flash, clean): first frame, waking up, every `full_every` partials, more than `full_threshold` of the screen changed, or a manual request (`ghostink refresh`, Ctrl+Alt+R)
- **clean-up**: one full refresh after `idle_cleanup_s` of quiet, which wipes the ghosts left by partials. It's skipped if fewer than `cleanup_min_partials` partials happened, so a clock ticking once a minute doesn't flash the screen every minute.
- **sleep**: after `sleep_after_s` of quiet. The panel retains the last image while it sleeps.

If the panel stops answering (a loose BUSY wire, say), ghostink exits with a clear message instead of hanging.

### The pointer

A partial refresh takes most e-paper around half a second, so a pointer drawn that way hops from one place it's been to the next. On the Waveshare 4.2" V2 the shell borrows a trick from Doom for as long as the mouse is in use. The drive voltages stay on, the ink gets a short push about 20 times a second, and where the pointer is gets looked up just before each one. Whatever else changes in the meantime (a menu, a window, a line lighting up) goes up the same way, so a click shows at once. When most of the page changes it gets one quick blink, about a third of a second, instead of a full refresh. Four seconds after you let go of the mouse the panel gets its own settings back, and both of the controller's memories are set to what's on the glass, so the next ordinary refresh carries on from there. There's no flash on the way in or on the way out.

- **How it looks**: a solid arrow, black on paper and white on black. On the move it's grey, since each place it passes gets one push of the five it takes to go all the way. It firms up as you slow down.
- **How it knows your panel**: from the speed test, Doom or Game Boo, if you've run one of them. If not, it goes by the panel it was written on. Either way it times its first push. A panel that isn't doing what it was told gets a full refresh and one more careful try, and after that ordinary refreshes until the next restart.
- **Wear**: only the dots the pointer's leaving or reaching are pushed, and every push is paid back by an equal one the other way. Each second of pushing counts as one partial refresh towards the next clean-up, and so does each new screen. Ten minutes of pushing earns a full refresh, if nothing else has asked for one by then.
- **Switching it off**: Apps → *Panel speed test*, and click the switch next to **QUICK POINTER** (or press P). Or `pointer = plain` in `ghostink.txt`.

On a simulated controller with a real panel's timings, a moving pointer went from one new place a second, nearly a second behind the hand, to 21 a second and less than a tenth of a second behind. New in v0.17.1, and not seen on a real panel yet. It's in `ghostink/glide.py`.

Other panels do better than they did, too: whatever the mouse does is drawn right away, without waiting for you to stop, and the full refresh that's due every `full_every` partials holds off while it's only the pointer that's moving.

### Panel speed test (4.2" V2 only)

Apps → *Panel speed test* finds out how fast your panel can go before the picture turns to soup. It takes about five minutes: it prints an arrow and asks which way it points, walks you down the same corridor at eight settings, asks how each one looked, and keeps the answers in `~/.local/share/ghostink/speedtest.json`.

It loads its own timing table into the controller, the way Waveshare's 4-gray mode does, and pushes the ink in shorter bursts than a normal refresh. Waveshare's driver switches the drive voltages on again for every refresh, which on the first real panel it met cost 95 ms a time, twice as long as the push. Now they're switched on once and left on, if timing the chip shows that it allows that; if not, it goes the long way round. The voltages are left exactly as Waveshare's driver sets them, every push is paid back by an equal one the other way, the data line stays within the controller's 20 MHz rating, and there's a limit on the total. Esc stops it at any point, and however it ends the panel is reset to its own settings and scrubbed. It's still harder on the ink than reading a book. How it works is written up in `ghostink/panels/turbo.py`.

Live Doom, Game Boo and [the pointer](#the-pointer) use the same driver. From v0.17.0 it doesn't stand about while a push is going: the next page is worked out in the meantime, and the buttons aren't read until the last moment there's time for that, so what you've just pressed counts.

Two things about it were wrong until v0.16.1, and it took a video of a real panel to show them:

- **Patches.** A pixel's two bits live in two memories, and on this panel the controller swaps the memories over after every push. (The data sheet calls it RAM ping-pong. It's how an ordinary quick refresh still knows what it showed last time.) The driver only sent what had changed, worked out for each memory on its own, so when one got an update that the other didn't, whole rectangles were left being pushed the wrong way. Now both always get the same rectangle, and it makes no odds whether they've swapped.
- **Negative.** The test used to ask which of four boxes had gone dark, on a page where the dark box covered its own number and the one beside it lost its number too. Get it wrong and everything after was drawn in negative, and the check that followed couldn't tell. Now one of two arrows turns up, whichever one the panel makes black, and you press the way it points. Answers from older versions aren't trusted: you're asked again once. (Pressed the wrong one? Start the speed test, and stop it after the arrow.)

## Config

All settings live in `ghostink.txt` on the boot partition, so you can edit them from any computer. `ghostink.txt.example` documents every key. The `roms` folder next to it is for [cartridges](#putting-your-own-cartridges-in).

```ini
mode = shell              # or terminal, desktop
panel = waveshare-4in2-v2
rotate = 0                # 0/90/180/270; portrait panels default to landscape
full_every = 40
idle_cleanup_s = 45
sleep_after_s = 120
dither = auto             # off / bayer / fs
pointer = quick           # keeps up with your hand, on the 4.2" V2; or plain
home = launcher           # or town, icons
home_art = auto           # or first_contact, midnight_matinee, rain_check, whale_frequency
terminal = dark           # or paper
gps = auto                # or off, demo, wifi, gpsd, /dev/ttyACM0
gestures = all            # any of: shake facedown lift flip tilt; or off
updates = releases        # or main: everything, as it lands
```

`rotate: 90` does as well as `rotate = 90`, and so do capitals, quotes and a file saved by Notepad. What it can't make sense of, it [tells you about](#when-somethings-wrong).

## Commands

```
ghostink panels                    list panels
ghostink testcard --panel NAME     draw the test card (first thing to try on new wiring)
ghostink testcard --second --panel NAME   the same, on the second panel's wiring
ghostink show photo.jpg            put an image up
ghostink refresh                   full refresh of a running ghostink (bind it to a key)
ghostink shell | desktop | terminal   run a mode by hand
ghostink run --plain               the shell, with none of your settings or saves
ghostink update                    fetch the newest version and install it (--check only looks)
ghostink update --back             go back to the version before
ghostink selftest                  try this copy out on a pretend panel
```

Logs: `~/.cache/ghostink/ghostink.log` in every mode, and `journalctl -u ghostink -f` for shell and terminal mode.

## Developing without a Pi

`panel = mock` writes every frame to `/tmp/ghostink-mock/` as a PNG, logs whether each refresh was full or partial, and takes as long as real glass would. On any Linux box:

```sh
mkdir -p ~/.config/ghostink
printf 'panel = mock\nkeyboard = no\n' > ~/.config/ghostink/ghostink.txt
python3 -m ghostink -v shell               # needs python3-pyte (+ fonts-terminus-otb for the real look,
                                           #   xvfb + python3-xlib for GUI programs in windows)
python3 -m ghostink -v terminal            # needs xvfb + xterm
# or the desktop path, with any labwc config (needs labwc, wayvnc, wlr-randr):
printf 'panel = mock\ndesktop_session = labwc\ndesktop_backends = headless\ndesktop_renderer = pixman\n' \
  > ~/.config/ghostink/ghostink.txt
python3 -m ghostink -v desktop
```

### Tests

```sh
python3 tests/run.py               # all of them, one after another
python3 tests/run.py shell tough   # some of them
```

GitHub runs them all on every push and pull request (`.github/workflows/tests.yml`), on arm64: with Ubuntu's Python, and with the packages `install.sh` asks for on the two versions of Debian that Raspberry Pi OS is made from. It also installs, updates, breaks and rescues a whole machine. Pictures of what was on the screen come with a run that fails.

- `tests/real_install.sh`: the installer, the launcher and the service for real, on a machine with systemd that you don't mind losing: put in, updated, a version that fails its self-test, one that passes it and then falls over, going back, safe mode
- `tests/test_updates.py`: updates against a pretend GitHub: what counts as newer, releases and `main`, downloads that are cut short, damaged, swapped or trying to climb out of their folder, the update that goes on a release, the window, and what the shell may and mayn't do as root
- `tests/test_tough.py`: always coming up with something: settings that make no sense, in every kind of text file; saves that have been trodden on; home screens and apps that fall over; safe mode; and the launcher with the power going at every awkward moment
- `tests/test_inbox.py`: Send to Ghostie's lock: guessing, a day of it non-stop, a hundred at once, phones it knows, a full card, files that stop half way
- `tests/test_panels.py`: profiles vs Waveshare's drivers
- `tests/test_input_bridge.py`: keyboard → glass
- `tests/test_wizard.py`: setup page, including a hung panel
- `tests/test_setup_desktop.py`: the lightdm/service/config switches on fake Pi OS trees
- `tests/test_shell.py`: a scripted session through every shell app, checking which refreshes it causes
- `tests/test_firstboot.py`: the first-boot account form, with keyboards and mice turning up while it's open, and (as root) the account rename itself
- `tests/test_two_panels.py`: two panels through Waveshare's real `epdconfig` with fake GPIO/SPI: separate driver copies, pins and chip selects
- `tests/test_dual_screen.py`: the shell on two simulated panels: status screen, moving apps, focus, the book, the pointer crossing over, exorcise and sleep on both
- `tests/test_shell_mouse.py`: the mouse, Apps, Settings, and a real X11 program in a shell window getting keys and clicks
- `tests/test_bluetooth.py`: Bluetooth with nothing but a mouse, against a pretend BlueZ that sulks the way the real one does: codes, yes or no, a number pad, devices that refuse, hang up, never answer, or pair without saying so, letting go and forgetting, your only mouse, Bluetooth off, missing, not running or not allowed, clicks meant for the last picture, and every screen at eight panel sizes
- `tests/test_reader.py`: EPUB 3, EPUB 2 and Gutenberg-style text, contents, bookmarks, and reopening at the same place on a different panel
- `tests/test_pocket.py`: every battery board against fake I2C chips, a fake `pisugar-server` and a fake sysfs; the warnings and the low-battery shutdown; buttons
- `tests/test_pet.py`: Ghostie over days of fake time: hunger, moods, feeding, petting, hide and seek, exorcisms, absences, sprite packs
- `tests/test_after_hours.py`: the boot reel on a simulated panel that takes its time (the four frames in order, each held after the panel finishes it, a key skipping it), the idle scenes (when they start, the panel sleeping between them, getting the screen back, alarms and slideshows), every picture fitted to small, portrait and big panels, and `ghostink shell` itself starting on 400×300 and 250×122
- `tests/test_dead_air.py`: Dead Air on the panel: Apps → Games, town and its rivals, duels (portraits, inspecting without spending a turn, a blocked hit, knockouts, forfeit, victory, save and resume), June's trade in separate home folders, packs, deck, Heat, a court objective and unlock, Signal and hidden cards from Reader, Writer, Web and Ghostie, every screen at six panel sizes, the art in an installed copy, and the terminal game
- `tests/test_deck.py`: the shared look: how much of the panel an app gets, black and paper screens, what stays as drawn (faces, card art, QR codes), the parts bay by arrows and by two buttons, and that home to a black screen stays a quick refresh
- `tests/test_launcher.py`, `tests/test_sleep_frame.py`: the launcher and menu at nine sizes, and the last frame before the panel sleeps
- `tests/test_turbo.py`: the panel speed test on a simulated controller, through Waveshare's real driver: every way round the chip might be, whether or not it lets the drive stay on and swaps its memories, every finished picture right to the dot, no voltage touched, every push paid back, and the panel put right however it ends
- `tests/test_glide.py`: the quick pointer, on the same simulated controller with the whole shell in front of it: how soon and how often it moves, the ink right to the dot whenever it's had time to finish, whichever way up the panel is, clicks and windows on the way, going back to ordinary refreshes without a flash, games and sleep cutting in, controllers that won't do it, and sixty things at random
- `tests/test_boo.py`: Game Boo, with Lights Out doing most of the work: a bot wins it, prints the certificate, and checks the page against the map as it goes. Cartridges, saves (old ones, damaged ones), photographs byte for byte against Waveshare's driver, controllers, live on the simulated controller, and a move at a time on seven sizes of panel. With `BOO_ROMS=/folder/with/game-boy-test-roms` it also runs the hardware tests and compares pictures dot for dot
- `tests/test_super.py`: Game Boo's Super Nintendo, with Lights On doing most of the work: a bot lights every lamp, and the page is checked as it goes (the layers sorted out, the score dot for dot, nothing drawn during a fade, nobody blinking). Looking ahead leaves the game exactly as it was, all twelve buttons get there, cartridges wired every which way, the folder on the card (never written to), damaged saves turned down, live on the simulated controller, and a move at a time at four sizes. Building the console takes most of the time
- `tests/test_doom.py`: Doom from fetching the levels to the end of the game, against a pretend engine: built and rebuilt, saves, dying, the pause page, played live on the simulated controller (the ink has to end up exactly right), and a move at a time on seven sizes of panel. With `FREEDOOM=/folder/with/the/wads` it also builds the real engine and plays that
- `tests/test_senses.py`: every accelerometer and humidity chip on a pretend I2C bus, NMEA from the textbook and from a noisy line, a GPS over a pseudo-terminal, UDP and a make-believe gpsd, gestures from synthetic motion, and what the shell does about each
- `tests/test_field_kit.py`: the town, Navigator, Airwaves and Sensors, with a fake `nmcli`, `iw`, `ip` and `ping`, a local server pretending to be Overpass, QR codes read back by a decoder (needs OpenCV), the Starlight Navigator bridge on a pretend board, and every screen at seven panel sizes
- `tests/test_sixth_light.py`: The Sixth Light from the launcher to the ending, walked with the arrow keys and following the NEXT sign: making a kid, fleeing and beating the Fare Gull, a reward offer that survives a restart and pays exactly once, a lost duel and its retry, quitting between two duels and in the middle of one, the door that opens a lamp at a time, all five rescues, the lens in several orders, a save from before the rooms existed, the reveal, the ending's lock, the way home from the dream, rematches and binder contracts, every screen at six panel sizes, and the campaign's own checker
- `tests/test_club_engine.py`: the rules: Midnight Court's own tests and 1,200-duel baseline, the Night Ferry puzzles, every print's twist, Heat, saving mid-duel, the classic rivals, and the club's JavaScript rules playing 1,500 random duels exactly as Python does (needs node)
- `tests/test_club_online.py`: the club end to end: the real Worker under wrangler, two players joining, ghost decks, a ghost duel and a live duel played through the duel screens, the ladder, trades and club mail (needs node and `npm install` in `server/`)
- `tests/test_clock.py`: the time zone worked out online, chosen by hand or named in `ghostink.txt`, and the 12-hour clock
- `tests/test_more_apps.py`: Tides & weather, Feeds, Send to Ghostie, Bench, Writer, Adventures, Gallery, Timer and Shelf, against a local server pretending to be NOAA, the Weather Service, OpenStreetMap and some blogs, and a pseudo-terminal pretending to be an ESP32
- `tests/test_web.py`: the Web app against a little local web server: article finding, links, back, bookmarks, search results, pictures and Ghostie cards, downloads, two panels (run it again with `WEB_NO_READABILITY=1` for the built-in article finder)

## Roadmap

- Expand hardware testing beyond the Pi 5 with a Waveshare 4.2-inch V2.
- Waveshare's touch HATs (their touch chips talk I2C, not USB; USB touchscreens already work as a pointer)
- Wi-Fi setup of the shell's own (for now: **j** in Airwaves opens `nmtui`)
- Field testing for the field kit: the sensors and GPS wiring have been tested against pretend chips, not yet real ones
- 4-gray mode for panels that support it
- Panels from other makers (Pimoroni Inky, Adafruit bonnets, IT8951 boards). Each needs a small adapter that implements `show_full` / `show_partial` / `sleep`.

## Visual identity

![GhostPiOS brand board showing the outlined Ghostie, terminal underscore, wordmark variants, and twelve black-and-white icon concepts](docs/ghostpios-brand.webp)

The board shows the logo and icon designs for GhostPiOS.

## Credits

GhostPiOS is © 2026 TheCatwoman, and free software: you can share it and change it under the terms of the GNU General Public License, version 3, as the Free Software Foundation published it. The whole text is in [LICENSE](LICENSE), and a copy goes on every card. It comes with no warranty of any kind. What's in `vendor/` keeps its own licence: bsnes is GPL 3, Doom's engine is GPL 2 or later, and Waveshare's drivers say in each file.

Panel drivers: Waveshare's [e-Paper](https://github.com/waveshareteam/e-Paper) Python library, unmodified and pinned to one commit. Release zips include it in `vendor/waveshare_epd/`. In a git checkout, `install.sh` and the image builder fetch it with `vendor/fetch-waveshare.sh` (or run that yourself before the tests). See the license header in each driver file. Built on Raspberry Pi OS, labwc, wlroots, wayvnc and pyte. The shell's text is Terminus, a bitmap font by Dimitar Zhekov. The Web app finds articles with readability-lxml (Apache 2.0) when it's installed. Tides & weather uses NOAA's tide predictions and the National Weather Service's forecasts, and looks places up on OpenStreetMap's Nominatim (© OpenStreetMap contributors). Navigator's maps are OpenStreetMap data fetched through Overpass (© OpenStreetMap contributors, ODbL). Doom's engine is id Software's, by way of Chocolate Doom and [doomgeneric](https://github.com/ozkl/doomgeneric) (GPL, in `vendor/doom` with its licence and our changes); the levels it fetches are [Freedoom](https://freedoom.github.io)'s (BSD-style licence, saved alongside them). Game Boo's emulator is ours, written from the hardware notes in [Pan Docs](https://gbdev.io/pandocs) and checked with the test cartridges [c-sp](https://github.com/c-sp/game-boy-test-roms) collects; its free games belong to their authors (the shelf says who, and under what licence) and come from [Homebrew Hub](https://github.com/gbdev/database)'s collection. Its Super Nintendo is [bsnes](https://github.com/bsnes-emu/bsnes), by byuu and others (GPL 3, in `vendor/bsnes` with its licence and our changes), and was tried out on [Peter Lemon](https://github.com/PeterLemon/SNES)'s test cartridges. Ghostie, its icons and the window styling come from Ghostie OS, by TheCatwoman.
