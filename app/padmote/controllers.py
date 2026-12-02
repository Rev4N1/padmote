"""Controllers Linux sees, read with evdev.

One physical controller can be several evdev devices: the DualSense and
DualShock 4 drivers split it into the gamepad, its motion sensors and its
touchpad. They share the same `uniq` (the Bluetooth address), so they are
grouped back into one Controller here.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from .mapping import AbsInfo, RawState

log = logging.getLogger(__name__)

# evdev constants, so callers and tests don't need evdev imported.
EV_KEY, EV_ABS, EV_FF = 0x01, 0x03, 0x15
BTN_GAMEPAD = 0x130
INPUT_PROP_ACCELEROMETER = 0x06
ABS_MT_SLOT, ABS_MT_TRACKING_ID = 0x2F, 0x39
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 0x35, 0x36


@dataclass
class Controller:
    id: str  # Bluetooth address, or the device path for USB
    name: str
    model: str  # "vvvv:pppp", the key for its remap profile
    gamepad: object  # evdev.InputDevice
    motion: object | None = None
    touchpad: object | None = None
    raw: RawState = field(default_factory=RawState)
    connected_at: float = field(default_factory=time.monotonic)
    last_motion: float = 0.0  # last report from the motion sensors (they never stop)
    ff_effect: int | None = None
    _tasks: list = field(default_factory=list)
    _slots: dict = field(default_factory=dict)  # touchpad MT slot -> (x, y)
    _slot: int = 0
    _touch_info: tuple | None = None
    _accel_res: tuple | None = None

    def info(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "model": self.model,
            "motion": self.motion is not None,
            "touchpad": self.touchpad is not None,
        }

    def rumble(self, small: int, large: int) -> None:
        """Rumble from the Wii (0-255 each), best effort."""
        dev = self.gamepad
        try:
            from evdev import ecodes, ff

            if EV_FF not in dev.capabilities():
                return
            if self.ff_effect is not None:
                dev.erase_effect(self.ff_effect)
                self.ff_effect = None
            if small == 0 and large == 0:
                return
            effect = ff.Effect(
                ecodes.FF_RUMBLE,
                -1,
                0,
                ff.Trigger(0, 0),
                ff.Replay(0, 0),  # length 0: until the Wii stops it
                ff.EffectType(ff_rumble_effect=ff.Rumble(strong_magnitude=large * 257, weak_magnitude=small * 257)),
            )
            self.ff_effect = dev.upload_effect(effect)
            dev.write(ecodes.EV_FF, self.ff_effect, 1)
        except (OSError, ImportError):
            pass


def is_gamepad(caps: dict) -> bool:
    keys = set(caps.get(EV_KEY, []))
    absc = {c if isinstance(c, int) else c[0] for c in caps.get(EV_ABS, [])}
    return bool(keys & set(range(BTN_GAMEPAD, BTN_GAMEPAD + 16))) and 0 in absc


def _absinfo(dev) -> dict[int, AbsInfo]:
    out = {}
    for code, info in dev.capabilities(absinfo=True).get(EV_ABS, []):
        out[code] = AbsInfo(info.min, info.max)
    return out


class ControllerManager:
    """Finds controllers as they connect, and keeps their raw state current."""

    def __init__(self, on_change=None):
        self.controllers: dict[str, Controller] = {}
        self.on_change = on_change or (lambda: None)
        self._known_paths: set[str] = set()
        self._orphan_tries: dict[str, int] = {}

    async def run(self) -> None:
        while True:
            try:
                self.scan()
            except Exception:  # never let a weird device stop discovery
                log.exception("scan failed")
            await asyncio.sleep(1.0)

    def scan(self) -> None:
        import evdev

        paths = set(evdev.list_devices())
        new = paths - self._known_paths
        self._known_paths = paths
        if not new:
            return
        devices = []
        for p in sorted(new):
            try:
                devices.append(evdev.InputDevice(p))
            except OSError:
                self._known_paths.discard(p)
        # Gamepads first, so sensors and touchpads find their controller.
        devices.sort(key=lambda d: not is_gamepad(d.capabilities()))
        for dev in devices:
            self._add(dev)

    def _group_id(self, dev) -> str:
        return dev.uniq or dev.phys.rsplit("/", 1)[0] or dev.path

    def _add(self, dev) -> None:
        caps = dev.capabilities()
        gid = self._group_id(dev)
        props = set(dev.input_props())
        if is_gamepad(caps):
            old = self.controllers.get(gid)
            if old is not None:
                if old.gamepad.path == dev.path:
                    dev.close()
                    return
                # Reconnected before its old device was cleaned up: the new
                # one wins, or the controller would stay dead until a restart.
                self._remove(old)
            info = dev.info
            c = Controller(id=gid, name=dev.name, model=f"{info.vendor:04x}:{info.product:04x}", gamepad=dev)
            c.raw.absinfo = _absinfo(dev)
            for code, ai in dev.capabilities(absinfo=True).get(EV_ABS, []):
                c.raw.abs[code] = ai.value
                c.raw.rest[code] = ai.value
            c.raw.keys = set(dev.active_keys())
            self.controllers[gid] = c
            c._tasks.append(asyncio.ensure_future(self._read_gamepad(c)))
            log.info("controller connected: %s (%s) %s", c.name, c.model, c.id)
            self.on_change()
            return
        is_touchpad = ABS_MT_POSITION_X in {a[0] for a in dev.capabilities(absinfo=True).get(EV_ABS, [])}
        c = self.controllers.get(gid)
        if c is None:
            dev.close()
            if INPUT_PROP_ACCELEROMETER in props or is_touchpad:
                # Motion sensors or a touchpad whose gamepad isn't up yet:
                # look at it again on the next scans, for up to 10 s.
                tries = self._orphan_tries.get(dev.path, 0) + 1
                self._orphan_tries[dev.path] = tries
                if tries <= 10:
                    self._known_paths.discard(dev.path)
            return
        self._orphan_tries.pop(dev.path, None)
        if INPUT_PROP_ACCELEROMETER in props and c.motion is None:
            c.motion = dev
            c.last_motion = time.monotonic()
            absinfo = dict(dev.capabilities(absinfo=True).get(EV_ABS, []))
            # resolution = units per g for accelerometer axes
            c._accel_res = tuple((absinfo[a].resolution or 1) if a in absinfo else 1 for a in (0, 1, 2))
            c._tasks.append(asyncio.ensure_future(self._read_motion(c)))
        elif is_touchpad and c.touchpad is None:
            c.touchpad = dev
            absinfo = dict(dev.capabilities(absinfo=True).get(EV_ABS, []))
            c._touch_info = (absinfo[ABS_MT_POSITION_X], absinfo[ABS_MT_POSITION_Y])
            c._tasks.append(asyncio.ensure_future(self._read_touch(c)))
        else:
            dev.close()

    def _remove(self, c: Controller) -> None:
        if self.controllers.get(c.id) is not c:
            return
        del self.controllers[c.id]
        for t in c._tasks:
            t.cancel()
        for d in (c.gamepad, c.motion, c.touchpad):
            if d is not None:
                self._known_paths.discard(d.path)
                try:
                    d.close()
                except OSError:
                    pass
        log.info("controller disconnected: %s %s", c.name, c.id)
        self.on_change()

    async def _read_gamepad(self, c: Controller) -> None:
        try:
            async for ev in c.gamepad.async_read_loop():
                if ev.type == EV_KEY:
                    if ev.value:
                        c.raw.keys.add(ev.code)
                    else:
                        c.raw.keys.discard(ev.code)
                elif ev.type == EV_ABS:
                    c.raw.abs[ev.code] = ev.value
        except (OSError, asyncio.CancelledError):
            pass
        finally:
            self._remove(c)

    async def _read_motion(self, c: Controller) -> None:
        acc = [0, 0, 0]
        try:
            async for ev in c.motion.async_read_loop():
                c.last_motion = time.monotonic()
                if ev.type == EV_ABS and ev.code in (0, 1, 2):
                    acc[ev.code] = ev.value
                elif ev.type == 0:  # EV_SYN: one full sample
                    rx, ry, rz = c._accel_res
                    # Linux reports the DualSense's accelerometer as x right,
                    # y up, z towards the player; a DS4 report has the same
                    # axes, in units of 1/8192 g.
                    c.raw.accel = (acc[0] / rx, acc[1] / ry, acc[2] / rz)
        except (OSError, asyncio.CancelledError):
            pass

    async def _read_touch(self, c: Controller) -> None:
        xi, yi = c._touch_info
        try:
            async for ev in c.touchpad.async_read_loop():
                if ev.type == EV_ABS:
                    if ev.code == ABS_MT_SLOT:
                        c._slot = ev.value
                    elif ev.code == ABS_MT_TRACKING_ID:
                        if ev.value < 0:
                            c._slots.pop(c._slot, None)
                        else:
                            c._slots.setdefault(c._slot, (0.0, 0.0))
                    elif ev.code in (ABS_MT_POSITION_X, ABS_MT_POSITION_Y) and c._slot in c._slots:
                        x, y = c._slots[c._slot]
                        if ev.code == ABS_MT_POSITION_X:
                            x = (ev.value - xi.min) / max(1, xi.max - xi.min)
                        else:
                            y = (ev.value - yi.min) / max(1, yi.max - yi.min)
                        c._slots[c._slot] = (x, y)
                elif ev.type == EV_KEY and ev.code == 0x110:  # BTN_LEFT: touchpad click
                    if ev.value:
                        c.raw.keys.add(ev.code)
                    else:
                        c.raw.keys.discard(ev.code)
                elif ev.type == 0:
                    pts = [c._slots.get(0), c._slots.get(1)]
                    c.raw.touches = (pts[0], pts[1])
        except (OSError, asyncio.CancelledError):
            pass
