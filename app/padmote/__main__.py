"""padmote's entry point.

python3 -m padmote run           the service: USB gadget, controllers, web page
python3 -m padmote gadget-down   remove the USB gadget (systemd ExecStopPost)
python3 -m padmote update        install the latest GitHub release if newer
python3 -m padmote check         print the latest padmote/Fakemote versions
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys

from . import __version__

log = logging.getLogger("padmote")


async def serve(port: int) -> None:
    from aiohttp import web

    from . import bt, gadget, wifi
    from .bridge import Bridge
    from .controllers import ControllerManager
    from .store import Store
    from .web import make_app

    store = Store()
    mode = store.mode_for_this_start()
    settings = store.settings()
    forced = settings["pads"] if settings["pads"] != "auto" else None
    # GameCube mode: one adapter whatever the players. Wii mode: a DS4 per
    # player; on auto, as many as were connected last time (on_resize).
    pads = forced or settings["auto_pads"]
    # A USB problem must not take the web page down with it: the page is
    # where it gets reported, since there's no screen and no login.
    usb_error = ""
    nodes: list = [None] * pads
    try:
        functions = gadget.create(pads, mode=mode)
        for _ in range(50):  # the /dev/hidgN nodes appear a moment after binding
            try:
                nodes = gadget.device_nodes(functions)
                break
            except gadget.GadgetError:
                await asyncio.sleep(0.1)
        else:
            nodes = gadget.device_nodes(functions)
        if mode == gadget.WII:
            nodes = gadget.player_order(nodes)
        log.info(
            "padmote %s: %s mode, players %s, on %s",
            __version__,
            mode,
            forced or "auto",
            ", ".join(map(str, nodes)),
        )
    except (gadget.GadgetError, OSError) as e:
        usb_error = str(e)
        log.error("USB side not working: %s", e)

    bridge: Bridge | None = None
    manager = ControllerManager(on_change=lambda: bridge and bridge.assign())

    def restart() -> None:
        # Exit non-zero: systemd (Restart=always) starts it again, and the
        # gadget is rebuilt with the new mode/number of players.
        log.info("restarting to apply settings")
        os._exit(3)

    def switch_mode() -> None:
        other = gadget.WII if mode == gadget.GAMECUBE else gadget.GAMECUBE
        log.info("Create + Options held: switching to %s mode", other)
        store.save_settings(mode=other)
        restart()

    def resize(n: int) -> None:
        log.info("players on auto: %d connected, reconnecting to the Wii as %d", n, n)
        store.save_settings(auto_pads=n)
        restart()

    bridge = Bridge(store, manager, nodes, mode=mode, forced=forced, on_mode_switch=switch_mode, on_resize=resize)
    bridge.usb_error = usb_error
    pairing = bt.Pairing()
    radio = bt.Radio()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    app = make_app(bridge, pairing, store.root, restart)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, port=port).start()

    # The service lives as long as these two do...
    tasks = [asyncio.ensure_future(manager.run()), asyncio.ensure_future(bridge.run())]
    # ...these are helpers (the Wi-Fi check ends after a minute, by design).
    helpers = [
        asyncio.ensure_future(pairing.auto(bridge.wants_more)),
        asyncio.ensure_future(radio.watch_kernel()),
        asyncio.ensure_future(radio.watch_controllers(manager)),
        asyncio.ensure_future(wifi.fallback()),
    ]
    stopper = asyncio.ensure_future(stop.wait())
    done, _ = await asyncio.wait([*tasks, stopper], return_when=asyncio.FIRST_COMPLETED)
    for t in tasks + helpers:
        t.cancel()
    await runner.cleanup()
    for t in done:
        if t is not stopper and t.exception():
            raise t.exception()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="padmote")
    p.add_argument("command", nargs="?", default="run", choices=["run", "gadget-down", "update", "check", "version"])
    p.add_argument("--port", type=int, default=int(os.environ.get("PADMOTE_PORT", "80")))
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "gadget-down":
        from . import gadget

        gadget.remove()
        return 0
    if args.command == "check":
        from . import update

        print(json.dumps(update.check(record=False), indent=2))
        return 0
    if args.command == "update":
        from . import update

        try:
            return update.run()
        except update.UpdateError as e:
            log.error("%s", e)
            return 1
    try:
        asyncio.run(serve(args.port))
    except Exception as e:
        from .gadget import GadgetError

        if isinstance(e, GadgetError):
            log.error("%s", e)
            return 2
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
