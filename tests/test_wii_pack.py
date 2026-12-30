import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import make_wii_pack as pack  # noqa: E402

# The shape of d2x's real ciosmaps.xml (base 57 and 58, trimmed).
CIOSMAPS = """<?xml version="1.0" encoding="UTF-8"?>
<ciosmaps>
\t<ciosmap name="d2x-v11-beta3">
\t\t<base ios="57" version="5918" contentscount="25" modulescount="6">
\t\t\t<content id="0x1" />
\t\t\t<content id="0x22" module="EHCI" tmdmoduleid="-1"/>
\t\t</base>
\t\t<base ios="58" version="6175" contentscount="25" modulescount="6">
\t\t\t<content id="0x13" patchscount="1">
\t\t\t\t<patch offset="0x00" size="4" originalbytes="0x66" newbytes="0x1e"/>
\t\t\t</content>
\t\t\t<content id="0x1" />
\t\t\t<content id="0x22" module="EHCI" tmdmoduleid="-1"/>
\t\t\t<content id="0x23" module="MLOAD" tmdmoduleid="-1"/>
\t\t</base>
\t</ciosmap>
</ciosmaps>
"""


def test_add_fakemote_to_base_58_only():
    out = pack.add_fakemote(CIOSMAPS)
    b58 = out[out.index('<base ios="58"') :]
    assert b58.startswith('<base ios="58" version="6175" contentscount="26" modulescount="7">')
    assert '\t\t\t<content id="0x24" module="FAKEMOTE" tmdmoduleid="-1"/>\n\t\t</base>' in b58
    assert '<base ios="57" version="5918" contentscount="25" modulescount="6">' in out  # untouched
    assert out.count("FAKEMOTE") == 1
    assert pack.add_fakemote(out) == out  # running twice changes nothing


def test_missing_base_is_an_error():
    with pytest.raises(pack.PackError):
        pack.add_fakemote(CIOSMAPS.replace('ios="58"', 'ios="99"'))


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def test_build_pack():
    d2x = _zip(
        {
            "apps/d2x-cios-installer/boot.dol": b"dol",
            "apps/d2x-cios-installer/meta.xml": b"<app><name>d2x cIOS Installer</name></app>",
            "apps/d2x-cios-installer/ciosmaps.xml": CIOSMAPS.encode(),
            "apps/d2x-cios-installer/d2x-v11-beta3/EHCI.app": b"ehci",
        }
    )
    fm = _zip({"FAKEMOTE.app": b"fakemote"})
    out = zipfile.ZipFile(io.BytesIO(pack.build(d2x, fm, "1.2.3")))
    names = set(out.namelist())
    assert "apps/d2x-fakemote/d2x-v11-beta3/FAKEMOTE.app" in names
    assert "apps/d2x-cios-installer/boot.dol" not in names
    assert out.read("apps/d2x-fakemote/d2x-v11-beta3/FAKEMOTE.app") == b"fakemote"
    assert b'module="FAKEMOTE"' in out.read("apps/d2x-fakemote/ciosmaps.xml")
    assert b"<name>d2x cIOS Installer (Fakemote)</name>" in out.read("apps/d2x-fakemote/meta.xml")
    readme = out.read("README-padmote.txt").decode()
    assert "1.2.3" in readme and "v11-beta3" in readme and "252" in readme


def test_build_refuses_unexpected_layouts():
    fm = _zip({"FAKEMOTE.app": b"x"})
    with pytest.raises(pack.PackError, match="ciosmaps"):
        pack.build(_zip({"apps/x/boot.dol": b""}), fm)
    d2x = _zip({"apps/d/ciosmaps.xml": CIOSMAPS.encode(), "apps/d/d2x-v1/a.app": b""})
    with pytest.raises(pack.PackError, match="FAKEMOTE"):
        pack.build(d2x, _zip({"other.txt": b""}))
