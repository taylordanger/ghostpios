"""Switch a Raspberry Pi OS desktop install (or a mounted image) between its
normal desktop and ghostink desktop mode.

  python3 -m ghostink.setup_desktop enable  [--root /mnt/img] [--panel NAME]
  python3 -m ghostink.setup_desktop disable [--root /mnt/img]

`enable` points lightdm's auto-login at a "ghostink" session. That session
runs the Pi's own labwc desktop on the panel instead of HDMI. The original
session name is saved, so `disable` puts everything back. It also turns on
SPI in config.txt and sets `mode = desktop` in ghostink.txt.

Everything is done with plain file edits under --root, so the same code
works on a live Pi and on an image mounted on a build machine.
"""

import argparse
import os
import re
import shutil
import sys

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
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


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


def set_ghostink_txt(boot, updates):
    path = os.path.join(boot, "ghostink.txt")
    if os.path.exists(path):
        text = _read(path)
    else:
        text = _read(os.path.join(os.path.dirname(HERE), "ghostink.txt.example"))
    for key, value in updates.items():
        pattern = rf"^#?[ \t]*{re.escape(key)}[ \t]*=.*$"
        if re.search(pattern, text, re.M):
            text = re.sub(pattern, f"{key} = {value}", text, count=1, flags=re.M)
        else:
            text = text.rstrip("\n") + f"\n{key} = {value}\n"
    _write(path, text)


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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["enable", "disable"])
    ap.add_argument("--root", default="/")
    ap.add_argument("--panel", default=None)
    args = ap.parse_args(argv)
    steps = enable(args.root, args.panel) if args.action == "enable" else disable(args.root)
    for s in steps:
        print("  -", s)


if __name__ == "__main__":
    sys.exit(main())
