"""The USB DualShock 4 the Wii side sees: its HID descriptor and input report.

The layout matches a real DS4 (CUH-ZCT1x, 054c:05c4) on USB, which is what
Fakemote's driver (embedded-game-controller, hid_drivers/sony_ds4.c) and
Nintendont's 054C_05C4.ini read:

    0      report id 0x01
    1-4    left x, left y, right x, right y   (0..255, 128 = centre, y down)
    5      bits 0-3 d-pad (0 = up, clockwise, 8 = none), 4 square, 5 cross,
           6 circle, 7 triangle
    6      0 L1, 1 R1, 2 L2, 3 R2, 4 share, 5 options, 6 L3, 7 R3
    7      0 PS, 1 touchpad click, 2-7 report counter
    8, 9   L2, R2 analog
    10-11  timestamp, 12 temperature
    13-18  gyro (le16)        19-24  accelerometer x, y, z (le16, 8192 = 1 g)
    30     status: cable + battery level
    33     touch packets, 34 packet counter
    35-38  finger 1: bit 7 = NOT touching, bits 0-6 id; x 12 bits, y 12 bits
    39-42  finger 2
"""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field

VENDOR_ID = 0x054C
PRODUCT_ID = 0x05C4
REPORT_LEN = 64
OUTPUT_REPORT_ID = 0x05

TOUCH_W = 1920
TOUCH_H = 942
ACCEL_PER_G = 8192

# Button names, as used in mappings and the web page.
BUTTONS = (
    "cross",
    "circle",
    "square",
    "triangle",
    "l1",
    "r1",
    "l2",
    "r2",
    "share",
    "options",
    "l3",
    "r3",
    "ps",
    "touchpad",
    "up",
    "down",
    "left",
    "right",
)

_BYTE5 = {"square": 0x10, "cross": 0x20, "circle": 0x40, "triangle": 0x80}
_BYTE6 = {"l1": 0x01, "r1": 0x02, "l2": 0x04, "r2": 0x08, "share": 0x10, "options": 0x20, "l3": 0x40, "r3": 0x80}
_BYTE7 = {"ps": 0x01, "touchpad": 0x02}

# (up, right, down, left) -> hat value
_HAT = {
    (1, 0, 0, 0): 0,
    (1, 1, 0, 0): 1,
    (0, 1, 0, 0): 2,
    (0, 1, 1, 0): 3,
    (0, 0, 1, 0): 4,
    (0, 0, 1, 1): 5,
    (0, 0, 0, 1): 6,
    (1, 0, 0, 1): 7,
}


@dataclass
class PadState:
    """One controller's state, already in DS4 terms."""

    lx: int = 128
    ly: int = 128
    rx: int = 128
    ry: int = 128
    l2_analog: int = 0
    r2_analog: int = 0
    buttons: set[str] = field(default_factory=set)
    accel: tuple[float, float, float] = (0.0, 1.0, 0.0)  # in g; 1 g down = resting flat
    gyro: tuple[float, float, float] = (0.0, 0.0, 0.0)  # raw DS4 units
    # Up to two touches, each (x, y) in 0.0-1.0 (y may go below 0: above the
    # top edge, see _touch_row), or None.
    touches: tuple[tuple[float, float] | None, tuple[float, float] | None] = (None, None)


def hat_value(buttons: set[str]) -> int:
    key = tuple(int(b in buttons) for b in ("up", "right", "down", "left"))
    return _HAT.get(key, 8)


def _clamp(v: float, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(v))))


def _bits(buttons: set[str], table: dict[str, int]) -> int:
    out = 0
    for name, bit in table.items():
        if name in buttons:
            out |= bit
    return out


# Fakemote's DS4 driver turns y into a signed 16-bit value, y * 0x7fff / 940.
# Rows past the bottom edge (941-1880) wrap to negative values there, which
# put the pointer above the top edge: how padmote reaches the top of the
# screen when Fakemote's own aim falls short (aim settings, mapping.aim).
FM_TOUCH_H = 940
FM_TOUCH_RES = 0x7FFF


def _touch_row(y: float) -> int:
    """Touch row for y in -1.0..1.0, where below 0 means above the top edge."""
    if y >= 0:
        return _clamp(y * (TOUCH_H - 1), 0, TOUCH_H - 1)
    want = max(-FM_TOUCH_RES, int(round(y * FM_TOUCH_RES)))  # the negative value Fakemote should see
    row = -(-(want + 0x10000) * FM_TOUCH_H // FM_TOUCH_RES)  # ceil: the smallest row that wraps to it
    return _clamp(row, FM_TOUCH_H + 1, 2 * FM_TOUCH_H)


def _touch(t: tuple[float, float] | None, finger_id: int) -> bytes:
    if t is None:
        return bytes((0x80 | (finger_id & 0x7F), 0, 0, 0))
    x = _clamp(t[0] * (TOUCH_W - 1), 0, TOUCH_W - 1)
    y = _touch_row(t[1])
    return bytes((finger_id & 0x7F, x & 0xFF, ((x >> 8) & 0x0F) | ((y & 0x0F) << 4), (y >> 4) & 0xFF))


def timestamp_now() -> int:
    """A DS4 report timestamp: units of 1/187500 s (5.33 us), wrapping at 16 bits."""
    return int(time.monotonic() * 187500) & 0xFFFF


def encode(state: PadState, counter: int, timestamp: int = 0) -> bytes:
    """The 64-byte input report 0x01 for this state. counter and timestamp
    change on every report sent; leave them 0 to compare two states."""
    b = state.buttons
    r = bytearray(REPORT_LEN)
    r[0] = 0x01
    r[1] = _clamp(state.lx, 0, 255)
    r[2] = _clamp(state.ly, 0, 255)
    r[3] = _clamp(state.rx, 0, 255)
    r[4] = _clamp(state.ry, 0, 255)
    r[5] = hat_value(b) | _bits(b, _BYTE5)
    r[6] = _bits(b, _BYTE6)
    r[7] = ((counter & 0x3F) << 2) | _bits(b, _BYTE7)
    r[8] = _clamp(state.l2_analog, 0, 255)
    r[9] = _clamp(state.r2_analog, 0, 255)
    struct.pack_into("<H", r, 10, timestamp & 0xFFFF)
    r[12] = 0x18
    struct.pack_into("<hhh", r, 13, *(_clamp(g, -32768, 32767) for g in state.gyro))
    struct.pack_into("<hhh", r, 19, *(_clamp(a * ACCEL_PER_G, -32768, 32767) for a in state.accel))
    r[30] = 0x1B  # cable plugged in, battery full
    r[33] = 0x01
    r[34] = counter & 0xFF
    r[35:39] = _touch(state.touches[0], 1)
    r[39:43] = _touch(state.touches[1], 2)
    return bytes(r)


def decode_output(report: bytes) -> tuple[int, int, tuple[int, int, int]] | None:
    """Rumble (small, large: 0-255) and light bar RGB from an output report 0x05."""
    if len(report) < 9 or report[0] != OUTPUT_REPORT_ID:
        return None
    return report[4], report[5], (report[6], report[7], report[8])


def _item(tag: int, *data: int) -> bytes:
    size = {0: 0, 1: 1, 2: 2}[len(data)]
    return bytes((tag | size, *data))


def report_descriptor() -> bytes:
    """HID report descriptor: report 0x01 = 63 bytes in, report 0x05 = 31 bytes out.

    The same shape as a real DS4's (gamepad, 4 axes, hat, 14 buttons, 6-bit
    counter, 2 triggers, vendor data), without its feature reports, which
    neither Fakemote nor Nintendont asks for.
    """
    usage_page, usage, collection, end = 0x04, 0x08, 0xA0, 0xC0
    report_id, report_size, report_count = 0x84, 0x74, 0x94
    logical_min, logical_max = 0x14, 0x24
    physical_min, physical_max, unit = 0x34, 0x44, 0x64
    usage_min, usage_max = 0x18, 0x28
    inp, out = 0x80, 0x90
    d = b"".join(
        [
            _item(usage_page, 0x01),
            _item(usage, 0x05),
            _item(collection, 0x01),
            _item(report_id, 0x01),
            # Sticks: X, Y, Z, Rz - 4 bytes
            _item(usage, 0x30),
            _item(usage, 0x31),
            _item(usage, 0x32),
            _item(usage, 0x35),
            _item(logical_min, 0x00),
            _item(logical_max, 0xFF, 0x00),
            _item(report_size, 8),
            _item(report_count, 4),
            _item(inp, 0x02),
            # Hat switch - 4 bits, null state 8
            _item(usage, 0x39),
            _item(logical_max, 7),
            _item(physical_min, 0),
            _item(physical_max, 0x3B, 0x01),
            _item(unit, 0x14),
            _item(report_size, 4),
            _item(report_count, 1),
            _item(inp, 0x42),
            _item(unit, 0x00),
            # 14 buttons
            _item(usage_page, 0x09),
            _item(usage_min, 1),
            _item(usage_max, 14),
            _item(logical_max, 1),
            _item(report_size, 1),
            _item(report_count, 14),
            _item(inp, 0x02),
            # 6-bit counter
            bytes((0x06, 0x00, 0xFF)),
            _item(usage, 0x20),
            _item(logical_max, 0x3F),
            _item(report_size, 6),
            _item(report_count, 1),
            _item(inp, 0x02),
            # Triggers: Rx, Ry - 2 bytes
            _item(usage_page, 0x01),
            _item(usage, 0x33),
            _item(usage, 0x34),
            _item(logical_max, 0xFF, 0x00),
            _item(report_size, 8),
            _item(report_count, 2),
            _item(inp, 0x02),
            # Vendor data - 54 bytes (timestamp, motion, touch, ...)
            bytes((0x06, 0x00, 0xFF)),
            _item(usage, 0x21),
            _item(report_count, 54),
            _item(inp, 0x02),
            # Output report 0x05: rumble + light bar, 31 bytes
            _item(report_id, OUTPUT_REPORT_ID),
            _item(usage, 0x22),
            _item(report_count, 31),
            _item(out, 0x02),
            bytes((end,)),
        ]
    )
    return d
