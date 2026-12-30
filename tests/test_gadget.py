from pathlib import Path

import pytest

from padmote import ds4, gadget


def test_create_builds_one_hid_function_per_player(tmp_path):
    configfs = tmp_path / "configfs"
    (configfs / "usb_gadget").mkdir(parents=True)
    udc = tmp_path / "udc"
    (udc / "3f980000.usb").mkdir(parents=True)

    functions = gadget.create(3, configfs=configfs, sys_class_udc=udc)

    g = configfs / "usb_gadget" / "padmote"
    assert (g / "idVendor").read_text() == "0x054c"
    assert (g / "idProduct").read_text() == "0x05c4"
    assert (g / "max_speed").read_text() == "full-speed"
    assert (g / "UDC").read_text() == "3f980000.usb"
    assert [f.name for f in functions] == ["hid.pad0", "hid.pad1", "hid.pad2"]
    for f in functions:
        assert (f / "report_length").read_text() == "64"
        assert (f / "report_desc").read_bytes() == ds4.report_descriptor()
        assert (g / "configs" / "c.1" / f.name).is_symlink()


def test_create_without_udc_explains(tmp_path):
    configfs = tmp_path / "configfs"
    (configfs / "usb_gadget").mkdir(parents=True)
    with pytest.raises(gadget.GadgetError, match="dwc2"):
        gadget.create(1, configfs=configfs, sys_class_udc=tmp_path / "missing")


def test_player_count_is_checked(tmp_path):
    with pytest.raises(gadget.GadgetError):
        gadget.create(5, configfs=tmp_path, sys_class_udc=tmp_path, bind=False)


def test_player_one_is_on_the_interface_the_wii_reads_first():
    nodes = [Path("/dev/hidg0"), Path("/dev/hidg1")]
    assert gadget.player_order(nodes) == [Path("/dev/hidg1"), Path("/dev/hidg0")]
    assert gadget.player_order([Path("/dev/hidg0")]) == [Path("/dev/hidg0")]
