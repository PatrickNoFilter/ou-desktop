#!/usr/bin/env bash
# Install OU Desktop.
#   sudo ./install.sh            system-wide (/usr/local) + login-screen session entry
#   ./install.sh --user          into ~/.local (no login entry; try with scripts/try-nested.sh)
# Options: --deps  install dependencies with apt   --no-themes   --no-update-manager   --no-ouclip   --prefix DIR
set -euo pipefail

SRC="$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)"
USER_MODE=0; DEPS=0; THEMES=1; UPDMGR=1; OUCLIP=1; PREFIX=""
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_MODE=1;; --deps) DEPS=1;; --no-themes) THEMES=0;; --no-update-manager) UPDMGR=0;;
    --no-ouclip) OUCLIP=0;; --prefix) PREFIX="$2"; shift;;
    -h|--help) sed -n 2,6p "$0"; exit 0;;
    *) echo "unknown option: $1" >&2; exit 2;;
  esac; shift
done

if [ "$USER_MODE" = 1 ]; then
  PREFIX="${PREFIX:-$HOME/.local}"
  THEME_DIR="$HOME/.themes"; ICON_DIR="$HOME/.local/share/icons"; XSESS=""
  TERM_DIR="$HOME/.local/share/xfce4/terminal/colorschemes"
else
  [ "$(id -u)" = 0 ] || { echo "System install needs root:  sudo ./install.sh   (or use --user)" >&2; exit 1; }
  PREFIX="${PREFIX:-/usr/local}"
  THEME_DIR="/usr/share/themes"; ICON_DIR="/usr/share/icons"; XSESS="/usr/share/xsessions"
  TERM_DIR="/usr/share/xfce4/terminal/colorschemes"
fi
LIB="$PREFIX/lib/ou-desktop"; SHARE="$PREFIX/share/ou-desktop"; BIN="$PREFIX/bin"; APPS="$PREFIX/share/applications"

# Add OuClip build dependencies
DEB_PKGS="python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-gdkpixbuf-2.0 librsvg2-common
 xfwm4 xfce4-settings xfconf x11-utils x11-xserver-utils network-manager bluez pulseaudio-utils rfkill brightnessctl
 libnotify-bin gir1.2-ayatanaappindicator3-0.1 policykit-1-gnome light-locker adwaita-icon-theme dbus-user-session
 pkg-config build-essential libx11-dev libgl1-mesa-dev"
# OuClip itself needs Rust 1.89+: install it with rustup (https://rustup.rs).
if [ "$DEPS" = 1 ]; then
  if command -v apt-get >/dev/null && [ "$(id -u)" = 0 ]; then
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y $DEB_PKGS
  else
    echo "Install these packages with your package manager:"; echo "  $DEB_PKGS"
  fi
fi
python3 -c "import gi; gi.require_version('Gtk','3.0'); gi.require_version('Wnck','3.0'); import cairo" 2>/dev/null \
  || { echo "Missing Python bindings. Re-run with --deps (Debian/Ubuntu) or install: python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0" >&2; exit 1; }

# A previously written user-dirs.dirs may point XDG_DESKTOP_DIR at $HOME
# itself (fresh images ship it that way), so the "desktop" would show the whole
# home folder as icons.  Fix the value and make sure ~/Desktop exists.
if [ "$USER_MODE" = 0 ]; then XDG_OWNER="$SUDO_USER"; else XDG_OWNER="$(id -un)"; fi
if [ -n "$XDG_OWNER" ] && [ "$XDG_OWNER" != "root" ]; then
  XDG_HOME="$(getent passwd "$XDG_OWNER" | cut -d: -f6)"
  XDG_DIRS="$XDG_HOME/.config/user-dirs.dirs"
  if [ -f "$XDG_DIRS" ] && grep -q '^XDG_DESKTOP_DIR="\$HOME/"' "$XDG_DIRS"; then
    sed -i 's|^XDG_DESKTOP_DIR="\$HOME/"|XDG_DESKTOP_DIR="$HOME/Desktop"|' "$XDG_DIRS"
    echo "  user-dirs: XDG_DESKTOP_DIR fixed to \$HOME/Desktop in $XDG_DIRS"
  elif [ ! -f "$XDG_DIRS" ] && command -v xdg-user-dirs-update >/dev/null; then
    ( cd /tmp && runuser -u "$XDG_OWNER" -- xdg-user-dirs-update >/dev/null 2>&1 || true )
  fi
  mkdir -p "$XDG_HOME/Desktop"
  chown "$XDG_OWNER" "$XDG_HOME/Desktop" 2>/dev/null || true
fi

echo "Installing OU Desktop into $PREFIX"
mkdir -p "$LIB" "$SHARE" "$BIN" "$APPS"
rm -rf "$LIB/oudesktop"; cp -r "$SRC/oudesktop" "$LIB/"
find "$LIB" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
# cp keeps the source modes: make the copied modules readable whatever umask the
# caller had, or the settings app and the pkexec helpers cannot import them.
chmod -R a+rX "$LIB/oudesktop"
rm -rf "$SHARE/data" "$SHARE/wallpapers"; cp -r "$SRC/data" "$SHARE/data"; cp -r "$SRC/wallpapers" "$SHARE/wallpapers"
rm -f "$SHARE/data/ou-desktop.desktop" "$SHARE/data/ou-settings.desktop"
for b in ou-session ou-shell ou-settings ou-screenshot ou-autologin ou-account ou-tile ou-power ou-sudo ou-sudo-auth ou-ai ou-app-manager; do install -m 0755 "$SRC/bin/$b" "$BIN/$b"; done

# PolicyKit knows /usr/local/bin/ou-account and the account change needs one
# password prompt.  The helper refuses to run for anyone but the caller.
if [ "$USER_MODE" = 0 ]; then
  sed "s|/usr/local/bin/ou-account|$BIN/ou-account|" \
    "$SRC/data/polkit/org.oulinux.ou-account.policy" > /usr/share/polkit-1/actions/org.oulinux.ou-account.policy
  chmod 0644 /usr/share/polkit-1/actions/org.oulinux.ou-account.policy
  sed "s|/usr/local/bin/ou-power|$BIN/ou-power|" \
    "$SRC/data/polkit/org.oulinux.ou-power.policy" > /usr/share/polkit-1/actions/org.oulinux.ou-power.policy
  chmod 0644 /usr/share/polkit-1/actions/org.oulinux.ou-power.policy
  sed "s|/usr/local/bin/ou-sudo|$BIN/ou-sudo|" \
    "$SRC/data/polkit/org.oulinux.ou-sudo.policy" > /usr/share/polkit-1/actions/org.oulinux.ou-sudo.policy
  chmod 0644 /usr/share/polkit-1/actions/org.oulinux.ou-sudo.policy
fi
sed "s|@PREFIX@|$PREFIX|g" "$SRC/data/ou-settings.desktop" > "$APPS/ou-settings.desktop"
sed "s|@BIN@|$BIN|g" "$SRC/data/ou-app-manager.desktop" > "$APPS/ou-app-manager.desktop"
if [ -n "$XSESS" ]; then
  mkdir -p "$XSESS"; sed "s|@PREFIX@|$PREFIX|g" "$SRC/data/ou-desktop.desktop" > "$XSESS/ou-desktop.desktop"
  echo "  session entry : $XSESS/ou-desktop.desktop  (choose “OU Desktop” on the login screen)"
fi

if [ "$THEMES" = 1 ]; then
  echo "Installing OU Utopia, Canopy City and Canopy City Blue themes"
  mkdir -p "$THEME_DIR" "$ICON_DIR" "$TERM_DIR"
  for t in "$SRC"/themes/*/; do
    cp -r "$t"themes/* "$THEME_DIR/"; cp -r "$t"icons/* "$ICON_DIR/"
    for f in "$t"extras/*.theme; do [ -f "$f" ] && cp "$f" "$TERM_DIR/"; done
  done
  for d in "$ICON_DIR"/OU-Utopia "$ICON_DIR"/Canopy-City "$ICON_DIR"/Canopy-City-Blue; do
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -f "$d" 2>/dev/null || true
  done
fi

# Build and install OuClip (Rust clipboard manager for OU Desktop)
if [ "$OUCLIP" = 1 ]; then
  echo "Building OuClip (Rust clipboard manager for OU Desktop)..."
  OUCLIP_SRC="$SRC/vendor/ou-clip"
  # Build as the repository owner, then install as root: cargo writes target/
  # into the source tree.
  OWNER=""; [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != root ] && OWNER="$SUDO_USER"

  if [ -f "$OUCLIP_SRC/Cargo.toml" ]; then
    CARGO_BIN="$(command -v cargo || true)"
    if [ -z "$CARGO_BIN" ] && [ -n "$OWNER" ]; then
      OWNER_HOME="$(getent passwd "$OWNER" | cut -d: -f6)"
      [ -x "$OWNER_HOME/.cargo/bin/cargo" ] && CARGO_BIN="$OWNER_HOME/.cargo/bin/cargo"
    fi
    if [ -z "$CARGO_BIN" ] && [ -x "$HOME/.cargo/bin/cargo" ]; then
      CARGO_BIN="$HOME/.cargo/bin/cargo"
    fi

    if [ -n "$CARGO_BIN" ]; then
      if [ -n "$OWNER" ]; then BUILD_AS=(sudo -u "$OWNER" -H); else BUILD_AS=(); fi
      "${BUILD_AS[@]}" "$CARGO_BIN" build --release --manifest-path "$OUCLIP_SRC/Cargo.toml"

      install -m 755 "$OUCLIP_SRC/target/release/ouclip" "$BIN/ouclip"
      install -m 755 "$OUCLIP_SRC/target/release/ouclipd" "$BIN/ouclipd"
      install -d "$APPS" "$ICON_DIR/hicolor/scalable/apps"
      sed "s|@BINDIR@|$BIN|g" "$OUCLIP_SRC/shared/org.ouclip.OuClip.desktop.in" \
        > "$APPS/org.ouclip.OuClip.desktop"
      install -m 644 "$OUCLIP_SRC/assets/ouclip.svg" "$ICON_DIR/hicolor/scalable/apps/ouclip.svg"
      install -m 644 "$OUCLIP_SRC/assets/ouclip-symbolic.svg" "$ICON_DIR/hicolor/scalable/apps/ouclip-symbolic.svg"

      # The daemon has to be running to record the history; autostart it with
      # the session (XDG autostart).
      if [ "$USER_MODE" = 1 ]; then AUTOSTART_DIR="$HOME/.config/autostart"; else AUTOSTART_DIR="/etc/xdg/autostart"; fi
      install -d "$AUTOSTART_DIR"
      sed "s|@BINDIR@|$BIN|g" "$OUCLIP_SRC/shared/org.ouclip.OuClip-autostart.desktop.in" \
        > "$AUTOSTART_DIR/org.ouclip.OuClip.desktop"
      echo "  OuClip installed to $BIN/ouclip (daemon autostarts at login)"
    else
      echo "WARNING: cargo not found; skipping OuClip build (install Rust 1.89+ from https://rustup.rs)"
    fi
  else
    echo "WARNING: OuClip source not found, skipping OuClip build"
  fi
fi

if [ "$UPDMGR" = 1 ] && ! command -v ou-update-manager >/dev/null && [ ! -x "$HOME/.local/bin/ou-update-manager" ]; then
  if [ "$USER_MODE" = 1 ]; then
    bash "$SRC/vendor/ou-update-manager/install.sh"
  elif [ -n "${SUDO_USER:-}" ]; then
    echo "Installing OU Update Manager for $SUDO_USER"; sudo -u "$SUDO_USER" -H bash "$SRC/vendor/ou-update-manager/install.sh"
  else
    echo "Skipped OU Update Manager (run vendor/ou-update-manager/install.sh as your normal user)."
  fi
fi

command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" 2>/dev/null || true
cat <<MSG

Done.
  Try it safely first :  $SRC/scripts/try-nested.sh --demo     (needs: xserver-xephyr)
  Use it for real     :  log out, pick “OU Desktop” on the login screen  (your XFCE session stays untouched)
  Customise           :  ou-settings
  Shortcuts (first login): Super+Space launcher · Super+A quick panel · Super+C calendar · Super+D do-not-disturb
  OuClip shortcuts    :  Super+V (paste menu) · Super+Shift+V (history) · Ctrl+Alt+V (quick paste)
MSG