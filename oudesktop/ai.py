"""AI harness manifest for OU Desktop.

The manifest (`data/ai-harnesses.toml`) lists coding agents and desktop AI
apps with the commands needed to install, authenticate, update or remove
them.  Nothing is bundled: `bin/ou-ai` runs the vendor installer on demand,
inside a terminal, as the user.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib

from . import util

CONFIG_DIR = os.path.join(
    os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "ou-ai"
)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")


def manifest_path() -> str:
    candidates = [
        os.path.join(
            os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
            "ou-ai",
            "ai-harnesses.toml",
        ),
        os.path.join(util.ROOT_DIR, "data", "ai-harnesses.toml"),
        "/usr/local/share/ou-desktop/data/ai-harnesses.toml",
        "/usr/share/ou-desktop/data/ai-harnesses.toml",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


def load_manifest() -> dict:
    path = manifest_path()
    if not path:
        return {}
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def harnesses() -> list[dict]:
    out = []
    for hid, item in load_manifest().items():
        entry = dict(item)
        entry["id"] = hid
        entry.setdefault("name", hid)
        entry.setdefault("command", hid)
        out.append(entry)
    out.sort(key=lambda e: e["name"].lower())
    return out


def get(name: str) -> dict | None:
    for entry in harnesses():
        if entry["id"] == name or entry.get("name", "").lower() == name.lower():
            return entry
    return None


def find_command(command: str) -> str:
    """Locate an executable, including the usual per-user bin dirs.

    The GUI session's PATH is shorter than a login shell's, so agents
    installed into ~/.local/bin or a vendor dir must still be found.
    """
    if os.path.isabs(command):
        return command if os.access(command, os.X_OK) else ""
    found = shutil.which(command)
    if found:
        return found
    import glob
    home = os.path.expanduser("~")
    for rel in (".local/bin", ".opencode/bin", ".hermes/bin", ".bun/bin",
                ".npm-global/bin", ".cargo/bin", ".cache/bin", ".volta/bin",
                ".asdf/shims", ".local/share/pnpm"):
        candidate = os.path.join(home, rel, command)
        if os.access(candidate, os.X_OK):
            return candidate
    # version-managed runtimes (nvm, fnm, …) are not in the GUI's PATH
    for pattern in (".nvm/versions/node/*/bin",
                    ".local/share/fnm/node-versions/*/installation/bin"):
        for directory in sorted(glob.glob(os.path.join(home, pattern)), reverse=True):
            candidate = os.path.join(directory, command)
            if os.access(candidate, os.X_OK):
                return candidate
    for absolute in ("/usr/local/bin", "/usr/bin", "/bin"):
        candidate = os.path.join(absolute, command)
        if os.access(candidate, os.X_OK):
            return candidate
    return ""


def installed(entry: dict) -> bool:
    return bool(find_command(entry.get("command") or entry["id"]))


def version(entry: dict) -> str:
    check = entry.get("check")
    if not check:
        return ""
    try:
        out = subprocess.run(check, shell=True, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (out.stdout or out.stderr).strip().splitlines()
    return text[0][:60] if text else ""


def launch_command(entry: dict) -> str:
    """The command used by "Open" (defaults to the executable)."""
    return entry.get("launch") or entry.get("command") or entry["id"]


def command_for(entry: dict, action: str) -> str:
    if action == "update":
        return entry.get("update") or entry.get("install", "")
    if action == "remove":
        return entry.get("uninstall", "")
    return entry.get(action, "")


def run(entry: dict, action: str) -> int:
    command = command_for(entry, action)
    if not command:
        print(f"{entry['name']}: no {action} command is known for this harness.")
        return 2
    print(f"$ {command}", flush=True)
    try:
        return subprocess.call(command, shell=True)
    except OSError as exc:
        print(f"error: {exc}")
        return 1


def default_agent() -> str:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            return json.load(fh).get("default", "")
    except (OSError, ValueError):
        return ""


def set_default(name: str) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
        json.dump({"default": name}, fh, indent=2)
