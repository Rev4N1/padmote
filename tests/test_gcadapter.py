import os

from padmote import gadget, gcadapter
from padmote import mapping as m
from padmote.bridge import Bridge
from padmote.ds4 import PadState
from padmote.store import Store

from .test_web import FakeManager, make


def nintendont_port(report: bytes, chan: int) -> bytes:
    """What Nintendont reads for player `chan`: 9 bytes from offset chan * 9
    (MultiIn=3, MultiInValue=9), indexed like its controller file."""
    return report[chan * 9 : chan * 9 + 10]


def test_report_matches_nintendonts_adapter_file():
    buttons = {"cross", "triangle", "up", "options", "r1"}
    pad = PadState(lx=255, ly=0, rx=0, ry=255, l2_analog=255, r2_analog=10, buttons=buttons)
    r = gcadapter.encode([pad, None])
    assert len(r) == gcadapter.REPORT_LEN and r[0] == 0x21
    p = nintendont_port(r, 0)
    assert p[1] & 0x10  # connected
    assert p[2] == 0x01 | 0x08 | 0x80  # A=2,01  Y=2,08  Up=2,80
    assert p[3] == 0x01 | 0x02 | 0x08  # S=3,01  Z=3,02  L=3,08 (full press)
    assert (p[4], p[5], p[6], p[7]) == (255, 255, 0, 0)  # stick right+up, C-stick left+down
    assert (p[8], p[9]) == (255, 10)
    assert nintendont_port(r, 1)[1] & 0x10 == 0  # nothing on port 2
    quit_ = nintendont_port(gcadapter.encode([PadState(buttons={"ps"})]), 0)
    assert quit_[3] & 0x0F == 0x0F  # Power=3,0F: Nintendont's quit


def test_rumble_output():
    assert gcadapter.decode_output(bytes((0x11, 1, 0, 1, 0))) == [True, False, True, False]
    assert gcadapter.decode_output(bytes((0x13,))) is None


def test_gadget_in_gamecube_mode(tmp_path):
    configfs = tmp_path / "configfs"
    (configfs / "usb_gadget").mkdir(parents=True)
    (tmp_path / "udc" / "3f980000.usb").mkdir(parents=True)
    functions = gadget.create(2, configfs=configfs, sys_class_udc=tmp_path / "udc", mode=gadget.GAMECUBE)
    g = configfs / "usb_gadget" / "padmote"
    assert (g / "idVendor").read_text() == "0x057e"
    assert (g / "idProduct").read_text() == "0x0337"
    assert len(functions) == 1  # one adapter, a port per player
    assert (g / "max_speed").read_text() == "full-speed"  # like the real one
    assert (functions[0] / "report_length").read_text() == "37"
    assert (functions[0] / "report_desc").read_bytes() == gcadapter.report_descriptor()


def test_bridge_sends_all_players_in_one_report(tmp_path):
    _, wii_bridge, c, _, _ = make(tmp_path)
    manager = FakeManager()
    manager.controllers[c.id] = c
    r, w = os.pipe()
    os.set_blocking(r, False)
    node = tmp_path / "node"
    bridge = Bridge(Store(tmp_path), manager, [node], mode="gamecube")
    bridge.port.fd = w  # write end: what the Wii would read
    bridge.assign()
    c.raw.keys.add(m.BTN_SOUTH)  # cross
    bridge._tick_gamecube(0.0)
    report = os.read(r, 64)
    assert len(bridge.slots) == 2 and report[0] == 0x21
    assert nintendont_port(report, 0)[2] & 0x01  # A on player 1
    assert nintendont_port(report, 1)[1] == 0  # player 2: nobody
    os.close(r)
    os.close(w)
    bridge.port.fd = None


def test_create_options_held_switches_mode(tmp_path):
    _, bridge, c, _, _ = make(tmp_path)
    switched = []
    bridge.on_mode_switch = lambda: switched.append(True)
    held = PadState(buttons={"share", "options"})
    bridge._check_switch(c, held, 10.0)
    bridge._check_switch(c, held, 12.0)
    assert not switched
    bridge._check_switch(c, PadState(), 12.5)  # let go: starts over
    bridge._check_switch(c, held, 13.0)
    bridge._check_switch(c, held, 16.1)
    assert switched == [True]


def test_forced_players_keep_their_port_plugged_in(tmp_path):
    _, _, c, _, _ = make(tmp_path)
    manager = FakeManager()
    manager.controllers[c.id] = c
    for forced, port2 in ((None, 0x00), (2, 0x14)):
        r, w = os.pipe()
        bridge = Bridge(Store(tmp_path), manager, [tmp_path / "node"], mode="gamecube", forced=forced)
        bridge.port.fd = w
        bridge.assign()
        bridge._tick_gamecube(0.0)
        assert nintendont_port(os.read(r, 64), 1)[1] == port2
        os.close(r)
        os.close(w)
        bridge.port.fd = None
