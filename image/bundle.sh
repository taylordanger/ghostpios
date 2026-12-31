#!/usr/bin/env bash
# The download a release's updates come from: what a Pi needs and nothing else, with
# Waveshare's panel drivers already in it, so that updating only depends on GitHub.
# .github/workflows/ghostpios.yml puts it on the release, and Apps > Update ghostpios
# finds it there (ghostink/update.py).
#
#   bash image/bundle.sh OUT      OUT/ghostpios-<version>.tar.gz, and its .sha256
#
# It's made from what's been committed, whatever else is lying about in the folder.
set -euo pipefail

OUT="$(mkdir -p "${1:?where to? bash image/bundle.sh OUT}" && cd "$1" && pwd)"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=system/parts.sh
. "$REPO/system/parts.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

git -C "$REPO" archive HEAD -- ghostink vendor system install.sh ghostink.txt.example GUIDE.md LICENSE | tar -x -C "$WORK"
VERSION="$(version_in "$WORK")"
COMMIT="$(git -C "$REPO" rev-parse HEAD)"
WHEN="$(git -C "$REPO" log -1 --format=%ct)"
[[ -n "$VERSION" ]]

WANT="$(sed -n 's/^COMMIT=//p' "$WORK/vendor/fetch-waveshare.sh")"
if [[ "$(cat "$REPO/vendor/waveshare_epd/COMMIT" 2>/dev/null)" == "$WANT" ]]; then
  cp "$REPO"/vendor/waveshare_epd/*.py "$REPO/vendor/waveshare_epd/COMMIT" "$WORK/vendor/waveshare_epd/"
else
  bash "$WORK/vendor/fetch-waveshare.sh"
fi
printf '{"from": "release", "version": "%s", "commit": "%s", "when": %s}\n' "$VERSION" "$COMMIT" "$WHEN" > "$WORK/FROM"

NAME="ghostpios-$VERSION.tar.gz"
tar -C "$WORK" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$WHEN" \
  --transform="s,^\.,ghostpios-$VERSION," -cf - . | gzip -9n > "$OUT/$NAME"
(cd "$OUT" && sha256sum "$NAME" > "$NAME.sha256")
echo "$OUT/$NAME  ($(($(stat -c %s "$OUT/$NAME") / 1000)) kB)"
