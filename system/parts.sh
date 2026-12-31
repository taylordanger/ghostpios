# shellcheck shell=bash
# Where everything goes. install.sh and image/build-ghostpios.sh both use this, so
# a Pi that's been updated and a card that's been flashed end up the same.
#
#   /opt/ghostink                       a version, whole: the code, the drivers, how to start it
#   /usr/local/bin/ghostink             the command
#   /usr/local/bin/ghostink-launch      what the service runs (it looks after the versions)
#   /usr/local/sbin/ghostink-helper     the few things the shell may do as root
#   /etc/sudoers.d/020_ghostink         ...and leave to do them
#   /etc/systemd/system/ghostink.service

version_in() { sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$1/ghostink/__init__.py" 2>/dev/null | head -n 1; }

commit_of() {  # the commit a source tree is, if there's any telling
  local said
  said=$(head -c 40 "$1/system/COMMIT" 2>/dev/null || true)
  if [[ "$said" =~ ^[0-9a-f]{40}$ ]]; then
    echo "$said"
  elif [[ -e "$1/.git" ]] && command -v git >/dev/null; then
    git -c safe.directory='*' -C "$1" rev-parse HEAD 2>/dev/null || true
  fi
}

make_copy() {  # make_copy SOURCE WHERE: a version, put together. It isn't whole until mark_whole says so
  local src=$1 dest=$2 version commit
  rm -rf "$dest"
  install -d "$dest"
  cp -r "$src/ghostink" "$src/vendor" "$src/ghostink.txt.example" "$dest/"
  install -m 755 "$src/system/ghostink-start" "$dest/ghostink-start"
  if [[ -f "$src/LICENSE" ]]; then install -m 644 "$src/LICENSE" "$dest/LICENSE"; fi     # (older downloads didn't have one)
  find "$dest" -name __pycache__ -prune -exec rm -rf {} +
  version=$(version_in "$src")
  commit=$(commit_of "$src")
  if [[ -f "$src/FROM" ]]; then
    install -m 644 "$src/FROM" "$dest/FROM"
  else
    printf '{"from": "main", "version": "%s", "commit": "%s", "when": %s}\n' "$version" "$commit" "$(date +%s)" > "$dest/FROM"
  fi
  echo "$version+$(date +%Y%m%d%H%M%S)${commit:+-${commit:0:7}}" > "$dest/BUILD"
  chown -R root:root "$dest"
  chmod -R u+rwX,go+rX,go-w "$dest"
}

mark_whole() {  # everything's on the card, not just on its way there
  sync
  : > "$1/.whole"
  sync
}

put() {  # put MODE FROM TO: the old one's there until the new one is
  install -m "$1" "$2" "$3.ghostpios-new"
  mv -f "$3.ghostpios-new" "$3"
}

put_system_parts() {  # put_system_parts SOURCE [ROOT]: everything outside /opt/ghostink
  local src=$1 root=${2:-}
  install -d "$root/usr/local/bin" "$root/usr/local/sbin" "$root/etc/systemd/system" "$root/etc/ghostink" "$root/var/lib/ghostink"
  put 755 "$src/system/ghostink" "$root/usr/local/bin/ghostink"
  put 755 "$src/system/ghostink-launch" "$root/usr/local/bin/ghostink-launch"
  put 755 "$src/system/ghostink-helper" "$root/usr/local/sbin/ghostink-helper"
  put 644 "$src/system/ghostink.service" "$root/etc/systemd/system/ghostink.service"
  # A mistake in here would lock everybody out of sudo, so it's looked over first.
  if [[ -d "$root/etc/sudoers.d" ]]; then
    if ! command -v visudo >/dev/null || visudo -c -q -f "$src/system/ghostink.sudoers"; then
      put 440 "$src/system/ghostink.sudoers" "$root/etc/sudoers.d/020_ghostink"
    else
      echo "   (the sudo rule didn't look right, so it's been left out: Shut down and Restart will ask for a terminal)"
    fi
  fi
}
