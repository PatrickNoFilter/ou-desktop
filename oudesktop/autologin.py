"""Automatic login ("skip the login screen") for OU Desktop.

The system configuration is the source of truth: OU Settings reads it directly and
applies changes through ``bin/ou-autologin`` (normally via pkexec).  Nothing is
cached in ``~/.config/ou-desktop/config.json``.

Only the user who runs the helper can be configured; the helper takes no user
argument, so a compromised settings process cannot point autologin at another
account.  ``autologin-session`` is set to OU Desktop when that session file is
installed.
"""

from __future__ import annotations

import configparser
import glob
import os
import pwd
import re
import shutil
import tempfile

OU_SESSION = "ou-desktop"
MARKER = "Managed by OU Settings"

LIGHTDM_DIR = "/etc/lightdm"
LIGHTDM_MAIN = os.path.join(LIGHTDM_DIR, "lightdm.conf")
LIGHTDM_CONFD = os.path.join(LIGHTDM_DIR, "lightdm.conf.d")
LIGHTDM_SHARE_CONFD = "/usr/share/lightdm/lightdm.conf.d"
LIGHTDM_DROPIN = os.path.join(LIGHTDM_CONFD, "99-ou-autologin.conf")

_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}$")


class AutologinError(RuntimeError):
    """A change could not be made (bad user, unsupported login manager, I/O)."""


def current_user() -> str:
    """The account the caller wants to configure.

    pkexec exposes the original uid in PKEXEC_UID; plain sudo uses SUDO_USER.
    """
    for key, uid in (("PKEXEC_UID", os.environ.get("PKEXEC_UID")),
                     ("SUDO_UID", os.environ.get("SUDO_UID"))):
        if uid and uid.isdigit():
            try:
                return pwd.getpwuid(int(uid)).pw_name
            except KeyError:
                pass
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get("USER", "")


def _running_dm() -> str:
    for path in glob.glob("/proc/[0-9]*/comm"):
        try:
            with open(path, encoding="utf-8") as fh:
                name = fh.read().strip()
        except OSError:
            continue
        if name in ("lightdm", "gdm", "gdm3", "sddm", "lxdm", "xdm"):
            return "gdm" if name == "gdm3" else name
    return ""


def detect() -> str:
    """Return the running/supported display manager name, or "" when unknown."""
    running = _running_dm()
    if running:
        return running
    if os.path.isdir(LIGHTDM_DIR) or shutil.which("lightdm"):
        return "lightdm"
    if os.path.isdir("/etc/gdm3") or os.path.isdir("/etc/gdm"):
        return "gdm"
    if os.path.isfile("/etc/sddm.conf") or os.path.isdir("/etc/sddm.conf.d"):
        return "sddm"
    return ""


def _lightdm_files() -> list[str]:
    files = []
    for folder in (LIGHTDM_SHARE_CONFD, LIGHTDM_CONFD):
        files.extend(sorted(glob.glob(os.path.join(folder, "*.conf"))))
    if os.path.isfile(LIGHTDM_MAIN):
        files.append(LIGHTDM_MAIN)
    return files


def _read(paths: list[str]) -> configparser.RawConfigParser:
    cp = configparser.RawConfigParser(strict=False)
    cp.optionxform = str
    for path in paths:
        try:
            cp.read(path, encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
    return cp


def _seat(cp: configparser.RawConfigParser, key: str) -> str:
    value = ""
    for section in cp.sections():
        if section == "Seat:*" or section.startswith("Seat:"):
            candidate = cp.get(section, key, fallback="").strip()
            if candidate:
                value = candidate
    return value


def session_available() -> bool:
    for folder in ("/usr/share/xsessions", "/usr/local/share/xsessions",
                   "/usr/share/wayland-sessions"):
        if os.path.isfile(os.path.join(folder, OU_SESSION + ".desktop")):
            return True
    return False


def _ours(path: str | None = None) -> bool:
    path = path or LIGHTDM_DROPIN
    try:
        with open(path, encoding="utf-8") as fh:
            return MARKER in fh.read(4096)
    except OSError:
        return False


def status(user: str | None = None) -> dict:
    """Describe the current automatic-login state without changing anything."""
    user = user or current_user()
    dm = detect()
    info = {
        "dm": dm,
        "user": user,
        "supported": dm == "lightdm",
        "enabled": False,
        "managed": False,
        "session": "",
        "path": LIGHTDM_DROPIN,
        "note": "",
        "warning": "",
    }
    if dm != "lightdm":
        info["note"] = "Automatic login is only supported with LightDM."
        return info

    cp = _read(_lightdm_files())
    value = _seat(cp, "autologin-user")
    info["enabled"] = value == user
    info["session"] = _seat(cp, "autologin-session") or _seat(cp, "user-session")
    info["managed"] = os.path.isfile(LIGHTDM_DROPIN) and _ours()
    if info["enabled"] and not info["managed"]:
        info["note"] = "Enabled by a configuration file that OU Settings does not manage."
    return info


def _atomic_write(path: str, text: str) -> None:
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ou-autologin-", dir=folder, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _write_lightdm(user: str) -> None:
    lines = [
        f"# {MARKER} (Settings -> Account). Do not edit by hand.",
        "[Seat:*]",
        f"autologin-user={user}",
        "autologin-user-timeout=0",
    ]
    if session_available():
        lines.append(f"autologin-session={OU_SESSION}")
    _atomic_write(LIGHTDM_DROPIN, "\n".join(lines) + "\n")


def set_enabled(enabled: bool, user: str | None = None) -> dict:
    """Turn automatic login on or off.  Must run as root (use pkexec)."""
    user = user or current_user()
    if not _USER_RE.match(user):
        raise AutologinError(f"Invalid user name: {user!r}")
    if user == "root":
        raise AutologinError("Automatic login as root is not supported.")
    try:
        pwd.getpwnam(user)
    except KeyError as exc:
        raise AutologinError(f"Unknown user: {user}") from exc

    if detect() != "lightdm":
        raise AutologinError("Automatic login is only supported with LightDM.")

    try:
        if enabled:
            if os.path.exists(LIGHTDM_DROPIN) and not _ours():
                raise AutologinError(
                    f"{LIGHTDM_DROPIN} exists but was not created by OU Settings.")
            _write_lightdm(user)
        elif os.path.exists(LIGHTDM_DROPIN):
            if not _ours():
                raise AutologinError(
                    f"{LIGHTDM_DROPIN} exists but was not created by OU Settings; "
                    "remove it manually.")
            os.unlink(LIGHTDM_DROPIN)
    except OSError as exc:
        raise AutologinError(f"Cannot update {LIGHTDM_DROPIN}: {exc}") from exc

    info = status(user)
    if enabled and not info["enabled"]:
        info["warning"] = ("Another configuration file overrides automatic login; "
                          "check /etc/lightdm/lightdm.conf.")
    elif not enabled and info["enabled"]:
        info["warning"] = ("Automatic login is still enabled by another configuration "
                           "file that OU Settings does not manage.")
    return info
