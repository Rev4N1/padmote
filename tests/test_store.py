from padmote.mapping import Profile
from padmote.store import Store


def test_settings_defaults_and_validation(tmp_path):
    s = Store(tmp_path)
    assert s.settings()["pads"] == "auto" and s.settings()["auto_pads"] == 1
    s.save_settings(pads=2)
    assert Store(tmp_path).settings()["pads"] == 2
    s.save_settings(pads=4)  # from a version that allowed 4
    assert s.settings()["pads"] == 2
    s.save_settings(pads="two", auto_pads=9)
    assert s.settings()["pads"] == "auto"  # invalid values ignored
    assert s.settings()["auto_pads"] == 1
    assert s.settings()["mode"] == "gamecube"
    s.save_settings(mode="n64")
    assert s.settings()["mode"] == "gamecube"
    s.save_settings(mode="wii")
    assert Store(tmp_path).settings()["mode"] == "wii"
    assert s.settings()["auto_update"] is None  # not asked yet
    s.save_settings(auto_update=1)
    assert s.settings()["auto_update"] is None
    s.save_settings(auto_update=True)
    assert Store(tmp_path).settings()["auto_update"] is True


def test_profiles(tmp_path):
    s = Store(tmp_path)
    assert s.profile("054c:0ce6") is None
    s.save_profile("054c:0ce6", Profile({"key:304": "circle"}, {}))
    assert Store(tmp_path).profile("054c:0ce6").buttons == {"key:304": "circle"}
    s.delete_profile("054c:0ce6")
    assert s.profile("054c:0ce6") is None


def test_corrupt_file_falls_back(tmp_path):
    (tmp_path / "settings.json").write_text("{not json")
    assert Store(tmp_path).settings()["pads"] == "auto"


def test_start_mode_once_per_pi_start(tmp_path):
    s = Store(tmp_path)
    assert s.mode_for_this_start("boot-1") == "gamecube"  # the default
    s.save_settings(mode="wii")  # switched (Create + Options)
    assert s.mode_for_this_start("boot-1") == "wii"  # padmote restarted: keeps it
    assert s.mode_for_this_start("boot-2") == "gamecube"  # the Wii turned off and on
    s.save_settings(start_mode="wii")
    assert s.mode_for_this_start("boot-3") == "wii"
    s.save_settings(start_mode="last", mode="gamecube")
    assert s.mode_for_this_start("boot-4") == "gamecube"
    s.save_settings(mode="wii")
    assert s.mode_for_this_start("boot-5") == "wii"
    s.save_settings(start_mode="sometimes")
    assert s.settings()["start_mode"] == "gamecube"
