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
MAX_PADS = 2  # players; two are what has been tested on a Wii
MODES = ("gamecube", "wii")
START_MODES = ("gamecube", "wii", "last")  # the mode each time the Pi starts (the Wii turns on)
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
PADS_CHOICES = ("auto", 1, 2)
# auto_update: None until the page has asked (installing updates is off until then)
DEFAULT_SETTINGS = {
    "pads": "auto",
    "mode": "gamecube",
    "start_mode": "gamecube",
    "auto_pads": 1,
    "auto_update": None,
}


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
        for gone in ("aim_above", "aim_nudge"):  # from 0.2.0 test builds
            s.pop(gone, None)
        pads = s.get("pads")
        if isinstance(pads, int) and not isinstance(pads, bool) and pads > MAX_PADS:
            s["pads"] = MAX_PADS  # from a version that allowed up to 4
        elif pads not in PADS_CHOICES or isinstance(pads, bool):
            s["pads"] = DEFAULT_SETTINGS["pads"]
        if s.get("auto_pads") not in range(1, MAX_PADS + 1) or isinstance(s.get("auto_pads"), bool):
            s["auto_pads"] = DEFAULT_SETTINGS["auto_pads"]
        if s.get("mode") not in MODES:
            s["mode"] = DEFAULT_SETTINGS["mode"]
        if s.get("start_mode") not in START_MODES:
            s["start_mode"] = DEFAULT_SETTINGS["start_mode"]
        if s.get("auto_update") is not None and not isinstance(s.get("auto_update"), bool):
            s["auto_update"] = DEFAULT_SETTINGS["auto_update"]
        return s

    def mode_for_this_start(self, boot_id: str | None = None) -> str:
        """The mode to run in. The first time after the Pi starts, start_mode
        (GameCube unless the page says otherwise); after that, the mode last
        switched to, so a switch survives padmote restarting (updates, the
        switch itself) until the Wii is turned off."""
        if boot_id is None:
            try:
                boot_id = BOOT_ID.read_text().strip()
            except OSError:
                boot_id = ""
        s = self.settings()
        if s.get("boot_id") == boot_id or s["start_mode"] == "last":
            if s.get("boot_id") != boot_id:
                self.save_settings(boot_id=boot_id)
            return s["mode"]
        self.save_settings(mode=s["start_mode"], boot_id=boot_id)
        return s["start_mode"]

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
