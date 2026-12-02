"""Players: which controller drives which DS4 on the USB side, and the loop
that keeps the Wii's view of them current."""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import time
from pathlib import Path

from . import ds4
from .controllers import Controller, ControllerManager
from .mapping import Profile, aim, default_profile, to_pad
from .store import Store

log = logging.getLogger(__name__)

TICK = 0.004  # 250 Hz, like a DS4 on USB
KEEPALIVE = 0.05  # resend an unchanged report this often

# Light bar per player, the same colours Fakemote sets: blue, red, green, pink.
PLAYER_COLOURS = [(0, 0, 255), (255, 0, 0), (0, 255, 0), (255, 0, 255)]


class Slot:
    def __init__(self, index: int, node: Path | None):
        self.index = index
        self.node = node
        self.fd: int | None = None
        self.controller_id: str | None = None
        self.last_report = b""
        self.last_sent = 0.0
        self.counter = 0
        self.rumble = (0, 0)
        self.host_reading = False

    def open(self) -> None:
        if self.node is not None and self.fd is None:
            self.fd = os.open(self.node, os.O_RDWR | os.O_NONBLOCK)

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def send(self, report: bytes) -> None:
        if self.fd is None:
            return
        try:
            os.write(self.fd, report)
            self.host_reading = True
        except BlockingIOError:
            # The Wii hasn't read the last one (or is off): drop, try later.
            self.host_reading = False
        except OSError as e:
            if e.errno in (errno.ESHUTDOWN, errno.EPIPE, errno.ENODEV):
                self.host_reading = False
            else:
                raise

    def read_output(self) -> bytes | None:
        if self.fd is None:
            return None
        try:
            return os.read(self.fd, 64)
        except (BlockingIOError, OSError):
            return None


class Bridge:
    def __init__(self, store: Store, manager: ControllerManager, nodes: list[Path | None]):
        self.store = store
        self.manager = manager
        self.slots = [Slot(i, n) for i, n in enumerate(nodes)]
        self.profiles: dict[str, Profile] = {}
        self.capturing: set[str] = set()  # controllers whose input goes to the remap page only
        self.usb_error = ""  # why the USB side isn't working, shown on the page
        self.load_aim()

    def load_aim(self) -> None:
        """Touchpad pointer correction (settings aim_above, aim_nudge)."""
        s = self.store.settings()
        self.aim_above, self.aim_nudge = s["aim_above"], float(s["aim_nudge"])

    # ---- players ----------------------------------------------------
    def assign(self) -> None:
        """Give every connected controller a slot, oldest first; free slots
        of controllers that left. Called on every connect/disconnect."""
        present = self.manager.controllers
        for s in self.slots:
            if s.controller_id not in present:
                s.controller_id = None
        taken = {s.controller_id for s in self.slots}
        waiting = sorted((c for c in present.values() if c.id not in taken), key=lambda c: c.connected_at)
        for s in self.slots:
            if s.controller_id is None and waiting:
                c = waiting.pop(0)
                s.controller_id = c.id
                set_player_leds(c, s.index)

    def swap(self, a: int, b: int) -> None:
        sa, sb = self.slots[a], self.slots[b]
        sa.controller_id, sb.controller_id = sb.controller_id, sa.controller_id
        for s in (sa, sb):
            c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
            if c:
                set_player_leds(c, s.index)

    def slot_of(self, controller_id: str) -> int | None:
        for s in self.slots:
            if s.controller_id == controller_id:
                return s.index
        return None

    # ---- profiles ---------------------------------------------------
    def profile_for(self, c: Controller) -> Profile:
        p = self.profiles.get(c.model)
        if p is None:
            p = self.store.profile(c.model) or default_profile(c.raw.absinfo, set(c.gamepad.capabilities().get(1, [])))
            self.profiles[c.model] = p
        return p

    def save_profile(self, model: str, p: Profile) -> None:
        self.profiles[model] = p
        self.store.save_profile(model, p)

    def reset_profile(self, model: str) -> None:
        self.profiles.pop(model, None)
        self.store.delete_profile(model)

    def pad_state(self, c: Controller) -> ds4.PadState:
        pad = to_pad(c.raw, self.profile_for(c))
        pad.touches = aim(pad.touches, self.aim_above, self.aim_nudge)
        return pad

    # ---- the loop ---------------------------------------------------
    async def run(self) -> None:
        for s in self.slots:
            s.open()
        neutral = ds4.PadState()
        next_tick = time.monotonic()
        try:
            while True:
                now = time.monotonic()
                for s in self.slots:
                    c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
                    pad = neutral if c is None or c.id in self.capturing else self.pad_state(c)
                    body = ds4.encode(pad, 0)
                    if body != s.last_report or now - s.last_sent >= KEEPALIVE:
                        s.counter = (s.counter + 1) & 0xFFFF
                        s.send(ds4.encode(pad, s.counter, ds4.timestamp_now()))
                        s.last_report, s.last_sent = body, now
                    out = s.read_output()
                    if out and c is not None:
                        decoded = ds4.decode_output(out)
                        if decoded and decoded[:2] != s.rumble:
                            s.rumble = decoded[:2]
                            c.rumble(*s.rumble)
                next_tick += TICK
                delay = next_tick - time.monotonic()
                if delay < -0.1:  # fell far behind (suspend, load): don't burst
                    next_tick = time.monotonic()
                    delay = 0
                await asyncio.sleep(max(0.0, delay))
        finally:
            for s in self.slots:
                s.close()


def set_player_leds(c: Controller, index: int) -> None:
    """Light bar colour and player number, on controllers that have them
    (DualSense, DualShock 4). Best effort: other controllers just keep theirs."""
    try:
        event = Path(c.gamepad.path).name
        hid = Path("/sys/class/input") / event / "device" / "device"
        leds = hid / "leds"
        if not leds.is_dir():
            return
        r, g, b = PLAYER_COLOURS[index % len(PLAYER_COLOURS)]
        for led in leds.iterdir():
            name = led.name
            if name.endswith(":rgb:indicator"):
                (led / "multi_intensity").write_text(f"{r} {g} {b}")
                (led / "brightness").write_text(str((led / "max_brightness").read_text().strip()))
            elif ":white:player-" in name:
                n = int(name.rsplit("-", 1)[1])
                (led / "brightness").write_text("1" if n == index + 1 else "0")
    except (OSError, ValueError):
        pass
