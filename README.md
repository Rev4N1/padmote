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
> but nobody has played on a Wii with it yet. It starts with **one** player;
> try more once that works (step 4).

## Setup (about 30 minutes)

### 1. What you need

- **A Raspberry Pi Zero 2 W**, a micro-SD card (8 GB or more), and a PC with
  [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
- **A micro-USB to USB-A data cable** (not a charge-only one): it goes from the
  Pi's inner port, marked **USB**, to the Wii, and powers the Pi too.
- **A softmodded Wii** with the Homebrew Channel, USB Loader GX and a free rear
  USB port.
- **Your controllers**, and your phone for the web page.

### 2. The Pi

1. **Flash the card.** In Raspberry Pi Imager choose *Raspberry Pi Zero 2 W* →
   *Raspberry Pi OS Lite (64-bit)*. When it offers to customise, set:
   - hostname **`padmote`**,
   - a username and password (you'll type them once, in the next step),
   - your Wi-Fi and its country,
   - **SSH on** (with password).
2. **Start the Pi**: card in, plug it into any USB charger, wait 3 minutes.
3. **Install padmote.** On your PC open a terminal (Windows: PowerShell), log
   in to the Pi with your username, and type the password when asked:

   ```powershell
   ssh <username>@padmote.local
   ```

   Then paste this on the Pi:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/Rev4N1/padmote/main/install.sh | sudo bash
   ```

   It takes about 10 minutes (system updates first) and reboots the Pi when it
   finishes. From then on it updates itself; running the same line again is
   also how you repair it.
4. **Check it:** open **http://padmote.local** on your phone (same Wi-Fi). You
   should see *Players* and a **Pair** button.

### 3. The Wii (once)

The Wii side is [Fakemote](https://github.com/xerpi/fakemote), a module that
turns USB DualShock 4s into Wii Remotes. It's installed as an extra cIOS, next
to the ones you have; it doesn't touch the Wii Menu. Have your NAND backup
before starting.

1. **Choose a free cIOS slot.** Don't overwrite the cIOS your loader uses: a
   ModMii setup already has d2x in **248–251**, so take **252** unless SysCheck
   (from the [Open Shop Channel](https://oscwii.org/)) shows it's taken.
2. **Copy to the SD card:**
   - [d2x cIOS Installer](https://github.com/wiidev/d2x-cios/releases) (the Wii
     version) to `sd:/apps/d2x-cIOS-Installer-Wii/`,
   - `FAKEMOTE.app` from [Fakemote's latest release](https://github.com/xerpi/fakemote/releases)
     into the installer's folder for the d2x version you'll install, for example
     `sd:/apps/d2x-cIOS-Installer-Wii/v11/beta3/d2x-v11-beta3/`.
3. **Tell the installer about it.** Open `sd:/apps/d2x-cIOS-Installer-Wii/ciosmaps.xml`
   in a text editor and find the line that starts with `<base ios="58"`:
   - add 1 to its `contentscount` and to its `modulescount`,
   - below the last `<content ...>` line of that base, add (with `0xNN` = the
     highest `id` in that base plus one, in hex; e.g. after `0x24` comes `0x25`):

     ```xml
     <content id="0xNN" module="FAKEMOTE" tmdmoduleid="-1"/>
     ```
4. **Install:** on the Wii, open d2x cIOS Installer from the Homebrew Channel,
   choose base **58** and slot **252**, and install.
5. **USB Loader GX:** pick a game → its settings → *Game Load* → *Game IOS* =
   **252**. Try one game first; once it works, set it for all games in
   *Settings → Global Settings → Loader Settings → Game IOS*. The loader's own
   menus keep using your Wii Remote.

**GameCube games** need none of this: Nintendont reads padmote directly, as a
USB DualShock 4 (player 1), with the `054C_05C4.ini` profile in `/controllers/`.

### 4. Play

1. **Plug the Pi** into the Wii's free rear USB port (the Pi's **USB** port, not
   `PWR`). Your hard drive stays in its port.
2. **Pair your controller** on http://padmote.local: press **Pair**, then put
   the controller in pairing mode:

   | Controller | Pairing mode |
   |---|---|
   | DualSense (PS5) | Hold **Create + PS** until the light bar flashes quickly |
   | DualShock 4 (PS4) | Hold **Share + PS** until the light bar flashes quickly |
   | Xbox (Bluetooth models) | Hold the **pair** button on top until the logo flashes fast |
   | Switch Pro, 8BitDo | Hold the **sync** button (8BitDo: in its Switch or X-input mode) |

   After that, pressing its PS / home button reconnects it whenever the Wii is on.
3. **Start the game** from USB Loader GX with your Wii Remote. The page says
   *The Wii is reading the controllers*; play with the DualSense. HOME is L3 or
   PS, **L1 + L3** switches Classic Controller ⇄ Nunchuk.
4. **More players:** on the page, *Settings → Players the Wii sees* → 2. Whether
   the Wii accepts two controllers through one USB plug is the one thing not
   proven yet: if player 1 stops working, set it back to 1 and tell me.

Each controller gets the next free player number and its light bar colour; the
↑ button on the page swaps players, and **Buttons** remaps them.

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
install.sh             what the setup line runs: latest release, checksum-verified, then setup.sh
setup.sh               runs on the Pi as root, one step at a time
app/padmote/           the bridge: Python 3, Debian's python3-evdev and python3-aiohttp
systemd/               the service and the daily updater
deploy.sh              for development: installs this checkout instead (padmote.conf.example)
tests/                 pytest, run by GitHub Actions on every push
```

On the Pi, `sudo bash setup.sh <step>` (from a release tarball) reruns one step.
To change the number of players at install time:
`curl -fsSL https://raw.githubusercontent.com/Rev4N1/padmote/main/install.sh | sudo env PADS=2 bash`.

| `setup.sh` step | |
|---|---|
| `system` | Updates, installs BlueZ, python3-evdev and python3-aiohttp, then keeps updating itself (Debian security and stable updates, the Raspberry Pi kernel and firmware), rebooting at 04:30 when needed. Hardware watchdog (reboots after a 14 s hang). Logs in RAM. LED, display, audio and idle consoles off. |
| `wifi` | Power saving off (lower latency), a dropped network retried forever. Wi-Fi is only for your phone's browser and updates; controllers use Bluetooth. |
| `gadget` | `dtoverlay=dwc2,dr_mode=peripheral` and `libcomposite`, so the inner USB port acts as a device. Turns off Raspberry Pi OS's own USB gadget if it was on. |
| `bluetooth` | BlueZ on, fast reconnects, re-pairing allowed. |
| `app` | Installs the app next to it to `/opt/padmote/releases/<version>` (`current` points at it), enables `padmote.service` and the daily `padmote-update.timer`. |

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

- **Multiple players need testing** on a real Wii (Setup, step 4.4). If the Wii only
  sees the first one, the fix is on the Fakemote side.
- **Menus:** controllers work where the Fakemote cIOS runs: in games. The Wii
  Menu and the loader's menus run on other IOS, so use a Wii Remote there.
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
- **`padmote.local` doesn't open:** wait a few minutes after power-on; some
  routers or Windows PCs don't resolve `.local` names, so try the Pi's IP
  address from your router's device list instead.
- **Something's broken:** run the install line again (step 2.3): it repairs and
  updates. Logs: `ssh <username>@padmote.local`, then `journalctl -u padmote -b`.

## Credits

- **[Fakemote](https://github.com/xerpi/fakemote)** by xerpi (GPL-2.0) and its
  controller library [embedded-game-controller](https://github.com/embedded-game-controller/embedded-game-controller)
  (MIT): the Wii side that makes this possible.
- **[Nintendont](https://github.com/FIX94/Nintendont)** for USB controllers in
  GameCube games, and **[d2x cIOS](https://github.com/wiidev/d2x-cios)**.
- **[skidbladnir](https://github.com/Rev4N1/skidbladnir)**, whose Pi setup this
  reuses.

padmote is not affiliated with Nintendo or Sony. "Wii", "DualSense" and
"DualShock" are their trademarks, used only to describe compatibility. The USB
IDs padmote presents are a DualShock 4's, because that is what Fakemote and
Nintendont recognise.

## License

[MIT](LICENSE)
