"""Nintendo's Wii U GameCube controller adapter (057e:0337), as padmote
presents it in GameCube mode: one USB device, up to 4 controller ports.

Nintendont reads this adapter by itself (its controller file
controller_Nintendo_Wii_U_GameCube_Adapter.ini, MultiIn=3): port 1 becomes the
first GameCube port with no real controller in it, port 2 the next, and so on.
Wii games don't read USB GameCube adapters; they need Wii mode (Fakemote).

Input report, 37 bytes:
    0      0x21
    1+9n   port n: status - 0x10 controller plugged in, 0x04 rumble power
    2+9n   A 01, B 02, X 04, Y 08, left 10, right 20, down 40, up 80
    3+9n   Start 01, Z 02, R 04, L 08 (all four = Nintendont's "quit game")
    4+9n   stick X, 5+9n stick Y (up = 255), 6/7+9n C-stick X/Y
    8+9n   L analog, 9+9n R analog
Output from the host: 0x13 (start reporting), 0x11 + 4 bytes (rumble per port).
"""

from __future__ import annotations

from .ds4 import PadState, _item

VENDOR_ID = 0x057E
PRODUCT_ID = 0x0337
REPORT_LEN = 37
PORTS = 4

STATUS_CONNECTED = 0x14  # wired controller, with rumble power

# padmote's buttons (DS4 names: the remap page and profiles use them)
# -> GameCube, by position: cross = A (bottom), square = B, circle = X, triangle = Y.
_B1 = {"cross": 0x01, "square": 0x02, "circle": 0x04, "triangle": 0x08,
       "left": 0x10, "right": 0x20, "down": 0x40, "up": 0x80}  # fmt: skip
START, Z, R, L = 0x01, 0x02, 0x04, 0x08
QUIT = START | Z | R | L  # Nintendont's exit combo; PS sends it
TRIGGER_CLICK = 240  # analog value where the GameCube's L/R click in


def report_descriptor() -> bytes:
    """Vendor-defined: report 0x21 in (36 bytes), 0x11 and 0x13 out. Nintendont
    doesn't read it; it is there so the device is a well-formed HID device."""
    usage, collection, end = 0x08, 0xA0, 0xC0
    report_id, report_size, report_count = 0x84, 0x74, 0x94
    logical_min, logical_max = 0x14, 0x24
    inp, out = 0x80, 0x90
    return b"".join(
        [
            bytes((0x06, 0x00, 0xFF)),  # usage page: vendor 0xFF00
            _item(usage, 0x01),
            _item(collection, 0x01),
            _item(logical_min, 0x00),
            _item(logical_max, 0xFF, 0x00),
            _item(report_size, 8),
            _item(report_id, 0x21),
            _item(usage, 0x01),
            _item(report_count, REPORT_LEN - 1),
            _item(inp, 0x02),
            _item(report_id, 0x11),
            _item(usage, 0x02),
            _item(report_count, PORTS),
            _item(out, 0x02),
            _item(report_id, 0x13),
            _item(usage, 0x03),
            _item(report_count, 1),
            _item(out, 0x02),
            bytes((end,)),
        ]
    )


def _port(pad: PadState) -> bytes:
    b = pad.buttons
    b1 = 0
    for name, bit in _B1.items():
        if name in b:
            b1 |= bit
    b2 = 0
    if "options" in b:
        b2 |= START
    if "r1" in b or "l1" in b:
        b2 |= Z
    if pad.r2_analog >= TRIGGER_CLICK:
        b2 |= R
    if pad.l2_analog >= TRIGGER_CLICK:
        b2 |= L
    if "ps" in b:
        b2 |= QUIT
    return bytes(
        (
            STATUS_CONNECTED,
            b1,
            b2,
            pad.lx,
            255 - pad.ly,  # DS4: down = 255; GameCube: up = 255
            pad.rx,
            255 - pad.ry,
            pad.l2_analog,
            pad.r2_analog,
        )
    )


def encode(pads: list[PadState | None]) -> bytes:
    """The adapter's report: one entry per port, None = nothing plugged in."""
    r = bytearray(REPORT_LEN)
    r[0] = 0x21
    for n, pad in enumerate(pads[:PORTS]):
        if pad is not None:
            r[1 + 9 * n : 10 + 9 * n] = _port(pad)
    return bytes(r)


def decode_output(data: bytes) -> list[bool] | None:
    """Rumble on/off per port from a 0x11 report; None for anything else."""
    if len(data) >= 1 + PORTS and data[0] == 0x11:
        return [bool(data[1 + n] & 1) for n in range(PORTS)]
    return None
