#!/usr/bin/env bash
# ghostink installer for Raspberry Pi OS (Bookworm or newer). Run from the unpacked folder.
#
#   sudo bash install.sh              terminal mode: a shell on the panel (works on Pi OS Lite)
#   sudo bash install.sh --desktop    desktop mode: the Pi desktop on the panel (needs Pi OS with desktop)
#   sudo bash install.sh --normal     put the normal HDMI desktop back (keeps ghostink installed)
set -euo pipefail

MODE=terminal
case "${1:-}" in
  ""|--terminal) MODE=terminal ;;
  --desktop) MODE=desktop ;;
  --normal) MODE=normal ;;
  *) echo "usage: sudo bash install.sh [--terminal | --desktop | --normal]"; exit 1 ;;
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
apt-get install -y --no-install-recommends \
  xvfb xterm fonts-dejavu-core avahi-daemon \
  python3-pil python3-numpy python3-xlib python3-evdev python3-spidev python3-gpiozero
apt-get install -y --no-install-recommends python3-lgpio || echo "   (python3-lgpio not available, gpiozero will use its fallback)"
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

echo "==> Giving $TARGET_USER access to SPI, GPIO and keyboards"
for g in spi gpio input video render; do
  if getent group "$g" >/dev/null; then usermod -aG "$g" "$TARGET_USER"; fi
done

if [[ $MODE == desktop ]]; then
  echo "==> Switching the desktop to the panel"
  PYTHONPATH="$PREFIX" python3 -m ghostink.setup_desktop enable
  if systemctl is-enabled ghostink.service >/dev/null 2>&1; then
    systemctl disable ghostink.service
  fi
else
  echo "==> Enabling SPI"
  if command -v raspi-config >/dev/null; then
    raspi-config nonint do_spi 0
  else
    echo "   raspi-config not found: add dtparam=spi=on to config.txt yourself"
  fi
  BOOT=/boot/firmware; [[ -d $BOOT ]] || BOOT=/boot
  if [[ ! -e "$BOOT/ghostink.txt" ]]; then
    cp "$SRC/ghostink.txt.example" "$BOOT/ghostink.txt"
  fi
  echo "==> Installing the service"
  sed "s/@USER@/$TARGET_USER/" "$SRC/ghostink.service" > /etc/systemd/system/ghostink.service
  systemctl daemon-reload
  systemctl enable ghostink.service
fi

HOST="$(hostname)"
cat <<EOF

Done ($MODE mode). Reboot:   sudo reboot

After the reboot:
  * panel set in ghostink.txt on the boot partition -> it comes up by itself
  * no panel set yet -> open http://$HOST.local:8080 and pick yours

EOF
if [[ $MODE == desktop ]]; then
  cat <<EOF
Desktop mode needs desktop auto-login (Raspberry Pi OS's default). If it's off:
  sudo raspi-config  ->  System Options  ->  Boot / Auto Login  ->  Desktop Autologin
Log:         ~/.cache/ghostink/ghostink.log
Normal HDMI desktop again:   sudo bash install.sh --normal
EOF
else
  echo "Log:   journalctl -u ghostink -f"
fi
