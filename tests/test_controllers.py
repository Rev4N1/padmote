"""Controller discovery with a fake evdev: a DualSense is three input devices."""

import asyncio
import sys
import types
from collections import namedtuple

import pytest

from padmote import controllers as ctl

AbsInfo = namedtuple("AbsInfo", "value min max fuzz flat resolution")
DevInfo = namedtuple("DevInfo", "bustype vendor product version")
MAC = "aa:bb:cc:dd:ee:ff"


class FakeDevice:
    registry: dict = {}

    def __init__(self, path):
        spec = self.registry[path]
        self.path = path
        self.name = spec["name"]
        self.uniq = spec.get("uniq", "")
        self.phys = spec.get("phys", "")
        self.info = DevInfo(5, 0x054C, 0x0CE6, 0x8111)
        self._caps = spec["caps"]
        self._props = spec.get("props", [])
        self.closed = False
        self.gone = asyncio.Event()

    def capabilities(self, absinfo=False):
        caps = {}
        for t, codes in self._caps.items():
            if t == ctl.EV_ABS:
                caps[t] = [(c, ai) if absinfo else c for c, ai in codes]
            else:
                caps[t] = list(codes)
        return caps

    def input_props(self):
        return self._props

    def active_keys(self):
        return []

    def close(self):
        self.closed = True

    async def async_read_loop(self):
        # No events; when the controller goes away, reading fails like evdev's (ENODEV).
        await self.gone.wait()
        raise OSError(19, "No such device")
        yield None  # pragma: no cover


def stick(rest=128):
    return AbsInfo(rest, 0, 255, 0, 0, 0)


GAMEPAD = {
    "name": "DualSense Wireless Controller",
    "uniq": MAC,
    "caps": {
        ctl.EV_KEY: [0x130, 0x131, 0x133, 0x134],
        ctl.EV_ABS: [(0, stick()), (1, stick()), (2, stick(0)), (3, stick()), (4, stick()), (5, stick(0))],
    },
}
MOTION = {
    "name": "DualSense Wireless Controller Motion Sensors",
    "uniq": MAC,
    "props": [ctl.INPUT_PROP_ACCELEROMETER],
    "caps": {ctl.EV_ABS: [(c, AbsInfo(0, -32768, 32767, 0, 0, 8192)) for c in range(6)]},
}
TOUCH = {
    "name": "DualSense Wireless Controller Touchpad",
    "uniq": MAC,
    "caps": {
        ctl.EV_KEY: [0x110],
        ctl.EV_ABS: [
            (ctl.ABS_MT_POSITION_X, AbsInfo(0, 0, 1919, 0, 0, 0)),
            (ctl.ABS_MT_POSITION_Y, AbsInfo(0, 0, 1079, 0, 0, 0)),
        ],
    },
}
KEYBOARD = {"name": "Some keyboard", "phys": "usb-x/input0", "caps": {ctl.EV_KEY: [30, 31]}}


@pytest.fixture
def fake_evdev(monkeypatch):
    present: list[str] = []
    mod = types.ModuleType("evdev")
    mod.list_devices = lambda: list(present)
    mod.InputDevice = FakeDevice
    monkeypatch.setitem(sys.modules, "evdev", mod)
    FakeDevice.registry = {}

    def plug(path, spec):
        FakeDevice.registry[path] = spec
        present.append(path)

    def unplug(path):
        present.remove(path)

    return plug, unplug


async def test_dualsense_devices_are_grouped(fake_evdev):
    plug, _ = fake_evdev
    plug("/dev/input/event3", TOUCH)
    plug("/dev/input/event1", GAMEPAD)
    plug("/dev/input/event2", MOTION)
    changes = []
    m = ctl.ControllerManager(on_change=lambda: changes.append(1))
    m.scan()
    assert list(m.controllers) == [MAC]
    c = m.controllers[MAC]
    assert c.model == "054c:0ce6"
    assert c.motion is not None and c.touchpad is not None
    assert c.raw.rest[2] == 0 and c.raw.rest[0] == 128  # trigger rests at 0, stick in the middle
    assert changes == [1]
    for t in c._tasks:
        t.cancel()


async def test_sensors_before_gamepad_are_retried(fake_evdev):
    plug, _ = fake_evdev
    plug("/dev/input/event2", MOTION)
    plug("/dev/input/event3", TOUCH)
    plug("/dev/input/event9", KEYBOARD)
    m = ctl.ControllerManager()
    m.scan()
    assert m.controllers == {}
    plug("/dev/input/event1", GAMEPAD)  # the gamepad shows up a moment later
    m.scan()
    c = m.controllers[MAC]
    assert c.motion is not None and c.touchpad is not None
    assert "/dev/input/event9" in m._known_paths  # a keyboard isn't retried forever
    for t in c._tasks:
        t.cancel()


async def test_disconnect_frees_everything(fake_evdev):
    plug, _ = fake_evdev
    plug("/dev/input/event1", GAMEPAD)
    plug("/dev/input/event2", MOTION)
    m = ctl.ControllerManager()
    m.scan()
    c = m.controllers[MAC]
    await asyncio.sleep(0)  # readers start
    c.gamepad.gone.set()  # the controller turns off
    for _ in range(5):
        await asyncio.sleep(0)
    assert m.controllers == {}
    assert c.gamepad.closed and c.motion.closed
    assert "/dev/input/event1" not in m._known_paths


def test_is_gamepad():
    assert ctl.is_gamepad({ctl.EV_KEY: [0x130], ctl.EV_ABS: [0, 1]})
    assert not ctl.is_gamepad({ctl.EV_KEY: [30], ctl.EV_ABS: [0]})
    assert not ctl.is_gamepad({ctl.EV_KEY: [0x130]})


async def test_reconnect_before_cleanup_takes_the_new_device(fake_evdev):
    plug, unplug = fake_evdev
    plug("/dev/input/event1", GAMEPAD)
    m = ctl.ControllerManager()
    m.scan()
    old = m.controllers[MAC]
    unplug("/dev/input/event1")
    plug("/dev/input/event5", GAMEPAD)  # same controller, new node, old one not cleaned up yet
    m.scan()
    new = m.controllers[MAC]
    assert new is not old and new.gamepad.path == "/dev/input/event5"
    assert old.gamepad.closed
    for t in new._tasks:
        t.cancel()


def test_stuck_controllers_are_the_silent_ones_with_motion():
    from types import SimpleNamespace

    from padmote.bt import STUCK_AFTER, stuck

    talking = SimpleNamespace(motion=object(), last_motion=100.0)
    silent = SimpleNamespace(motion=object(), last_motion=100.0 - STUCK_AFTER - 1)
    no_motion = SimpleNamespace(motion=None, last_motion=0.0)  # can't tell: leave alone
    assert stuck([talking, silent, no_motion], 100.0) == [silent]


async def test_radio_reset_turns_the_chip_off_and_on_at_most_once_a_minute(monkeypatch):
    from padmote import bt

    calls = []

    async def run(*args, timeout=15):
        calls.append(args)
        return ""

    async def nap(_):
        pass

    monkeypatch.setattr(bt, "_run", run)
    monkeypatch.setattr(bt, "_ctl", run)
    monkeypatch.setattr(bt.asyncio, "sleep", nap)

    async def powered():
        return True

    radio = bt.Radio()
    monkeypatch.setattr(radio, "power_on", powered)
    await radio.reset("hci0: command 0x2005 tx timeout")
    await radio.reset("again")  # too soon: once is enough
    assert calls == [("rfkill", "block", "bluetooth"), ("rfkill", "unblock", "bluetooth")]


async def test_radio_reset_reloads_the_driver_if_the_chip_still_doesnt_answer(monkeypatch, tmp_path):
    from padmote import bt

    async def run(*args, timeout=15):
        return ""

    async def nap(_):
        pass

    answers = iter([False, True])

    async def power_on():
        return next(answers)

    drv = tmp_path / "hci_uart_bcm"
    (drv / "serial0-0").mkdir(parents=True)
    monkeypatch.setattr(bt, "BCM_DRIVER", drv)
    monkeypatch.setattr(bt, "_run", run)
    monkeypatch.setattr(bt.asyncio, "sleep", nap)
    radio = bt.Radio()
    monkeypatch.setattr(radio, "power_on", power_on)
    await radio.reset("hci0: Opcode 0x0c03 failed: -110")
    assert (drv / "unbind").read_text() == "serial0-0" and (drv / "bind").read_text() == "serial0-0"


def test_stuck_kernel_lines():
    import re

    from padmote.bt import STUCK_KERNEL

    for line, stuck in [
        ("Bluetooth: hci0: command 0x2005 tx timeout", True),
        ("Bluetooth: hci0: link tx timeout", True),
        ("Bluetooth: hci0: Opcode 0x0c03 failed: -110", True),
        ("Bluetooth: hci0: BCM: features 0x2e", False),
    ]:
        assert bool(re.search(STUCK_KERNEL, line, re.I)) == stuck
