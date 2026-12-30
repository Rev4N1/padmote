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
import time
from pathlib import Path

log = logging.getLogger(__name__)

STUCK_AFTER = 3.0  # a controller with motion sensors silent this long: its link is dead
RESET_EVERY = 60.0  # at most one radio reset this often
# The chip not answering: a command or a link timing out (-110 = ETIMEDOUT).
STUCK_KERNEL = r"hci[0-9]+: (command 0x[0-9a-f]+ tx timeout|link tx timeout|opcode 0x[0-9a-f]+ failed: -110)"
# The Pi's Bluetooth chip, a serial device of this driver: unbinding and
# binding it again reopens the UART and loads the chip's firmware again.
BCM_DRIVER = Path("/sys/bus/serial/drivers/hci_uart_bcm")
PAIR_TIMEOUT = 60  # "Pair" on the web page
AUTO_SCAN = 12  # automatic pairing: look this long...
AUTO_PAUSE = 8  # ...then rest this long
AUTO_IDLE = 60  # recheck this often once a controller is already paired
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


async def _run(*args: str, timeout: float = 15) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
    except FileNotFoundError:
        return f"{args[0]} not found"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return "timed out"
    return out.decode(errors="replace").strip()


def stuck(controllers, now: float) -> list:
    """Controllers still listed as connected that stopped sending. DualSense
    and DualShock 4 send motion reports nonstop while connected, so a second
    or more of silence means the link died without the Pi noticing."""
    return [c for c in controllers if c.motion is not None and c.last_motion and now - c.last_motion > STUCK_AFTER]


def _bcm_devices() -> list[str]:
    return [d.name for d in BCM_DRIVER.glob("*-*")] if BCM_DRIVER.is_dir() else []


class Radio:
    """Restarts the Pi's Bluetooth chip when it gets stuck. The Pi Zero 2 W's
    (BCM43436, on a UART) can stop answering: the kernel logs "hci0: command
    ... tx timeout", the controller playing goes dead but stays "connected",
    and pressing PS never reconnects it. Turning the chip off and on (rfkill)
    reloads it; then PS reconnects the controller as usual."""

    def __init__(self):
        self.last_reset = float("-inf")

    async def reset(self, why: str) -> None:
        """Off and on (rfkill); if the chip still doesn't answer, its driver
        off and on (it reloads the firmware)."""
        now = time.monotonic()
        if now - self.last_reset < RESET_EVERY:
            return
        self.last_reset = now
        log.warning("restarting the Pi's Bluetooth: %s", why)
        log.info("rfkill block: %s", await _run("rfkill", "block", "bluetooth") or "ok")
        await asyncio.sleep(2)
        log.info("rfkill unblock: %s", await _run("rfkill", "unblock", "bluetooth") or "ok")
        await asyncio.sleep(3)
        if await self.power_on():
            return
        devices = await asyncio.to_thread(_bcm_devices)
        if not devices:
            log.error("Bluetooth still not answering, and no %s device to reload", BCM_DRIVER.name)
            return
        for name in devices:
            log.warning("Bluetooth still not answering: reloading its driver (%s)", name)
            try:
                await asyncio.to_thread((BCM_DRIVER / "unbind").write_text, name)
                await asyncio.sleep(2)
                await asyncio.to_thread((BCM_DRIVER / "bind").write_text, name)
            except OSError as e:
                log.error("couldn't reload %s: %s", name, e)
        await asyncio.sleep(8)  # firmware download over the UART
        await _run("rfkill", "unblock", "bluetooth")
        if not await self.power_on():
            log.error("Bluetooth still not answering: unplug the Pi and plug it back in")
        self.last_reset = time.monotonic()  # its own timeouts don't count

    async def power_on(self) -> bool:
        out = await _ctl("power", "on", timeout=10)
        ok = "succeeded" in out or "Powered: yes" in await _ctl("show", timeout=10)
        log.info("Bluetooth power on: %s", "ok" if ok else out.strip()[-120:] or "no answer")
        return ok

    async def watch_kernel(self) -> None:
        """Follow the kernel log for the chip not answering."""
        while True:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "journalctl", "-k", "-f", "-n", "0", "-o", "cat", "--grep", STUCK_KERNEL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )  # fmt: skip
            except FileNotFoundError:
                return
            try:
                while line := await proc.stdout.readline():
                    await self.reset(line.decode(errors="replace").strip())
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            await asyncio.sleep(10)

    async def watch_controllers(self, manager) -> None:
        """A controller that went silent but stays "connected": disconnect it;
        if that doesn't free it, the chip is stuck."""
        while True:
            await asyncio.sleep(1)
            dead = stuck(manager.controllers.values(), time.monotonic())
            if not dead or time.monotonic() - self.last_reset < RESET_EVERY:
                continue
            for c in dead:
                log.warning("%s sent nothing for %.0f s: its Bluetooth link is dead", c.name, STUCK_AFTER)
                out = await _ctl("disconnect", c.id.upper(), timeout=10)
                log.info("bluetoothctl disconnect: %s", out.strip()[-120:] or "no answer")
            await asyncio.sleep(5)
            if any(c.id in manager.controllers for c in dead):
                await self.reset("a controller stopped sending and couldn't be disconnected")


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
        """Pair without the web page on first setup: while no controller is
        paired yet, look for one in pairing mode every so often so holding
        PS + Create is all it takes. Once at least one is paired, stop
        scanning: paired controllers reconnect on their own without a scan,
        and continuous scanning adds periodic RF/5V spikes while playing with
        a real Wii Remote. To pair another controller, use "Search now"."""
        while True:
            if want_more() and not self.busy():
                if await paired_gamepads():
                    await asyncio.sleep(AUTO_IDLE)
                    continue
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
