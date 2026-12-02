"""Wi-Fi without a computer: home network if there is one, padmote's own
hotspot if not, and a way to switch from the phone.

The Pi needs Wi-Fi only for the web page and for updates; playing doesn't.
On a card flashed without Wi-Fi settings (or away from home), the Pi opens
its own network "padmote" a minute after starting, so a phone can always
reach the page at http://10.42.0.1. From there you can join it to your home
Wi-Fi, which it then uses from the next start on.

setup.sh creates the hotspot connection; this module uses nmcli
(NetworkManager, the default on Raspberry Pi OS).
"""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

HOTSPOT = "padmote-hotspot"
HOTSPOT_SSID = "padmote"
HOTSPOT_PASSWORD = "padmote123"
HOTSPOT_ADDRESS = "10.42.0.1"
IFACE = "wlan0"
FALLBACK_DELAY = 60  # seconds after start to wait for a home network
RETRY_HOME = 180  # on the hotspot with nobody connected: try home this often
HOME_WAIT = 30  # seconds to wait for a home network on each try


async def _run(*args: str, timeout: float = 40) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
    except FileNotFoundError:
        return 127, f"{args[0]} not found"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "timed out"
    return proc.returncode, out.decode(errors="replace").strip()


def _field(text: str, name: str) -> str:
    for line in text.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip()
    return ""


async def status() -> dict:
    rc, out = await _run("nmcli", "-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION", "device", "show", IFACE)
    if rc != 0:
        return {"mode": "unknown", "network": "", "error": out}
    connected = _field(out, "GENERAL.STATE").startswith("100")
    network = _field(out, "GENERAL.CONNECTION")
    if connected and network == HOTSPOT:
        return {"mode": "hotspot", "network": HOTSPOT_SSID, "address": HOTSPOT_ADDRESS}
    if connected:
        return {"mode": "home", "network": network}
    return {"mode": "off", "network": ""}


async def networks() -> list[dict]:
    """Networks in range, strongest first (best effort: a hotspot can't always scan)."""
    rc, out = await _run("nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto")
    seen, result = set(), []
    if rc != 0:
        return result
    for line in out.splitlines():
        parts = line.replace("\\:", "\x00").split(":")
        if len(parts) < 3:
            continue
        ssid = parts[0].replace("\x00", ":")
        if not ssid or ssid in seen or ssid == HOTSPOT_SSID:
            continue
        seen.add(ssid)
        result.append({"ssid": ssid, "signal": int(parts[1] or 0), "secure": parts[2] not in ("", "--")})
    return sorted(result, key=lambda n: -n["signal"])


async def start_hotspot() -> bool:
    await _run("rfkill", "unblock", "wifi")
    rc, out = await _run("nmcli", "connection", "up", HOTSPOT)
    if rc != 0:
        log.warning("hotspot didn't start: %s", out)
    return rc == 0


async def _hotspot_in_use() -> bool:
    """A phone (or anything) is connected to the hotspot right now."""
    rc, out = await _run("iw", "dev", IFACE, "station", "dump", timeout=10)
    if rc != 0:
        return True  # can't tell (no iw?): leave the hotspot alone rather than drop a phone
    return "Station" in out


async def _try_home() -> bool:
    """Close the hotspot and give NetworkManager time to rejoin a saved home
    network. Back to the hotspot if none answers."""
    await _run("nmcli", "connection", "down", HOTSPOT)
    for _ in range(HOME_WAIT // 5):
        await asyncio.sleep(5)
        if (await status())["mode"] == "home":
            log.info("back on the home Wi-Fi")
            return True
    log.info("no home Wi-Fi yet: hotspot again")
    await start_hotspot()
    return False


async def fallback() -> None:
    """Give the home network a minute, then open the hotspot; while on the
    hotspot with nobody connected, keep trying home every few minutes, so a
    router that was slow to start (or a short outage) doesn't leave the Pi
    off the home network until the next restart."""
    await asyncio.sleep(FALLBACK_DELAY)
    while True:
        await fallback_step()
        await asyncio.sleep(RETRY_HOME)


async def fallback_step() -> None:
    st = await status()
    if st["mode"] == "off":
        log.info("no Wi-Fi network: opening the %s hotspot", HOTSPOT_SSID)
        await start_hotspot()
    elif st["mode"] == "hotspot" and not await _hotspot_in_use():
        await _try_home()


async def join(ssid: str, password: str) -> tuple[bool, str]:
    """Join a home network (and remember it). Back to the hotspot if it fails."""
    was_hotspot = (await status())["mode"] == "hotspot"
    if was_hotspot:
        await _run("nmcli", "connection", "down", HOTSPOT)
        await asyncio.sleep(2)
    args = ["nmcli", "device", "wifi", "connect", ssid]
    if password:
        args += ["password", password]
    rc, out = await _run(*args, timeout=45)
    if rc == 0:
        log.info("joined Wi-Fi %s", ssid)
        return True, f"Joined {ssid}"
    log.warning("couldn't join %s: %s", ssid, out)
    if was_hotspot:
        await start_hotspot()
    return False, out or "couldn't join"
