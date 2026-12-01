# padmote

Play a real Wii with any Bluetooth controller (a DualSense, a DualShock 4, an
Xbox or Switch Pro controller, an 8BitDo...). A Raspberry Pi Zero 2 W sits in
the Wii's USB port: the controllers connect to it over Bluetooth, and the Wii
sees them as Wii Remotes with a Classic Controller (or Nunchuk) attached.

```
DualSense ─╮ Bluetooth                 USB cable
DualSense ─┼──────────► Pi Zero 2 W ───────────► Wii (rear USB port)
  ...    ──╯            (looks like DualShock 4s)   Fakemote cIOS: DS4 → Wii Remote + Classic
```

- **Any controller Linux supports**, up to **4 players**. Each one gets a
  player number and its light bar colour.
- **Remap anything** from your phone: open `http://padmote.local`, tap a Wii
  button, press the controller button you want. Saved per controller model.
- **Works in every Wii game** started through the Fakemote cIOS: the
  controllers are real Wii Remotes to the game, no per-game patches. Shaking the
  controller works (accelerometer), and the touchpad or right stick aims the
  pointer.
- **Updates itself.** The Pi installs new padmote releases from GitHub daily
  (with automatic rollback if one fails to start) and Debian/kernel security
  updates through `unattended-upgrades`, rebooting at 04:30 if one needs it.
- **Built for being unplugged.** The Pi loses power whenever the Wii turns off,
  so logs live in RAM and settings are written atomically.

> **Status: untested on real hardware.** The Pi side builds and its tests pass,
> but nobody has played on a Wii with it yet. Start with **one** player (§6).

**Quick start.** Flash the card (§3), set up the Wii (§5), then:

```bash
cp -n padmote.conf.example padmote.conf   # fill in every CHANGE_ME
./deploy.sh                               # with the Pi booted on your Wi-Fi
```

## 1. What you need

- **A Raspberry Pi Zero 2 W** and a micro-SD card (8 GB or more), with
  [Raspberry Pi Imager](https://www.raspberrypi.com/software/) 2.x.
- **A micro-USB to USB-A data cable**, from the Pi's inner **USB** port (not
  `PWR`) to the Wii. It also powers the Pi.
- **A softmodded Wii** with the Homebrew Channel and a USB loader (USB Loader
  GX), and a free rear USB port. Your USB hard drive keeps port 0.
- **Your controllers.**
- **PC:** `bash` and `ssh`: Linux, macOS, or Git Bash on Windows.
  [`sshpass`](https://sourceforge.net/projects/sshpass/) is optional: it types
  the Pi's password for you (Linux/macOS).

## 2. Configure

```bash
cp -n padmote.conf.example padmote.conf
```

Fill in every `CHANGE_ME`: the user and password you'll create in Imager, and
`PADS`, how many players the Wii sees (1–4; changeable later on the web page).
`padmote.conf` is git-ignored.

## 3. Flash and set up the Pi (about 15 minutes)

1. **Flash the card** with Raspberry Pi Imager: *Raspberry Pi Zero 2 W* →
   *Raspberry Pi OS Lite (64-bit)* (Trixie). In Customisation, set:
   - the hostname `padmote` (or your `PI_NAME`), and the user and password
     from `padmote.conf`,
   - your Wi-Fi and its country,
   - **enable SSH**.

   Don't enable USB gadget mode: padmote uses that port for the Wii.

2. **Boot it** from any USB charger (the `PWR` port is fine for this first
   time) and wait 2–3 minutes for it to join your Wi-Fi.

3. **Set it up:**

   ```bash
   ./deploy.sh
   ```

   It reaches the Pi at `<PI_NAME>.local` (or `PI_HOST`), checks its hostname
   before touching anything, copies `setup.sh` and the app from this checkout,
   and runs the whole setup: updates, Bluetooth, the USB gadget, the app and
   its updater. It reboots at the end. On Windows without `sshpass`, SSH asks
   the password twice (copy, then run) and `sudo` once.

   The same command is the maintenance run after changing `padmote.conf`.

   By hand: copy the files over and run `setup.sh` on the Pi:

   ```powershell
   scp -r setup.sh app systemd <PI_USER>@padmote.local:padmote-setup/
   ```

   ```powershell
   ssh -t <PI_USER>@padmote.local "printf 'PI_NAME=padmote\nPADS=2\n' > padmote-setup/pi.conf && sudo bash padmote-setup/setup.sh; rm -rf padmote-setup"
   ```

4. **Open `http://padmote.local`** on your phone (same Wi-Fi). You should see
   the players and a **Pair** button.

## 4. Pair your controllers

On the web page, press **Pair**, then put the controller in pairing mode:

| Controller | Pairing mode |
|---|---|
| DualSense (PS5) | Hold **Create + PS** until the light bar flashes quickly |
| DualShock 4 (PS4) | Hold **Share + PS** until the light bar flashes quickly |
| Xbox (Bluetooth models) | Hold the **pair** button on top until the logo flashes fast |
| Switch Pro, 8BitDo | Hold the **sync** button (8BitDo: in its Switch or X-input mode) |

The page says when it's paired. From then on, pressing the controller's home
button (PS, Xbox...) reconnects it whenever the Pi is on. The first controller
to connect is player 1, the next player 2, and so on; the ↑ button on the page
swaps players.

**Paired controllers** on the page lists them, with **Forget** to remove one.

## 5. Set up the Wii (once)

The Wii side is [Fakemote](https://github.com/xerpi/fakemote), a module for
d2x cIOS that turns USB DualShock 4s into Wii Remotes. You install it as an
extra cIOS slot, next to the ones you have; it doesn't touch the System Menu.

1. **Pick a free cIOS slot.** Your current USB loader uses 249 (and maybe 250,
   251). Open SysCheck (from the [Open Shop Channel](https://oscwii.org/)) and look
   for a slot between 240 and 255 that isn't installed, for example **248**.
2. **Get the files** on your SD card:
   - [d2x cIOS Installer](https://github.com/wiidev/d2x-cios/releases) (the Wii
     version) → `sd:/apps/d2x-cIOS-Installer-Wii/`,
   - `FAKEMOTE.app` from [Fakemote's latest release](https://github.com/xerpi/fakemote/releases),
     copied into the installer's folder for the d2x version you'll install
     (for example `sd:/apps/d2x-cIOS-Installer-Wii/v11/beta3/d2x-v11-beta3/`).
3. **Add Fakemote to base IOS 58** in `sd:/apps/d2x-cIOS-Installer-Wii/ciosmaps.xml`.
   Find the line `<base ios="58" ...>`, add 1 to its `contentscount` and
   `modulescount`, and after its last `<content ... module=...>` line add:

   ```xml
   <content id="0xNN" module="FAKEMOTE" tmdmoduleid="-1"/>
   ```

   where `0xNN` is the highest `id` in that base plus one, in hex. Base 58 is
   the one that works with both rear USB ports (Fakemote's own advice).
4. **Install it:** run d2x cIOS Installer from the Homebrew Channel, choose
   base **58** and the free slot from step 1, and install.
5. **Use it in USB Loader GX:** *Settings → Global Settings → Loader Settings
   → Game IOS* = your new slot (for example 248). Optionally also
   *Settings → Global Settings → Loader IOS* = that slot, so the controllers
   also work in the loader's menus.
6. **Plug the Pi** (inner **USB** port) into the Wii's free rear USB port.

**GameCube games:** Nintendont doesn't use the cIOS, but it reads a USB
DualShock 4 directly, and padmote is one: player 1 works in GameCube games
with Nintendont's `054C_05C4.ini` controller profile (in `/controllers/`).

## 6. First test

1. With `PADS=1` (one player), turn the Wii on and pair a controller.
2. On `http://padmote.local`, the **Players** box says *The Wii is reading the
   controllers* once the Wii runs the Fakemote cIOS (a game started from USB
   Loader GX with the Game IOS from §5).
3. In a game, check buttons, sticks, HOME (L3 or PS), and **L1 + L3** to switch
   Classic Controller ⇄ Nunchuk.
4. Then try **two players**: set *Players the Wii sees* to 2 on the page.
   Whether the Wii's USB driver accepts two controllers on one USB plug is the
   one thing this project hasn't proven yet - please report what you see.

## On the Wii

| Controller (DualSense name) | Wii Classic Controller | Wii Remote + Nunchuk |
|---|---|---|
| ✕ / ○ / □ / △ | B / A / Y / X | A / B / 2 / 1 |
| L1 / R1 | L / R | C / Z (Nunchuk) |
| L2 / R2 | ZL / ZR | - |
| Create / Options | − / + | − / + |
| L3 or PS | HOME | HOME |
| Left stick / right stick | Left / right stick | Nunchuk stick / pointer |
| **L1 + L3** | switch to Nunchuk | switch to Classic |
| **R1 + R3** | pointer mode (touchpad, stick relative, stick absolute) | |

That's Fakemote's mapping; padmote's remap page changes which physical button
produces each of these. It also has **Classic ⇄ Nunchuk** and **Pointer mode**
as single buttons you can put anywhere.

## How it works

```
padmote.conf.example   every setting, in the order you fill them in
deploy.sh              the one command you run on the PC
setup.sh               runs on the Pi, one step at a time
app/padmote/           the bridge: Python 3, Debian's python3-evdev and python3-aiohttp
systemd/               the service and the daily updater
tests/                 pytest, run by GitHub Actions on every push
```

| `setup.sh` step | |
|---|---|
| `system` | Updates, installs BlueZ, python3-evdev and python3-aiohttp, then keeps updating itself (Debian security and stable updates, the Raspberry Pi kernel and firmware), rebooting at 04:30 when needed. Hardware watchdog (reboots after a 14 s hang). Logs in RAM. LED, display, audio and idle consoles off. |
| `wifi` | Power saving off (lower latency), a dropped network retried forever. Wi-Fi is only for your phone's browser and updates; controllers use Bluetooth. |
| `gadget` | `dtoverlay=dwc2,dr_mode=peripheral` and `libcomposite`, so the inner USB port acts as a device. Turns off Raspberry Pi OS's own USB gadget if it was on. |
| `bluetooth` | BlueZ on, fast reconnects, re-pairing allowed. |
| `app` | Installs the app from this checkout to `/opt/padmote/releases/<version>` (`current` points at it), enables `padmote.service` and the daily `padmote-update.timer`. |

The service (`python3 -m padmote run`):

- **USB:** builds a configfs gadget, `054c:05c4` with one HID function per
  player, each a DualShock 4 with the real report layout (`app/padmote/ds4.py`
  documents it byte by byte). Reports go out at up to 250 Hz, only when
  something changed or every 50 ms. Rumble and light bar from the Wii come back
  as output reports: rumble goes to the controller.
- **Controllers:** evdev. A DualSense or DualShock 4 is three devices to Linux
  (buttons, motion sensors, touchpad); they're grouped back by Bluetooth
  address, so motion and touchpad come through.
- **Web page:** port 80, JSON API, one HTML file. No login: anyone on your
  Wi-Fi can open it, like a console's own settings.
- **Updates:** `padmote-update.timer` daily, or *Update now*. It downloads the
  latest release's tarball and `SHA256SUMS` from GitHub, checks the hash,
  unpacks next to the running version, switches `current` and restarts; if the
  new version doesn't stay up for 15 s, it switches back. The page also shows
  Fakemote's latest version, because that part the Pi can't update for you.

### Releasing

Bump `__version__` in `app/padmote/__init__.py`, commit, and push a tag
`vX.Y.Z`. The *Release* workflow runs the tests, builds
`padmote-X.Y.Z.tar.gz` and `SHA256SUMS`, and publishes the release; every Pi
picks it up within a day.

## Limits

- **Multiple players need testing** on a real Wii (§6, step 4). If the Wii only
  sees the first one, the fix is on the Fakemote side.
- **Wii Menu:** controllers work where the Fakemote cIOS runs (games and, with
  the Loader IOS setting, USB Loader GX). The System Menu uses its own IOS;
  Priiloader can change that, but it's left alone here.
- **GameCube:** player 1 only (Nintendont's USB controller support).
- **No pointer from aiming the controller:** the Wii's pointer comes from the
  touchpad or the right stick (R1 + R3 switches mode). Motion is the
  accelerometer only (shaking, tilting).
- **Bluetooth range and 2.4 GHz:** the Zero 2 W's single antenna serves Wi-Fi
  and Bluetooth. If controllers lag, keep the Wi-Fi router away from the Pi.
- **Power:** the Pi runs from the Wii's USB port (500 mA), enough for a Zero 2 W.

## Troubleshooting

- **The page says the Wii isn't reading the controllers:** the game isn't
  running on the Fakemote cIOS (check *Game IOS* in USB Loader GX), or the
  cable is in the Pi's `PWR` port instead of `USB`, or it's a charge-only cable.
- **A controller won't pair:** put it in pairing mode again *after* pressing
  Pair; if it was paired to another device (a PS5), that's fine, it re-pairs.
  Still nothing: *Forget* it on the page and retry.
- **Wrong buttons:** *Buttons* next to the player, then *Set* on each wrong
  one. *Back to default* undoes all changes for that controller model.
- **Logs:** `ssh <PI_USER>@padmote.local`, then `journalctl -u padmote -b`.
  `sudo bash setup.sh app` (in a copy from deploy) reinstalls just the app.

## Credits

- **[Fakemote](https://github.com/xerpi/fakemote)** by xerpi (GPL-2.0) and its
  controller library [embedded-game-controller](https://github.com/embedded-game-controller/embedded-game-controller)
  (MIT): the Wii side that makes this possible.
- **[Nintendont](https://github.com/FIX94/Nintendont)** for USB controllers in
  GameCube games, and **[d2x cIOS](https://github.com/wiidev/d2x-cios)**.
- **[skidbladnir](https://github.com/Rev4N1/skidbladnir)**, whose Pi setup this
  reuses.
- Earlier commits of this repo hold an unmodified import of
  [PepoMote](https://aplicaciones.pepotech.es/descargas/pepomote) 2.3.3
  (GPL-3.0), from an approach that was dropped; none of it is used here.

padmote is not affiliated with Nintendo or Sony. "Wii", "DualSense" and
"DualShock" are their trademarks, used only to describe compatibility. The USB
IDs padmote presents are a DualShock 4's, because that is what Fakemote and
Nintendont recognise.

## License

[MIT](LICENSE)
