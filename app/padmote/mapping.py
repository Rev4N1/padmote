"""From any controller Linux understands to a DualShock 4 state.

A controller's raw state is what evdev reports: the keys held down and the
value of each absolute axis. A profile says what each physical input does:

    buttons:  input id -> DS4 button or macro, e.g. "key:304" -> "cross",
              "abs:16:-" -> "left" (d-pad as a hat), "abs:2:+" -> "l2"
    axes:     DS4 axis -> {"code": evdev ABS code, "invert": bool}
              for lx, ly, rx, ry and the analog triggers l2, r2

Input ids are strings so profiles are plain JSON. A profile is stored per
controller model (vendor:product), so every DS5 shares one remap.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .ds4 import BUTTONS, PadState

# evdev codes (linux/input-event-codes.h), so this module needs no evdev.
BTN_SOUTH, BTN_EAST, BTN_C, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x132, 0x133, 0x134
BTN_TL, BTN_TR, BTN_TL2, BTN_TR2 = 0x136, 0x137, 0x138, 0x139
BTN_SELECT, BTN_START, BTN_MODE, BTN_THUMBL, BTN_THUMBR = 0x13A, 0x13B, 0x13C, 0x13D, 0x13E
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 0x220, 0x221, 0x222, 0x223
BTN_LEFT = 0x110  # touchpad click on DualShock 4 / DualSense
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ = 0x00, 0x01, 0x02, 0x03, 0x04, 0x05
ABS_HAT0X, ABS_HAT0Y = 0x10, 0x11

# Macros: buttons that press a DS4 combination Fakemote reacts to.
MACROS = {
    "home": ("l3",),  # Fakemote: L3 is the Wii's HOME
    "switch_extension": ("l1", "l3"),  # Fakemote: Classic Controller <-> Nunchuk
    "pointer_mode": ("r1", "r3"),  # Fakemote: how the right stick/touchpad aims
}
# Shake: while held, the accelerometer swings hard, for games that want a
# shake (Mario Galaxy spin, NSMBW, Kirby...) on controllers without motion.
SHAKE = "shake"
TARGETS = BUTTONS + tuple(MACROS) + (SHAKE,)
AXES = ("lx", "ly", "rx", "ry", "l2", "r2")

# What each DS4 button becomes on the Wii, with Fakemote's mapping.
WII_LABELS = {
    "cross": "B",
    "circle": "A",
    "square": "Y",
    "triangle": "X",
    "l1": "L",
    "r1": "R",
    "l2": "ZL",
    "r2": "ZR",
    "share": "−",
    "options": "+",
    "l3": "HOME",
    "r3": "R3 (pointer combo)",
    "ps": "PS (unused)",
    "touchpad": "Touchpad click",
    "up": "D-pad up",
    "down": "D-pad down",
    "left": "D-pad left",
    "right": "D-pad right",
    "home": "HOME",
    "switch_extension": "Classic ⇄ Nunchuk",
    "pointer_mode": "Pointer mode",
    "shake": "Shake",
    "lx": "Left stick →",
    "ly": "Left stick ↓",
    "rx": "Right stick →",
    "ry": "Right stick ↓",
}

# Readable names for the physical inputs the remap page shows. Linux names
# buttons by position, so "South" is ✕ on PlayStation, A on Xbox, B on Nintendo.
_KEY_NAMES = {
    BTN_SOUTH: "South (✕/A)",
    BTN_EAST: "East (○/B)",
    BTN_NORTH: "North (△/Y)",
    BTN_WEST: "West (□/X)",
    BTN_C: "C",
    BTN_TL: "L1/LB",
    BTN_TR: "R1/RB",
    BTN_TL2: "L2/LT",
    BTN_TR2: "R2/RT",
    BTN_SELECT: "Select/Create/View",
    BTN_START: "Start/Options/Menu",
    BTN_MODE: "Home/PS/Xbox",
    BTN_THUMBL: "L3 (left stick click)",
    BTN_THUMBR: "R3 (right stick click)",
    BTN_DPAD_UP: "D-pad up",
    BTN_DPAD_DOWN: "D-pad down",
    BTN_DPAD_LEFT: "D-pad left",
    BTN_DPAD_RIGHT: "D-pad right",
    BTN_LEFT: "Touchpad click",
}
_ABS_NAMES = {
    ABS_X: "left stick X",
    ABS_Y: "left stick Y",
    ABS_Z: "L2/LT trigger",
    ABS_RX: "right stick X",
    ABS_RY: "right stick Y",
    ABS_RZ: "R2/RT trigger",
    ABS_HAT0X: "d-pad X",
    ABS_HAT0Y: "d-pad Y",
}
_HAT_DIRS = {
    (ABS_HAT0X, "-"): "D-pad left",
    (ABS_HAT0X, "+"): "D-pad right",
    (ABS_HAT0Y, "-"): "D-pad up",
    (ABS_HAT0Y, "+"): "D-pad down",
}


def input_label(input_id: str) -> str:
    """'key:304' -> 'South (✕/A)', 'abs:16:-' -> 'D-pad left', 'abs:2' -> 'L2/LT trigger'."""
    parts = input_id.split(":")
    try:
        code = int(parts[1])
    except (IndexError, ValueError):
        return input_id
    if parts[0] == "key":
        return _KEY_NAMES.get(code, f"button {code}")
    if parts[0] == "abs":
        if len(parts) == 3 and (code, parts[2]) in _HAT_DIRS:
            return _HAT_DIRS[(code, parts[2])]
        name = _ABS_NAMES.get(code, f"axis {code}")
        return name + (f" {parts[2]}" if len(parts) == 3 else "")
    return input_id


PRESS_THRESHOLD = 0.3  # of an axis's full range, moved from rest, counts as pressed


@dataclass
class AbsInfo:
    min: int
    max: int

    def norm(self, value: int) -> float:
        """-1.0 .. 1.0 (sticks, hats) or 0.0 .. 1.0 for one-sided axes."""
        span = self.max - self.min
        if span <= 0:
            return 0.0
        return (value - self.min) / span * 2.0 - 1.0


@dataclass
class RawState:
    keys: set[int] = field(default_factory=set)
    abs: dict[int, int] = field(default_factory=dict)
    absinfo: dict[int, AbsInfo] = field(default_factory=dict)
    # Where each axis sits untouched: the middle for sticks and hats, the
    # start for triggers. Taken from the first values the controller sends.
    rest: dict[int, int] = field(default_factory=dict)
    accel: tuple[float, float, float] | None = None
    touches: tuple = (None, None)

    def axis(self, code: int) -> float:
        info = self.absinfo.get(code)
        if info is None or code not in self.abs:
            return 0.0
        return info.norm(self.abs[code])

    def moved(self, code: int) -> float:
        """How far an axis is from rest, as a fraction of its range (signed)."""
        info = self.absinfo.get(code)
        if info is None or code not in self.abs or info.max <= info.min:
            return 0.0
        centred = info.min < 0 or code in (ABS_HAT0X, ABS_HAT0Y)
        rest = self.rest.get(code, (info.min + info.max) // 2 if centred else info.min)
        return (self.abs[code] - rest) / (info.max - info.min)

    def active_inputs(self) -> set[str]:
        """Every input id that counts as pressed right now."""
        out = {f"key:{k}" for k in self.keys}
        for code in self.abs:
            d = self.moved(code)
            if d >= PRESS_THRESHOLD:
                out.add(f"abs:{code}:+")
            elif d <= -PRESS_THRESHOLD:
                out.add(f"abs:{code}:-")
        return out


@dataclass
class Profile:
    buttons: dict[str, str] = field(default_factory=dict)
    axes: dict[str, dict] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"buttons": dict(self.buttons), "axes": {k: dict(v) for k, v in self.axes.items()}}

    @classmethod
    def from_json(cls, data: dict) -> Profile:
        buttons = {str(k): str(v) for k, v in data.get("buttons", {}).items() if v in TARGETS}
        axes = {}
        for k, v in data.get("axes", {}).items():
            if k in AXES and isinstance(v, dict) and isinstance(v.get("code"), int):
                axes[k] = {"code": v["code"], "invert": bool(v.get("invert", False))}
        return cls(buttons, axes)

    def bind_button(self, input_id: str, target: str) -> None:
        if target not in TARGETS:
            raise ValueError(f"unknown target {target}")
        # One physical input does one thing: drop what it did before, and
        # the old input of this target, so "press the button" replaces.
        self.buttons = {i: t for i, t in self.buttons.items() if i != input_id and t != target}
        self.buttons[input_id] = target

    def bind_axis(self, target: str, code: int, invert: bool) -> None:
        if target not in AXES:
            raise ValueError(f"unknown axis {target}")
        self.axes[target] = {"code": code, "invert": invert}


def default_profile(absinfo: dict[int, AbsInfo], keys: set[int]) -> Profile:
    """The standard Linux gamepad layout (DS4, DS5, Xbox, Switch Pro, 8BitDo...)."""
    buttons = {
        f"key:{BTN_SOUTH}": "cross",
        f"key:{BTN_EAST}": "circle",
        f"key:{BTN_WEST}": "square",
        f"key:{BTN_NORTH}": "triangle",
        f"key:{BTN_TL}": "l1",
        f"key:{BTN_TR}": "r1",
        f"key:{BTN_SELECT}": "share",
        f"key:{BTN_START}": "options",
        f"key:{BTN_MODE}": "home",
        f"key:{BTN_THUMBL}": "l3",
        f"key:{BTN_THUMBR}": "r3",
        f"key:{BTN_LEFT}": "touchpad",
        f"key:{BTN_DPAD_UP}": "up",
        f"key:{BTN_DPAD_DOWN}": "down",
        f"key:{BTN_DPAD_LEFT}": "left",
        f"key:{BTN_DPAD_RIGHT}": "right",
        f"abs:{ABS_HAT0X}:-": "left",
        f"abs:{ABS_HAT0X}:+": "right",
        f"abs:{ABS_HAT0Y}:-": "up",
        f"abs:{ABS_HAT0Y}:+": "down",
    }
    axes = {"lx": ABS_X, "ly": ABS_Y, "rx": ABS_RX, "ry": ABS_RY}
    has_triggers = ABS_Z in absinfo and ABS_RZ in absinfo and absinfo[ABS_Z].min >= 0
    if has_triggers:
        axes.update(l2=ABS_Z, r2=ABS_RZ)
    elif ABS_Z in absinfo and ABS_RZ in absinfo and ABS_RX not in absinfo:
        # Generic HID pads: right stick on Z/Rz, triggers as buttons.
        axes.update(rx=ABS_Z, ry=ABS_RZ)
    if BTN_TL2 in keys and not has_triggers:
        buttons[f"key:{BTN_TL2}"] = "l2"
        buttons[f"key:{BTN_TR2}"] = "r2"
    profile = Profile(buttons, {k: {"code": c, "invert": False} for k, c in axes.items() if c in absinfo})
    return profile


def to_pad(raw: RawState, profile: Profile, now: float | None = None) -> PadState:
    pad = PadState()
    pressed = raw.active_inputs()
    shaking = False
    for input_id, target in profile.buttons.items():
        if input_id in pressed:
            if target in MACROS:
                pad.buttons.update(MACROS[target])
            elif target == SHAKE:
                shaking = True
            else:
                pad.buttons.add(target)

    def stick(name: str) -> int:
        src = profile.axes.get(name)
        if not src:
            return 128
        v = raw.axis(src["code"])
        if src["invert"]:
            v = -v
        return max(0, min(255, int(round((v + 1.0) * 127.5))))

    pad.lx, pad.ly, pad.rx, pad.ry = stick("lx"), stick("ly"), stick("rx"), stick("ry")
    for name in ("l2", "r2"):
        analog = 0
        src = profile.axes.get(name)
        if src:
            v = raw.axis(src["code"])
            if src["invert"]:
                v = -v
            analog = max(0, min(255, int(round((v + 1.0) * 127.5))))
        if name in pad.buttons:
            analog = 255
        elif analog >= 128:
            pad.buttons.add(name)  # Fakemote reads ZL/ZR from the digital bits
        if name == "l2":
            pad.l2_analog = analog
        else:
            pad.r2_analog = analog
    if raw.accel is not None:
        pad.accel = raw.accel
    if shaking:
        # +3 g / -1 g, eight times a second: reads as a firm shake.
        up = int((time.monotonic() if now is None else now) * 16) % 2 == 0
        pad.accel = (0.0, 3.0 if up else -1.0, 0.0)
    pad.touches = raw.touches
    return pad


# Fakemote's touchpad pointer, measured on a Wii with the sensor bar set to
# "Above TV": the top of the touchpad lands a bit above the middle of the
# screen and its middle at the bottom (screen = 0.4 + 1.2 * touch). This
# undoes that, so the whole touchpad covers the whole screen.
ABOVE_OFFSET = 0.4
ABOVE_SCALE = 1.2
NUDGE_LIMIT = 0.5


def aim(touches: tuple, above: bool, nudge: float = 0.0) -> tuple:
    """Touch positions adjusted for where Fakemote puts the pointer.
    nudge moves it: negative = higher, in touchpad heights."""
    if not above and not nudge:
        return touches
    out = []
    for t in touches:
        if t is None:
            out.append(None)
            continue
        x, y = t
        if above:
            y = (y - ABOVE_OFFSET) / ABOVE_SCALE
        out.append((x, max(-1.0, min(1.0, y + nudge))))
    return tuple(out)


def capture_button(before: set[str], after: set[str]) -> str | None:
    """The input that was just pressed, comparing two active_inputs() sets."""
    new = sorted(after - before)
    keys = [i for i in new if i.startswith("key:")]
    return (keys or new or [None])[0]


def capture_axis(raw: RawState, candidates: set[int]) -> tuple[int, bool] | None:
    """The axis moved furthest from rest, and whether it moved negative.

    The page asks to move the stick right (for x) or down (for y), or to
    press a trigger, so a negative move means the axis is inverted."""
    best, best_delta = None, 0.0
    for code in candidates:
        delta = raw.moved(code)
        if abs(delta) > abs(best_delta):
            best, best_delta = code, delta
    if best is None or abs(best_delta) < PRESS_THRESHOLD:
        return None
    return best, best_delta < 0
