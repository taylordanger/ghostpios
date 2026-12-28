#!/usr/bin/env bash
# ghostink installer for Raspberry Pi OS (Bookworm or newer). Run from the unpacked folder.
#
#   sudo bash install.sh              shell mode: the ghostpios e-paper desktop (works on Pi OS Lite)
#   sudo bash install.sh --terminal   terminal mode: just a fullscreen shell on the panel
#   sudo bash install.sh --desktop    desktop mode: the Pi desktop on the panel (needs Pi OS with desktop)
#   sudo bash install.sh --normal     put the normal HDMI desktop back (keeps ghostink installed)
#
# Shell and terminal mode can be swapped later with `mode =` in ghostink.txt.
#
# Running it again updates what's there, and it's careful about it. The new version
# is put together next to the one in use, has to pass its own self-test on this Pi,
# and then takes its place in one step. The one before stays in /opt/ghostink.old,
# to go back to. Up to that step nothing's been changed, so it can fail, or lose
# its power, at any point. (ghostink-launch sorts out whatever's left lying about.)
set -euo pipefail

MODE=shell
case "${1:-}" in
  ""|--shell) MODE=shell ;;
  --terminal) MODE=terminal ;;
  --desktop) MODE=desktop ;;
  --normal) MODE=normal ;;
  *) echo "usage: sudo bash install.sh [--shell | --terminal | --desktop | --normal]"; exit 1 ;;
esac

if [[ $EUID -ne 0 ]]; then
  echo "Run me with sudo:  sudo bash install.sh $*"
  exit 1
fi

SRC="$(cd "$(dirname "$0")" && pwd)"
PREFIX=/opt/ghostink
KEEP=/var/lib/ghostink
# shellcheck source=system/parts.sh
. "$SRC/system/parts.sh"

if [[ $MODE == normal ]]; then
  PYTHONPATH="$PREFIX" python3 -P -m ghostink.setup_desktop disable
  echo "Reboot to get the normal desktop back:  sudo reboot"
  exit 0
fi

TARGET_USER="${SUDO_USER:-}"
if [[ -z "$TARGET_USER" || "$TARGET_USER" == "root" ]]; then
  TARGET_USER="$(cat /etc/ghostink/user 2>/dev/null || true)"
  [[ -n "$TARGET_USER" ]] && getent passwd "$TARGET_USER" >/dev/null || TARGET_USER="$(getent passwd 1000 | cut -d: -f1 || true)"
fi
if [[ -z "$TARGET_USER" ]]; then
  echo "Couldn't work out which user should own the session. Run with sudo from your normal account."
  exit 1
fi

VERSION="$(version_in "$SRC")"
WAS=""
if [[ -f "$PREFIX/ghostink/__init__.py" ]]; then WAS="$(version_in "$PREFIX")"; fi
if [[ -z "$VERSION" ]]; then echo "There's no ghostpios in $SRC."; exit 1; fi

install -d "$KEEP"
exec 9>"$KEEP/lock"
if ! flock -n 9; then
  echo "Something else is installing ghostpios just now. Try again when it's done."
  exit 1
fi
if (( $(df --output=avail -k /opt | tail -n 1) < 80000 )); then
  echo "The card's too full: this wants 80 MB free. Nothing's been changed."
  exit 1
fi

trap 'echo; echo "That stopped before anything was changed${WAS:+. You still have $WAS}."; rm -rf "$PREFIX.new"' ERR

# --- packages ---------------------------------------------------------------------------------------
have() { [[ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" == installed ]]; }
LOOKED=0
get() {  # get PACKAGE...: with the list brought up to date first, once
  if [[ $LOOKED == 0 ]]; then apt-get update || echo "   (couldn't bring the package list up to date; trying with the old one)"; LOOKED=1; fi
  apt-get install -y --no-install-recommends "$@"
}
# Everything shell and terminal mode need, so `mode =` can be switched without reinstalling.
NEED=(python3-pil python3-numpy python3-evdev python3-spidev python3-gpiozero avahi-daemon
      python3-pyte fonts-terminus-otb fonts-dejavu-core ncurses-term xvfb xterm python3-xlib sudo util-linux)
if [[ $MODE == desktop ]]; then NEED+=(wayvnc wlr-randr); fi
MISSING=()
for p in "${NEED[@]}"; do have "$p" || MISSING+=("$p"); done
if (( ${#MISSING[@]} )); then
  echo "==> Installing packages: ${MISSING[*]}"
  get "${MISSING[@]}"
else
  echo "==> All the packages it needs are here"
fi
have python3-lgpio || get python3-lgpio || echo "   (python3-lgpio not available, gpiozero will use its fallback)"
have python3-smbus2 || have python3-smbus || get python3-smbus2 || get python3-smbus \
  || echo "   (no smbus module: battery boards on I2C won't be read)"
have python3-readability || get python3-readability \
  || echo "   (no python3-readability: the Web app uses its own simpler article finder)"
{ have gcc && have g++ && have libc6-dev; } || get gcc g++ libc6-dev \
  || echo "   (no compiler: Doom and Game Boo need one, to build their engines the first time)"
# Raspberry Pi OS comes with it; a trimmed-down one might not.
have bluez || get bluez || echo "   (no bluez: nothing can be paired over Bluetooth)"

if [[ ! -f "$SRC/vendor/waveshare_epd/epdconfig.py" ]]; then
  WANT="$(sed -n 's/^COMMIT=//p' "$SRC/vendor/fetch-waveshare.sh")"
  if [[ "$(cat "$PREFIX/vendor/waveshare_epd/COMMIT" 2>/dev/null)" == "$WANT" && -f "$PREFIX/vendor/waveshare_epd/epdconfig.py" ]]; then
    install -d "$SRC/vendor/waveshare_epd"
    cp "$PREFIX"/vendor/waveshare_epd/*.py "$PREFIX/vendor/waveshare_epd/COMMIT" "$SRC/vendor/waveshare_epd/"
  else
    echo "==> Fetching Waveshare's panel drivers"
    have git || get git
    bash "$SRC/vendor/fetch-waveshare.sh"
  fi
fi

# --- put it together, and try it out -------------------------------------------------------------------
echo "==> Putting $VERSION together"
make_copy "$SRC" "$PREFIX.new"
python3 -m compileall -q -f "$PREFIX.new/ghostink"       # it starts quicker, too: the shell can't write these itself
python3 -m compileall -q -f "$PREFIX.new/vendor/waveshare_epd" >/dev/null || true
for f in ghostink-launch ghostink-start ghostink; do sh -n "$SRC/system/$f"; done

echo "==> Trying it out on a pretend panel"
THEIR_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
if ! (cd / && runuser -u "$TARGET_USER" -- env -i HOME="$THEIR_HOME" USER="$TARGET_USER" LANG="${LANG:-C.UTF-8}" \
      PATH=/usr/local/bin:/usr/bin:/bin PYTHONPATH="$PREFIX.new" python3 -P -m ghostink selftest); then
  rm -rf "$PREFIX.new"
  echo
  echo "$VERSION doesn't pass its own self-test on this Pi, so it hasn't been installed."
  echo "Nothing's been changed${WAS:+. You still have $WAS}. Please say what it printed: https://github.com/taylordanger/ghostpios/issues"
  exit 1
fi
mark_whole "$PREFIX.new"
trap - ERR

# --- swap them ------------------------------------------------------------------------------------------
# One that was put in by an older installer can still be gone back to. It just needs to know how it's started.
if [[ -n "$WAS" && ! -e "$PREFIX/.whole" ]]; then
  if [[ ! -e "$PREFIX/ghostink-start" && -f /usr/local/bin/ghostink-launch ]] && ! grep -q "ghostink-start" /usr/local/bin/ghostink-launch; then
    install -m 755 /usr/local/bin/ghostink-launch "$PREFIX/ghostink-start"
  fi
  [[ -e "$PREFIX/BUILD" ]] || echo "$WAS+before" > "$PREFIX/BUILD"
  [[ -x "$PREFIX/ghostink-start" ]] && mark_whole "$PREFIX"
fi
put_system_parts "$SRC"
cat "$PREFIX.new/BUILD" > "$KEEP/trial"              # on trial until it's had a picture up
rm -f "$KEEP/tries" "$KEEP/went-back"
sync
if [[ -e "$PREFIX" ]]; then
  if [[ -e "$PREFIX/.whole" ]]; then
    rm -f "$PREFIX.old/.whole"
    rm -rf "$PREFIX.old"
    mv "$PREFIX" "$PREFIX.old"
  else
    rm -rf "$PREFIX.aside"
    mv "$PREFIX" "$PREFIX.aside"
  fi
fi
mv "$PREFIX.new" "$PREFIX"
sync
rm -rf "$PREFIX.aside"
exec 9>&-

# --- the rest of the Pi ------------------------------------------------------------------------------------
echo "$TARGET_USER" > /etc/ghostink/user
getent group ghostink >/dev/null || groupadd -r ghostink
echo "==> Giving $TARGET_USER access to SPI, GPIO and keyboards"
for g in spi gpio i2c input video render dialout bluetooth ghostink; do
  if getent group "$g" >/dev/null; then usermod -aG "$g" "$TARGET_USER"; fi
done

if command -v raspi-config >/dev/null; then
  raspi-config nonint do_spi 0 || true
fi
SETUP=(console --mode "$MODE")
if [[ $MODE == desktop ]]; then
  echo "==> Switching the desktop to the panel"
  SETUP=(enable)
else
  echo "==> Setting up $MODE mode"
fi
PYTHONPATH="$PREFIX" python3 -P -m ghostink.setup_desktop "${SETUP[@]}" || {
  echo "   (that part didn't work. $VERSION is in place all the same.)"
  if [[ -z "$WAS" ]]; then exit 1; fi
}
systemctl daemon-reload || true

if [[ -n "$WAS" ]]; then
  echo
  echo "Updated: $WAS is now $VERSION. It starts when the shell does."
  echo "The old one's still here. To go back: Apps, Pi, Update ghostpios, or  ghostink update --back"
  exit 0
fi
HOST="$(hostname)"
cat <<EOT

Done ($MODE mode). Reboot:   sudo reboot

After the reboot:
  * panel set in ghostink.txt on the boot partition -> it comes up by itself
  * no panel set yet -> open http://$HOST.local:8080 and pick yours
  * cartridges for Game Boo go in the roms folder on the card, next to ghostink.txt

EOT
if [[ $MODE == desktop ]]; then
  cat <<EOT
Desktop mode needs desktop auto-login (Raspberry Pi OS's default). If it's off:
  sudo raspi-config  ->  System Options  ->  Boot / Auto Login  ->  Desktop Autologin
Log:         ~/.cache/ghostink/ghostink.log
Normal HDMI desktop again:   sudo bash install.sh --normal
EOT
else
  echo "Log:   journalctl -u ghostink -f     (or ~/.cache/ghostink/ghostink.log)"
  if [[ $MODE == shell ]]; then
    echo "Keys:  F1 = ghost menu, Ctrl+Alt+T terminal, Ctrl+Alt+R exorcise (full refresh)"
  fi
fi
