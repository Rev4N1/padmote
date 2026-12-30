"""Players: which controller drives which DS4 on the USB side, and the loop
that keeps the Wii's view of them current."""

from __future__ import annotations

import asyncio
import dataclasses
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
# The automatic Bluetooth search (pairing.auto) runs only while no controller
# is connected: on a Pi Zero, Bluetooth and Wi-Fi share one radio, and
# searching next to a connected controller drops it (seen: a DualSense that
# went dead seconds after a search, with the Pi's Bluetooth stuck). Paired
# controllers reconnect without a search; a second new one: "Search now".

# The light bar shows what the controller is on the Wii right now; the
# player number is on the DualSense's white lights.
COLOURS = {
    "gamecube": (90, 0, 255),  # purple: a GameCube controller (Nintendont)
    "nunchuk": (255, 255, 255),  # white: a Wii Remote + Nunchuk (Fakemote)
    "classic": (255, 70, 0),  # orange: a Classic Controller (Fakemote)
}
# Fakemote 0.5.1 starts every controller as a Wii Remote + Nunchuk, toggles
# to Classic Controller and back each time L1 + L3 go down together, and
# changes the pointer mode on R1 + R3. It maps L3 and R3 to nothing else, so
# padmote never passes them through: L1 + L3 by chance, or held, can't switch.
# Instead padmote presses Fakemote's combo itself, once per press of a harder
# combo (or a remapped button), however long that is held: in exactly one
# report the Wii reads, then let go. That way padmote knows every switch
# Fakemote makes. padmote wants Classic Controller first, so a moment after
# Fakemote starts it switches once by itself.
#
# Fakemote starts over (Nunchuk, pointer 1) whenever its Wii Remote connects:
# a game starting, or after Reconnect in the HOME menu, when it drops the
# Wii Remote and connects it again a second later. Each time, it turns the
# DS4's light off (or isn't running at all) and, once the game sets the player
# lights, on again. padmote reads that from the light bar colour Fakemote
# sends: off for a second or more, then on = a Fakemote that has just started.
# (Off-and-on light blinks a game makes are shorter.) Fakemote starts over when
# the Wii loads it again too, which padmote sees as the Wii not reading the
# DS4 for a moment: that counts as its light being off.
FAKEMOTE_COMBOS = {
    # request: (what you press, what Fakemote gets)
    "switch_extension": ({"l1", "share", "r3"}, {"l1", "l3"}),
    "pointer_mode": ({"r1", "options", "l3"}, {"r1", "r3"}),
}
COMBO_GIVE_UP = 0.5  # the Wii didn't read the combo in this long (not playing): drop it
COMBO_GAP = 0.15  # after a combo, this long without one before the next
FAKEMOTE_RESTART = 1.0  # seconds Fakemote's light was off (or the Wii not reading): it starts over
START_CLASSIC_AFTER = 1.0  # seconds after Fakemote starts: switch it to Classic
# A combo that reached the Wii buzzes: once for Classic/Nunchuk; for the
# pointer, as many times as the mode's number (Fakemote 0.5.1's order).
POINTER_MODES = ("touchpad", "stick moves", "stick points")
PULSE = 0.15  # each buzz, and the pause between two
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
        self.last_read = 0.0
        self.extension = "nunchuk"  # Wii mode: what Fakemote makes of this DS4
        self.requests_down: set[str] = set()
        self.combo: str | None = None  # the Fakemote combo padmote is pressing
        self.combo_since = 0.0
        self.combo_delivered: float | None = None  # when the Wii read it
        # The Wii not reading since then (0: since padmote started, so the
        # first read is a Fakemote that has just started).
        self.stopped_since: float | None = 0.0
        self.dark_since: float | None = 0.0  # Fakemote's light for this DS4 off since then
        self.classic_at: float | None = None  # when to switch a new Fakemote to Classic
        self.combo_auto = False
        self.pointer = 0  # index in POINTER_MODES
        self.buzz: list[tuple[float, float]] = []  # (from, to) of each buzz
        self.buzzing = False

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
            self.last_read = time.monotonic()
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
    def in_game(self) -> bool:
        """The Wii is reading the Pi: a game is running (Fakemote or Nintendont;
        nothing else on the Wii reads it). Rebuilding the USB side now would
        unplug the controller under the game, and Fakemote can freeze the Wii
        on that, so mode switches and player changes wait for the game to end."""
        now = time.monotonic()
        return any(s.host_reading or (s.last_read > 0 and now - s.last_read < 1.0) for s in self.slots)

    def _check_switch(self, c: Controller, pad: ds4.PadState, now: float) -> None:
        """Create + Options held SWITCH_HOLD seconds: the other mode (not
        during a game, see in_game)."""
        if pad.buttons >= SWITCH_COMBO:
            since = self._combo_since.setdefault(c.id, now)
            if now - since >= SWITCH_HOLD and self.on_mode_switch:
                self._combo_since.clear()
                if self.in_game():
                    log.info("Create + Options held during a game: quit the game first to switch modes")
                    self._combo_since[c.id] = float("inf")  # once per hold
                    return
                self.on_mode_switch()
        else:
            self._combo_since.pop(c.id, None)

    def _fakemote_combos(self, s: Slot, pad: ds4.PadState, now: float) -> ds4.PadState:
        """Wii mode: what goes to Fakemote. L3 and R3 never do on their own;
        a new combo request (FAKEMOTE_COMBOS) becomes Fakemote's combo until
        one report with it has gone to the Wii, then COMBO_GAP without it."""
        held = pad.buttons
        requests = {name for name, (press, _) in FAKEMOTE_COMBOS.items() if press <= held or name in held}
        new = requests - s.requests_down
        s.requests_down = requests
        out = held - {"l3", "r3"} - set(FAKEMOTE_COMBOS)
        for name in requests:
            out -= FAKEMOTE_COMBOS[name][0]  # held for the combo: not for the game
        if s.combo is not None:
            done = s.combo_delivered is not None and now - s.combo_delivered >= COMBO_GAP
            if done or (s.combo_delivered is None and now - s.combo_since >= COMBO_GIVE_UP):
                s.combo = None
        if s.combo is None and new:
            s.combo, s.combo_since, s.combo_delivered, s.combo_auto = sorted(new)[0], now, None, False
        elif s.combo is None and s.classic_at is not None and now >= s.classic_at:
            s.classic_at = None
            if s.extension == "nunchuk":
                s.combo, s.combo_since, s.combo_delivered, s.combo_auto = "switch_extension", now, None, True
        if s.combo is not None and s.combo_delivered is None:
            out |= FAKEMOTE_COMBOS[s.combo][1]
        if out == held:
            return pad
        return dataclasses.replace(pad, buttons=out)

    def _track_fakemote(self, s: Slot, c: Controller | None, sent: ds4.PadState | None, now: float) -> None:
        """Wii mode: what Fakemote has made of this DS4, shown on the light bar.
        sent: the report that just reached the Wii, if one did. A combo counts
        once a report holding it has."""
        before = s.extension
        if not s.host_reading:
            if s.stopped_since is None:
                s.stopped_since = now
            return
        if s.stopped_since is not None:
            if now - s.stopped_since >= FAKEMOTE_RESTART and s.dark_since is None:
                s.dark_since = s.stopped_since  # no Fakemote, no light
            s.stopped_since = None
        if (
            sent is not None
            and s.combo is not None
            and s.combo_delivered is None
            and FAKEMOTE_COMBOS[s.combo][1] <= sent.buttons
        ):
            s.combo_delivered = now
            if s.combo == "switch_extension":
                s.extension = "classic" if s.extension == "nunchuk" else "nunchuk"
                log.info("player %d: %s", s.index + 1, s.extension)
                buzzes = 1
            else:
                s.pointer = (s.pointer + 1) % len(POINTER_MODES)
                log.info("player %d: pointer %s", s.index + 1, POINTER_MODES[s.pointer])
                buzzes = s.pointer + 1
            if not s.combo_auto:
                s.buzz = [(now + 2 * k * PULSE, now + (2 * k + 1) * PULSE) for k in range(buzzes)]
        if s.extension != before and c is not None:
            set_leds(c, s.index, self.colour(s))

    def _fakemote_light(self, s: Slot, c: Controller | None, rgb: tuple[int, int, int], now: float) -> None:
        """The light bar colour Fakemote sets: on again after a second or more
        off means it has just (re)connected its Wii Remote (see the top)."""
        if rgb == (0, 0, 0):
            if s.dark_since is None:
                s.dark_since = now
            return
        if s.dark_since is not None and now - s.dark_since >= FAKEMOTE_RESTART:
            log.info("player %d: Fakemote connected, Nunchuk first", s.index + 1)
            s.extension, s.pointer = "nunchuk", 0
            s.classic_at = now + START_CLASSIC_AFTER
            if c is not None:
                set_leds(c, s.index, self.colour(s))
        s.dark_since = None

    def _buzz(self, s: Slot, c: Controller | None, now: float) -> None:
        """Play s.buzz; then back to the rumble the Wii wants."""
        if not s.buzz:
            return
        on = any(a <= now < b for a, b in s.buzz)
        if now >= s.buzz[-1][1]:
            s.buzz, on = [], False
        if on != s.buzzing:
            s.buzzing = on
            if c is not None:
                c.rumble(*(PULSE_RUMBLE if on else s.rumble))

    def info(self, s: Slot) -> dict:
        """For the page: what the Wii sees this player as, and its light."""
        r, g, b = self.colour(s)
        d = {"light": f"#{r:02x}{g:02x}{b:02x}"}
        if self.mode == "wii":
            d["extension"] = s.extension
            d["pointer"] = POINTER_MODES[s.pointer]
        return d

    def wants_more(self, now: float | None = None) -> bool:
        """Whether the automatic pairing search should run: nobody connected."""
        return len(self.manager.controllers) == 0

    def _check_resize(self, now: float) -> None:
        """Wii mode, auto: as many DS4s as connected controllers (1-2)."""
        if self.forced or self.port or not self.on_resize:
            return
        connected = len(self.manager.controllers)
        want = max(1, min(MAX_PADS, connected))
        # Nobody connected yet (just turned on): keep the players from last
        # time. In a game: wait until it's quit (see in_game).
        if want == len(self.slots) or connected == 0 or self.in_game():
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
                    pad = self._fakemote_combos(s, pad, now)
                    body = ds4.encode(pad, 0)
                    sent = None
                    combo_waiting = s.combo is not None and s.combo_delivered is None
                    if body != s.last_report or now - s.last_sent >= KEEPALIVE or combo_waiting:
                        s.counter = (s.counter + 1) & 0xFFFF
                        s.send(ds4.encode(pad, s.counter, ds4.timestamp_now()))
                        s.last_report, s.last_sent = body, now
                        sent = pad if s.host_reading else None
                    self._track_fakemote(s, c, sent, now)
                    self._buzz(s, c, now)
                    out = s.read_output()
                    decoded = ds4.decode_output(out) if out else None
                    if decoded:
                        self._fakemote_light(s, c, decoded[2], now)
                    if decoded and c is not None and decoded[:2] != s.rumble:
                        s.rumble = decoded[:2]
                        if not s.buzz:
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
