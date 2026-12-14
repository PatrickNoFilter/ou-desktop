# OU Desktop

A lightweight desktop environment for **OU Linux**, built with Python + GTK3 for X11.
It takes its look from the OU Utopia / Canopy City / Canopy City Blue themes and replaces
`xfce4-panel`, `xfdesktop` and the notification daemon with its own shell.

| ![day](docs/screenshots/desktop-day.jpg) | ![night](docs/screenshots/night-mode.jpg) |
|---|---|
| OU Utopia (day) | Canopy City Blue (night) |
| ![qs](docs/screenshots/quick-panel.jpg) | ![launcher](docs/screenshots/launcher.jpg) |

## What you get

| Piece | What it does |
|---|---|
| **Panel** | OU menu button, workspace switcher (numbered pills with window dots; click/scroll to switch, right-click to rename or add/remove workspaces), window list (libwnck), system tray, network/Bluetooth/sound/battery icons, clock with unread badge. Top or bottom, reserves screen space. |
| **Quick Panel** (Android-style) | One panel for **Wi-Fi, Ethernet (LAN), Bluetooth, Sound, SSH, Tailscale**, Night mode, Do-not-disturb, Airplane, Screenshot, Lock; brightness + volume sliders; each network/Bluetooth/sound tile opens a detail page (connect to networks with password prompt, pair devices, pick output device); calendar; notification history. |
| **OU Update Manager in the tray** | A real StatusNotifier tray host, so `ou-update-manager --tray` appears in the panel (with its full menu), and the Quick Panel shows a native **Updates card** (count, risk level, *Open / Check now / Install safe*) fed by that same tray item, so no extra apt checks. Any other AppIndicator app (nm-applet, blueman…) works too. |
| **OuClip clipboard manager** | `ouclip` — a dedicated clipboard history manager integrated into the tray. Stores text, HTML, images, and files. Press `Super+V` for the paste menu, `Super+Shift+V` for full history, `Ctrl+Alt+V` for quick paste. Search, pin, tag, and organize clipboard items. Theme-sync with OU Desktop. |
| **Notifications** | A complete `org.freedesktop.Notifications` server: heads-up toasts, actions, urgency, markup, replace-by-id, history in the Quick Panel, DND. |
| **Dock** | Pinned + running apps, indicators, right-click menus, pin/unpin, *always / intellihide / autohide*, bottom/left/right. |
| **Window layout** | Tiles the windows of the workspace into 2–4 columns, 2–3 rows or a 2×2–4×2 grid, with a gap and the original positions kept for *Restore*. Each workspace keeps its own default layout (set from the workspace pill's right-click menu or OU Settings), used by *Automatic*. Menu on the OU button and on the desktop, or `Super+Alt+2/3/4`, `Super+Alt+1` automatic, `Super+Alt+0` restore.  `4` is a 2×2 quad when windows fit, otherwise 4 columns, then 2 columns. |
| **Desktop** | Wallpaper (zoom/fit/stretch/centre/tile) that follows the active theme, Home / File System / Trash / `~/Desktop` icons, right-click menu. |
| **Launcher** | Full-screen app drawer: search, categories, most-used first. `Super+Space`. |
| **OU Settings** | `ou-settings`: Appearance (day/night/schedule themes, accent, radius, font, icons), Wallpaper, Panel, Dock, Desktop icons, Quick Settings tile order, Notifications, Windows, Account (user info, password, automatic login), Startup, and a health page. Changes apply **live**. |
| **Session** | `ou-session` starts `xfsettingsd`, `xfwm4`, polkit agent, the shell and XDG autostart; restarts crashed components; adds **OU Desktop** to the login screen. |

Window borders still come from your `xfwm4` theme, so the three themes you made look exactly as designed.

## Try it without leaving XFCE

```bash
sudo apt install xserver-xephyr
./scripts/try-nested.sh --demo      # opens OU Desktop in a window with fake Wi-Fi/BT/battery data
```
The nested mode never touches your real XFCE, GTK, xfconf or systemd settings.

## Install

```bash
sudo ./install.sh --deps            # Debian/Ubuntu: installs dependencies, themes, session entry, OuClip
# or without root:  ./install.sh --user
# without OuClip: sudo ./install.sh --deps --no-ouclip
```
Log out and choose **OU Desktop** on the login screen. Your XFCE session is not modified; pick it again whenever you like.
`sudo ./uninstall.sh [--themes] [--no-ouclip]` removes it (settings in `~/.config/ou-desktop` are kept).

Dependencies: `python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 xfwm4 xfce4-settings x11-utils`
and, for the tiles, `network-manager bluez pulseaudio-utils (or pipewire-pulse) rfkill brightnessctl`.
OuClip build: Rust 1.89+ (`rustup`), `build-essential pkg-config libx11-dev libgl1-mesa-dev`.
`ou-settings` → *About & Health* shows what is missing; each tile degrades to "Unavailable" instead of failing.

## Automatic login

`ou-settings` → **Account** → *Log in automatically* skips the LightDM login screen for
your user. It writes `/etc/lightdm/lightdm.conf.d/99-ou-autologin.conf` through a
PolicyKit prompt (the `ou-autologin` helper) and can be turned off from the same switch.
The lock screen still asks for your password, and uninstalling OU Desktop removes the
override. It only applies to the user who authenticated to PolicyKit.

## Shortcuts (registered on first login, only if the key is free)

`Super+Space` / `Alt+F1` launcher · `Super+A` Quick Panel · `Super+C` calendar · `Super+N` notifications ·
`Super+D` do-not-disturb · `Super+L` lock · `Super+,` settings · `Ctrl+Print` popup-safe screenshot to ~/Pictures (right-click the Screenshot tile for the same, panel included).
`Super+Alt+1` automatic · `Super+Alt+2/3/4` columns · `Super+Alt+0` restore
**OuClip:** `Super+V` paste menu · `Super+Shift+V` clipboard history · `Ctrl+Alt+V` quick paste
From a script: `ou-shell --toggle launcher|quick|calendar|wifi|bluetooth|sound|dnd|lock`, `ou-shell --logout`.
From a script: `ou-tile auto|2|3|4|rows-2|rows-3|grid-2x2|grid-3x2|grid-4x2|restore`, `ou-tile status` prints the layout of the workspace as JSON.  `4` means a 2×2 quad when windows fit, otherwise 4 columns, then 2 columns.

## Customising

Everything lives in `~/.config/ou-desktop/config.json` (edit by hand or via OU Settings; the shell reloads on save).
To add a theme, drop a GTK theme in `~/.themes`; OU Desktop derives a palette from its `@define-color` lines
(see `oudesktop/theme.py` → `PALETTES` for hand-tuned ones).

## Layout

```
oudesktop/            config.py theme.py icons.py services.py notifyd.py sni.py autologin.py tiling.py
  backends/           network bluetooth audio power (nmcli / bluetoothctl / pactl / sysfs) + demo data
  shell/              app panel dock desktop launcher quickpanel toasts
  settings/           OU Settings app
bin/                  ou-session ou-shell ou-settings ou-autologin
themes/ wallpapers/   your three themes, installed by install.sh
vendor/               ou-update-manager (installed only if missing), ou-clip (clipboard manager, built from source)
tests/                python3 -m unittest discover -s tests
```

## Known limits (v0.1)

- **X11 only.** No Wayland.
- Depends on `xfwm4` (window management) and, for live theme changes in running apps, `xfsettingsd`.
- Panel/dock/desktop are drawn on the **primary monitor** only.
- No built-in lock screen or login-screen wallpaper switching (uses `light-locker`/`xflock4`/`loginctl`).
- Automatic login is implemented for **LightDM** only. It does not unlock a keyring or an encrypted home directory,
  so those can still ask for a password after the desktop appears.
- The accent colour recolours the shell only; GTK apps keep the theme's own colours.
- Wi-Fi/Bluetooth/audio were exercised in demo mode, and the `nmcli`/`bluetoothctl`/`pactl` parsers are unit-tested
  against sample output, but have **not** yet been run on a machine with real radios. Please report what breaks.

## Credits & licence

Code: MIT (see `LICENSE`). Themes, wallpapers, logo and `ou-update-manager` keep the licences of their own repositories.
