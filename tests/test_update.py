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


def test_waits_for_nobody_playing_and_a_day(tmp_path, monkeypatch):
    import json as _json

    monkeypatch.setattr(update, "STATE", tmp_path)
    calls = []
    monkeypatch.setattr(update, "check", lambda: calls.append(1) or {"current": "1.0.0"})
    monkeypatch.setattr(update, "playing", lambda: True)
    assert update.run() == 0 and calls == []  # never checked, but someone plays
    monkeypatch.setattr(update, "playing", lambda: False)
    (tmp_path / "update.json").write_text(_json.dumps({"checked_at": update.time.time(), "error": "offline"}))
    assert update.due()  # the last check failed: try again now
    (tmp_path / "update.json").write_text(_json.dumps({"checked_at": update.time.time(), "latest": "1.0.0"}))
    assert update.run() == 0 and calls == []  # checked recently
    (tmp_path / "update-now").touch()
    monkeypatch.setattr(update, "playing", lambda: True)
    update.run()  # the page asked: goes ahead anyway
    assert calls == [1] and not (tmp_path / "update-now").exists()


def test_installs_only_when_auto_update_is_on_or_asked(tmp_path, monkeypatch):
    import json as _json

    monkeypatch.setattr(update, "STATE", tmp_path)
    monkeypatch.setattr(update, "playing", lambda: False)
    monkeypatch.setattr(update, "check", lambda: {"latest": "9.0.0", "update_available": True})
    fetched = []
    monkeypatch.setattr(update, "latest_release", lambda repo: fetched.append(repo) or {"assets": []})
    assert update.run() == 0 and fetched == []  # not asked yet: off
    (tmp_path / "settings.json").write_text(_json.dumps({"auto_update": False}))
    assert update.run() == 0 and fetched == []
    (tmp_path / "update-now").touch()
    assert update.run() == 1 and fetched  # asked from the page: goes ahead (no assets here)
    fetched.clear()
    (tmp_path / "settings.json").write_text(_json.dumps({"auto_update": True}))
    assert update.run() == 1 and fetched


def test_playing_reads_the_running_padmote(tmp_path):
    f = tmp_path / "status.json"
    f.write_text('{"controllers": [], "slots": [{"wii_reading": false}]}')
    assert not update.playing(f.as_uri())
    f.write_text('{"controllers": [{"id": "x"}], "slots": []}')
    assert update.playing(f.as_uri())
    assert not update.playing((tmp_path / "missing").as_uri())


def test_install_waits_for_the_game_to_end(monkeypatch):
    answers = iter([True, True, False])
    monkeypatch.setattr(update, "in_game", lambda: next(answers))
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    assert update.wait_for_no_game(limit=100, every=1)
    monkeypatch.setattr(update, "in_game", lambda: True)
    clock = iter(range(0, 1000, 50))
    monkeypatch.setattr(update.time, "monotonic", lambda: next(clock))
    assert not update.wait_for_no_game(limit=100, every=1)  # never quit: later
