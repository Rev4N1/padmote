from padmote import wifi


def fake_run(responses):
    calls = []

    async def run(*args, timeout=40):
        calls.append(args)
        for prefix, result in responses:
            if args[: len(prefix)] == prefix:
                return result
        return 0, ""

    return run, calls


async def test_status_modes(monkeypatch):
    run, _ = fake_run([(("nmcli",), (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:padmote-hotspot"))])
    monkeypatch.setattr(wifi, "_run", run)
    assert (await wifi.status())["mode"] == "hotspot"

    run, _ = fake_run([(("nmcli",), (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:MyHome"))])
    monkeypatch.setattr(wifi, "_run", run)
    assert await wifi.status() == {"mode": "home", "network": "MyHome"}

    run, _ = fake_run([(("nmcli",), (0, "GENERAL.STATE:30 (disconnected)\nGENERAL.CONNECTION:"))])
    monkeypatch.setattr(wifi, "_run", run)
    assert (await wifi.status())["mode"] == "off"


async def test_networks_parsing(monkeypatch):
    out = "Home:70:WPA2\nCafe\\:Free:40:\nHome:30:WPA2\npadmote:90:WPA2\n:50:WPA2"
    run, _ = fake_run([(("nmcli",), (0, out))])
    monkeypatch.setattr(wifi, "_run", run)
    nets = await wifi.networks()
    assert nets == [
        {"ssid": "Home", "signal": 70, "secure": True},
        {"ssid": "Cafe:Free", "signal": 40, "secure": False},
    ]


async def test_join_falls_back_to_hotspot(monkeypatch):
    run, calls = fake_run(
        [
            (("nmcli", "-t"), (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:padmote-hotspot")),
            (("nmcli", "device", "wifi", "connect"), (10, "Secrets were required")),
        ]
    )
    monkeypatch.setattr(wifi, "_run", run)

    async def no_sleep(_):
        pass

    monkeypatch.setattr(wifi.asyncio, "sleep", no_sleep)
    ok, msg = await wifi.join("Home", "wrong")
    assert not ok and "Secrets" in msg
    assert ("nmcli", "connection", "down", wifi.HOTSPOT) in calls
    assert ("nmcli", "connection", "up", wifi.HOTSPOT) in calls  # hotspot back


async def test_fallback_only_when_offline(monkeypatch):
    run, calls = fake_run([(("nmcli", "-t"), (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:MyHome"))])
    monkeypatch.setattr(wifi, "_run", run)
    await wifi.fallback_step()
    assert ("nmcli", "connection", "up", wifi.HOTSPOT) not in calls

    run, calls = fake_run([(("nmcli", "-t"), (0, "GENERAL.STATE:30 (disconnected)\nGENERAL.CONNECTION:"))])
    monkeypatch.setattr(wifi, "_run", run)
    await wifi.fallback_step()
    assert ("rfkill", "unblock", "wifi") in calls
    assert ("nmcli", "connection", "up", wifi.HOTSPOT) in calls


def _no_sleep(monkeypatch):
    async def no_sleep(_):
        pass

    monkeypatch.setattr(wifi.asyncio, "sleep", no_sleep)


async def test_hotspot_with_nobody_on_it_tries_home_again(monkeypatch):
    states = iter(["padmote-hotspot", "", "MyHome"])

    async def run(*args, timeout=40):
        calls.append(args)
        if args[:2] == ("nmcli", "-t"):
            net = next(states)
            state = "100 (connected)" if net else "30 (disconnected)"
            return 0, f"GENERAL.STATE:{state}\nGENERAL.CONNECTION:{net}"
        return 0, ""  # iw station dump: nobody connected

    calls = []
    monkeypatch.setattr(wifi, "_run", run)
    _no_sleep(monkeypatch)
    await wifi.fallback_step()
    assert ("nmcli", "connection", "down", wifi.HOTSPOT) in calls
    assert ("nmcli", "connection", "up", wifi.HOTSPOT) not in calls  # home answered


async def test_hotspot_in_use_is_left_alone(monkeypatch):
    run, calls = fake_run(
        [
            (("nmcli", "-t"), (0, "GENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:padmote-hotspot")),
            (("iw",), (0, "Station aa:bb:cc:dd:ee:ff (on wlan0)")),
        ]
    )
    monkeypatch.setattr(wifi, "_run", run)
    await wifi.fallback_step()
    assert ("nmcli", "connection", "down", wifi.HOTSPOT) not in calls
