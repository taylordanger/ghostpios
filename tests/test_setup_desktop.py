"""setup_desktop against fake Pi OS roots (Bookworm-style and a bare one)."""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ghostink import setup_desktop as sd  # noqa: E402

LIGHTDM = """[LightDM]

[Seat:*]
greeter-session=pi-greeter-labwc
greeter-hide-users=false
user-session=LXDE-pi-labwc
display-setup-script=/usr/share/dispsetup.sh
autologin-user=tay
autologin-session=LXDE-pi-labwc
#fallback-test=
"""

SESSION = """[Desktop Entry]
Name=LXDE-pi-labwc
Comment=Raspberry Pi desktop (labwc)
Exec=/usr/bin/labwc-pi
TryExec=/usr/bin/labwc-pi
Type=Application
DesktopNames=LXDE-pi;labwc
"""

CONFIG_TXT = "# For more options\n#dtparam=i2c_arm=on\n#dtparam=i2s=on\n#dtparam=spi=on\n\n[all]\n"


def make_root(with_session=True):
    root = tempfile.mkdtemp()
    os.makedirs(f"{root}/etc/lightdm")
    os.makedirs(f"{root}/boot/firmware")
    os.makedirs(f"{root}/usr/share/wayland-sessions")
    open(f"{root}/etc/lightdm/lightdm.conf", "w").write(LIGHTDM)
    open(f"{root}/boot/firmware/config.txt", "w").write(CONFIG_TXT)
    if with_session:
        open(f"{root}/usr/share/wayland-sessions/LXDE-pi-labwc.desktop", "w").write(SESSION)
    return root


ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


root = make_root()
for line in sd.enable(root, panel="waveshare-4in2-v2"):
    print("    ", line)
conf = open(f"{root}/etc/lightdm/lightdm.conf").read()
check("autologin-session=ghostink", "autologin-session=ghostink" in conf)
check("user-session=ghostink", "user-session=ghostink" in conf)
check("greeter untouched", "greeter-session=pi-greeter-labwc" in conf and "autologin-user=tay" in conf)
check("pi session saved", open(f"{root}/etc/ghostink/pi-session").read().strip() == "LXDE-pi-labwc")
entry = open(f"{root}/usr/share/wayland-sessions/ghostink.desktop").read()
check("session copies DesktopNames", "DesktopNames=LXDE-pi;labwc" in entry)
check("session runs ghostink", "Exec=/usr/local/bin/ghostink desktop" in entry and "labwc-pi" not in entry)
cfg = open(f"{root}/boot/firmware/config.txt").read()
check("SPI uncommented once", cfg.count("dtparam=spi=on") == 1 and "#dtparam=spi=on" not in cfg)
check("config.txt keeps its line breaks", "dtparam=spi=on\n\n[all]" in cfg)
gtxt = open(f"{root}/boot/firmware/ghostink.txt").read()
check("desktop mode gets the cartridge folder too", os.path.exists(f"{root}/boot/firmware/roms/README.txt"))
check("ghostink.txt mode/panel", "mode = desktop" in gtxt and "panel = waveshare-4in2-v2" in gtxt)

sd.enable(root)  # running twice must not lose the saved Pi session
check("idempotent", open(f"{root}/etc/ghostink/pi-session").read().strip() == "LXDE-pi-labwc"
      and open(f"{root}/etc/lightdm/lightdm.conf").read().count("autologin-session=") == 1)

sd.disable(root)
conf = open(f"{root}/etc/lightdm/lightdm.conf").read()
check("disable restores", "autologin-session=LXDE-pi-labwc" in conf and "user-session=LXDE-pi-labwc" in conf)

# Fresh image: autologin points at a first-boot wizard session, user-session at the desktop.
fresh = make_root()
open(f"{fresh}/etc/lightdm/lightdm.conf", "w").write(
    "[Seat:*]\nuser-session=LXDE-pi-labwc\nautologin-user=rpi-first-boot-wizard\nautologin-session=pi-firstboot\n")
sd.enable(fresh)
check("first-boot session not mistaken for the desktop",
      open(f"{fresh}/etc/ghostink/pi-session").read().strip() == "LXDE-pi-labwc")
entry = open(f"{fresh}/usr/share/wayland-sessions/ghostink.desktop").read()
check("session file has no blank lines", "\n\n" not in entry)

bare = make_root(with_session=False)
open(f"{bare}/etc/lightdm/lightdm.conf", "w").write("[Seat:*]\n")
sd.enable(bare)
entry = open(f"{bare}/usr/share/wayland-sessions/ghostink.desktop").read()
check("bare system gets template session", "Exec=/usr/local/bin/ghostink desktop" in entry)
check("bare lightdm gets keys", "autologin-session=ghostink" in open(f"{bare}/etc/lightdm/lightdm.conf").read())

# Console (shell/terminal) mode on a Lite root: no lightdm at all.
lite = tempfile.mkdtemp()
os.makedirs(f"{lite}/boot/firmware")
os.makedirs(f"{lite}/etc/systemd/system")
open(f"{lite}/boot/firmware/config.txt", "w").write(CONFIG_TXT)
open(f"{lite}/etc/systemd/system/ghostink.service", "w").write("[Unit]\n")
for line in sd.console(lite, panel="waveshare-4in2-v2"):
    print("    ", line)
link = f"{lite}/etc/systemd/system/multi-user.target.wants/ghostink.service"
check("console enables the service", os.path.islink(link)
      and os.readlink(link) == "/etc/systemd/system/ghostink.service")
gtxt = open(f"{lite}/boot/firmware/ghostink.txt").read()
check("console sets mode = shell", "\nmode = shell" in gtxt and "panel = waveshare-4in2-v2" in gtxt)
check("console turns on SPI", "\ndtparam=spi=on" in open(f"{lite}/boot/firmware/config.txt").read())
roms = f"{lite}/boot/firmware/roms"
note = open(f"{roms}/README.txt", newline="").read()
check("there's a folder on the card for cartridges, and it says what goes in it", ".sfc" in note and ".gb" in note and "\r\n" in note)
open(f"{roms}/Mine.sfc", "w").write("a game")
sd.console(lite, mode="terminal")
check("console again: what's in there is left alone", sorted(os.listdir(roms)) == ["Mine.sfc", "README.txt"] and open(f"{roms}/Mine.sfc").read() == "a game")
stuck = tempfile.mkdtemp()
open(f"{stuck}/roms", "w").write("not a folder")
check("if it can't be made, that's not worth stopping for", "couldn't" in sd.roms_folder(stuck))
gtxt = open(f"{lite}/boot/firmware/ghostink.txt").read()
check("console again: terminal, panel kept", "mode = terminal" in gtxt and "mode = shell" not in gtxt
      and "panel = waveshare-4in2-v2" in gtxt)

# Desktop -> shell on a desktop install undoes the lightdm switch; back to desktop stops the service.
both = make_root()
os.makedirs(f"{both}/etc/systemd/system")
open(f"{both}/etc/systemd/system/ghostink.service", "w").write("[Unit]\n")
sd.enable(both)
sd.console(both)
conf = open(f"{both}/etc/lightdm/lightdm.conf").read()
check("shell after desktop restores the Pi session", "autologin-session=LXDE-pi-labwc" in conf)
check("shell after desktop sets mode", "mode = shell" in open(f"{both}/boot/firmware/ghostink.txt").read())
sd.main(["enable", "--root", both])
check("desktop again stops the service at boot",
      not os.path.lexists(f"{both}/etc/systemd/system/multi-user.target.wants/ghostink.service"))

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
