"""The USB side: a configfs gadget, in one of two modes.

- Wii mode: one HID function per player, each a DualShock 4 (054c:05c4)
  with its own /dev/hidgN, for Fakemote in Wii games.
- GameCube mode: one HID function, Nintendo's Wii U GameCube adapter
  (057e:0337) with a port per player, for Nintendont (gcadapter.py).

The gadget is created from scratch on every start and removed on stop, so
changing mode or the number of players needs only a service restart.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import ds4, gcadapter

WII, GAMECUBE = "wii", "gamecube"
MODES = (GAMECUBE, WII)

NAME = "padmote"


class GadgetError(RuntimeError):
    pass


def _write(path: Path, value: str | bytes) -> None:
    if isinstance(value, str):
        value = value.encode()
    with open(path, "wb") as f:
        f.write(value)


def gadget_dir(configfs: Path) -> Path:
    return configfs / "usb_gadget" / NAME


def find_udc(sys_class_udc: Path) -> str:
    try:
        udcs = sorted(p.name for p in sys_class_udc.iterdir())
    except FileNotFoundError:
        udcs = []
    if not udcs:
        raise GadgetError(
            "no USB device controller - is dtoverlay=dwc2,dr_mode=peripheral in config.txt "
            "and the Pi rebooted? (sudo bash setup.sh gadget)"
        )
    return udcs[0]


def create(
    pads: int,
    configfs: Path = Path("/sys/kernel/config"),
    sys_class_udc: Path = Path("/sys/class/udc"),
    serial: str = "padmote",
    bind: bool = True,
    mode: str = WII,
) -> list[Path]:
    """Build the gadget and bind it: `pads` DS4 functions in Wii mode, one
    adapter function in GameCube mode. Returns the configfs function dirs."""
    if not 1 <= pads <= 4:
        raise GadgetError("pads must be 1-4")
    if mode not in MODES:
        raise GadgetError(f"unknown mode {mode!r}")
    gc = mode == GAMECUBE
    remove(configfs)
    g = gadget_dir(configfs)
    try:
        g.mkdir(parents=False)
    except FileNotFoundError as e:
        raise GadgetError("configfs usb_gadget missing - is libcomposite loaded?") from e
    _write(g / "idVendor", f"0x{(gcadapter.VENDOR_ID if gc else ds4.VENDOR_ID):04x}")
    _write(g / "idProduct", f"0x{(gcadapter.PRODUCT_ID if gc else ds4.PRODUCT_ID):04x}")
    _write(g / "bcdDevice", "0x0100")
    _write(g / "bcdUSB", "0x0200")
    _write(g / "bDeviceClass", "0x00")
    if gc:
        # The real adapter is a full-speed (USB 1.1) device. Presented at high
        # speed, the Wii hands it to its USB 2.0 driver, the one the hard drive
        # uses, and USB Loader GX hangs on a black screen when it starts.
        _write(g / "max_speed", "full-speed")
    strings = g / "strings" / "0x409"
    strings.mkdir(parents=True, exist_ok=True)
    _write(strings / "manufacturer", "Nintendo" if gc else "Sony Computer Entertainment")
    _write(strings / "product", "WUP-028" if gc else "Wireless Controller")
    _write(strings / "serialnumber", serial)
    config = g / "configs" / "c.1"
    config.mkdir(parents=True, exist_ok=True)
    _write(config / "MaxPower", "500")
    _write(config / "bmAttributes", "0x80")
    (config / "strings" / "0x409").mkdir(parents=True, exist_ok=True)
    _write(config / "strings" / "0x409" / "configuration", "padmote")

    desc = gcadapter.report_descriptor() if gc else ds4.report_descriptor()
    length = gcadapter.REPORT_LEN if gc else ds4.REPORT_LEN
    functions = []
    for i in range(1 if gc else pads):
        f = g / "functions" / f"hid.pad{i}"
        f.mkdir(parents=True, exist_ok=True)
        _write(f / "protocol", "0")
        _write(f / "subclass", "0")
        _write(f / "report_length", str(length))
        _write(f / "report_desc", desc)
        link = config / f"hid.pad{i}"
        if not link.exists():
            os.symlink(f, link)
        functions.append(f)
    if bind:
        _write(g / "UDC", find_udc(sys_class_udc))
    return functions


def remove(configfs: Path = Path("/sys/kernel/config")) -> None:
    """Unbind and delete the gadget (configfs needs it taken apart in order)."""
    g = gadget_dir(configfs)
    if not g.exists():
        return
    udc = g / "UDC"
    try:
        if udc.exists() and udc.read_text().strip():
            _write(udc, "\n")
    except OSError:
        pass
    config = g / "configs" / "c.1"
    for link in sorted(config.glob("hid.*")) if config.exists() else []:
        link.unlink()
    for p in [config / "strings" / "0x409", config]:
        if p.exists():
            p.rmdir()
    for f in sorted((g / "functions").glob("hid.*")) if (g / "functions").exists() else []:
        f.rmdir()
    if (g / "strings" / "0x409").exists():
        (g / "strings" / "0x409").rmdir()
    g.rmdir()


def player_order(nodes: list) -> list:
    """Which /dev/hidgN each player writes to: player 1 first.

    The Wii takes the gadget's interfaces newest first: with 2 players, both
    Fakemote (Wii Remote 1) and Nintendont (its one USB controller) use the
    second interface. Seen on hardware (Boom Blox, Melee). So player 1 goes
    on the last interface, player 2 on the one before, and so on."""
    return list(reversed(nodes))


def device_nodes(functions: list[Path], dev: Path = Path("/dev")) -> list[Path]:
    """/dev/hidgN for each function, matched by device number, not by guess."""
    by_rdev = {}
    for node in dev.glob("hidg*"):
        try:
            st = node.stat()
        except OSError:
            continue
        by_rdev[(os.major(st.st_rdev), os.minor(st.st_rdev))] = node
    nodes = []
    for f in functions:
        major, minor = (int(x) for x in (f / "dev").read_text().strip().split(":"))
        node = by_rdev.get((major, minor))
        if node is None:
            raise GadgetError(f"no /dev node for {f.name} ({major}:{minor})")
        nodes.append(node)
    return nodes
