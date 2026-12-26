#!/usr/bin/env bash
# Build ghostpios: official Raspberry Pi OS (64-bit) with ghostink baked in.
# Flash it, plug the card in, and the panel is the screen.
#
#   shell mode (default): Pi OS Lite + the ghostpios e-paper desktop, drawn for the panel
#   desktop mode:         Pi OS with desktop, its labwc desktop mirrored to the panel
#
# Run as root on arm64 Linux: a Pi 4/5 running Pi OS, or GitHub's ubuntu-24.04-arm
# runner (see .github/workflows/ghostpios.yml). An x86 machine works too, if
# qemu-user-static and binfmt support are installed for the apt step.
#
#   sudo bash image/build-ghostpios.sh [--mode shell|desktop] [--panel NAME] [--base FILE_OR_URL] [--out DIR]
#
#   --mode    shell (default) or desktop
#   --panel   preselect the panel (otherwise the setup page appears on first boot)
#   --base    a Pi OS .img or .img.xz to start from (default: the latest Lite image for
#             shell mode, the latest desktop image for desktop mode, from raspberrypi.com)
#   --out     where to write ghostpios-YYYY-MM-DD.img.xz (default: ./out)
#   --no-apt  skip installing packages in the image (testing the build plumbing only)
set -euo pipefail

MODE=shell
PANEL=""
BASE=""
OUT="$(pwd)/out"
NO_APT=0
# Shell and terminal mode packages go in every image, so `mode =` can be switched later.
PACKAGES="python3-pil python3-numpy python3-evdev python3-spidev python3-gpiozero python3-lgpio
python3-pyte fonts-terminus-otb fonts-dejavu-core ncurses-term avahi-daemon xvfb xterm python3-xlib bluez"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode) MODE="$2"; shift 2 ;;
    --panel) PANEL="$2"; shift 2 ;;
    --base) BASE="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --no-apt) NO_APT=1; shift ;;
    *) echo "unknown option $1"; exit 1 ;;
  esac
done

case "$MODE" in
  shell)   BASE_URL=https://downloads.raspberrypi.com/raspios_lite_arm64_latest; GROW=768M ;;
  desktop) BASE_URL=https://downloads.raspberrypi.com/raspios_arm64_latest; GROW=1536M
           PACKAGES="$PACKAGES wayvnc wlr-randr" ;;
  *) echo "--mode must be shell or desktop"; exit 1 ;;
esac

[[ $EUID -eq 0 ]] || { echo "run as root (sudo)"; exit 1; }
for t in xz parted partx losetup e2fsck resize2fs python3 curl sha256sum git; do
  command -v "$t" >/dev/null || { echo "missing tool: $t"; exit 1; }
done

SRC="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d /var/tmp/ghostpios.XXXXXX)"
ROOT="$WORK/root"
IMG="$WORK/ghostpios.img"
LOOPS=()
mkdir -p "$ROOT" "$OUT"

cleanup() {
  set +e
  for m in dev/pts dev proc sys boot/firmware boot; do
    mountpoint -q "$ROOT/$m" && umount -l "$ROOT/$m"
  done
  mountpoint -q "$ROOT" && umount -l "$ROOT"
  for l in "${LOOPS[@]}"; do losetup -d "$l" 2>/dev/null; done
  rm -rf "$WORK"
}
trap cleanup EXIT

step() { echo; echo "==> $*"; }

# One loop device per partition, by byte offset. (Partition device nodes like
# /dev/loop0p2 don't appear inside containers, so don't rely on them.)
part_loop() {  # part_loop <partition number> <variable to set>
  local start sectors dev
  read -r start sectors < <(partx -g -o START,SECTORS -n "$1" "$IMG")
  dev="$(losetup -f --show -o $((start * 512)) --sizelimit $((sectors * 512)) "$IMG")"
  LOOPS+=("$dev")
  printf -v "$2" '%s' "$dev"
}

# 1. Base image -----------------------------------------------------------
BASE="${BASE:-$BASE_URL}"
if [[ "$BASE" =~ ^https?:// ]]; then
  step "Downloading Raspberry Pi OS"
  FINAL="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "$BASE")"
  echo "   $FINAL"
  curl -fL --retry 3 -o "$WORK/base.img.xz" "$FINAL"
  if curl -fsSL -o "$WORK/base.sha256" "$FINAL.sha256"; then
    echo "$(cut -d' ' -f1 "$WORK/base.sha256")  $WORK/base.img.xz" | sha256sum -c -
  else
    echo "   (no .sha256 published next to the image; skipping checksum)"
  fi
  BASE="$WORK/base.img.xz"
fi
step "Unpacking $(basename "$BASE")"
case "$BASE" in
  *.xz) xz -dc "$BASE" > "$IMG" ;;
  *) cp "$BASE" "$IMG" ;;
esac
# Free the download's space now: GitHub's runners only have about 14 GB of disk.
[[ "$BASE" == "$WORK/base.img.xz" ]] && rm -f "$BASE"

# 2. Room for packages, then mount ------------------------------------------
step "Growing the root partition by $GROW"
truncate -s +"$GROW" "$IMG"
parted -s "$IMG" resizepart 2 100%
part_loop 2 ROOT_DEV
part_loop 1 BOOT_DEV
e2fsck -fy "$ROOT_DEV" >/dev/null || true
resize2fs "$ROOT_DEV" >/dev/null
mount "$ROOT_DEV" "$ROOT"
BOOT_REL=boot/firmware
[[ -d "$ROOT/$BOOT_REL" ]] || BOOT_REL=boot
mount "$BOOT_DEV" "$ROOT/$BOOT_REL"
echo "   base: $(. "$ROOT/etc/os-release"; echo "$PRETTY_NAME")"
echo "   users: $(awk -F: '$3 >= 1000 && $3 < 60000 {printf "%s(%s) ", $1, $3}' "$ROOT/etc/passwd")"
echo "   cloud-init: $([[ -d "$ROOT/etc/cloud" ]] && echo yes || echo no)"
PI_HASH="$(awk -F: '$1 == "pi" {print substr($2, 1, 1)}' "$ROOT/etc/shadow" 2>/dev/null || true)"
echo "   first user password: $(case "$PI_HASH" in '*'|'!') echo locked ;; '') echo none ;; *) echo set ;; esac)"
echo "   userconf: $([[ -x "$ROOT/usr/lib/userconf-pi/userconf" ]] && echo yes || echo no)," \
     "sudoers.d: $(ls "$ROOT/etc/sudoers.d" 2>/dev/null | tr '\n' ' ')," \
     "userconfig.service: $(ls "$ROOT"/lib/systemd/system/userconfig.service "$ROOT"/usr/lib/systemd/system/userconfig.service 2>/dev/null | head -n1 | sed "s|$ROOT||")"
if [[ $MODE == desktop && ! -f "$ROOT/etc/lightdm/lightdm.conf" ]]; then
  echo "this image has no desktop (no lightdm). Desktop mode needs Raspberry Pi OS with desktop."
  exit 1
fi

# 3. ghostink itself ----------------------------------------------------------
if [[ ! -f "$SRC/vendor/waveshare_epd/epdconfig.py" ]]; then
  step "Fetching Waveshare's panel drivers"
  bash "$SRC/vendor/fetch-waveshare.sh"
fi
step "Copying ghostink"
rm -rf "$ROOT/opt/ghostink"
install -d "$ROOT/opt/ghostink"
cp -r "$SRC/ghostink" "$SRC/vendor" "$SRC/ghostink.txt.example" "$ROOT/opt/ghostink/"
find "$ROOT/opt/ghostink" -name __pycache__ -prune -exec rm -rf {} +
cat > "$ROOT/usr/local/bin/ghostink" <<'EOF'
#!/bin/sh
PYTHONPATH=/opt/ghostink exec python3 -m ghostink "$@"
EOF
chmod 755 "$ROOT/usr/local/bin/ghostink"
install -m 755 "$SRC/ghostink-launch" "$ROOT/usr/local/bin/ghostink-launch"
install -m 644 "$SRC/ghostink.service" "$ROOT/etc/systemd/system/ghostink.service"

# 4. Packages (inside the image) ------------------------------------------
if [[ $NO_APT -eq 0 ]]; then
  step "Installing packages inside the image"
  if [[ "$(uname -m)" != "aarch64" && ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]]; then
    echo "This machine can't run arm64 programs. Build on a Pi / arm64 runner, or install qemu-user-static."
    exit 1
  fi
  for m in dev dev/pts proc sys; do mount --bind "/$m" "$ROOT/$m"; done
  if [[ -e "$ROOT/etc/resolv.conf" || -L "$ROOT/etc/resolv.conf" ]]; then
    mv "$ROOT/etc/resolv.conf" "$ROOT/etc/resolv.conf.ghostpios-orig"
  fi
  cp -L /etc/resolv.conf "$ROOT/etc/resolv.conf"
  printf '#!/bin/sh\nexit 101\n' > "$ROOT/usr/sbin/policy-rc.d"; chmod 755 "$ROOT/usr/sbin/policy-rc.d"
  # shellcheck disable=SC2086
  chroot "$ROOT" /bin/sh -c "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $(echo $PACKAGES) && apt-get clean"
  # Battery boards on I2C (pocket mode); optional, so a missing package doesn't stop the build.
  chroot "$ROOT" /bin/sh -c "DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-smbus2 \
    || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-smbus || true; apt-get clean"
  # The Web app's article finder (it has a simpler one of its own if this is missing).
  chroot "$ROOT" /bin/sh -c "DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-readability \
    || true; apt-get clean"
  # Doom and Game Boo build their engines the first time they're wanted.
  chroot "$ROOT" /bin/sh -c "DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends gcc g++ libc6-dev || true; apt-get clean"
  rm -f "$ROOT/usr/sbin/policy-rc.d" "$ROOT/etc/resolv.conf"
  if [[ -e "$ROOT/etc/resolv.conf.ghostpios-orig" || -L "$ROOT/etc/resolv.conf.ghostpios-orig" ]]; then
    mv "$ROOT/etc/resolv.conf.ghostpios-orig" "$ROOT/etc/resolv.conf"
  fi
  for m in dev/pts dev proc sys; do umount -l "$ROOT/$m"; done
else
  step "Skipping packages (--no-apt)"
fi

# 5. Point the screen at the panel ---------------------------------------
if [[ $MODE == desktop ]]; then
  step "Pointing the desktop at the panel"
  PYTHONPATH="$SRC" python3 -m ghostink.setup_desktop enable --root "$ROOT" ${PANEL:+--panel "$PANEL"}
else
  step "Setting up shell mode"
  PYTHONPATH="$SRC" python3 -m ghostink.setup_desktop console --mode shell --root "$ROOT" ${PANEL:+--panel "$PANEL"}
fi
VERSION="$(PYTHONPATH="$SRC" python3 -c 'import ghostink; print(ghostink.__version__)')"
echo "ghostpios $(date +%Y-%m-%d) $MODE (ghostink $VERSION)" > "$ROOT/etc/ghostpios-release"

# 6. Pack it up -------------------------------------------------------------
step "Unmounting"
sync
umount "$ROOT/$BOOT_REL"
umount "$ROOT"
e2fsck -fy "$ROOT_DEV" >/dev/null || true
for l in "${LOOPS[@]}"; do losetup -d "$l"; done
LOOPS=()

NAME="ghostpios-$(date +%Y-%m-%d)-$MODE${PANEL:+-$PANEL}.img.xz"
step "Compressing to $OUT/$NAME"
rm -rf "$ROOT"
xz -T0 -6 -c "$IMG" > "$OUT/$NAME"
rm -f "$IMG"
SIZE=$(stat -c %s "$OUT/$NAME")
if (( SIZE >= 2147483648 )); then
  echo "warning: image is $((SIZE / 1048576)) MiB; GitHub release files must be under 2 GiB"
fi
(cd "$OUT" && sha256sum "$NAME" > "$NAME.sha256")
echo
echo "Done: $OUT/$NAME"
if [[ $MODE == shell ]]; then
  echo "Flash it with Raspberry Pi Imager (Choose OS -> Use custom). On first boot the panel asks"
  echo "for a name and password, so a USB keyboard is all the setup it needs."
else
  echo "Flash it with Raspberry Pi Imager (Choose OS -> Use custom). Desktop mode needs a user made"
  echo "first (Imager 1.9's OS customisation, or the Pi's own first-boot wizard on HDMI)."
fi
