"""Build padmote-wii-sd.zip: d2x cIOS Installer with Fakemote already added.

Fakemote's own instructions have you copy FAKEMOTE.app into the installer
and hand-edit ciosmaps.xml; this does both, so the SD card is ready:

    python3 tools/make_wii_pack.py d2x-vXX.zip FAKEMOTE-vX.zip out.zip [version] [fakemote-version]

- d2x-vXX.zip:  the d2x release zip (wiidev/d2x-cios), which unpacks to
                apps/d2x-cios-installer/ with ciosmaps.xml and a d2x-v*/ folder
- FAKEMOTE.zip: Fakemote's release zip (xerpi/fakemote), with FAKEMOTE.app
"""

from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import PurePosixPath

BASE_IOS = 58  # works with both rear USB ports (Fakemote's advice)
PACK_APP_DIR = PurePosixPath("apps/d2x-fakemote")
README = """padmote Wii pack
================

d2x cIOS Installer with Fakemote added (padmote {version}).

1. Copy the "apps" folder in this zip to the root of your Wii's SD card.
   (Installed under apps/d2x-fakemote/ so it won't overwrite ModMii's
   apps/d2x-cios-installer/.)
2. On the Wii, open the Homebrew Channel -> d2x cIOS Installer (Fakemote).
3. Choose: cIOS = d2x {d2x}, IOS base = 58, slot = 252 (or another free slot:
   ModMii setups already use 248-251). Install.
4. USB Loader GX: game -> settings -> Game Load -> Game IOS = 252.

Parts: d2x cIOS (https://github.com/wiidev/d2x-cios) and
Fakemote {fakemote} (https://github.com/xerpi/fakemote), unmodified, under
their own licenses (GPL); their source is at those addresses.
"""


class PackError(RuntimeError):
    pass


def add_fakemote(ciosmaps: str, base_ios: int = BASE_IOS) -> str:
    """ciosmaps.xml with FAKEMOTE added to one base IOS: one more content and
    module, with the next free content id. Formatting is kept as it is."""
    m = re.search(rf'<base ios="{base_ios}"[^>]*>(.*?)</base>', ciosmaps, re.S)
    if not m:
        raise PackError(f"no base IOS {base_ios} in ciosmaps.xml")
    block, head = m.group(0), m.group(0)[: m.group(0).index(">") + 1]
    if 'module="FAKEMOTE"' in block:
        return ciosmaps  # already there
    ids = [int(x, 16) for x in re.findall(r'<content id="0x([0-9a-fA-F]+)"', block)]
    if not ids:
        raise PackError(f"base IOS {base_ios} has no contents")

    def bump(attr: str, text: str) -> str:
        found = re.search(rf'{attr}="(\d+)"', text)
        if not found:
            raise PackError(f"base IOS {base_ios} has no {attr}")
        return text.replace(found.group(0), f'{attr}="{int(found.group(1)) + 1}"', 1)

    new_head = bump("modulescount", bump("contentscount", head))
    # Indent like the base's other <content> lines, right before </base>.
    indent = re.search(r"\n([ \t]*)<content", block)
    pad = indent.group(1) if indent else "\t\t\t"
    entry = f'{pad}<content id="0x{max(ids) + 1:x}" module="FAKEMOTE" tmdmoduleid="-1"/>\n'
    close = block.rindex("</base>")
    line_start = block.rindex("\n", 0, close) + 1
    new_block = new_head + block[len(head) : line_start] + entry + block[line_start:]
    return ciosmaps.replace(block, new_block, 1)


def build(d2x_zip: bytes, fakemote_zip: bytes, version: str = "dev", fakemote_version: str = "") -> bytes:
    src = zipfile.ZipFile(io.BytesIO(d2x_zip))
    names = src.namelist()
    maps = [n for n in names if PurePosixPath(n).name == "ciosmaps.xml"]
    if len(maps) != 1:
        raise PackError(f"expected one ciosmaps.xml in the d2x zip, found {maps}")
    maps_path = PurePosixPath(maps[0])
    app_dir = maps_path.parent
    module_dirs = sorted(
        {
            PurePosixPath(n).parts[len(app_dir.parts)]
            for n in names
            if PurePosixPath(n).parent != app_dir
            and str(PurePosixPath(n)).startswith(str(app_dir) + "/")
            and PurePosixPath(n).parts[len(app_dir.parts)].startswith("d2x-v")
        }
    )
    if len(module_dirs) != 1:
        raise PackError(f"expected one d2x-v* module folder next to ciosmaps.xml, found {module_dirs}")
    d2x_name = module_dirs[0]

    fm = zipfile.ZipFile(io.BytesIO(fakemote_zip))
    apps = [n for n in fm.namelist() if PurePosixPath(n).name.upper() == "FAKEMOTE.APP"]
    if len(apps) != 1:
        raise PackError(f"expected one FAKEMOTE.app in the Fakemote zip, found {apps}")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for n in names:
            if n.endswith("/"):
                continue
            p = PurePosixPath(n)
            data = src.read(n)
            if p == maps_path:
                data = add_fakemote(data.decode("utf-8")).encode("utf-8")
            elif p == app_dir / "meta.xml":
                text = data.decode("utf-8")
                text = re.sub(r"<name>.*?</name>", "<name>d2x cIOS Installer (Fakemote)</name>", text, count=1)
                data = text.encode("utf-8")
            dest = str(PACK_APP_DIR / p.relative_to(app_dir)) if p.is_relative_to(app_dir) else n
            dst.writestr(dest, data)
        dst.writestr(str(PACK_APP_DIR / d2x_name / "FAKEMOTE.app"), fm.read(apps[0]))
        dst.writestr(
            "README-padmote.txt",
            README.format(
                version=version,
                d2x=d2x_name.removeprefix("d2x-"),
                fakemote=fakemote_version or "(latest)",
            ),
        )
    return out.getvalue()


def main(argv: list[str]) -> int:
    if not 4 <= len(argv) <= 6:
        print(__doc__)
        return 2
    d2x, fm, out = argv[1], argv[2], argv[3]
    version = argv[4] if len(argv) > 4 else "dev"
    fakemote_version = argv[5] if len(argv) > 5 else ""
    with open(d2x, "rb") as a, open(fm, "rb") as b:
        data = build(a.read(), b.read(), version, fakemote_version)
    with open(out, "wb") as f:
        f.write(data)
    print(f"wrote {out} ({len(data) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
