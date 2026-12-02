from padmote import mapping as m
from padmote.mapping import AbsInfo, Profile, RawState, default_profile, to_pad

# A DualSense as Linux's hid-playstation driver reports it.
DS5_ABS = {
    m.ABS_X: AbsInfo(0, 255),
    m.ABS_Y: AbsInfo(0, 255),
    m.ABS_RX: AbsInfo(0, 255),
    m.ABS_RY: AbsInfo(0, 255),
    m.ABS_Z: AbsInfo(0, 255),
    m.ABS_RZ: AbsInfo(0, 255),
    m.ABS_HAT0X: AbsInfo(-1, 1),
    m.ABS_HAT0Y: AbsInfo(-1, 1),
}
DS5_KEYS = {
    m.BTN_SOUTH,
    m.BTN_EAST,
    m.BTN_NORTH,
    m.BTN_WEST,
    m.BTN_TL,
    m.BTN_TR,
    m.BTN_TL2,
    m.BTN_TR2,
    m.BTN_SELECT,
    m.BTN_START,
    m.BTN_MODE,
    m.BTN_THUMBL,
    m.BTN_THUMBR,
}
REST = {
    m.ABS_X: 128,
    m.ABS_Y: 128,
    m.ABS_RX: 128,
    m.ABS_RY: 128,
    m.ABS_Z: 0,
    m.ABS_RZ: 0,
    m.ABS_HAT0X: 0,
    m.ABS_HAT0Y: 0,
}


def ds5(**abs_changes) -> RawState:
    raw = RawState(absinfo=dict(DS5_ABS), abs=dict(REST), rest=dict(REST))
    raw.abs.update(abs_changes)
    return raw


def test_rest_is_neutral():
    raw = ds5()
    pad = to_pad(raw, default_profile(raw.absinfo, DS5_KEYS))
    assert (pad.lx, pad.ly, pad.rx, pad.ry) == (128, 128, 128, 128)
    assert pad.l2_analog == 0 and pad.r2_analog == 0
    assert pad.buttons == set()
    assert raw.active_inputs() == set()


def test_default_face_buttons_follow_position():
    raw = ds5()
    raw.keys = {m.BTN_SOUTH, m.BTN_NORTH}
    pad = to_pad(raw, default_profile(raw.absinfo, DS5_KEYS))
    assert pad.buttons == {"cross", "triangle"}


def test_hat_becomes_dpad():
    raw = ds5()
    raw.abs[m.ABS_HAT0X] = -1
    raw.abs[m.ABS_HAT0Y] = 1
    pad = to_pad(raw, default_profile(raw.absinfo, DS5_KEYS))
    assert pad.buttons == {"left", "down"}


def test_analog_trigger_sets_digital_bit_past_half():
    raw = ds5()
    profile = default_profile(raw.absinfo, DS5_KEYS)
    assert profile.axes["l2"]["code"] == m.ABS_Z
    raw.abs[m.ABS_Z] = 100
    pad = to_pad(raw, profile)
    assert pad.l2_analog == 100 and "l2" not in pad.buttons
    raw.abs[m.ABS_Z] = 200
    pad = to_pad(raw, profile)
    assert pad.l2_analog == 200 and "l2" in pad.buttons


def test_home_button_is_l3_macro():
    raw = ds5()
    raw.keys = {m.BTN_MODE}
    assert to_pad(raw, default_profile(raw.absinfo, DS5_KEYS)).buttons == {"l3"}


def test_macros_press_combinations():
    p = Profile({"key:1": "switch_extension", "key:2": "pointer_mode"}, {})
    raw = RawState(keys={1})
    assert to_pad(raw, p).buttons == {"l1", "l3"}
    raw.keys = {2}
    assert to_pad(raw, p).buttons == {"r1", "r3"}


def test_shake_swings_the_accelerometer():
    p = Profile({"key:1": "shake"}, {})
    raw = RawState(keys={1}, accel=(0.0, 1.0, 0.0))
    a = to_pad(raw, p, now=0.0).accel
    b = to_pad(raw, p, now=1 / 16).accel
    assert {a[1], b[1]} == {3.0, -1.0}
    assert to_pad(raw, p, now=0.0).buttons == set()
    raw.keys = set()
    assert to_pad(raw, p, now=0.0).accel == (0.0, 1.0, 0.0)  # released: real motion again
    assert "shake" in m.TARGETS


def test_bind_button_replaces_old_binding():
    p = default_profile(DS5_ABS, DS5_KEYS)
    p.bind_button(f"key:{m.BTN_EAST}", "cross")  # circle now does B
    assert p.buttons[f"key:{m.BTN_EAST}"] == "cross"
    assert f"key:{m.BTN_SOUTH}" not in p.buttons  # old cross input freed
    assert "circle" not in p.buttons.values()


def test_inverted_axis():
    raw = ds5()
    p = default_profile(raw.absinfo, DS5_KEYS)
    p.bind_axis("ly", m.ABS_Y, True)
    raw.abs[m.ABS_Y] = 0  # pushed up
    assert to_pad(raw, p).ly == 255


def test_digital_triggers_without_analog_axes():
    absinfo = {m.ABS_X: AbsInfo(-32768, 32767), m.ABS_Y: AbsInfo(-32768, 32767)}
    p = default_profile(absinfo, {m.BTN_SOUTH, m.BTN_TL2, m.BTN_TR2})
    assert p.buttons[f"key:{m.BTN_TL2}"] == "l2"
    raw = RawState(keys={m.BTN_TL2}, absinfo=absinfo, abs={m.ABS_X: 0, m.ABS_Y: 0})
    pad = to_pad(raw, p)
    assert "l2" in pad.buttons and pad.l2_analog == 255


def test_signed_stick_centre():
    absinfo = {m.ABS_X: AbsInfo(-32768, 32767), m.ABS_Y: AbsInfo(-32768, 32767)}
    raw = RawState(absinfo=absinfo, abs={m.ABS_X: 0, m.ABS_Y: -32768})
    pad = to_pad(raw, default_profile(absinfo, set()))
    assert pad.lx in (127, 128) and pad.ly == 0


def test_capture_button_prefers_keys():
    before = set()
    after = {"abs:2:+", "key:305"}
    assert m.capture_button(before, after) == "key:305"
    assert m.capture_button({"key:305"}, {"key:305"}) is None


def test_capture_axis_and_direction():
    raw = ds5()
    raw.abs[m.ABS_RX] = 10  # moved left when asked to move right: inverted
    assert m.capture_axis(raw, {m.ABS_X, m.ABS_RX}) == (m.ABS_RX, True)
    raw.abs[m.ABS_RX] = 128
    assert m.capture_axis(raw, {m.ABS_X, m.ABS_RX}) is None


def test_trigger_counts_as_pressed_only_one_way():
    raw = ds5()
    raw.abs[m.ABS_Z] = 255
    assert f"abs:{m.ABS_Z}:+" in raw.active_inputs()


def test_input_labels():
    assert m.input_label(f"key:{m.BTN_SOUTH}") == "South (✕/A)"
    assert m.input_label(f"abs:{m.ABS_HAT0Y}:-") == "D-pad up"
    assert m.input_label(f"abs:{m.ABS_Z}") == "L2/LT trigger"
    assert m.input_label(f"abs:{m.ABS_RX}:+") == "right stick X +"
    assert m.input_label("key:999") == "button 999"
    assert m.input_label("nonsense") == "nonsense"


def test_profile_json_round_trip_drops_junk():
    p = Profile.from_json(
        {
            "buttons": {"key:1": "cross", "key:2": "nonsense"},
            "axes": {"lx": {"code": 0, "invert": True}, "zz": {"code": 1}},
        }
    )
    assert p.buttons == {"key:1": "cross"}
    assert p.axes == {"lx": {"code": 0, "invert": True}}
    assert Profile.from_json(p.to_json()).to_json() == p.to_json()


def test_aim_for_a_sensor_bar_above_the_tv():
    from padmote.mapping import ABOVE_OFFSET, ABOVE_SCALE, aim

    touches = ((0.2, 0.0), None)
    assert aim(touches, False) is touches  # nothing to do
    (x, y), none = aim(touches, True)
    assert x == 0.2 and none is None
    # Where Fakemote then puts it on screen (0 = top, 1 = bottom):
    for t in (0.0, 0.5, 1.0):
        y = aim(((0, t), None), True)[0][1]
        assert abs(ABOVE_OFFSET + ABOVE_SCALE * y - t) < 1e-9
    assert aim(((0, 0.5), None), False, -0.1)[0][1] == 0.4  # nudge: higher
    assert aim(((0, 0.0), None), True, -0.9)[0][1] == -1.0  # clamped
