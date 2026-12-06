"""The user account behind Settings -> Account.

System state is the source of truth: this module reads ``/etc/passwd``,
``/etc/shadow``, the AccountsService files and ``/var/log/wtmp`` directly, and
changes go through ``bin/ou-account`` (normally via pkexec), never through the
settings process itself.

The helper takes no user name argument.  It edits the account of whoever
authenticated to PolicyKit (``PKEXEC_UID``/``SUDO_UID``), so a compromised
settings process cannot aim it at another account.  Every write is validated
and every replaced file keeps a ``.ou-account.bak`` copy for a day.
"""

from __future__ import annotations

import grp
import os
import pwd
import re
import shutil
import struct
import subprocess
import tempfile
import time

GECOS_MAX = 128
IMAGE_MAX_BYTES = 16 * 1024 * 1024
IMAGE_MAX_SIDE = 4096                # px; also the limit checked in _png_ok()
LAST_N = 10

# AccountsService keeps its per-user state here; the greeter and the GNOME stack
# read it for the displayed name and for the face.
ACCOUNTS_DIR = "/var/lib/AccountsService/users"
ACCOUNTS_ICONS = "/var/lib/AccountsService/icons"
_FACE_NAMES = (".face", ".face.png", ".face.icon", ".face.jpg")

_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}$")
_FORBIDDEN = set("\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f"
                 "\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f\x7f"
                 "{};\"'`$\\|&<>*?\n\r")


class AccountError(RuntimeError):
    """A read or a change could not be carried out."""


# --- who ---------------------------------------------------------------------------------------
def current_user() -> str:
    """The account the caller wants to act on.

    pkexec exposes the original uid in PKEXEC_UID; plain sudo uses SUDO_UID.
    """
    for key in ("PKEXEC_UID", "SUDO_UID"):
        uid = os.environ.get(key, "")
        if uid.isdigit():
            try:
                return pwd.getpwuid(int(uid)).pw_name
            except KeyError:
                pass
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return os.environ.get("USER", "")


def check_user(user: str) -> str:
    if not _USER_RE.match(user or ""):
        raise AccountError(f"Invalid user name: {user!r}")
    try:
        pwd.getpwnam(user)
    except KeyError as exc:
        raise AccountError(f"Unknown user: {user}") from exc
    return user


def _home(user: str) -> str:
    """The user's home, only when there is one to write into."""
    try:
        pw = pwd.getpwnam(user)
    except KeyError as exc:
        raise AccountError(f"Unknown user: {user}") from exc
    home = pw.pw_dir
    if home in ("", "/") or not os.path.isdir(home):
        return ""
    return home


# --- small safe file replacement ---------------------------------------------------------------
def _atomic_write(path: str, text: str, mode: int, uid: int, gid: int) -> None:
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ou-account-", dir=folder, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        try:
            os.chown(tmp, uid, gid)
        except PermissionError:            # not root: only our own files can change hands
            if uid not in (0, os.geteuid()) or gid not in (0, os.getegid()):
                raise AccountError(f"Cannot set the owner of {path} to {uid}:{gid}.")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _backup(path: str) -> None:
    """Keep one copy a day of any file about to be replaced."""
    if not os.path.isfile(path):
        return
    backup = path + ".ou-account.bak"
    try:
        if not os.path.exists(backup) or time.time() - os.path.getmtime(backup) > 86400:
            shutil.copy2(path, backup)
    except OSError:
        pass


# --- reading -----------------------------------------------------------------------------------
def _shadow_field(user: str, index: int) -> str:
    try:
        with open("/etc/shadow", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split(":")
                if parts and parts[0] == user and len(parts) > index:
                    return parts[index]
    except OSError:
        pass
    return ""


def _age(user: str) -> dict:
    """Password age from /etc/shadow: days since the change, valid for, warn at."""
    last, minimum, maximum, warn = (_shadow_field(user, i) for i in (2, 3, 4, 5))

    def days(value: str) -> int | None:
        return int(value) if value.isdigit() else None

    last_days, max_days = days(last), days(maximum)
    out = {"changed_days": last_days, "expires_days": max_days, "warn_days": days(warn),
           "minimum_days": days(minimum), "changed_on": None, "expires_on": None}
    if last_days is not None:
        out["changed_on"] = time.strftime("%d %b %Y", time.localtime(last_days * 86400))
    if max_days is not None:                      # 99999 means "never" in shadow(5)
        stamp = last_days if last_days is not None else 0
        out["expires_on"] = time.strftime("%d %b %Y", time.localtime((stamp + max_days) * 86400))
    return out


# struct utmpx on glibc/x86_64 is 384 bytes: type h, 4 pad, pid i, 32-byte id, user 32,
# line 32, host 256, exit h + e_exit h, session i, tv_sec i, tv_usec i, 16 address,
# 20 pad.  Field reads are sliced from the record rather than unpacked whole, so a
# layout that differs only in padding still decodes; an implausible timestamp is
# what marks a record as noise from a different layout.
_UTMP_RECORD = 384
_HDR = slice(0, 2)          # ut_type
_USER = slice(12, 44)       # ut_user, 32 bytes
_LINE = slice(44, 76)       # ut_line, 32 bytes
_HOST = slice(76, 332)      # ut_host, 256 bytes


def _text(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", "replace")


def _epoch(record: bytes) -> int | None:
    """tv_sec of the record, trying the two byte alignments this platform uses."""
    for slice_ in (slice(368, 372), slice(364, 368), slice(376, 380), slice(372, 376)):
        value = int.from_bytes(record[slice_], "little", signed=True)
        if 1_100_000_000 < value < 4_000_000_000:
            return value
    return None


def last_logins(user: str, limit: int = LAST_N, path: str = "/var/log/wtmp") -> list[dict]:
    """Recent session starts from the login log, newest first; best effort."""
    entries = []
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return entries
    if len(data) < _UTMP_RECORD:
        return entries
    for offset in range(len(data) - _UTMP_RECORD, -1, -_UTMP_RECORD):
        record = data[offset:offset + _UTMP_RECORD]
        if record[_HDR] != b"\x07\x00":                   # USER_PROCESS
            continue
        if _text(record[_USER]) != user:
            continue
        epoch = _epoch(record)
        if epoch is None:
            continue
        entries.append({"time": time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch)),
                        "line": _text(record[_LINE]) or "tty",
                        "host": _text(record[_HOST]) or "local"})
        if len(entries) >= limit:
            break
    return entries


def image_format(path: str) -> str:
    """Sniff the image type from its first bytes, or "" for anything else."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
    except OSError:
        return ""
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"GIF8"):
        return "gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"BM"):
        return "bmp"
    return ""


def faces(user: str | None = None) -> dict:
    """Where a face may live: hidden files in home and the system copies."""
    user = user or current_user()
    home = _home(user)
    system = os.path.join(ACCOUNTS_ICONS, user)
    found = {"home": "", "system": system, "current": ""}
    if home:
        for name in _FACE_NAMES:
            path = os.path.join(home, name)
            if os.path.isfile(path):
                found["home"] = path
                break
    if os.path.isfile(system):
        found["current"] = found["home"] or system
    else:
        found["current"] = found["home"]
    return found


def info(user: str | None = None) -> dict:
    """Everything the Account page shows; never raises for a normal account."""
    out = {"user": user or current_user(), "name": "", "admin": False, "uid": None,
           "home": "", "shell": "", "gecos": "", "hostname": os.uname().nodename,
           "pw": "unreadable", "shadow": False, "age": {}, "faces": {}, "face_format": "",
           "last": [], "keyring": "absent", "readable": False}
    try:
        pw = pwd.getpwnam(out["user"])
    except KeyError:
        return out
    out.update(uid=pw.pw_uid, home=pw.pw_dir, shell=pw.pw_shell, gecos=pw.pw_gecos,
               name=(pw.pw_gecos.split(",")[0].strip() or pw.pw_name))
    groups = set()
    for gid in os.getgrouplist(out["user"], pw.pw_gid):
        try:
            groups.add(grp.getgrgid(gid).gr_name)
        except KeyError:
            pass
    out["admin"] = bool(groups & {"sudo", "admin", "wheel"})
    shade = _shadow_field(pw.pw_name, 1)
    out["shadow"] = os.path.isfile("/etc/shadow") and bool(shade)
    if shade in ("", None):
        out["pw"] = "unreadable"
    elif shade in ("!", "*", "!!"):
        out["pw"] = "locked"
    elif shade.startswith("!"):
        out["pw"] = "locked (disabled)"
    else:
        out["pw"] = "set"
    if os.access("/etc/shadow", os.R_OK):
        out["age"] = _age(pw.pw_name)
    out["faces"] = faces(pw.pw_name)
    out["face_format"] = image_format(out["faces"]["current"]) if out["faces"]["current"] else ""
    out["last"] = last_logins(pw.pw_name)
    out["keyring"] = "present" if (shutil.which("gnome-keyring-daemon")
                                   or shutil.which("kwalletd5")) else "absent"
    out["readable"] = True
    return out