"""Bluetooth: pairing new controllers and forgetting old ones, through
bluetoothctl (part of BlueZ, already on Raspberry Pi OS).

Pairing is "Just Works": no PIN. Put the controller in pairing mode (DS5:
hold Create + PS until the light bar flashes quickly), and the Pi pairs,
trusts and connects the first gamepad it finds. It looks by itself whenever
a player is free, so the web page is optional. Trusted controllers then
reconnect on their own when you press their home button.
"""

from __future__ import annotations

import asyncio
import logging
import re

log = logging.getLogger(__name__)

PAIR_TIMEOUT = 60  # "Pair" on the web page
AUTO_SCAN = 12  # automatic pairing: look this long...
AUTO_PAUSE = 8  # ...then rest this long, so connected controllers keep a quiet radio
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")
_SEEN_DEVICE = re.compile(r"\[(?:NEW|CHG)\] Device ([0-9A-F:]{17})")
_MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


async def _ctl(*args: str, timeout: float = 15) -> str:
    proc = await asyncio.create_subprocess_exec(
        "bluetoothctl", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return ""
    return _ANSI.sub("", out.decode(errors="replace"))


async def is_gamepad(mac: str) -> bool:
    info = await _ctl("info", mac)
    # BlueZ names the icon from the Class of Device: gamepads and joysticks
    # are input-gaming. Some controllers only say so in their name.
    return "Icon: input-gaming" in info or bool(
        re.search(r"Name: .*(Controller|Gamepad|DualSense|Joy-?Con|Xbox|8BitDo)", info, re.I)
    )


async def paired_gamepads() -> list[dict]:
    out = await _ctl("devices", "Paired")
    if "Device" not in out:  # older BlueZ: "paired-devices"
        out = await _ctl("paired-devices")
    result = []
    for line in out.splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.*)", line.strip())
        if m:
            info = await _ctl("info", m.group(1))
            result.append({"mac": m.group(1), "name": m.group(2), "connected": "Connected: yes" in info})
    return result


async def forget(mac: str) -> bool:
    if not _MAC.match(mac):
        raise ValueError("not a Bluetooth address")
    out = await _ctl("remove", mac)
    return "removed" in out.lower() or "not available" in out.lower()


class Pairing:
    """One pairing attempt at a time; the web page polls its status."""

    def __init__(self):
        self.task: asyncio.Task | None = None
        self.status = "idle"  # idle | searching | pairing | done | failed
        self.message = ""

    def start(self, timeout: float = PAIR_TIMEOUT, auto: bool = False) -> None:
        if self.busy():
            return
        self.status = "searching"
        self.message = "Looking for a controller in pairing mode…" if auto else "Put the controller in pairing mode"
        self.task = asyncio.ensure_future(self._run(timeout, auto))

    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def info(self) -> dict:
        return {"status": self.status, "message": self.message}

    async def auto(self, want_more) -> None:
        """Pair without the web page: while fewer controllers are connected
        than there are players, look for one in pairing mode every so often.
        Holding PS + Create on a DualSense is then all it takes."""
        while True:
            if want_more() and not self.busy():
                self.start(timeout=AUTO_SCAN, auto=True)
                await self.task
            await asyncio.sleep(AUTO_PAUSE)

    async def _run(self, timeout: float, auto: bool) -> None:
        proc = await asyncio.create_subprocess_exec(
            "bluetoothctl",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        async def send(cmd: str) -> None:
            proc.stdin.write((cmd + "\n").encode())
            await proc.stdin.drain()

        try:
            for cmd in ("power on", "agent NoInputNoOutput", "default-agent", "pairable on", "scan on"):
                await send(cmd)
            seen: set[str] = set()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            while loop.time() < deadline:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), deadline - loop.time())
                except TimeoutError:
                    break
                if not line:
                    break
                # New devices, and known ones seen again (a controller that was
                # found before but not paired only shows up as a change).
                m = _SEEN_DEVICE.search(_ANSI.sub("", line.decode(errors="replace")))
                if not m or m.group(1) in seen:
                    continue
                mac = m.group(1)
                seen.add(mac)
                info = await _ctl("info", mac)
                if "Paired: yes" in info or not await is_gamepad(mac):
                    continue
                nm = re.search(r"Name: (.*)", info)
                name = nm.group(1).strip() if nm else mac
                self.status, self.message = "pairing", f"Pairing {name}…"
                await send("scan off")
                ok = await self._pair(mac)
                if ok:
                    self.status, self.message = "done", f"{name} paired - it reconnects by itself from now on"
                else:
                    self.status, self.message = "failed", f"{name} didn't pair - put it in pairing mode again and retry"
                return
            if auto:  # nothing in pairing mode right now: not an error
                self.status, self.message = "idle", ""
            else:
                self.status, self.message = "failed", "No controller found in pairing mode"
        except Exception as e:  # report, don't crash the service
            log.exception("pairing failed")
            self.status, self.message = "failed", f"Pairing error: {e}"
        finally:
            # Also on cancellation (service stopping): never leave bluetoothctl
            # running with scanning on.
            try:
                await send("scan off")
                await send("quit")
                await asyncio.wait_for(proc.wait(), 5)
            except BaseException as e:
                if proc.returncode is None:
                    proc.kill()
                if isinstance(e, asyncio.CancelledError):
                    raise

    async def _pair(self, mac: str) -> bool:
        out = await _ctl("--timeout", "20", "pair", mac, timeout=25)
        if "Pairing successful" not in out and "AlreadyExists" not in out:
            log.warning("pair %s: %s", mac, out.strip()[-200:])
            return False
        await _ctl("trust", mac)
        out = await _ctl("--timeout", "10", "connect", mac, timeout=15)
        return "Connection successful" in out or "Connected: yes" in await _ctl("info", mac)
