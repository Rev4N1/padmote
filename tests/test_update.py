import hashlib
import io
import tarfile

import pytest

from padmote import update


def _tar(files: dict[str, bytes], extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if extra:
            tar.addfile(extra)
    return buf.getvalue()


def test_versions():
    assert update.parse_version("v1.2.3") == (1, 2, 3)
    assert update.parse_version("1.2") is None
    assert update.newer("v0.10.0", "0.9.9")
    assert not update.newer("0.1.0", "0.1.0")
    assert not update.newer("garbage", "0.1.0")


def test_verify_checksum():
    data = b"release"
    sums = f"{hashlib.sha256(data).hexdigest()}  padmote-1.0.0.tar.gz\n"
    update.verify(data, "padmote-1.0.0.tar.gz", sums)
    with pytest.raises(update.UpdateError, match="mismatch"):
        update.verify(b"tampered", "padmote-1.0.0.tar.gz", sums)
    with pytest.raises(update.UpdateError, match="not in"):
        update.verify(data, "other.tar.gz", sums)


def test_safe_extract(tmp_path):
    update.safe_extract(_tar({"app/padmote/__init__.py": b'__version__ = "1.0.0"\n'}), tmp_path / "r")
    assert (tmp_path / "r" / "app" / "padmote" / "__init__.py").is_file()


def test_safe_extract_refuses_escapes(tmp_path):
    with pytest.raises(update.UpdateError, match="unsafe"):
        update.safe_extract(_tar({"../evil": b"x"}), tmp_path / "r")
    link = tarfile.TarInfo("app/link")
    link.type = tarfile.SYMTYPE
    link.linkname = "/etc/passwd"
    with pytest.raises(update.UpdateError, match="unexpected"):
        update.safe_extract(_tar({}, extra=link), tmp_path / "r2")
