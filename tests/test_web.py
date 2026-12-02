import asyncio

from padmote import mapping as m
from padmote.bridge import Bridge
from padmote.controllers import Controller
from padmote.store import Store
from padmote.web import make_app


class FakeDevice:
    path = "/dev/input/event99"

    def capabilities(self, absinfo=False):
        return {1: [m.BTN_SOUTH, m.BTN_EAST]}


class FakeManager:
    def __init__(self):
        self.controllers = {}


class FakePairing:
    def __init__(self):
        self.started = False

    def start(self):
        self.started = True

    def info(self):
        return {"status": "searching" if self.started else "idle", "message": ""}


def make(tmp_path):
    manager = FakeManager()
    c = Controller(
        id="AA:BB:CC:DD:EE:FF", name="DualSense Wireless Controller", model="054c:0ce6", gamepad=FakeDevice()
    )
    c.raw.absinfo = {m.ABS_X: m.AbsInfo(0, 255), m.ABS_Y: m.AbsInfo(0, 255)}
    c.raw.abs = {m.ABS_X: 128, m.ABS_Y: 128}
    c.raw.rest = dict(c.raw.abs)
    manager.controllers[c.id] = c
    bridge = Bridge(Store(tmp_path), manager, [None, None])
    bridge.assign()
    pairing = FakePairing()
    restarted = []
    app = make_app(bridge, pairing, tmp_path, lambda: restarted.append(True))
    return app, bridge, c, pairing, restarted


async def test_status_lists_players(aiohttp_client, tmp_path):
    app, _, c, _, _ = make(tmp_path)
    client = await aiohttp_client(app)
    data = await (await client.get("/api/status")).json()
    assert data["pads"] == "auto" and data["players"] == 2
    assert data["slots"][0]["controller"]["id"] == c.id
    assert data["slots"][1]["controller"] is None
    assert data["controllers"][0]["slot"] == 0


async def test_capture_binds_next_press(aiohttp_client, tmp_path):
    app, bridge, c, _, _ = make(tmp_path)
    client = await aiohttp_client(app)

    async def press_later():
        await asyncio.sleep(0.1)
        c.raw.keys.add(m.BTN_EAST)

    task = asyncio.ensure_future(press_later())
    r = await client.post(f"/api/profile/{c.id}/capture", json={"target": "cross"})
    await task
    data = await r.json()
    assert r.status == 200, data
    assert data["input"] == "East (○/B)"
    assert data["profile"]["labels"][f"key:{m.BTN_EAST}"] == "East (○/B)"
    assert Store(tmp_path).profile("054c:0ce6").buttons[f"key:{m.BTN_EAST}"] == "cross"
    assert c.id not in bridge.capturing


async def test_capture_axis_with_inversion(aiohttp_client, tmp_path):
    app, _, c, _, _ = make(tmp_path)
    client = await aiohttp_client(app)

    async def move_later():
        await asyncio.sleep(0.1)
        c.raw.abs[m.ABS_Y] = 0  # moved up when asked to move down

    task = asyncio.ensure_future(move_later())
    r = await client.post(f"/api/profile/{c.id}/capture", json={"target": "ly"})
    await task
    data = await r.json()
    assert data["profile"]["axes"]["ly"] == {"code": m.ABS_Y, "invert": True}


async def test_unknown_controller_and_target(aiohttp_client, tmp_path):
    app, _, c, _, _ = make(tmp_path)
    client = await aiohttp_client(app)
    assert (await client.get("/api/profile/nope")).status == 404
    r = await client.post(f"/api/profile/{c.id}/capture", json={"target": "self_destruct"})
    assert r.status == 400


async def test_settings_restart(aiohttp_client, tmp_path):
    app, _, _, _, restarted = make(tmp_path)
    client = await aiohttp_client(app)
    assert (await client.post("/api/settings", json={"pads": 3})).status == 400
    assert (await client.post("/api/settings", json={"mode": "n64"})).status == 400
    r = await client.post("/api/settings", json={"pads": 2, "mode": "wii"})
    assert (await r.json())["restarting"]
    await asyncio.sleep(0.7)
    s = Store(tmp_path).settings()
    assert restarted and s["pads"] == 2 and s["mode"] == "wii"


async def test_auto_update_setting_no_restart(aiohttp_client, tmp_path):
    app, _, _, _, restarted = make(tmp_path)
    client = await aiohttp_client(app)
    assert (await (await client.get("/api/status")).json())["auto_update"] is None
    assert (await client.post("/api/settings", json={"auto_update": "yes"})).status == 400
    r = await client.post("/api/settings", json={"auto_update": False})
    assert not (await r.json())["restarting"]
    await asyncio.sleep(0.7)
    assert not restarted
    assert (await (await client.get("/api/status")).json())["auto_update"] is False


async def test_pair_and_swap(aiohttp_client, tmp_path):
    app, bridge, c, pairing, _ = make(tmp_path)
    client = await aiohttp_client(app)
    await client.post("/api/pair")
    assert pairing.started
    await client.post("/api/swap", json={"a": 0, "b": 1})
    assert bridge.slots[1].controller_id == c.id
    assert (await client.post("/api/swap", json={"a": 0, "b": 9})).status == 400


async def test_usb_error_reported(aiohttp_client, tmp_path):
    app, bridge, *_ = make(tmp_path)
    bridge.usb_error = "no USB device controller"
    client = await aiohttp_client(app)
    assert (await (await client.get("/api/status")).json())["usb_error"] == "no USB device controller"


async def test_wifi_join_answers_first(aiohttp_client, tmp_path, monkeypatch):
    from padmote import wifi

    joined = []

    async def fake_join(ssid, password):
        joined.append((ssid, password))
        return True, "ok"

    monkeypatch.setattr(wifi, "join", fake_join)
    app, *_ = make(tmp_path)
    client = await aiohttp_client(app)
    assert (await client.post("/api/wifi", json={"ssid": ""})).status == 400
    r = await client.post("/api/wifi", json={"ssid": "Home", "password": "secret123"})
    assert r.status == 200 and joined == []  # not yet: the reply goes out first
    await asyncio.sleep(1.2)
    assert joined == [("Home", "secret123")]


async def test_index_served(aiohttp_client, tmp_path):
    app, *_ = make(tmp_path)
    client = await aiohttp_client(app)
    r = await client.get("/")
    assert r.status == 200 and "padmote" in await r.text()


def test_auto_players_resize_after_a_delay(tmp_path):
    from padmote import bridge as b

    _, bridge, c, _, _ = make(tmp_path)  # Wii mode, auto, 2 DS4s, 1 controller
    sizes = []
    bridge.on_resize = sizes.append
    bridge._check_resize(0.0)
    bridge._check_resize(b.SHRINK_AFTER - 1)
    assert sizes == []  # a controller may just have gone to sleep
    bridge._check_resize(b.SHRINK_AFTER + 0.1)
    assert sizes == [1]
    bridge.forced = 2
    bridge._check_resize(100.0)
    bridge._check_resize(200.0)
    assert sizes == [1]  # forced: never


def test_auto_players_wait_for_someone_to_connect(tmp_path):
    from padmote import bridge as b

    _, bridge, c, _, _ = make(tmp_path)  # Wii mode, auto, 2 DS4s
    del bridge.manager.controllers[c.id]  # just turned on: nobody yet
    sizes = []
    bridge.on_resize = sizes.append
    bridge._check_resize(0.0)
    bridge._check_resize(b.SHRINK_AFTER + 60)
    assert sizes == []


def test_automatic_pairing_search_only_with_nobody_connected(tmp_path):
    _, bridge, c, _, _ = make(tmp_path)  # 1 controller, room for 2
    assert not bridge.wants_more()  # one is playing: never search next to it
    del bridge.manager.controllers[c.id]
    assert bridge.wants_more()


def test_no_usb_rebuild_during_a_game(tmp_path):
    from padmote import bridge as b

    _, bridge, c, _, _ = make(tmp_path)  # Wii mode, auto, 2 DS4s, 1 controller
    sizes, switches = [], []
    bridge.on_resize = sizes.append
    bridge.on_mode_switch = lambda: switches.append(1)
    bridge.slots[0].host_reading = True  # in a game
    bridge._check_resize(0.0)
    bridge._check_resize(b.SHRINK_AFTER + 1)
    assert sizes == []
    from padmote.ds4 import PadState

    pad = PadState(buttons={"share", "options"})
    bridge._check_switch(c, pad, 0.0)
    bridge._check_switch(c, pad, b.SWITCH_HOLD + 1)
    assert switches == []
    bridge.slots[0].host_reading = False  # game quit
    bridge._check_resize(100.0)
    bridge._check_resize(100.0 + b.SHRINK_AFTER + 1)
    assert sizes == [1]


async def test_settings_refused_during_a_game(aiohttp_client, tmp_path):
    app, bridge, _, _, restarted = make(tmp_path)
    client = await aiohttp_client(app)
    bridge.slots[0].host_reading = True
    r = await client.post("/api/settings", json={"mode": "gamecube"})
    assert r.status == 409 and "quit the game" in (await r.json())["error"]
    assert (await client.post("/api/settings", json={"auto_update": True})).status == 200  # no restart: fine
    await asyncio.sleep(0.7)
    assert not restarted
