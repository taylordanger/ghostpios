#!/usr/bin/env bash
# ghostink installer for Raspberry Pi OS (Bookworm or newer). Run from the unpacked folder.
#
#   sudo bash install.sh              shell mode: the ghostpios e-paper desktop (works on Pi OS Lite)
#   sudo bash install.sh --terminal   terminal mode: just a fullscreen shell on the panel
#   sudo bash install.sh --desktop    desktop mode: the Pi desktop on the panel (needs Pi OS with desktop)
#   sudo bash install.sh --normal     put the normal HDMI desktop back (keeps ghostink installed)
#
# Shell and terminal mode can be swapped later with `mode =` in ghostink.txt.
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

if [[ $MODE == normal ]]; then
  PYTHONPATH="$PREFIX" python3 -m ghostink.setup_desktop disable
  echo "Reboot to get the normal desktop back:  sudo reboot"
  exit 0
fi

TARGET_USER="${SUDO_USER:-}"
if [[ -z "$TARGET_USER" || "$TARGET_USER" == "root" ]]; then
  TARGET_USER="$(getent passwd 1000 | cut -d: -f1 || true)"
fi
if [[ -z "$TARGET_USER" ]]; then
  echo "Couldn't work out which user should own the session. Run with sudo from your normal account."
  exit 1
fi

echo "==> Installing packages"
apt-get update
# Everything shell and terminal mode need, so `mode =` can be switched without reinstalling.
apt-get install -y --no-install-recommends \
  python3-pil python3-numpy python3-evdev python3-spidev python3-gpiozero avahi-daemon \
  python3-pyte fonts-terminus-otb fonts-dejavu-core ncurses-term \
  xvfb xterm python3-xlib
apt-get install -y --no-install-recommends python3-lgpio || echo "   (python3-lgpio not available, gpiozero will use its fallback)"
apt-get install -y --no-install-recommends python3-smbus2 || apt-get install -y --no-install-recommends python3-smbus \
  || echo "   (no smbus module: battery boards on I2C won't be read)"
apt-get install -y --no-install-recommends python3-readability \
  || echo "   (no python3-readability: the Web app uses its own simpler article finder)"
apt-get install -y --no-install-recommends gcc g++ libc6-dev \
  || echo "   (no compiler: Doom and Game Boo need one, to build their engines the first time)"
# Raspberry Pi OS comes with it; a trimmed-down one might not.
apt-get install -y --no-install-recommends bluez || echo "   (no bluez: nothing can be paired over Bluetooth)"
if [[ $MODE == desktop ]]; then
  apt-get install -y --no-install-recommends wayvnc wlr-randr
fi

if [[ ! -f "$SRC/vendor/waveshare_epd/epdconfig.py" ]]; then
  echo "==> Fetching Waveshare's panel drivers"
  apt-get install -y --no-install-recommends git
  bash "$SRC/vendor/fetch-waveshare.sh"
fi

echo "==> Copying ghostink to $PREFIX"
rm -rf "$PREFIX"
install -d "$PREFIX"
cp -r "$SRC/ghostink" "$SRC/vendor" "$SRC/ghostink.txt.example" "$PREFIX/"
cat > /usr/local/bin/ghostink <<EOF
#!/bin/sh
PYTHONPATH=$PREFIX exec python3 -m ghostink "\$@"
EOF
chmod 755 /usr/local/bin/ghostink
install -m 755 "$SRC/ghostink-launch" /usr/local/bin/ghostink-launch
install -m 644 "$SRC/ghostink.service" /etc/systemd/system/ghostink.service
install -d /etc/ghostink
echo "$TARGET_USER" > /etc/ghostink/user

echo "==> Giving $TARGET_USER access to SPI, GPIO and keyboards"
for g in spi gpio i2c input video render dialout bluetooth; do
  if getent group "$g" >/dev/null; then usermod -aG "$g" "$TARGET_USER"; fi
done

if command -v raspi-config >/dev/null; then
  raspi-config nonint do_spi 0 || true
fi
if [[ $MODE == desktop ]]; then
  echo "==> Switching the desktop to the panel"
  PYTHONPATH="$PREFIX" python3 -m ghostink.setup_desktop enable
else
  echo "==> Setting up $MODE mode"
  PYTHONPATH="$PREFIX" python3 -m ghostink.setup_desktop console --mode "$MODE"
fi
systemctl daemon-reload

HOST="$(hostname)"
cat <<EOF

Done ($MODE mode). Reboot:   sudo reboot

After the reboot:
  * panel set in ghostink.txt on the boot partition -> it comes up by itself
  * no panel set yet -> open http://$HOST.local:8080 and pick yours
  * cartridges for Game Boo go in the roms folder on the card, next to ghostink.txt

EOF
if [[ $MODE == desktop ]]; then
  cat <<EOF
Desktop mode needs desktop auto-login (Raspberry Pi OS's default). If it's off:
  sudo raspi-config  ->  System Options  ->  Boot / Auto Login  ->  Desktop Autologin
Log:         ~/.cache/ghostink/ghostink.log
Normal HDMI desktop again:   sudo bash install.sh --normal
EOF
else
  echo "Log:   journalctl -u ghostink -f     (or ~/.cache/ghostink/ghostink.log)"
  if [[ $MODE == shell ]]; then
    echo "Keys:  F1 = ghost menu, Ctrl+Alt+T terminal, Ctrl+Alt+R exorcise (full refresh)"
  fi
fi
