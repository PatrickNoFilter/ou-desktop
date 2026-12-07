#!/usr/bin/env bash
# Remove OU Desktop.  Your settings (~/.config/ou-desktop) are kept.  Add --themes to remove the bundled themes too.
set -euo pipefail
USER_MODE=0; THEMES=0; OUCLIP=1; PREFIX=""
for a in "$@"; do case "$a" in --user) USER_MODE=1;; --themes) THEMES=1;; --no-ouclip) OUCLIP=0;; esac; done
if [ "$USER_MODE" = 1 ]; then PREFIX="$HOME/.local"; TH="$HOME/.themes"; IC="$HOME/.local/share/icons"; XS=""
else [ "$(id -u)" = 0 ] || { echo "Run with sudo (or --user)"; exit 1; }; PREFIX=/usr/local; TH=/usr/share/themes; IC=/usr/share/icons; XS=/usr/share/xsessions; fi
rm -rf "$PREFIX/lib/ou-desktop" "$PREFIX/share/ou-desktop"
rm -f "$PREFIX"/bin/ou-session "$PREFIX"/bin/ou-shell "$PREFIX"/bin/ou-settings "$PREFIX"/bin/ou-autologin "$PREFIX"/bin/ou-account "$PREFIX"/bin/ou-tile "$PREFIX"/bin/ou-screenshot "$PREFIX/share/applications/ou-settings.desktop"
[ -n "$XS" ] && rm -f "$XS/ou-desktop.desktop"
# Remove our autologin override, otherwise the next boot would try to start a
# session that no longer exists.
if [ "$USER_MODE" = 0 ] && [ -f /etc/lightdm/lightdm.conf.d/99-ou-autologin.conf ] \
   && grep -q "Managed by OU Settings" /etc/lightdm/lightdm.conf.d/99-ou-autologin.conf; then
  rm -f /etc/lightdm/lightdm.conf.d/99-ou-autologin.conf
fi

# Remove OuClip
if [ "$OUCLIP" = 1 ]; then
  rm -f "$PREFIX"/bin/ouclip "$PREFIX"/bin/ouclipd
  rm -f "$PREFIX/share/applications/org.ouclip.OuClip.desktop"
  rm -f "$PREFIX/share/metainfo/org.ouclip.OuClip.metainfo.xml"
  rm -f "$PREFIX/share/icons/hicolor/scalable/apps/ouclip.svg" "$PREFIX/share/icons/hicolor/scalable/apps/ouclip-symbolic.svg"
  for size in 16 22 24 32 48 64 128 256; do
    rm -f "$PREFIX/share/icons/hicolor/${size}x${size}/apps/ouclip.png"
  done
  rm -f "$PREFIX/share/bash-completion/completions/ouclip"
  rm -f "$PREFIX/share/man/man1/ouclip.1"
  rm -f "$PREFIX/share/autostart/org.ouclip.OuClip.desktop"
  rm -f "$PREFIX/share/ou-desktop/autostart/org.ouclip.OuClip.desktop"
  if [ "$USER_MODE" = 1 ]; then rm -f "$HOME/.config/autostart/org.ouclip.OuClip.desktop"; else rm -f /etc/xdg/autostart/org.ouclip.OuClip.desktop; fi
  rm -rf "$PREFIX/share/ouclip/themes"
  echo "OuClip removed"
fi

if [ "$USER_MODE" = 0 ]; then rm -f /usr/share/polkit-1/actions/org.oulinux.ou-account.policy; fi
if [ "$THEMES" = 1 ]; then rm -rf "$TH"/OU-Utopia "$TH"/Canopy-City "$TH"/Canopy-City-Blue "$IC"/OU-Utopia "$IC"/Canopy-City "$IC"/Canopy-City-Blue; fi
echo "OU Desktop removed. Config kept in ~/.config/ou-desktop"