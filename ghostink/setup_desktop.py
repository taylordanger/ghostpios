"""Switch a Raspberry Pi OS desktop install (or a mounted image) between its
normal desktop and ghostink desktop mode.

  python3 -m ghostink.setup_desktop enable  [--root /mnt/img] [--panel NAME]
  python3 -m ghostink.setup_desktop disable [--root /mnt/img]
  python3 -m ghostink.setup_desktop console [--root /mnt/img] [--panel NAME] [--mode shell|terminal]

`enable` points lightdm's auto-login at a "ghostink" session. That session
runs the Pi's own labwc desktop on the panel instead of HDMI. The original
session name is saved, so `disable` puts everything back. It also turns on
SPI in config.txt and sets `mode = desktop` in ghostink.txt.

`console` is for shell and terminal mode, which run as a system service
instead of a desktop session: it undoes `enable` if it was on, turns on SPI,
sets the mode in ghostink.txt, and enables ghostink.service (the unit file
itself is copied by install.sh or the image builder).

Either way there'll be a folder called `roms` next to ghostink.txt, on the part
of the card that any computer can open, for putting cartridges in.

Everything is done with plain file edits under --root, so the same code
works on a live Pi and on an image mounted on a build machine.
"""

import argparse
import os
import re
import sys

from .textfile import read_text, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
LIGHTDM = "etc/lightdm/lightdm.conf"
PI_SESSION = "etc/ghostink/pi-session"
SESSIONS = "usr/share/wayland-sessions"
FALLBACK_SESSIONS = ["LXDE-pi-labwc", "rpd-labwc"]

SESSION_TEMPLATE = """[Desktop Entry]
Name=ghostink
Comment=Raspberry Pi desktop on an e-paper panel
Exec=/usr/local/bin/ghostink desktop
Type=Application
DesktopNames=labwc;wlroots
"""


def _p(root, rel):
    return os.path.join(root, rel)


def _read(path):
    return read_text(path)


def _write(path, text):
    """In one go, and only if it's any different: these are the files the Pi starts from."""
    write_text(path, text)


def lightdm_get(text, key):
    section = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            section = s
        elif section == "[Seat:*]" and re.match(rf"{re.escape(key)}\s*=", s):
            return s.split("=", 1)[1].strip()
    return None


def lightdm_set(text, key, value):
    """Set key=value inside [Seat:*], reusing an existing (possibly commented) line."""
    lines = text.splitlines()
    section, seat_header, done = None, None, False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            section = s
            if s == "[Seat:*]":
                seat_header = i
        elif section == "[Seat:*]" and re.match(rf"#?\s*{re.escape(key)}\s*=", s) and not done:
            lines[i] = f"{key}={value}"
            done = True
    if not done:
        if seat_header is None:
            lines += ["", "[Seat:*]"]
            seat_header = len(lines) - 1
        lines.insert(seat_header + 1, f"{key}={value}")
    return "\n".join(lines) + "\n"


def boot_dir(root):
    for rel in ("boot/firmware", "boot"):
        if os.path.exists(_p(root, rel + "/config.txt")):
            return _p(root, rel)
    raise SystemExit(f"no config.txt under {root}/boot/firmware or {root}/boot")


def enable_spi(boot):
    path = os.path.join(boot, "config.txt")
    text = _read(path)
    if re.search(r"^[ \t]*dtparam=spi=on[ \t]*$", text, re.M):
        return "already on"
    if re.search(r"^[ \t]*#[ \t]*dtparam=spi=on[ \t]*$", text, re.M):
        text = re.sub(r"^[ \t]*#[ \t]*dtparam=spi=on[ \t]*$", "dtparam=spi=on", text, count=1, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n\n[all]\ndtparam=spi=on\n"
    _write(path, text)
    return "turned on"


def enable_i2c(boot):
    """For battery boards (pocket mode)."""
    path = os.path.join(boot, "config.txt")
    text = _read(path)
    if re.search(r"^[ \t]*dtparam=i2c_arm=on[ \t]*$", text, re.M):
        return "already on"
    if re.search(r"^[ \t]*#[ \t]*dtparam=i2c_arm=on[ \t]*$", text, re.M):
        text = re.sub(r"^[ \t]*#[ \t]*dtparam=i2c_arm=on[ \t]*$", "dtparam=i2c_arm=on", text, count=1, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n\n[all]\ndtparam=i2c_arm=on\n"
    _write(path, text)
    return "turned on"


def load_i2c_dev(root):
    """/dev/i2c-1 only appears once this module's loaded (raspi-config does the same)."""
    path = _p(root, "etc/modules-load.d/ghostink.conf")
    if not os.path.exists(path):
        _write(path, "# ghostink: battery boards and sensors on I2C\ni2c-dev\n")


def enable_gps_uart(boot):
    """The Pi 5's serial port on GPIO 14 and 15, for a GPS module. Its boot console has
    a connector of its own, so nothing else wants these pins; older Pis are left
    alone (raspi-config > Interface Options > Serial Port), because theirs does."""
    path = os.path.join(boot, "config.txt")
    text = _read(path)
    if re.search(r"^[ \t]*dtparam=uart0(=on)?[ \t]*$", text, re.M):
        return "already on"
    txt = os.path.join(boot, "ghostink.txt")
    if os.path.exists(txt) and re.search(r"^[ \t]*buttons[ \t]*=.*:1[45]\b", _read(txt), re.M):
        return "left off (GPIO 14 or 15 is a button)"
    _write(path, text.rstrip("\n") + "\n\n# ghostink: a GPS on GPIO 14/15\n[pi5]\ndtparam=uart0=on\n[all]\n")
    return "turned on (Pi 5)"


def set_ghostink_txt(boot, updates):
    path = os.path.join(boot, "ghostink.txt")
    if os.path.exists(path):
        text = _read(path)
    else:
        text = _read(os.path.join(os.path.dirname(HERE), "ghostink.txt.example"))
    for key, value in updates.items():
        # The last line that sets it is the one that counts, so that's the one to change. If there isn't one, the
        # example that's commented out will do.
        name = rf"[ \t]*{re.escape(key)}[ \t]*[=:].*$"
        found = list(re.finditer(rf"^{name}", text, re.M | re.I)) or list(re.finditer(rf"^#{name}", text, re.M | re.I))[:1]
        if found:
            a, b = found[-1].span()
            text = text[:a] + f"{key} = {value}" + text[b:]
        else:
            text = text.rstrip("\n") + f"\n{key} = {value}\n"
    _write(path, text)


ROMS_NOTE = """Cartridges go in this folder.

  .gb  .gbc    Game Boy and Game Boy Color
  .sfc .smc    Super Nintendo
  .zip         any of those, zipped

Folders in here are fine too, one inside another.

Then eject the card properly, put it back in the Pi, and they're on the shelf:
Apps, Games, Game Boo.

If you're bringing a save from another emulator (.sav or .srm), give it the same
name as its game and put it next to it. Your game starts from there. After that
the Pi keeps its own copy at home, and never writes anything in here.

No games come with GhostPiOS except ours. Put in what's yours: ones you've
copied off your own cartridges, or ones whose authors give them away.
"""


def roms_folder(boot):
    """Somewhere to drop cartridges. Not worth stopping for if it can't be done."""
    folder = os.path.join(boot, "roms")
    new = not os.path.isdir(folder)
    try:
        _write(os.path.join(folder, "README.txt"), ROMS_NOTE.replace("\n", "\r\n"))              # somebody'll open it in Notepad
    except OSError as exc:
        return f"couldn't be made: {exc.strerror}"
    return "made, for your cartridges" if new else "there already"


def enable(root, panel=None):
    report = []
    conf_path = _p(root, LIGHTDM)
    if not os.path.exists(conf_path):
        raise SystemExit("lightdm isn't installed here. Desktop mode needs Raspberry Pi OS *with desktop*.")
    conf = _read(conf_path)

    # The Pi's normal desktop session: user-session first (autologin-session can
    # point at the first-boot wizard on a fresh image), and it must be a real
    # Wayland session on this system.
    saved = _read(_p(root, PI_SESSION)).strip() if os.path.exists(_p(root, PI_SESSION)) else None
    candidates = [lightdm_get(conf, "user-session"), lightdm_get(conf, "autologin-session"), saved] + FALLBACK_SESSIONS
    found = next((n for n in candidates
                  if n and n != "ghostink" and os.path.exists(_p(root, f"{SESSIONS}/{n}.desktop"))), None)
    if found and found != saved:
        _write(_p(root, PI_SESSION), found + "\n")
        report.append(f"saved the Pi's desktop session ({found})")
    elif not found:
        report.append("couldn't find the Pi's labwc session file; ghostink will run `labwc -m`")
    pi = _read(_p(root, PI_SESSION)).strip() if os.path.exists(_p(root, PI_SESSION)) else None

    # Copy the Pi's session entry so DesktopNames (which decides what autostarts) match.
    src = _p(root, f"{SESSIONS}/{pi}.desktop") if pi else None
    entry = SESSION_TEMPLATE
    if src and os.path.exists(src):
        ours = {"Name": "ghostink", "Comment": "Raspberry Pi desktop on an e-paper panel",
                "Exec": "/usr/local/bin/ghostink desktop"}
        kept = [ln for ln in _read(src).splitlines()
                if ln.strip() and not re.match(r"(Name|Comment|Exec|TryExec)(\[[^\]]*\])?=", ln)]
        head = kept.index("[Desktop Entry]") if "[Desktop Entry]" in kept else -1
        if head < 0:
            kept.insert(0, "[Desktop Entry]")
            head = 0
        kept[head + 1:head + 1] = [f"{k}={v}" for k, v in ours.items()]
        entry = "\n".join(kept) + "\n"
    _write(_p(root, f"{SESSIONS}/ghostink.desktop"), entry)
    report.append("added the ghostink session")

    conf = lightdm_set(conf, "autologin-session", "ghostink")
    conf = lightdm_set(conf, "user-session", "ghostink")
    _write(conf_path, conf)
    report.append("lightdm now auto-logs in to ghostink")

    boot = boot_dir(root)
    report.append("SPI " + enable_spi(boot))
    updates = {"mode": "desktop"}
    if panel:
        updates["panel"] = panel
    set_ghostink_txt(boot, updates)
    report.append(f"{os.path.relpath(boot, root)}/ghostink.txt: " + ", ".join(f"{k} = {v}" for k, v in updates.items()))
    report.append(f"{os.path.relpath(boot, root)}/roms: " + roms_folder(boot))
    return report


def disable(root):
    conf_path = _p(root, LIGHTDM)
    pi_path = _p(root, PI_SESSION)
    if not os.path.exists(pi_path):
        raise SystemExit("no saved Pi session; nothing to restore")
    pi = _read(pi_path).strip()
    conf = _read(conf_path)
    conf = lightdm_set(conf, "autologin-session", pi)
    conf = lightdm_set(conf, "user-session", pi)
    _write(conf_path, conf)
    return [f"lightdm auto-logs in to {pi} again (the normal desktop)"]


SERVICE = "etc/systemd/system/ghostink.service"
SERVICE_LINK = "etc/systemd/system/multi-user.target.wants/ghostink.service"


def desktop_enabled(root):
    path = _p(root, LIGHTDM)
    return os.path.exists(path) and lightdm_get(_read(path), "autologin-session") == "ghostink"


def console(root, panel=None, mode="shell"):
    report = []
    if desktop_enabled(root):
        if os.path.exists(_p(root, PI_SESSION)):
            report += disable(root)
        else:
            report.append("warning: lightdm still logs in to ghostink and there's no saved session to put back")
    boot = boot_dir(root)
    report.append("SPI " + enable_spi(boot))
    report.append("I2C " + enable_i2c(boot))
    load_i2c_dev(root)
    report.append("GPS serial port " + enable_gps_uart(boot))
    updates = {"mode": mode}
    if panel:
        updates["panel"] = panel
    set_ghostink_txt(boot, updates)
    report.append(f"{os.path.relpath(boot, root)}/ghostink.txt: " + ", ".join(f"{k} = {v}" for k, v in updates.items()))
    report.append(f"{os.path.relpath(boot, root)}/roms: " + roms_folder(boot))
    if os.path.exists(_p(root, SERVICE)):
        link = _p(root, SERVICE_LINK)
        os.makedirs(os.path.dirname(link), exist_ok=True)
        if os.path.lexists(link):
            os.remove(link)
        os.symlink("/" + SERVICE, link)
        report.append("ghostink.service starts at boot")
    else:
        report.append(f"warning: no {SERVICE}; copy ghostink.service there first")
    return report


def stop_service_at_boot(root):
    link = _p(root, SERVICE_LINK)
    if os.path.lexists(link):
        os.remove(link)
        return ["ghostink.service no longer starts at boot"]
    return []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["enable", "disable", "console"])
    ap.add_argument("--root", default="/")
    ap.add_argument("--panel", default=None)
    ap.add_argument("--mode", default="shell", choices=["shell", "terminal"])
    args = ap.parse_args(argv)
    if args.action == "enable":
        steps = enable(args.root, args.panel) + stop_service_at_boot(args.root)
    elif args.action == "disable":
        steps = disable(args.root)
    else:
        steps = console(args.root, args.panel, args.mode)
    for s in steps:
        print("  -", s)


if __name__ == "__main__":
    sys.exit(main())
