#!/usr/bin/env bash
# The installer, the launcher and the service, for real: on a whole Linux machine
# with systemd, as root, with nothing pretend but the panel. It installs this copy,
# updates it to a good version and three bad ones, asks to go back, breaks what's in
# use, and looks at what ends up on the glass each time.
#
# It makes a user and takes over /opt/ghostink, so it's for machines nobody minds
# losing. GitHub runs it on every push (.github/workflows/tests.yml).
#
#   sudo THROWAWAY=yes bash tests/real_install.sh
set -uo pipefail

[[ "${THROWAWAY:-}" == yes || "${CI:-}" == true ]] || { echo "This takes the machine over. If that's all right: THROWAWAY=yes"; exit 2; }
[[ $EUID -eq 0 ]] || { echo "as root, please"; exit 2; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
GLASS=/var/glass
WHO=robin
FAILS=0

check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1   [$(now)]"; FAILS=$((FAILS + 1)); fi; }
version() { sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$1/ghostink/__init__.py" 2>/dev/null; }
pictures() { grep -c 'full\|partial' $GLASS/refresh.log 2>/dev/null; }       # (it's got one for every refresh. The frames start from 1 again)
running() { journalctl -u ghostink --no-pager -o cat 2>/dev/null | sed -n 's/^ghostink: ghostink \([^ ]*\) (.*/\1/p' | tail -n 1; }
now() { echo "in use $(version /opt/ghostink), before it $(version /opt/ghostink.old), running $(running), $(pictures) pictures, goes $(cat /run/ghostink/goes 2>/dev/null), trial $(cat /var/lib/ghostink/trial 2>/dev/null)"; }
settled() { [[ "$(cat /var/lib/ghostink/drew 2>/dev/null)" == "$(cat /opt/ghostink/BUILD)" ]]; }
until_() { local n=0; until eval "$2"; do sleep 1; n=$((n + 1)); if ((n > $1)); then return 1; fi; done; }
picture() { local had; had=$(pictures); until_ 120 "[[ \$(pictures) -gt ${had:-0} ]]"; }
copy() {  # copy NAME VERSION: this one, with another number on it
  rm -rf "${WORK:?}/$1"; mkdir "$WORK/$1"
  tar -C "$ROOT" --exclude=./.git --exclude=./docs --exclude=./out -cf - . | tar -C "$WORK/$1" -xf -
  sed -i "s/^__version__ = .*/__version__ = \"$2\"/" "$WORK/$1/ghostink/__init__.py"
}
put_in() { SUDO_USER=$WHO bash "$WORK/$1/install.sh" --shell > "$WORK/$1.log" 2>&1; }
again() { systemctl restart ghostink; }

HAVE="$(version "$ROOT")"
useradd -m -s /bin/bash -G sudo $WHO 2>/dev/null
echo "$WHO:$(head -c 12 /dev/urandom | base64)" | chpasswd
mkdir -p /boot/firmware $GLASS; chmod 777 $GLASS
[[ -f /boot/firmware/config.txt ]] || printf 'dtparam=audio=on\n#dtparam=spi=on\n' > /boot/firmware/config.txt
cat > /boot/firmware/ghostink.txt <<EOF
panel = mock
mock_dir = $GLASS
boot_reel = no
timezone = off
inbox = off
senses = off
after_hours = 0
EOF

echo "== putting it in"
copy first "$HAVE"
put_in first; check "it installs" "[[ $? == 0 ]]"
[[ $FAILS == 0 ]] || { cat "$WORK/first.log"; exit 1; }
check "SPI's on, and the service starts with the Pi" "grep -q '^dtparam=spi=on' /boot/firmware/config.txt && systemctl is-enabled -q ghostink"
systemctl start ghostink; picture; check "there's a picture" "[[ $? == 0 && \$(running) == $HAVE ]]"
until_ 60 settled; check "and it settles in" "[[ $? == 0 ]]"
as() { runuser -u $WHO -- "$@"; }
check "$WHO needs a password for sudo" "! as sudo -n true 2>/dev/null"
check "...but the shell can do its handful of things" "as sudo -n /usr/local/sbin/ghostink-helper timezone Europe/Paris && [[ \$(readlink /etc/localtime) == */Europe/Paris ]]"
check "...and only those" "! as sudo -n /usr/local/sbin/ghostink-helper timezone ../../../etc/shadow 2>/dev/null && ! as sudo -n /usr/bin/systemctl poweroff 2>/dev/null"

echo "== a newer one"
copy good 0.90.0
put_in good; check "it goes in, and the old one's kept" "[[ $? == 0 && \$(version /opt/ghostink) == 0.90.0 && \$(version /opt/ghostink.old) == $HAVE ]]"
check "it's on trial" "[[ -s /var/lib/ghostink/trial ]]"
as touch /tmp/ghostink-restart
until_ 90 "[[ \$(running) == 0.90.0 ]]"; check "the shell starts again by itself, as the new one" "[[ $? == 0 ]]"
until_ 60 settled; again; picture; check "once it's settled, it's no longer on trial" "[[ ! -e /var/lib/ghostink/trial ]]"

echo "== one that doesn't pass its own test"
copy untested 0.91.0
echo 'raise RuntimeError("this was never going to work")' >> "$WORK/untested/ghostink/shell/shelf.py"
put_in untested; check "it's turned away, and nothing's changed" "[[ $? != 0 && \$(version /opt/ghostink) == 0.90.0 && ! -e /opt/ghostink.new ]] && grep -q 'never going to work' $WORK/untested.log"

echo "== one that passes, and then falls over"
copy crash 0.92.0
sed -i 's/^def cmd_run(args, mode=None):$/def cmd_run(args, mode=None):\n    raise OSError("somebody forgot the crates")/' "$WORK/crash/ghostink/__main__.py"
put_in crash; check "it gets in" "[[ $? == 0 && \$(version /opt/ghostink) == 0.92.0 ]]"
again; until_ 90 "[[ \$(version /opt/ghostink) == 0.90.0 ]]"; check "three goes, and the old one's back by itself" "[[ $? == 0 ]]"
picture; check "with a picture up" "[[ \$(running) == 0.90.0 ]]"
check "and a note of what went wrong" "grep -q '^0.92.0+.*forgot the crates' /var/lib/ghostink/went-back"

echo "== going back and forward"
copy next 0.93.0
put_in next && again && picture
as ghostink update --back > "$WORK/back.log" 2>&1; until_ 90 "[[ \$(version /opt/ghostink) == 0.90.0 ]]"; check "back when it's asked to" "[[ $? == 0 && \$(version /opt/ghostink.old) == 0.93.0 ]]"
picture; check "with a picture up" "[[ \$(running) == 0.90.0 ]]"

echo "== something breaks what's in use"
until_ 60 settled
echo 'raise RuntimeError("bit rot")' >> /opt/ghostink/ghostink/shell/ui.py
had=$(pictures); again
until_ 180 "[[ \$(pictures) -gt $had ]] && journalctl -u ghostink --no-pager -o cat | grep -q 'safe mode. What went wrong: RuntimeError: bit rot'"
check "safe mode, with a picture, saying what it was" "[[ $? == 0 ]]"
systemctl stop ghostink

echo; journalctl -u ghostink --no-pager -o cat | grep "^ghostink-launch" | sed 's/^/   /'
if [[ $FAILS != 0 ]]; then echo; journalctl -u ghostink --no-pager -o cat | tail -n 60; fi
rm -rf "$WORK"
echo; if [[ $FAILS == 0 ]]; then echo "ALL PASSED"; else echo "$FAILS FAILED"; fi
exit $((FAILS > 0))
