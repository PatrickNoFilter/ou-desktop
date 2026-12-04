#!/usr/bin/env bash
# Preview OU Desktop in a window (Xephyr) without touching your running XFCE session.
#   ./scripts/try-nested.sh [WIDTHxHEIGHT] [--demo]
# --demo uses fake Wi-Fi/Bluetooth/sound/battery data so every Quick Panel page has something to show.
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/.." && pwd)"
SIZE="1280x760"; DEMO=0
for a in "$@"; do case "$a" in --demo) DEMO=1;; *x*) SIZE="$a";; esac; done
command -v Xephyr >/dev/null || { echo "Install Xephyr first:  sudo apt install xserver-xephyr"; exit 1; }
N=7; while [ -e "/tmp/.X11-unix/X$N" ]; do N=$((N+1)); done
Xephyr ":$N" -screen "$SIZE" -resizeable -ac +extension Composite >/dev/null 2>&1 &
XPID=$!
trap 'kill $XPID 2>/dev/null || true' EXIT
sleep 1
# Make the two OU themes visible to the nested session's apps without installing anything.
export GTK_THEME="${GTK_THEME:-OU-Utopia}"
export XDG_DATA_DIRS="$HERE/themes/ou-utopia:$HERE/themes/canopy-city:$HERE/themes/canopy-city-blue:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export OU_NESTED=1
[ "$DEMO" = 1 ] && export OU_SHELL_DEMO=1
echo "Starting OU Desktop on :$N  (close the Xephyr window or press Ctrl+C to leave)"
DISPLAY=":$N" dbus-run-session -- "$HERE/bin/ou-session"
