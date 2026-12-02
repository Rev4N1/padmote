import struct

from padmote import ds4
from padmote.ds4 import PadState, encode


def test_neutral_report():
    r = encode(PadState(), 0)
    assert len(r) == 64
    assert r[0] == 0x01
    assert r[1:5] == bytes([128, 128, 128, 128])
    assert r[5] == 0x08  # d-pad released, no face buttons
    assert r[6] == 0 and r[7] == 0
    assert r[8] == 0 and r[9] == 0
    assert r[35] & 0x80 and r[39] & 0x80  # no fingers on the touchpad
    assert struct.unpack_from("<hhh", r, 19) == (0, 8192, 0)  # 1 g, resting


def test_face_buttons_and_dpad_share_byte_5():
    r = encode(PadState(buttons={"cross", "triangle", "up", "right"}), 0)
    assert r[5] & 0x0F == 1  # up-right
    assert r[5] & 0xF0 == 0x20 | 0x80  # cross, triangle


def test_every_dpad_direction():
    cases = {
        (): 8,
        ("up",): 0,
        ("up", "right"): 1,
        ("right",): 2,
        ("down", "right"): 3,
        ("down",): 4,
        ("down", "left"): 5,
        ("left",): 6,
        ("up", "left"): 7,
        ("up", "down"): 8,
    }  # impossible combination: released
    for buttons, hat in cases.items():
        assert encode(PadState(buttons=set(buttons)), 0)[5] & 0x0F == hat, buttons


def test_shoulder_and_system_buttons():
    r = encode(PadState(buttons={"l1", "r2", "share", "options", "l3", "r3", "ps", "touchpad"}), 5)
    assert r[6] == 0x01 | 0x08 | 0x10 | 0x20 | 0x40 | 0x80
    assert r[7] & 0x03 == 0x03
    assert r[7] >> 2 == 5  # counter


def test_counter_wraps_in_six_bits():
    assert encode(PadState(), 64)[7] >> 2 == 0
    assert encode(PadState(), 65)[7] >> 2 == 1


def test_sticks_and_triggers_are_clamped():
    r = encode(PadState(lx=-5, ly=300, rx=0, ry=255, l2_analog=999, r2_analog=-1), 0)
    assert r[1:5] == bytes([0, 255, 0, 255])
    assert r[8] == 255 and r[9] == 0


def test_touch_encoding_matches_fakemote_parser():
    """Fakemote reads x = lo | (hi & 0x0f) << 8, y = (byte >> 4) | next << 4."""
    r = encode(PadState(touches=((1.0, 1.0), (0.5, 0.25))), 0)
    f1 = r[35:39]
    assert f1[0] & 0x80 == 0
    x = f1[1] | ((f1[2] & 0x0F) << 8)
    y = (f1[2] >> 4) | (f1[3] << 4)
    assert (x, y) == (ds4.TOUCH_W - 1, ds4.TOUCH_H - 1)
    f2 = r[39:43]
    assert f2[0] & 0x80 == 0
    assert f2[1] | ((f2[2] & 0x0F) << 8) == round(0.5 * (ds4.TOUCH_W - 1))


def test_timestamp_and_comparison():
    assert struct.unpack_from("<H", encode(PadState(), 1, 0x1234), 10) == (0x1234,)
    # With counter and timestamp left at 0, equal states encode equal.
    assert encode(PadState(buttons={"cross"}), 0) == encode(PadState(buttons={"cross"}), 0)
    assert 0 <= ds4.timestamp_now() <= 0xFFFF


def test_accelerometer_scale():
    r = encode(PadState(accel=(0.5, -1.0, 2.0)), 0)
    assert struct.unpack_from("<hhh", r, 19) == (4096, -8192, 16384)


def test_decode_output_report():
    report = bytes([0x05, 0x03, 0, 0, 10, 200, 1, 2, 3]) + bytes(23)
    assert ds4.decode_output(report) == (10, 200, (1, 2, 3))
    assert ds4.decode_output(b"\x01" + bytes(40)) is None
    assert ds4.decode_output(b"\x05") is None


def _parse_descriptor(d: bytes):
    """Minimal HID descriptor walk: total bits per report id and direction."""
    i, size, count, rid = 0, 0, 0, 0
    totals = {}
    while i < len(d):
        prefix = d[i]
        n = {0: 0, 1: 1, 2: 2, 3: 4}[prefix & 3]
        data = int.from_bytes(d[i + 1 : i + 1 + n], "little")
        tag = prefix & 0xFC
        if tag == 0x74:
            size = data
        elif tag == 0x94:
            count = data
        elif tag == 0x84:
            rid = data
        elif tag in (0x80, 0x90):
            key = (rid, "in" if tag == 0x80 else "out")
            totals[key] = totals.get(key, 0) + size * count
        i += 1 + n
    return totals


def test_descriptor_report_sizes():
    totals = _parse_descriptor(ds4.report_descriptor())
    assert totals[(1, "in")] == 63 * 8  # + report id = 64 bytes
    assert totals[(5, "out")] == 31 * 8  # + report id = 32 bytes
    assert ds4.report_descriptor()[-1] == 0xC0


def fakemote_y(report: bytes) -> int:
    """What Fakemote's DS4 driver stores for finger 1's y: s16(y * 0x7fff / 940)."""
    f = report[35:39]
    row = (f[2] >> 4) | (f[3] << 4)
    v = row * 0x7FFF // 940
    return v - 0x10000 if v >= 0x8000 else v


def test_touch_above_the_top_edge_wraps_to_negative_in_fakemote():
    assert fakemote_y(encode(PadState(touches=((0.5, 0.0), None)), 0)) == 0
    for want in (-0.05, -0.33, -0.6, -1.0):
        got = fakemote_y(encode(PadState(touches=((0.5, want), None)), 0)) / 0x7FFF
        assert got < 0 and abs(got - want) < 0.002, (want, got)
    # Further up never wraps back round to the bottom.
    assert fakemote_y(encode(PadState(touches=((0.5, -5.0), None)), 0)) < 0
