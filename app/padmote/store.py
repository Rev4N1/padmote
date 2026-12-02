"""Settings and remap profiles, as small JSON files written atomically.

The Pi loses power whenever the Wii turns off, so every write goes to a
temporary file first and replaces the old one in one step.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .mapping import Profile

DEFAULT_DIR = Path(os.environ.get("PADMOTE_STATE", "/var/lib/padmote"))
DEFAULT_SETTINGS = {"pads": 1, "aim_above": False, "aim_nudge": 0.0}


def _read(path: Path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Store:
    def __init__(self, root: Path = DEFAULT_DIR):
        self.root = Path(root)

    @property
    def settings_path(self) -> Path:
        return self.root / "settings.json"

    @property
    def profiles_path(self) -> Path:
        return self.root / "profiles.json"

    def settings(self) -> dict:
        s = dict(DEFAULT_SETTINGS)
        s.update(_read(self.settings_path, {}))
        pads = s.get("pads")
        if not isinstance(pads, int) or not 1 <= pads <= 4:
            s["pads"] = DEFAULT_SETTINGS["pads"]
        if not isinstance(s.get("aim_above"), bool):
            s["aim_above"] = DEFAULT_SETTINGS["aim_above"]
        nudge = s.get("aim_nudge")
        if not isinstance(nudge, (int, float)) or isinstance(nudge, bool) or not -0.5 <= nudge <= 0.5:
            s["aim_nudge"] = DEFAULT_SETTINGS["aim_nudge"]
        return s

    def save_settings(self, **changes) -> dict:
        s = self.settings()
        s.update(changes)
        _write(self.settings_path, s)
        return s

    def profile(self, model: str) -> Profile | None:
        data = _read(self.profiles_path, {}).get(model)
        return Profile.from_json(data) if isinstance(data, dict) else None

    def save_profile(self, model: str, profile: Profile) -> None:
        all_ = _read(self.profiles_path, {})
        all_[model] = profile.to_json()
        _write(self.profiles_path, all_)

    def delete_profile(self, model: str) -> None:
        all_ = _read(self.profiles_path, {})
        if all_.pop(model, None) is not None:
            _write(self.profiles_path, all_)
