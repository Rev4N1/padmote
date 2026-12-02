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
    assert data["pads"] == 2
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
    assert (await client.post("/api/settings", json={"pads": 7})).status == 400
    r = await client.post("/api/settings", json={"pads": 3})
    assert (await r.json())["restarting"]
    await asyncio.sleep(0.7)
    assert restarted and Store(tmp_path).settings()["pads"] == 3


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


async def test_aim_settings_apply_without_restart(aiohttp_client, tmp_path):
    app, bridge, _, _, restarted = make(tmp_path)
    client = await aiohttp_client(app)
    assert (await client.post("/api/settings", json={"aim_nudge": 3})).status == 400
    assert (await client.post("/api/settings", json={"aim_above": "yes"})).status == 400
    r = await client.post("/api/settings", json={"aim_above": True, "aim_nudge": -0.05})
    assert (await r.json())["ok"]
    assert bridge.aim_above and bridge.aim_nudge == -0.05 and not restarted
    data = await (await client.get("/api/status")).json()
    assert data["aim_above"] is True and data["aim_nudge"] == -0.05
    s = Store(tmp_path).settings()
    assert s["aim_above"] is True and s["pads"] == 1
