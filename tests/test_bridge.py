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


def test_follows_fakemotes_nunchuk_classic_switch(tmp_path, monkeypatch):
    lights = []
    monkeypatch.setattr(b, "set_leds", lambda c, i, colour: lights.append(colour))
    br = b.Bridge(Store(tmp_path), FakeManager(), [None])
    s, c = br.slots[0], FakeController()
    s.host_reading = True
    assert s.extension == "nunchuk" and br.colour(s) == b.COLOURS["nunchuk"]

    br._track_extension(s, c, pad("l1"), 0.0)
    br._track_extension(s, c, pad("l1", "l3"), 0.1)  # goes down together: switch
    assert s.extension == "classic" and lights == [b.COLOURS["classic"]] and c.rumbles
    br._track_extension(s, c, pad("l1", "l3", "cross"), 0.2)  # still held: once only
    assert s.extension == "classic" and len(lights) == 1
    br._track_extension(s, c, pad(), 0.3)

    s.host_reading = False  # the Wii stops reading for a moment: no change
    br._track_extension(s, c, pad(), 0.4)
    s.host_reading = True
    br._track_extension(s, c, pad(), 0.6)
    assert s.extension == "classic"

    s.host_reading = False  # a game starting reloads Fakemote: Nunchuk again
    br._track_extension(s, c, pad(), 1.0)
    s.host_reading = True
    br._track_extension(s, c, pad(), 1.0 + b.FAKEMOTE_RESTART)
    assert s.extension == "nunchuk" and lights[-1] == b.COLOURS["nunchuk"]


def test_gamecube_mode_is_purple(tmp_path):
    br = b.Bridge(Store(tmp_path), FakeManager(), [None], mode="gamecube")
    assert br.colour(br.slots[0]) == b.COLOURS["gamecube"]
