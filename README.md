# padmote

Play a real Wii with your PS5 controller (or any Bluetooth controller). A
Raspberry Pi Zero 2 W plugs into the back of the Wii; your controller connects
to the Pi, and the Wii sees a Wii Remote with a Classic Controller or Nunchuk.

```
DualSense ── Bluetooth ──► Pi Zero 2 W ── USB cable ──► Wii (back USB port)
```

> **Status: untested on real hardware.** Everything builds and its tests pass,
> but nobody has played on a Wii with it yet. Please report how it goes.

## What you need

- A **Raspberry Pi Zero 2 W** and a **micro-SD card** (8 GB or more)
- A **micro-USB to USB-A data cable** (not a charge-only one)
- A **softmodded Wii** with the Homebrew Channel and USB Loader GX
- Your controller, and a computer (Windows, Mac or Linux) to prepare the SD cards

## Setup: 3 steps, about 20 minutes

### 1. The Pi

1. Download **`padmote-X.Y.Z.img.xz`** from the [latest release](https://github.com/Rev4N1/padmote/releases/latest).
2. Open [Raspberry Pi Imager](https://www.raspberrypi.com/software/) →
   *Choose OS* → **Use custom** → pick that file → choose the micro-SD card →
   **Write**. If Imager offers settings, you can add your home Wi-Fi there
   (optional).
3. Put the card in the Pi.

### 2. The Wii (once)

1. Download **`padmote-wii-sd.zip`** from the same release and copy its `apps`
   folder to the root of the Wii's SD card.
2. On the Wii: Homebrew Channel → **d2x cIOS Installer**. Choose IOS base
   **58** and slot **252** (a ModMii setup already uses 248–251), and install.
3. USB Loader GX: pick a game → its settings → *Game Load* → **Game IOS = 252**.
   Once it works, set it for every game in *Settings → Global Settings →
   Loader Settings → Game IOS*.

### 3. Play

1. Plug the Pi's **USB** port (the inner one, not `PWR`) into a **USB port on
   the back of the Wii**, and turn the Wii on. The Pi starts with it.
2. Hold **Create + PS** on the DualSense until the light bar flashes quickly. It
   pairs by itself in a few seconds (light bar turns blue = player 1).
   From then on, just press **PS**.
3. Start the game from USB Loader GX (with a Wii Remote) and play.

| Controller | Pairing mode |
|---|---|
| DualSense (PS5) | Hold **Create + PS** until the light flashes quickly |
| DualShock 4 (PS4) | Hold **Share + PS** until the light flashes quickly |
| Xbox (Bluetooth models) | Hold the **pair** button on top until the logo flashes fast |
| Switch Pro, 8BitDo | Hold the **sync** button (8BitDo: Switch or X-input mode) |

## The phone page (optional)

To remap buttons, see the players or add a second one, open the page on your
phone:

- **At home**, if you set your Wi-Fi in Imager or on the page:
  **http://padmote.local**
- **Otherwise**, the Pi makes its own Wi-Fi a minute after starting: join
  **`padmote`** (password **`padmote123`**) and open **http://10.42.0.1**.
  From there you can put it on your home Wi-Fi.

On the page:
- **Buttons** next to a player: tap a Wii button, press the one you want on
  the controller. **Shake** is there too, for games that want a shake (a
  DualSense also shakes for real).
- **Players the Wii sees**: 1 by default. Two players through one USB plug is
  the one thing not proven yet; if player 1 stops working, set it back to 1.
- **Show the log**, if something goes wrong.

Wi-Fi is only for the page and for updates: playing doesn't need it.

## On the Wii

| DualSense | Classic Controller | Wii Remote + Nunchuk |
|---|---|---|
| ✕ / ○ / □ / △ | B / A / Y / X | A / B / 2 / 1 |
| L1 / R1 | L / R | C / Z |
| L2 / R2 | ZL / ZR | - |
| Create / Options | − / + | − / + |
| L3 or PS | HOME | HOME |
| Sticks | Left / right stick | Nunchuk stick / pointer |
| **L1 + L3** | switch to Nunchuk | switch to Classic |
| **R1 + R3** | pointer: touchpad, or right stick | |

**GameCube games** (Nintendont) also work for player 1: Nintendont sees the Pi
as a USB DualShock 4 and uses its `054C_05C4.ini` controller profile.

## Limits

- **Menus:** the controllers work in games. The Wii Menu and USB Loader GX's
  own menus use a Wii Remote.
- **Pointer:** from the touchpad or the right stick, not by aiming. Motion is
  tilt and shake.
- **Players:** 1 for sure; 2–4 untested.

## Troubleshooting

- **Nothing happens in the game:** the game isn't using IOS **252** (step 2.3),
  or the cable is in the Pi's `PWR` port, or it's a charge-only cable. The
  page's top box says when the USB side has a problem.
- **The controller won't pair:** put it in pairing mode again; if it was paired
  to a PS5 before, that's fine. Or press **Search now** on the page.
- **Wrong buttons:** page → **Buttons** → *Set* on each wrong one, or *Back to
  default*.
- **`padmote.local` doesn't open:** use the Pi's IP address from your router's
  device list, or its own Wi-Fi (`padmote`, then http://10.42.0.1).

It updates itself from this page's releases every day, when it has internet.

## For developers

```
app/padmote/      the bridge (Python 3): USB DualShock 4 gadget, controllers, web page, updates
setup.sh          configures Raspberry Pi OS: used by the image build and by install.sh
image/            the pi-gen stage that builds the SD card image
tools/            make_wii_pack.py: the Wii SD pack (d2x + Fakemote, ciosmaps.xml edited)
install.sh        install on an existing Raspberry Pi OS Lite (Trixie):
                  curl -fsSL https://raw.githubusercontent.com/Rev4N1/padmote/main/install.sh | sudo bash
tests/            pytest; GitHub Actions runs them on every push
```

How it works: the Pi's USB port is a configfs gadget, `054c:05c4`, one
DualShock 4 per player with the real report layout (`app/padmote/ds4.py`
documents it byte by byte), which [Fakemote](https://github.com/xerpi/fakemote)
turns into Wii Remotes inside the cIOS. Controllers are read with evdev (a
DualSense's buttons, motion and touchpad are grouped back into one). Rumble from
the Wii goes back to the controller.

**Releasing:** bump `__version__` in `app/padmote/__init__.py`, commit, push a
tag `vX.Y.Z`. The *Release* workflow tests, builds the image (pi-gen, about an
hour), the Wii pack (from the latest d2x and Fakemote) and the app tarball, and
publishes them; installed Pis update within a day (checksum-verified, rolled
back if the new version doesn't start).

## Credits

- **[Fakemote](https://github.com/xerpi/fakemote)** by xerpi (GPL-2.0) and
  [embedded-game-controller](https://github.com/embedded-game-controller/embedded-game-controller)
  (MIT): the Wii side that makes this possible.
- **[d2x cIOS](https://github.com/wiidev/d2x-cios)** and its installer, shipped
  unmodified in the Wii pack.
- **[Nintendont](https://github.com/FIX94/Nintendont)** for USB controllers in
  GameCube games.
- **[PicoGamepadConverter](https://github.com/Loc15/PicoGamepadConverter)**,
  for the ideas of pairing without an app and a shake button.
- **[pi-gen](https://github.com/RPi-Distro/pi-gen)** and
  [pi-gen-action](https://github.com/usimd/pi-gen-action) for the image, and
  **[skidbladnir](https://github.com/Rev4N1/skidbladnir)** for the Pi setup.

padmote is not affiliated with Nintendo or Sony. "Wii", "DualSense" and
"DualShock" are their trademarks, used only to describe compatibility. The USB
IDs padmote presents are a DualShock 4's, because that is what Fakemote and
Nintendont recognise.

## License

[MIT](LICENSE). The Wii pack contains d2x cIOS and Fakemote, under their own
GPL licenses.
