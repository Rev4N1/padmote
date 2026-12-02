from padmote import bridge as b
from padmote.ds4 import PadState
from padmote.store import Store


class FakeController:
    id = "c1"

    def __init__(self):
        self.rumbles = []

    def rumble(self, small, large):
        self.rumbles.append((small, large))


class FakeManager:
    controllers = {}


def pad(*buttons):
    p = PadState()
    p.buttons = set(buttons)
    return p


def step(br, s, c, buttons, now, reading=True):
    """One tick of the Wii loop: what padmote sends, and the Wii reading it."""
    sent = br._fakemote_combos(s, pad(*buttons), now)
    s.host_reading = reading
    br._track_fakemote(s, c, sent if reading else None, now)
    return sent.buttons


def test_starts_classic_and_switches_once_per_press(tmp_path, monkeypatch):
    lights = []
    monkeypatch.setattr(b, "set_leds", lambda c, i, colour: lights.append(colour))
    br = b.Bridge(Store(tmp_path), FakeManager(), [None])
    s, c = br.slots[0], FakeController()

    # The Wii starts reading (a game loaded Fakemote): Nunchuk, then padmote
    # switches it to Classic by itself, without a buzz.
    assert step(br, s, c, [], 100.0) == set()
    assert s.extension == "nunchuk"
    assert step(br, s, c, [], 100.5) == set()
    assert step(br, s, c, [], 101.0) == {"l1", "l3"}
    assert s.extension == "classic" and lights[-1] == b.COLOURS["classic"] and not s.buzz
    assert step(br, s, c, [], 101.004) == set()  # let go after one report

    # L1 + L3 by hand never reaches Fakemote.
    assert step(br, s, c, ["l1", "l3"], 102.0) == {"l1"}
    assert s.extension == "classic"

    # L1 + Create + R3, held: exactly one switch, buttons kept from the game.
    t = 103.0
    assert step(br, s, c, ["l1", "share", "r3"], t) == {"l1", "l3"}
    assert s.extension == "nunchuk" and len(s.buzz) == 1
    for k in range(1, 300):
        assert step(br, s, c, ["l1", "share", "r3"], t + k * 0.004) == set()
    assert s.extension == "nunchuk"
    step(br, s, c, [], t + 2)

    # The Wii can't take the report yet: padmote keeps it until it can.
    t = 106.0
    assert step(br, s, c, ["r1", "options", "l3"], t, reading=False) == {"r1", "r3"}
    assert step(br, s, c, ["r1", "options", "l3"], t + 0.004) == {"r1", "r3"}
    assert step(br, s, c, ["r1", "options", "l3"], t + 0.008) == set()
    assert s.extension == "nunchuk"  # pointer mode doesn't change it
    assert b.POINTER_MODES[s.pointer] == "stick moves" and len(s.buzz) == 2  # mode 2: two buzzes
    assert br.info(s) == {"light": "#ffffff", "extension": "nunchuk", "pointer": "stick moves"}

    # A game starting reloads Fakemote: Nunchuk, then Classic again.
    step(br, s, c, [], 110.0, reading=False)
    step(br, s, c, [], 112.0)
    assert s.extension == "nunchuk" and s.pointer == 0
    assert step(br, s, c, [], 113.0) == {"l1", "l3"} and s.extension == "classic"


def test_remapped_button_switches(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "set_leds", lambda c, i, colour: None)
    br = b.Bridge(Store(tmp_path), FakeManager(), [None])
    s, c = br.slots[0], FakeController()
    s.stopped_since, s.host_reading = None, True
    assert step(br, s, c, ["switch_extension", "cross"], 0.0) == {"l1", "l3", "cross"}
    assert s.extension == "classic"


def test_gamecube_mode_is_purple(tmp_path):
    br = b.Bridge(Store(tmp_path), FakeManager(), [None], mode="gamecube")
    assert br.colour(br.slots[0]) == b.COLOURS["gamecube"]


def test_buzz_plays_then_gives_the_wii_its_rumble_back(tmp_path):
    br = b.Bridge(Store(tmp_path), FakeManager(), [None])
    s, c = br.slots[0], FakeController()
    s.rumble = (10, 20)
    s.buzz = [(0.0, 0.15), (0.3, 0.45)]
    for t in (0.0, 0.1, 0.2, 0.3, 0.5):
        br._buzz(s, c, t)
    assert c.rumbles == [b.PULSE_RUMBLE, (10, 20), b.PULSE_RUMBLE, (10, 20)] and not s.buzz
