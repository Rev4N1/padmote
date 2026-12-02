"""The web page you open on your phone: players, pairing, remapping, updates.

Plain JSON over HTTP on port 80, on your home Wi-Fi or padmote's own
hotspot (there is no login, the same as a console's own settings: anyone
holding a controller can change them).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from aiohttp import web

from . import __version__, bt, wifi
from .bridge import Bridge
from .mapping import AXES, MACROS, TARGETS, WII_LABELS, Profile, capture_axis, capture_button, input_label
from .store import MAX_PADS, MODES, PADS_CHOICES, START_MODES

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
CAPTURE_TIMEOUT = 10.0


def profile_json(p: Profile) -> dict:
    """A profile plus readable names for every physical input in it."""
    d = p.to_json()
    ids = list(d["buttons"]) + [f"abs:{a['code']}" for a in d["axes"].values()]
    d["labels"] = {i: input_label(i) for i in ids}
    return d


def _json_error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


def make_app(bridge: Bridge, pairing: bt.Pairing, state_dir: Path, restart) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    routes = web.RouteTableDef()
    background: set[asyncio.Task] = set()  # keep fire-and-forget tasks alive

    def controller(cid: str):
        c = bridge.manager.controllers.get(cid)
        if c is None:
            raise web.HTTPNotFound(text="controller not connected")
        return c

    @routes.get("/")
    async def index(_):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @routes.get("/api/status")
    async def status(_):
        ctrls = bridge.manager.controllers
        slots = []
        for s in bridge.slots:
            c = ctrls.get(s.controller_id) if s.controller_id else None
            slots.append(
                dict(bridge.info(s), index=s.index, controller=c.info() if c else None, wii_reading=s.host_reading)
            )
        try:
            upd = json.loads((state_dir / "update.json").read_text())
        except (OSError, ValueError):
            upd = {}
        return web.json_response(
            {
                "version": __version__,
                "pads": bridge.forced or "auto",
                "players": len(bridge.slots),
                "mode": bridge.mode,
                "start_mode": bridge.store.settings()["start_mode"],
                "slots": slots,
                "controllers": [dict(c.info(), slot=bridge.slot_of(c.id)) for c in ctrls.values()],
                "pairing": pairing.info(),
                "update": upd,
                "auto_update": bridge.store.settings()["auto_update"],
                "usb_error": bridge.usb_error,
            }
        )

    @routes.get("/api/wifi")
    async def wifi_status(_):
        st, nets = await asyncio.gather(wifi.status(), wifi.networks())
        return web.json_response(dict(st, networks=nets))

    @routes.post("/api/wifi")
    async def wifi_join(req):
        data = await req.json()
        ssid, password = str(data.get("ssid", "")).strip(), str(data.get("password", ""))
        if not ssid or len(ssid) > 32 or len(password) > 63:
            return _json_error(400, "enter the network name (and its password)")

        # Joining drops the hotspot the phone may be on, so answer first.
        async def later():
            await asyncio.sleep(1)
            await wifi.join(ssid, password)

        task = asyncio.ensure_future(later())
        background.add(task)
        task.add_done_callback(background.discard)
        return web.json_response({"ok": True})

    @routes.get("/api/logs")
    async def logs(_):
        async def journal(*args: str) -> str:
            proc = await asyncio.create_subprocess_exec(
                "journalctl",
                *args,
                "-b",
                "--no-pager",
                "-o",
                "short",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await proc.communicate()
            return out.decode(errors="replace")

        app_log = await journal("-u", "padmote", "-u", "padmote-update", "-u", "bluetooth", "-n", "300")
        # The kernel's Bluetooth messages: a stuck radio shows up there.
        kernel = await journal("-k", "-n", "100", "--grep", "bluetooth|hci|brcm|bcm|l2cap")
        text = app_log + "\n---- kernel: Bluetooth ----\n" + kernel
        return web.Response(text=text, content_type="text/plain")

    @routes.post("/api/swap")
    async def swap(req):
        data = await req.json()
        a, b = int(data.get("a", -1)), int(data.get("b", -1))
        if not (0 <= a < len(bridge.slots) and 0 <= b < len(bridge.slots)):
            return _json_error(400, "bad player numbers")
        bridge.swap(a, b)
        return web.json_response({"ok": True})

    @routes.post("/api/pair")
    async def pair(_):
        pairing.start()
        return web.json_response(pairing.info())

    @routes.get("/api/bluetooth")
    async def bluetooth(_):
        return web.json_response({"devices": await bt.paired_gamepads()})

    @routes.post("/api/bluetooth/forget")
    async def forget(req):
        data = await req.json()
        try:
            ok = await bt.forget(str(data.get("mac", "")))
        except ValueError as e:
            return _json_error(400, str(e))
        return web.json_response({"ok": ok})

    @routes.get("/api/profile/{cid}")
    async def get_profile(req):
        c = controller(req.match_info["cid"])
        p = bridge.profile_for(c)
        return web.json_response(
            {
                "model": c.model,
                "name": c.name,
                "profile": profile_json(p),
                "targets": [{"id": t, "label": WII_LABELS.get(t, t), "macro": t in MACROS} for t in TARGETS],
                "axes": [{"id": a, "label": WII_LABELS.get(a, a)} for a in AXES],
            }
        )

    @routes.post("/api/profile/{cid}/reset")
    async def reset_profile(req):
        c = controller(req.match_info["cid"])
        bridge.reset_profile(c.model)
        return web.json_response({"ok": True})

    @routes.post("/api/profile/{cid}/unbind")
    async def unbind(req):
        c = controller(req.match_info["cid"])
        target = (await req.json()).get("target")
        p = Profile.from_json(bridge.profile_for(c).to_json())
        p.buttons = {i: t for i, t in p.buttons.items() if t != target}
        p.axes.pop(target, None)
        bridge.save_profile(c.model, p)
        return web.json_response({"ok": True, "profile": profile_json(p)})

    @routes.post("/api/profile/{cid}/capture")
    async def capture(req):
        """Wait for the next button press (or stick/trigger move) on this
        controller and bind it to the target."""
        c = controller(req.match_info["cid"])
        data = await req.json()
        target = data.get("target")
        if target not in TARGETS and target not in AXES:
            return _json_error(400, "unknown target")
        bridge.capturing.add(c.id)
        try:
            # Wait for everything to be released first, so a held button
            # (the one that opened this) isn't taken as the answer.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + CAPTURE_TIMEOUT
            while c.raw.active_inputs() and loop.time() < deadline:
                await asyncio.sleep(0.02)
            before = c.raw.active_inputs()
            while loop.time() < deadline:
                if c.id not in bridge.manager.controllers:
                    return _json_error(410, "controller disconnected")
                # Sticks bind an axis; triggers (l2/r2) take an analog axis
                # or a plain button, whichever the controller has.
                if target in AXES:
                    codes = set(c.raw.absinfo) - {0x10, 0x11}
                    got = capture_axis(c.raw, codes)
                    if got:
                        p = Profile.from_json(bridge.profile_for(c).to_json())
                        p.bind_axis(target, got[0], got[1])
                        p.buttons = {i: t for i, t in p.buttons.items() if t != target}
                        bridge.save_profile(c.model, p)
                        return web.json_response(
                            {"ok": True, "input": input_label(f"abs:{got[0]}"), "profile": profile_json(p)}
                        )
                if target in TARGETS:
                    now = c.raw.active_inputs()
                    got = capture_button(before, {i for i in now if i.startswith("key:")} if target in AXES else now)
                    if got:
                        p = Profile.from_json(bridge.profile_for(c).to_json())
                        p.bind_button(got, target)
                        if target in AXES:
                            p.axes.pop(target, None)
                        bridge.save_profile(c.model, p)
                        return web.json_response({"ok": True, "input": input_label(got), "profile": profile_json(p)})
                await asyncio.sleep(0.01)
            return _json_error(408, "nothing pressed")
        finally:
            bridge.capturing.discard(c.id)

    @routes.get("/api/live/{cid}")
    async def live(req):
        c = controller(req.match_info["cid"])
        pad = bridge.pad_state(c)
        return web.json_response(
            {
                "buttons": sorted(pad.buttons),
                "lx": pad.lx,
                "ly": pad.ly,
                "rx": pad.rx,
                "ry": pad.ry,
                "l2": pad.l2_analog,
                "r2": pad.r2_analog,
                "pressed": sorted(c.raw.active_inputs()),
            }
        )

    @routes.post("/api/settings")
    async def settings(req):
        data = await req.json()
        changes = {}
        if "mode" in data:
            if data["mode"] not in MODES:
                return _json_error(400, "mode must be gamecube or wii")
            changes["mode"] = data["mode"]
        if "pads" in data:
            if data["pads"] not in PADS_CHOICES or isinstance(data["pads"], bool):
                return _json_error(400, f"players must be auto or 1-{MAX_PADS}")
            changes["pads"] = data["pads"]
        if "start_mode" in data:
            if data["start_mode"] not in START_MODES:
                return _json_error(400, "start_mode must be gamecube, wii or last")
            changes["start_mode"] = data["start_mode"]
        if "auto_update" in data:
            if not isinstance(data["auto_update"], bool):
                return _json_error(400, "auto_update must be true or false")
            changes["auto_update"] = data["auto_update"]
        if not changes:
            return _json_error(400, "nothing to change")
        if {"mode", "pads"} & changes.keys() and bridge.in_game():
            # It restarts padmote, unplugging the controllers under the game.
            return _json_error(409, "quit the game first: changing this mid-game can freeze the Wii")
        bridge.store.save_settings(**changes)
        if not ({"mode", "pads"} & changes.keys()):
            return web.json_response({"ok": True, "restarting": False})
        # The USB side is rebuilt on start: restart shortly after replying.
        asyncio.get_running_loop().call_later(0.5, restart)
        return web.json_response({"ok": True, "restarting": True})

    @routes.post("/api/update")
    async def update(_):
        # The updater runs as its own unit, so it survives restarting this one.
        # Asked for: the updater skips its once-a-day and not-while-playing rules.
        (state_dir / "update-now").touch()
        proc = await asyncio.create_subprocess_exec("systemctl", "start", "--no-block", "padmote-update.service")
        await proc.wait()
        return web.json_response({"ok": True})

    app.add_routes(routes)
    app.router.add_static("/static/", STATIC)
    return app
