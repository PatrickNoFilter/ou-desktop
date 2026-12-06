"""Writes for Settings -> Account.  Run only through ``bin/ou-account`` as root.

Every function here changes the account of ``current_user()`` and nothing else:
there is no user-name argument anywhere.  Inputs are validated, files are
replaced atomically (keeping a ``.ou-account.bak``), and errors are reported as
``AccountError`` so the helper can answer in JSON.
"""

from __future__ import annotations

import os
import pwd
import shutil
import struct
import tempfile

from . import accounts
from .accounts import AccountError


# --- displayed name ----------------------------------------------------------------------------
def set_display_name(name: str) -> dict:
    """Set the GECOS name in /etc/passwd and mirror it into AccountsService."""
    user = accounts.check_user(accounts.current_user())
    if user == "root":
        raise AccountError("Changing the root account's name is not supported.")
    name = (name or "").strip()
    if not 0 < len(name) <= accounts.GECOS_MAX:
        raise AccountError("The name must be between 1 and 128 characters.")
    bad = sorted({ch for ch in name if ch in accounts._FORBIDDEN})
    if bad:
        raise AccountError(f"The name cannot contain {''.join(bad)!r}.")
    try:
        pw = pwd.getpwnam(user)
    except KeyError as exc:
        raise AccountError(f"Unknown user: {user}") from exc

    gecos = name
    if pw.pw_gecos and "," in pw.pw_gecos:
        gecos = name + "," + pw.pw_gecos.split(",", 1)[1]
    try:
        proc = accounts.subprocess.run(["usermod", "-c", gecos, user],
                                       capture_output=True, text=True, timeout=90)
    except (OSError, accounts.subprocess.SubprocessError) as exc:
        raise AccountError(f"usermod failed: {exc}") from exc
    if proc.returncode != 0:
        raise AccountError((proc.stderr or proc.stdout or "usermod failed").strip())

    _write_accounts_service(user, {"Name": name})
    return {"name": name, "gecos": gecos}


# --- password ----------------------------------------------------------------------------------
def password_age(user: str) -> dict:
    return accounts._age(accounts.check_user(user)) if os.access("/etc/shadow", os.R_OK) else {}


def set_password_time(user: str, days: int | None) -> dict:
    """chage -M: how many days a password stays valid (None = never expires)."""
    user = accounts.check_user(user)
    if user == "root":
        raise AccountError("Changing the root password policy is not supported.")
    if days is None:
        days = -1                                        # chage -1 removes the maximum
    if days != -1 and not 0 <= days <= 3650:
        raise AccountError("Choose between 1 and 3650 days, or never.")
    if not shutil.which("chage"):
        raise AccountError("chage is not installed (the “passwd” package provides it).")
    proc = accounts.subprocess.run(["chage", "-M", str(days), user],
                                   capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AccountError((proc.stderr or proc.stdout or "chage failed").strip())
    return password_age(user)


# --- profile picture ---------------------------------------------------------------------------
def set_face(src: str) -> dict:
    """Copy a PNG into the system icon place and the user's home."""
    user = accounts.check_user(accounts.current_user())
    src = os.path.realpath(src or "")
    if not os.path.isfile(src):
        raise AccountError(f"No such file: {src}")
    _png_ok(src)
    try:
        pw = pwd.getpwnam(user)
    except KeyError as exc:
        raise AccountError(f"Unknown user: {user}") from exc

    os.makedirs(accounts.ACCOUNTS_ICONS, exist_ok=True)
    os.chmod(accounts.ACCOUNTS_ICONS, 0o755)        # the greeter runs as its own user
    target = os.path.join(accounts.ACCOUNTS_ICONS, user)
    accounts._backup(target)
    folder = os.path.dirname(target)
    fd, tmp = tempfile.mkstemp(prefix=".ou-face-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as fh, open(src, "rb") as source:
            shutil.copyfileobj(source, fh)
        os.chmod(tmp, 0o644)
        try:
            os.chown(tmp, 0, 0)
        except PermissionError:              # only root can hand the file to root
            pass
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass

    home = accounts._home(user)
    if home:
        for name in accounts._FACE_NAMES:
            path = os.path.join(home, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                accounts._backup(path)
                shutil.copyfile(target, path)
                os.chmod(path, 0o644)
                os.chown(path, pw.pw_uid, pw.pw_gid)
            except OSError:
                pass
    return {"faces": accounts.faces(user)}


def clear_face() -> dict:
    """Remove the system icon; leave the home files alone (they are the user's own)."""
    user = accounts.check_user(accounts.current_user())
    target = os.path.join(accounts.ACCOUNTS_ICONS, user)
    if os.path.isfile(target):
        accounts._backup(target)
        try:
            os.unlink(target)
        except OSError as exc:
            raise AccountError(f"Cannot remove {target}: {exc}") from exc
    home = accounts._home(user)
    if home:
        for name in accounts._FACE_NAMES:
            path = os.path.join(home, name)
            if os.path.isfile(path) and not os.path.islink(path):
                try:
                    accounts._backup(path)
                    os.unlink(path)
                except OSError:
                    pass
    return {"faces": accounts.faces(user)}


# --- AccountsService ---------------------------------------------------------------------------
def _write_accounts_service(user: str, values: dict) -> None:
    """Merge ``values`` into /var/lib/AccountsService/users/<user>."""
    try:
        pwd.getpwnam(user)
    except KeyError as exc:
        raise AccountError(f"Unknown user: {user}") from exc
    path = os.path.join(accounts.ACCOUNTS_DIR, user)
    os.makedirs(accounts.ACCOUNTS_DIR, exist_ok=True)
    lines, seen = [], set()
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = []
    in_users = -1
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_users = index if stripped == "[User]" else -1
            continue
        if in_users >= 0 and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in values:
                lines[index] = f"{key}={values[key]}"
                seen.add(key)
    if not any(line.strip() == "[User]" for line in lines):
        lines = ["[User]"] + lines
    for key, value in values.items():
        if key not in seen:
            insert_at = next((i for i, line in enumerate(lines) if line.strip() == "[User]"), -1) + 1
            lines.insert(insert_at, f"{key}={value}")
    accounts._backup(path)
    accounts._atomic_write(path, "\n".join(lines) + "\n", 0o644, 0, 0)

def _png_ok(path: str) -> None:
    """Structural check of a PNG submitted as a face: header, size, decodable."""
    if accounts.image_format(path) != "png":
        raise AccountError("The profile picture must be a PNG file.")
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise AccountError(f"Cannot read {path}: {exc}") from exc
    if not 0 < size <= accounts.IMAGE_MAX_BYTES:
        raise AccountError("The profile picture must be smaller than "
                           f"{accounts.IMAGE_MAX_BYTES // (1024 * 1024)} MB.")
    try:
        with open(path, "rb") as fh:
            head = fh.read(33)
    except OSError as exc:
        raise AccountError(f"Cannot read {path}: {exc}") from exc
    if len(head) < 24 or head[12:16] != b"IHDR":
        raise AccountError("The file is not a valid PNG image.")
    width, height = struct.unpack(">II", head[16:24])
    if not (0 < width <= accounts.IMAGE_MAX_SIDE and 0 < height <= accounts.IMAGE_MAX_SIDE):
        raise AccountError(f"The image is too large; use at most "
                           f"{accounts.IMAGE_MAX_SIDE}x{accounts.IMAGE_MAX_SIDE} pixels.")
    try:
        proc = accounts.subprocess.run(
            ["python3", "-c",
             "import sys;from gi.repository import GdkPixbuf;"
             "GdkPixbuf.Pixbuf.new_from_file(sys.argv[1]).get_n_channels()", path],
            capture_output=True, text=True, timeout=60)
    except (OSError, accounts.subprocess.SubprocessError):
        return                                  # no decoder available: the header checks stand
    if proc.returncode != 0:
        raise AccountError("The file could not be decoded as an image.")
