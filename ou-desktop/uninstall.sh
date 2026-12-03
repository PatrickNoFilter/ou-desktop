#!/usr/bin/env bash
# Remove OU Desktop.  Your settings (~/.config/ou-desktop) are kept.  Add --themes to remove the bundled themes too.
set -euo pipefail
USER_MODE=0; THEMES=0; PREFIX=""
for a in "$@"; do case "$a" in --user) USER_MODE=1;; --themes) THEMES=1;; esac; done
if [ "$USER_MODE" = 1 ]; then PREFIX="$HOME/.local"; TH="$HOME/.themes"; IC="$HOME/.local/share/icons"; XS=""
else [ "$(id -u)" = 0 ] || { echo "Run with sudo (or --user)"; exit 1; }; PREFIX=/usr/local; TH=/usr/share/themes; IC=/usr/share/icons; XS=/usr/share/xsessions; fi
rm -rf "$PREFIX/lib/ou-desktop" "$PREFIX/share/ou-desktop"
rm -f "$PREFIX"/bin/ou-session "$PREFIX"/bin/ou-shell "$PREFIX"/bin/ou-settings "$PREFIX/share/applications/ou-settings.desktop"
[ -n "$XS" ] && rm -f "$XS/ou-desktop.desktop"
if [ "$THEMES" = 1 ]; then rm -rf "$TH"/OU-Utopia "$TH"/Canopy-City "$TH"/Canopy-City-Blue "$IC"/OU-Utopia "$IC"/Canopy-City "$IC"/Canopy-City-Blue; fi
echo "OU Desktop removed. Config kept in ~/.config/ou-desktop"
