"""Players: which controller drives which DS4 on the USB side, and the loop
that keeps the Wii's view of them current."""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import time
from pathlib import Path

from . import ds4, gcadapter
from .controllers import Controller, ControllerManager
from .mapping import Profile, default_profile, to_pad
from .store import Store

log = logging.getLogger(__name__)

TICK = 0.004  # 250 Hz, like a DS4 on USB
KEEPALIVE = 0.05  # resend an unchanged report this often

SWITCH_COMBO = {"share", "options"}  # held this long: switch Wii <-> GameCube mode
SWITCH_HOLD = 3.0
GC_RUMBLE = (200, 200)
MAX_PADS = 2
# Players set to auto, Wii mode: rebuild the USB side for the number of
# controllers connected - soon when one arrives, later when one leaves (a
# controller that went to sleep for a moment shouldn't reconnect everything).
GROW_AFTER = 2.0
SHRINK_AFTER = 15.0
# The automatic Bluetooth search (pairing.auto) runs while no controller is
# connected, or in the first minutes after start while there's room for one
# more. Not forever: on a Pi Zero, Bluetooth and Wi-Fi share one radio and
# scanning adds lag to the controllers already playing. "Search now" on the
# page works any time.
AUTO_PAIR_WINDOW = 180.0

# The light bar shows what the controller is on the Wii right now; the
# player number is on the DualSense's white lights.
COLOURS = {
    "gamecube": (90, 0, 255),  # purple: a GameCube controller (Nintendont)
    "nunchuk": (255, 255, 255),  # white: a Wii Remote + Nunchuk (Fakemote)
    "classic": (255, 70, 0),  # orange: a Classic Controller (Fakemote)
}
# Fakemote 0.5.1 starts every controller as a Wii Remote + Nunchuk and
# toggles to Classic Controller and back each time L1 + L3 go down together.
# padmote can't ask Fakemote, so it follows the same rule on the reports it
# sends. Fakemote starts over when the Wii loads it again (a game starting),
# which padmote sees as the Wii not reading the DS4 for a moment.
EXTENSION_COMBO = {"l1", "l3"}
FAKEMOTE_RESTART = 1.0  # seconds the Wii stopped reading: Fakemote starts over
PULSE = 0.2  # a short rumble when the controller type changes
PULSE_RUMBLE = (200, 200)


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
        self.extension = "nunchuk"  # Wii mode: what Fakemote makes of this DS4
        self.combo_down = False
        self.stopped_since: float | None = None
        self.pulse_until = 0.0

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
    def __init__(
        self,
        store: Store,
        manager: ControllerManager,
        nodes: list[Path | None],
        mode: str = "wii",
        forced: int | None = None,
        on_mode_switch=None,
        on_resize=None,
    ):
        """Wii mode: one node per player (a DS4 each). GameCube mode: one node,
        the adapter, with a port per player.

        forced: always this many players; None = auto, as many as are
        connected (GameCube mode: ports come and go by themselves; Wii mode:
        on_resize(n) is called to rebuild the USB side for n players)."""
        self.store = store
        self.manager = manager
        self.mode = mode
        self.forced = forced
        self.on_mode_switch = on_mode_switch
        self.on_resize = on_resize
        self._combo_since: dict[str, float] = {}
        self._resize_since: float | None = None
        self._started = time.monotonic()
        self._gc_reading = False
        self._gc_flip_since: float | None = None
        self._gc_last_out = b""
        if mode == "gamecube":
            self.port: Slot | None = Slot(-1, nodes[0] if nodes else None)
            self.slots = [Slot(i, None) for i in range(forced or MAX_PADS)]
        else:
            self.port = None
            self.slots = [Slot(i, n) for i, n in enumerate(nodes)]
        self.profiles: dict[str, Profile] = {}
        self.capturing: set[str] = set()  # controllers whose input goes to the remap page only
        self.usb_error = ""  # why the USB side isn't working, shown on the page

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
                set_leds(c, s.index, self.colour(s))

    def swap(self, a: int, b: int) -> None:
        sa, sb = self.slots[a], self.slots[b]
        sa.controller_id, sb.controller_id = sb.controller_id, sa.controller_id
        for s in (sa, sb):
            c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
            if c:
                set_leds(c, s.index, self.colour(s))

    def colour(self, s: Slot) -> tuple[int, int, int]:
        return COLOURS["gamecube"] if self.mode == "gamecube" else COLOURS[s.extension]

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
        return to_pad(c.raw, self.profile_for(c))

    # ---- the loop ---------------------------------------------------
    def _check_switch(self, c: Controller, pad: ds4.PadState, now: float) -> None:
        """Create + Options held SWITCH_HOLD seconds: the other mode."""
        if pad.buttons >= SWITCH_COMBO:
            since = self._combo_since.setdefault(c.id, now)
            if now - since >= SWITCH_HOLD and self.on_mode_switch:
                self._combo_since.clear()
                self.on_mode_switch()
        else:
            self._combo_since.pop(c.id, None)

    def _track_extension(self, s: Slot, c: Controller | None, pad: ds4.PadState, now: float) -> None:
        """Wii mode: follow Fakemote's Wii Remote + Nunchuk / Classic Controller
        switch (see EXTENSION_COMBO), shown on the light bar."""
        before = s.extension
        if not s.host_reading:
            if s.stopped_since is None:
                s.stopped_since = now
            s.combo_down = False
            return
        if s.stopped_since is not None:
            if now - s.stopped_since >= FAKEMOTE_RESTART:
                s.extension = "nunchuk"
            s.stopped_since = None
        down = c is not None and pad.buttons >= EXTENSION_COMBO
        if down and not s.combo_down:
            s.extension = "classic" if s.extension == "nunchuk" else "nunchuk"
            log.info("player %d: %s", s.index + 1, s.extension)
        s.combo_down = down
        if s.extension != before and c is not None:
            set_leds(c, s.index, self.colour(s))
            c.rumble(*PULSE_RUMBLE)
            s.pulse_until = now + PULSE

    def wants_more(self, now: float | None = None) -> bool:
        """Whether the automatic pairing search should run (see AUTO_PAIR_WINDOW)."""
        n = len(self.manager.controllers)
        if n >= (self.forced or MAX_PADS):
            return False
        now = time.monotonic() if now is None else now
        return n == 0 or now - self._started < AUTO_PAIR_WINDOW

    def _check_resize(self, now: float) -> None:
        """Wii mode, auto: as many DS4s as connected controllers (1-2)."""
        if self.forced or self.port or not self.on_resize:
            return
        connected = len(self.manager.controllers)
        want = max(1, min(MAX_PADS, connected))
        # Nobody connected yet (just turned on): keep the players from last time.
        if want == len(self.slots) or connected == 0:
            self._resize_since = None
            return
        if self._resize_since is None:
            self._resize_since = now
        if now - self._resize_since >= (GROW_AFTER if want > len(self.slots) else SHRINK_AFTER):
            self._resize_since = None
            self.on_resize(want)

    def _tick_gamecube(self, now: float) -> None:
        pads: list[ds4.PadState | None] = []
        for s in self.slots:
            c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
            if c is None:
                # Auto: an empty port. Forced: a player with nothing pressed.
                pads.append(ds4.PadState() if self.forced else None)
                continue
            pad = ds4.PadState() if c.id in self.capturing else self.pad_state(c)
            self._check_switch(c, pad, now)
            pads.append(pad)
        port = self.port
        report = gcadapter.encode(pads)
        if report != port.last_report or now - port.last_sent >= KEEPALIVE:
            port.send(report)
            port.last_report, port.last_sent = report, now
        # Shown in the log: when the Wii starts and stops reading the adapter
        # (changes that last a second, not a single late read).
        if port.host_reading == self._gc_reading:
            self._gc_flip_since = None
        elif self._gc_flip_since is None:
            self._gc_flip_since = now
        elif now - self._gc_flip_since >= 1.0:
            self._gc_reading, self._gc_flip_since = port.host_reading, None
            log.info("GameCube adapter: Wii %s", "reading" if port.host_reading else "stopped reading")
        for s in self.slots:
            s.host_reading = port.host_reading
        out = port.read_output()
        if out and out[0] != 0x11 and out != self._gc_last_out:
            # Anything but rumble (which comes several times a second).
            log.info("GameCube adapter: Wii sent %s", out[:8].hex(" "))
            self._gc_last_out = out
        rumble = gcadapter.decode_output(out) if out else None
        if rumble is not None:
            for s, on in zip(self.slots, rumble, strict=False):
                want = GC_RUMBLE if on else (0, 0)
                c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
                if c is not None and want != s.rumble:
                    s.rumble = want
                    c.rumble(*want)

    async def run(self) -> None:
        for s in self.slots:
            s.open()
        if self.port:
            self.port.open()
        neutral = ds4.PadState()
        next_tick = time.monotonic()
        try:
            while True:
                now = time.monotonic()
                self._check_resize(now)
                if self.port:
                    self._tick_gamecube(now)
                for s in self.slots if not self.port else ():
                    c = self.manager.controllers.get(s.controller_id) if s.controller_id else None
                    pad = neutral if c is None or c.id in self.capturing else self.pad_state(c)
                    if c is not None:
                        self._check_switch(c, pad, now)
                    body = ds4.encode(pad, 0)
                    if body != s.last_report or now - s.last_sent >= KEEPALIVE:
                        s.counter = (s.counter + 1) & 0xFFFF
                        s.send(ds4.encode(pad, s.counter, ds4.timestamp_now()))
                        s.last_report, s.last_sent = body, now
                    self._track_extension(s, c, pad, now)
                    if s.pulse_until and now >= s.pulse_until:
                        s.pulse_until = 0.0
                        if c is not None:
                            c.rumble(*s.rumble)  # back to what the Wii wants
                    out = s.read_output()
                    if out and c is not None:
                        decoded = ds4.decode_output(out)
                        if decoded and decoded[:2] != s.rumble:
                            s.rumble = decoded[:2]
                            if not s.pulse_until:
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
            if self.port:
                self.port.close()


def set_leds(c: Controller, index: int, colour: tuple[int, int, int]) -> None:
    """Light bar colour and player number, on controllers that have them
    (DualSense, DualShock 4). Best effort: other controllers just keep theirs."""
    try:
        event = Path(c.gamepad.path).name
        hid = Path("/sys/class/input") / event / "device" / "device"
        leds = hid / "leds"
        if not leds.is_dir():
            return
        r, g, b = colour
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
