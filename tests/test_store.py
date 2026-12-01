from padmote.mapping import Profile
from padmote.store import Store


def test_settings_defaults_and_validation(tmp_path):
    s = Store(tmp_path)
    assert s.settings()["pads"] == 1
    s.save_settings(pads=4)
    assert Store(tmp_path).settings()["pads"] == 4
    s.save_settings(pads=9)
    assert s.settings()["pads"] == 1  # invalid value ignored


def test_profiles(tmp_path):
    s = Store(tmp_path)
    assert s.profile("054c:0ce6") is None
    s.save_profile("054c:0ce6", Profile({"key:304": "circle"}, {}))
    assert Store(tmp_path).profile("054c:0ce6").buttons == {"key:304": "circle"}
    s.delete_profile("054c:0ce6")
    assert s.profile("054c:0ce6") is None


def test_corrupt_file_falls_back(tmp_path):
    (tmp_path / "settings.json").write_text("{not json")
    assert Store(tmp_path).settings()["pads"] == 1
