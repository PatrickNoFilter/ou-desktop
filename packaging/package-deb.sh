#!/usr/bin/env bash
# Build dist/ou-desktop_<version>_amd64.deb
#
# The package installs into /usr/local on purpose: that is where the OU
# session looks first, so an apt upgrade replaces an existing install.
set -euo pipefail
cd "$(dirname "$0")/.."

PKG=ou-desktop
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' oudesktop/__init__.py | head -1)"
PREFIX=/usr/local
ARCH=amd64
DIST=dist
STAGE="$(mktemp -d)"
chmod 755 "$STAGE"
trap 'rm -rf "$STAGE"' EXIT

LIB="$STAGE$PREFIX/lib/ou-desktop"
SHARE="$STAGE$PREFIX/share/ou-desktop"
BIN="$STAGE$PREFIX/bin"
APPS="$STAGE$PREFIX/share/applications"

install -d "$LIB" "$SHARE" "$BIN" "$APPS" \
    "$STAGE/usr/share/xsessions" "$STAGE/usr/share/polkit-1/actions" \
    "$STAGE/DEBIAN"

cp -r oudesktop "$LIB/"
find "$LIB" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
cp -r data "$SHARE/data"
cp -r wallpapers "$SHARE/wallpapers"
rm -f "$SHARE/data/ou-desktop.desktop" "$SHARE/data/ou-settings.desktop"
for b in ou-session ou-shell ou-settings ou-screenshot ou-autologin ou-account \
         ou-tile ou-power ou-sudo ou-sudo-auth ou-ai ou-app-manager; do
    install -m 0755 "bin/$b" "$BIN/$b"
done

sed "s|@PREFIX@|$PREFIX|g" data/ou-settings.desktop > "$APPS/ou-settings.desktop"
sed "s|@BIN@|$PREFIX/bin|g" data/ou-app-manager.desktop > "$APPS/ou-app-manager.desktop"
sed "s|@PREFIX@|$PREFIX|g" data/ou-desktop.desktop > "$STAGE/usr/share/xsessions/ou-desktop.desktop"
install -m 0644 data/polkit/org.oulinux.ou-account.policy \
    data/polkit/org.oulinux.ou-power.policy \
    data/polkit/org.oulinux.ou-sudo.policy "$STAGE/usr/share/polkit-1/actions/"

cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: OU Linux <164853302+PatrickNoFilter@users.noreply.github.com>
Section: x11
Priority: optional
Depends: python3, python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, gir1.2-wnck-3.0, gir1.2-gdkpixbuf-2.0, gir1.2-ayatanaappindicator3-0.1, librsvg2-common, xfwm4, xfce4-settings, xfconf, network-manager, x11-utils, x11-xserver-utils, libnotify-bin, lxpolkit | policykit-1-gnome | polkit-1-auth-agent, light-locker, adwaita-icon-theme, dbus-user-session, bluez, pulseaudio-utils, rfkill, brightnessctl
Recommends: ou-themes, ou-update-manager, ouclip, tesseract-ocr
Description: OU Desktop - the GTK3 desktop shell for OU Linux
 The desktop, panel, launcher, quick settings, settings app and session
 helpers of OU (Orang Utan) Linux.
CONTROL

cat > "$STAGE/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
[ -d /usr/local/share/applications ] && command -v update-desktop-database >/dev/null \
    && update-desktop-database -q /usr/local/share/applications || true
exit 0
POSTINST
chmod 755 "$STAGE/DEBIAN/postinst"

mkdir -p "$DIST"
dpkg-deb --build --root-owner-group "$STAGE" "$DIST/${PKG}_${VERSION}_${ARCH}.deb"
echo "built $DIST/${PKG}_${VERSION}_${ARCH}.deb"
