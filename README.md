<div align="center">

<img src="docs/ghostpios-icon.png" alt="Ghostie, the GhostPiOS mascot with a mint terminal cursor" width="128">

# GhostPiOS

### A whole computer. On paper.

**An opinionated, e-paper-first Raspberry Pi experience.**

The power of Raspberry Pi OS, reimagined as a handcrafted, one-bit desktop for pocket computers, digital notebooks, field terminals and wonderfully strange DIY devices.

[![Development version: v0.18.1](https://img.shields.io/badge/main-v0.18.1-75DDB2?style=flat-square)](ghostink/__init__.py)

[**Get GhostPiOS**](#get-started) · [**Official website**](https://taylordanger.github.io/ghostpios/) · [**Explore the desktop**](#the-ghostpios-experience) · [**Documentation**](GUIDE.md)

[Releases & downloads](https://github.com/taylordanger/ghostpios/releases) · [Supported hardware](#supported-panels)

<img src="docs/shell-simulated.png" alt="GhostPiOS home launcher on a simulated 400 × 300 e-paper panel" width="640">

<sub>The GhostPiOS launcher · 400 × 300 e-paper simulation</sub>

</div>

---

## Your Pi deserves a different kind of desktop.

Most desktop environments assume a fast, glowing display and a mouse. GhostPiOS starts with a different question: **what if your computer was built around ink?**

GhostPiOS is a curated Linux experience built on Raspberry Pi OS. Instead of asking you to assemble a collection of themes, scripts and applications yourself, it gives you a cohesive desktop designed for the limitations and possibilities of e-paper. It comes with its own visual language, keyboard-driven workflow, native apps and a little ghost named Ghostie.

It is not a new Linux distribution built from scratch. Underneath the custom shell is the familiar Raspberry Pi OS environment, with a real terminal and access to the software you already use.

| Designed for ink | Designed for you |
| :--- | :--- |
| Native 1-bit rendering with panel-aware partial refreshes | Keyboard-first, with mouse and controller input |
| No constant animation or unnecessary redraws | A curated suite of reading, writing and maker tools |
| Optional dual-panel workspace | Familiar Linux packages and a real Bash terminal |
| A display that retains its last image when asleep | A distinctive haunted world woven through the desktop |
| Experimental fast pointer on the 4.2" V2 | Built-in updates with recovery and rollback |

## The GhostPiOS experience

<div align="center">
<img src="docs/cockpit-simulated.png" alt="GhostPiOS system stats, apps launcher, Ghostie and card duel, shown in simulation" width="820">
</div>

### A desktop with a personality

Three homes, one world: choose the portrait-based launcher, an icon grid, or Port Signal, a little town where buildings open apps. The interface is made for monochrome displays, from bitmap typography to the dark cockpit and paper-white reading surfaces.

### A desktop you can control your way

<div align="center">
<img src="docs/bluetooth-simulated.png" alt="Mouse-driven Bluetooth pairing, from the home screen to a connected keyboard, in simulation" width="820">
</div>

Pair Bluetooth keyboards, mice and controllers right from the shell. Click **BT** on any screen to discover devices, pair and reconnect, or forget a device. You can even pair a keyboard using only a mouse.

On the Waveshare 4.2" V2, the experimental quick pointer uses short ink refreshes to make menus, clicks and mouse movement more responsive. In a controller simulation with realistic panel timing, it reached about 21 pointer updates per second, with less than a tenth of a second of lag. Real-panel validation is still pending.

[Bluetooth setup](GUIDE.md#bluetooth) · [Quick pointer and refresh behavior](GUIDE.md#the-pointer)

### Read. Write. Make.

<div align="center">
<img src="docs/apps-simulated.png" alt="Simulated GhostPiOS apps for weather, file transfer, serial monitoring, writing, timers and collections" width="820">
</div>

| Your quiet workspace | Your maker toolkit |
| :--- | :--- |
| **Writer**: focused writing with autosave and EPUB export | **Terminal**: a real Linux command line |
| **Reader**: EPUB and plain-text books with bookmarks | **Bench**: a serial monitor for microcontrollers |
| **Web & Feeds**: articles and RSS presented as pages | **Files & Apps**: manage files and launch installed programs |
| **Notes, Timer & Shelf**: tasks, focus sessions and collections | **Stats & Settings**: system information and Pi configuration |

Install more Linux programs with `apt`. Supported graphical programs open in their own monochrome windows, with sharp-text and dithered-image modes.

### A field computer, not just a desktop

<div align="center">
<img src="docs/field-kit-simulated.png" alt="Simulated home, GPS map, Wi-Fi skyline and sensor graph" width="820">
</div>

Build a handheld navigator, environmental monitor or portable Linux terminal. Navigator caches downloaded maps for offline use, Airwaves visualizes Wi-Fi conditions, and Sensors provides graphs and readings from compatible hardware. Optional GPS, accelerometers, humidity sensors, battery boards and GPIO buttons make the project a starting point for your own physical computer.

[Explore the field kit](GUIDE.md#the-field-kit) · [Pocket mode](GUIDE.md#pocket-mode)

### Two screens. One computer.

<div align="center">
<img src="docs/dual-simulated.png" alt="Two simulated e-paper panels displaying a launcher and status screen, then an open book" width="820">
</div>

Use a second e-paper panel as a status display, another workspace, or the facing page of a digital book. Each panel refreshes independently.

[Dual-panel setup and wiring](GUIDE.md#two-panels)

### A little soul in the machine

<div align="center">
<img src="docs/ghostie-moods.png" alt="Ghostie mascot showing different moods" width="620">
</div>

Ghostie lives on your desktop. Feed it, play with it, and discover a hidden world in the apps you use. **Dead Air Trading Club** is a collectible card game, **The Sixth Light** is its story adventure, and **Game Boo** brings compatible Game Boy, Game Boy Color and Super Nintendo cartridges to ink. There's also experimental Doom support using Freedoom levels.

<div align="center">
<img src="docs/sixth-light-simulated.png" alt="The Sixth Light island adventure and rooms shown in simulation" width="820">
</div>

<div align="center">
<img src="docs/superboo-simulated.png" alt="Game Boo's Super Nintendo shelf and original Lights On game on a simulated e-paper panel" width="820">
</div>

Bring your own legally obtained cartridges as ROM files in the `roms` folder on the SD card, or try the included original games **Lights Out** and **Lights On**. Game Boo uses ink-aware graphics and experimental fast refreshes for live play on the 4.2" V2; other supported game-sized panels use step-based play. Game Boy driver fixes have been checked on a real panel; Super Nintendo support is currently simulation-tested.

[Explore games and Ghostie](GUIDE.md#games) · [Game Boo and your own cartridges](GUIDE.md#game-boo)

## Update with confidence

<div align="center">
<img src="docs/safe-mode-simulated.png" alt="GhostPiOS safe mode showing an error and recovery choices in simulation" width="400">
</div>

GhostPiOS now includes a built-in update and recovery system designed to keep your little computer usable, even when an update goes wrong.

- **Update from the desktop:** open Apps → Update ghostpios to see your version, what's new and available updates. Choose reviewed releases when available or follow the experimental main branch.
- **Test before switching:** the new version is prepared alongside the running copy and must pass a local self-test. Published release downloads are checksum-verified.
- **Go back:** the previous version is retained, with manual rollback from the update window or automatic rollback if the new version fails to start successfully three times.
- **Recover without starting over:** safe mode offers troubleshooting, a clean temporary session, a terminal and rollback when available. Your existing files, settings and saves are preserved during normal updates.

The v0.18.1 development version fixes an updater compatibility issue on Raspberry Pi OS Bookworm.

[Updating GhostPiOS](GUIDE.md#updates) · [Recovery and safe mode](GUIDE.md#when-somethings-wrong)

## Get started

Choose the way you want to experience GhostPiOS.

**[Install on Raspberry Pi OS](#install-ghostink-on-raspberry-pi-os)** · **[Build a bootable image](GUIDE.md#build-the-image)** · [Check for published downloads](https://github.com/taylordanger/ghostpios/releases)

The current development version is v0.18.1. If no release image is published yet, use the installer or image builder below.

| Mode | What you get |
| :--- | :--- |
| **Shell** (recommended) | The complete GhostPiOS desktop, built on Raspberry Pi OS Lite |
| **Desktop** | The standard Raspberry Pi desktop mirrored onto e-paper |
| **Terminal** | A full-screen login shell, including support for small panels |

### Install Ghostink on Raspberry Pi OS

Ghostink is the display engine and custom shell behind GhostPiOS. On an existing Raspberry Pi OS installation, clone this repository and select the mode you want:

```bash
git clone https://github.com/taylordanger/ghostpios.git
cd ghostpios
sudo bash install.sh
sudo reboot
```

The default installs shell mode. The installer changes system services or desktop configuration depending on mode. Read the [installation and restoration instructions](GUIDE.md#install-ghostink-on-raspberry-pi-os) before using it on a system you rely on.

### Flash and boot

GhostPiOS can also be built as a dedicated Raspberry Pi OS image. Build your own image on an arm64 Linux system, use the repository's GitHub Actions workflow, or check [GitHub Releases](https://github.com/taylordanger/ghostpios/releases) for published images when available. Flash the resulting image with Raspberry Pi Imager using **Choose OS → Use custom**.

[Build the image](GUIDE.md#build-the-image) · [First boot and panel setup](GUIDE.md#flash-and-boot) · [Wiring](GUIDE.md#wiring)

## Supported panels

GhostPiOS includes profiles for the following monochrome Waveshare SPI e-paper displays. Partial refresh availability depends on the panel revision.

| Display | Resolution | Partial refresh |
| :--- | :---: | :---: |
| 1.54" V2 | 200 × 200 | Yes |
| 2.13" V3 / V4 | 250 × 122 | Yes |
| 2.7" V2 | 264 × 176 | Yes |
| 2.9" V2 / V3 | 296 × 128 | Yes |
| 4.2" V1 | 400 × 300 | No |
| 4.2" V2 | 400 × 300 | Yes |
| 4.26" | 800 × 480 | Yes |
| 7.5" V2 | 800 × 480 | Yes |

**Development status:** GhostPiOS is an active experimental project. The Pi 5 with a Waveshare 4.2" V2 has been used on real hardware. Several other panels, dual-screen functionality and accessory integrations have primarily been tested in simulation. Game Boy driver fixes have been confirmed on a real panel, but the new Super Nintendo support, Bluetooth pairing on physical Pi radios and quick pointer still need real-hardware validation. The images on this page are simulator captures, not hardware photographs.

[Panel identifiers and driver details](GUIDE.md#supported-panels) · [Refresh rules](GUIDE.md#refresh-rules) · [Roadmap](GUIDE.md#roadmap)

## Documentation

| Start here | Learn more |
| :--- | :--- |
| [Complete user guide](GUIDE.md) | [Built-in apps](GUIDE.md#built-in-apps) |
| [Install and restore Pi OS](GUIDE.md#install-ghostink-on-raspberry-pi-os) | [Keyboard shortcuts](GUIDE.md#keyboard-shortcuts) |
| [Build a bootable image](GUIDE.md#build-the-image) | [Configure Ghostink](GUIDE.md#config) |
| [Panel wiring](GUIDE.md#wiring) | [Two-panel setup](GUIDE.md#two-panels) |
| [Run without real hardware](GUIDE.md#developing-without-a-pi) | [Development and tests](GUIDE.md#developing-without-a-pi) |
| [Update and rollback](GUIDE.md#updates) | [Recovery and safe mode](GUIDE.md#when-somethings-wrong) |
| [Bluetooth and peripherals](GUIDE.md#bluetooth) | [Game Boo and cartridges](GUIDE.md#game-boo) |
| [Roadmap](GUIDE.md#roadmap) | [Credits and third-party licensing](GUIDE.md#credits) |

## Help shape GhostPiOS

Building an e-paper computer? Trying a different Waveshare panel? Share what works, what doesn't, and what you'd love to build with it.

[Report a bug or suggest a feature](https://github.com/taylordanger/ghostpios/issues) · [View the source](ghostink/) · [Brand identity](BRAND.md) · [Product website](https://taylordanger.github.io/ghostpios/)

<div align="center">

<img src="docs/ghostpios-icon.png" width="48" alt="Ghostie">

**Power your own little haunted computer.**

Created by **TheCatwoman** · [taylordanger](https://github.com/taylordanger)

</div>
