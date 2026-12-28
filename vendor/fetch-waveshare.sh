#!/usr/bin/env bash
# Fetch Waveshare's e-Paper Python drivers into vendor/waveshare_epd, pinned to
# the commit ghostink was tested against. The release zip already includes
# them; the git repo doesn't, to keep it small. install.sh and the image
# builder run this automatically when the drivers are missing.
set -euo pipefail
COMMIT=d28b3c4cfc78eef1c6cd6e6e3013654e449d2864
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HERE/waveshare_epd"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git -C "$TMP" init -q
git -C "$TMP" remote add origin https://github.com/waveshareteam/e-Paper.git
git -C "$TMP" config core.sparseCheckout true
echo "RaspberryPi_JetsonNano/python/lib/waveshare_epd/*.py" > "$TMP/.git/info/sparse-checkout"
git -C "$TMP" fetch -q --depth 1 --filter=blob:none origin "$COMMIT"
git -C "$TMP" checkout -q FETCH_HEAD

mkdir -p "$DEST"
cp "$TMP"/RaspberryPi_JetsonNano/python/lib/waveshare_epd/*.py "$DEST/"
echo "$COMMIT" > "$DEST/COMMIT"          # so an update can tell it already has these
echo "Waveshare drivers ($COMMIT) -> $DEST"
