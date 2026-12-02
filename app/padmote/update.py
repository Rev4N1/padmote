"""Self-update from GitHub Releases, through padmote-update.timer.

A release has padmote-<version>.tar.gz and SHA256SUMS. The new version is
unpacked next to the running one in /opt/padmote/releases/, `current` is
switched to it, and padmote restarted. If it doesn't stay up, `current` goes
back to the previous version. Debian, the kernel and BlueZ update through
unattended-upgrades instead.

It also looks up Fakemote's latest release, so the web page can tell you
when the Wii side has a new version: that one is installed on the Wii by
hand, because the Pi can't write to the Wii.

The Pi only runs while the Wii is on, so the timer fires every 30 minutes and
this does nothing while someone is playing (installing restarts padmote and
drops the controllers for a moment) and checks GitHub at most once a day. It
only installs on its own if automatic updates are on (the page asks the first
time it's opened; off until then); otherwise the page shows the new version.
The page's "Update now" (an UPDATE_NOW file) skips those three rules, but like
every install it waits until no game is running (see wait_for_no_game).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

from . import __version__
from .store import Store

log = logging.getLogger(__name__)

REPO = os.environ.get("PADMOTE_REPO", "Rev4N1/padmote")
FAKEMOTE_REPO = "xerpi/fakemote"
APP_ROOT = Path(os.environ.get("PADMOTE_ROOT", "/opt/padmote"))
STATE = Path(os.environ.get("PADMOTE_STATE", "/var/lib/padmote"))
UA = {"User-Agent": "padmote-updater", "Accept": "application/vnd.github+json"}
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
STATUS_URL = "http://127.0.0.1/api/status"  # the running padmote
CHECK_EVERY = 20 * 3600  # seconds between GitHub checks
UPDATE_NOW = "update-now"  # file in STATE: the page asked for an update
GAME_WAIT = 3 * 3600  # an asked-for update waits this long for the game to end


class UpdateError(RuntimeError):
    pass


def parse_version(v: str) -> tuple[int, int, int] | None:
    m = _VERSION.match(v.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


def _get(url: str, limit: int = 20 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise UpdateError(f"{url} is too big")
    return data


def latest_release(repo: str) -> dict:
    return json.loads(_get(f"https://api.github.com/repos/{repo}/releases/latest"))


def verify(data: bytes, name: str, sums: str) -> None:
    want = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            want = parts[0].lower()
    if want is None:
        raise UpdateError(f"{name} is not in SHA256SUMS")
    if hashlib.sha256(data).hexdigest() != want:
        raise UpdateError(f"{name}: checksum mismatch")


def safe_extract(data: bytes, dest: Path) -> None:
    """Unpack a release tarball, refusing anything outside dest or odd file types."""
    dest = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = tar.getmembers()
        for m in members:
            target = (dest / m.name).resolve()
            if not (target == dest or str(target).startswith(str(dest) + os.sep)):
                raise UpdateError(f"unsafe path in release: {m.name}")
            if not (m.isfile() or m.isdir()):
                raise UpdateError(f"unexpected file type in release: {m.name}")
        dest.mkdir(parents=True, exist_ok=True)
        extra = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        for m in members:
            tar.extract(m, dest, set_attrs=False, **extra)


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", *args], check=False).returncode


def install(version: str, tarball: bytes) -> None:
    releases = APP_ROOT / "releases"
    staging = releases / f"{version}.new"
    final = releases / version
    if staging.exists():
        subprocess.run(["rm", "-rf", str(staging)], check=True)
    safe_extract(tarball, staging)
    if not (staging / "app" / "padmote" / "__init__.py").is_file():
        raise UpdateError("release has no app/padmote")
    if final.exists():
        subprocess.run(["rm", "-rf", str(final)], check=True)
    staging.rename(final)

    current = APP_ROOT / "current"
    previous = current.resolve() if current.exists() else None
    _switch(current, final)
    for unit in ("padmote.service", "padmote-update.service", "padmote-update.timer"):
        src = final / "systemd" / unit
        if src.is_file():
            Path("/etc/systemd/system", unit).write_bytes(src.read_bytes())
    _systemctl("daemon-reload")
    _systemctl("restart", "padmote.service")
    time.sleep(15)
    if _systemctl("is-active", "--quiet", "padmote.service") != 0:
        log.error("padmote %s didn't stay up - rolling back", version)
        if previous is not None:
            _switch(current, previous)
            _systemctl("restart", "padmote.service")
        raise UpdateError(f"{version} failed to start; kept {previous.name if previous else 'nothing'}")
    # Keep the newest three releases.
    old = sorted(
        (p for p in releases.iterdir() if p.is_dir() and not p.name.endswith(".new")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[3:]
    for p in old:
        if p != final.resolve():
            subprocess.run(["rm", "-rf", str(p)], check=False)


def _switch(link: Path, target: Path) -> None:
    tmp = link.with_name(link.name + ".new")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(target)
    os.replace(tmp, link)


def check(record: bool = True) -> dict:
    """Latest versions of padmote and Fakemote, saved for the web page."""
    result = {"checked_at": int(time.time()), "current": __version__}
    try:
        rel = latest_release(REPO)
        result["latest"] = rel.get("tag_name", "").lstrip("v")
        result["update_available"] = newer(result["latest"], __version__)
    except Exception as e:
        result["error"] = f"padmote: {e}"
    try:
        fm = latest_release(FAKEMOTE_REPO)
        result["fakemote_latest"] = fm.get("tag_name", "")
        result["fakemote_url"] = fm.get("html_url", "")
    except Exception as e:
        result.setdefault("error", f"fakemote: {e}")
    if record:
        STATE.mkdir(parents=True, exist_ok=True)
        (STATE / "update.json").write_text(json.dumps(result, indent=2))
    return result


def playing(status_url: str = STATUS_URL) -> bool:
    """Someone is playing: a controller is connected or the Wii reads the Pi.
    If padmote doesn't answer, nobody is."""
    try:
        with urllib.request.urlopen(status_url, timeout=5) as r:
            st = json.loads(r.read())
    except (OSError, ValueError):
        return False
    return bool(st.get("controllers")) or any(s.get("wii_reading") for s in st.get("slots", []))


def in_game(status_url: str = STATUS_URL) -> bool:
    """The Wii is reading the Pi: a game is running."""
    try:
        with urllib.request.urlopen(status_url, timeout=5) as r:
            st = json.loads(r.read())
    except (OSError, ValueError):
        return False
    return any(s.get("wii_reading") for s in st.get("slots", []))


def wait_for_no_game(limit: float = GAME_WAIT, every: float = 10) -> bool:
    """Installing restarts padmote, which unplugs the controllers from the
    Wii; Fakemote can freeze the Wii on that mid-game. So even "Update now"
    waits for the game to be quit. False if it never is (within limit)."""
    if not in_game():
        return True
    log.info("a game is running: installing when it's quit")
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        time.sleep(every)
        if not in_game():
            return True
    log.info("still in a game after %d hours: trying again later", limit // 3600)
    return False


def due(now: float | None = None) -> bool:
    """A day since the last successful GitHub check (update.json). A failed
    one (no internet: on the hotspot, router down) doesn't count, so the next
    timer run tries again instead of waiting a day."""
    try:
        last = json.loads((STATE / "update.json").read_text())
    except (OSError, ValueError):
        return True
    if not isinstance(last, dict) or "latest" not in last:
        return True
    return (time.time() if now is None else now) - last.get("checked_at", 0) >= CHECK_EVERY


def auto_update_on() -> bool:
    return Store(STATE).settings()["auto_update"] is True


def run() -> int:
    flag = STATE / UPDATE_NOW
    asked = flag.exists()
    if asked:
        flag.unlink(missing_ok=True)
    elif not due():
        return 0
    elif playing():
        log.info("someone is playing: checking for updates later")
        return 0
    status = check()
    if "latest" not in status:
        log.error("can't reach GitHub: %s", status.get("error"))
        return 1
    if not status.get("update_available"):
        log.info("padmote %s is up to date", __version__)
        return 0
    version = status["latest"]
    if not asked and not auto_update_on():
        log.info("padmote %s is available; automatic updates are off", version)
        return 0
    rel = latest_release(REPO)
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    name = f"padmote-{version}.tar.gz"
    if name not in assets or "SHA256SUMS" not in assets:
        log.error("release %s is missing %s or SHA256SUMS", version, name)
        return 1
    tarball = _get(assets[name])
    verify(tarball, name, _get(assets["SHA256SUMS"]).decode())
    if not wait_for_no_game():
        if asked:
            flag.touch()  # still asked for: the next timer run tries again
        return 0
    install(version, tarball)
    log.info("updated padmote %s -> %s", __version__, version)
    return 0
