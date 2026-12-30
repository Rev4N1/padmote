# padmote

Play a real Wii with your PS5 controller (or any Bluetooth controller), up to
two of them. A Raspberry Pi Zero 2 W plugs into the back of the Wii and your
controllers connect to the Pi. In GameCube games the Wii sees GameCube
controllers; in Wii games, Wii Remotes with a Classic Controller or Nunchuk.

```
DualSense ── Bluetooth ──► Pi Zero 2 W ── USB cable ──► Wii (back USB port)
```

> **Status:** tested on one Wii (ModMii softmod, USB Loader GX, Nintendont)
> with two DualSenses, in both modes. Other controllers should work but are
> untested. Please report how it goes.

## What you need

- A **Raspberry Pi Zero 2 W** and a **micro-SD card** (8 GB or more)
- A **micro-USB to USB-A data cable** (not a charge-only one)
- A **softmodded Wii** with the Homebrew Channel and USB Loader GX
- Your controller, and a computer (Windows, Mac or Linux) to prepare the SD cards

## Setup: 3 steps, about 20 minutes

### 1. The Pi

1. Open [Raspberry Pi Imager](https://www.raspberrypi.com/software/): device
   **Raspberry Pi Zero 2 W**, OS **Raspberry Pi OS (other) → Raspberry Pi OS
   Lite (64-bit)**, then your micro-SD card.
2. When it asks about settings, choose **Edit settings** and set: hostname
   **`padmote`**, a username and password, **your home Wi-Fi**, and on the
   *Services* tab **Enable SSH** (password). Write the card.
3. Put the card in the Pi and power it from any USB charger (`PWR` port). Give
   it two minutes, then open a terminal (Windows: *PowerShell*; Mac/Linux:
   *Terminal*) and log in with the username you chose:

   ```
   ssh yourname@padmote.local
   ```

4. Install padmote (it asks for your password once, takes about 10 minutes and
   reboots the Pi at the end):

   ```
   curl -fsSL https://raw.githubusercontent.com/Rev4N1/padmote/main/install.sh | sudo bash
   ```

Already have a Pi running Raspberry Pi OS Lite (Trixie)? Steps 3–4 are all it
needs: the install renames it `padmote` and takes over its USB port (it
removes Raspberry Pi OS's own "USB gadget mode").

### 2. The Wii (once)

1. Download **`padmote-wii-sd.zip`** from the [latest release](https://github.com/Rev4N1/padmote/releases/latest) and copy its `apps`
   folder to the root of the Wii's SD card (unpacks to `apps/d2x-fakemote/` so
   it won't overwrite ModMii's `apps/d2x-cios-installer/`).
2. On the Wii: Homebrew Channel → **d2x cIOS Installer (Fakemote)**. Choose IOS
   base **58** and slot **252** (a ModMii setup already uses 248–251), and
   install.
3. USB Loader GX: pick a game → its settings → *Game Load* → **Game IOS = 252**.
   Once it works, set it for every game in *Settings → Global Settings →
   Loader Settings → Game IOS*.

### 3. Play

1. Plug the Pi's **USB** port (the inner one, not `PWR`) into a **USB port on
   the back of the Wii**, and turn the Wii on. The Pi starts with it.
2. Hold **Create + PS** on the DualSense until the light bar flashes quickly. It
   pairs by itself in a few seconds (light bar turns blue = player 1).
   From then on, just press **PS**.
3. Start the game from USB Loader GX (with a Wii Remote) and play. padmote
   starts in **GameCube mode**; for Wii games, switch to **Wii mode** first
   (hold **Create + Options** for 3 seconds, see below).

| Controller | Pairing mode |
|---|---|
| DualSense (PS5) | Hold **Create + PS** until the light flashes quickly |
| DualShock 4 (PS4) | Hold **Share + PS** until the light flashes quickly |
| Xbox (Bluetooth models) | Hold the **pair** button on top until the logo flashes fast |
| Switch Pro, 8BitDo | Hold the **sync** button (8BitDo: Switch or X-input mode) |

## The phone page (optional)

To remap buttons, see the players or add a second one, open the page on your
phone:

- **At home**:
  **http://padmote.local**
- **Away from home**, the Pi makes its own Wi-Fi a minute after starting: join
  **`padmote`** (password **`padmote123`**) and open **http://10.42.0.1**.
  From there you can put it on your home Wi-Fi.

On the page:
- **Buttons** next to a player: tap a Wii button, press the one you want on
  the controller. **Shake** is there too, for games that want a shake (a
  DualSense also shakes for real).
- **Mode**: GameCube games or Wii games (see below).
- **Players**: *Auto* (the default) follows how many controllers are
  connected, 1 or 2. *Always 1* / *Always 2* fix it: with *Always 2*, player 2
  is there for the game even before its controller connects. (In Wii mode a
  change of players reconnects padmote to the Wii, so on *Auto* that happens a
  couple of seconds after a 2nd controller connects, or 15 s after it leaves.)
- **Show the log**, if something goes wrong.

Wi-Fi is only for the page and for updates: playing doesn't need it.

## On the Wii: two modes

padmote is one of two USB devices, and the Wii only reads each one in its own
kind of game. **Hold Create + Options for 3 seconds** on a controller (or use
the page) to switch; padmote reconnects in a few seconds. It starts in
GameCube mode each time the Wii turns on (the page's *Start in* changes that:
GameCube, Wii or last used). **Switch before
starting the game**, in USB Loader GX (the light: purple = GameCube mode):
Nintendont and Fakemote look for their controller only when the game starts,
and switching while a game runs unplugs padmote under it, which freezes the
Wii. padmote refuses while the game reads it, but a GameCube game started in
Wii mode doesn't read padmote at all, so it can't tell.

**GameCube mode** (the default) - GameCube games through Nintendont. padmote
is Nintendo's Wii U GameCube adapter, which Nintendont supports by itself:
player 1 and 2 are GameCube ports 1 and 2 (or the first free ones, if real
GameCube controllers are plugged in).

| DualSense | GameCube |
|---|---|
| ✕ / □ / ○ / △ | A / B / X / Y |
| L1 or R1 | Z |
| L2 / R2 | L / R (analog, click at full press) |
| Options | START |
| Sticks | Stick / C-stick |
| PS | quit the game (Nintendont) |

**Wii mode** - Wii games through Fakemote (Game IOS 252): a Wii Remote with a
Nunchuk or a Classic Controller per player. Every controller starts as a
**Classic Controller** each time a game starts (a second after it loads);
**L1 + Create + R3** switches to Wii Remote + Nunchuk and back, once per
press however long you hold it. In Classic mode the Wii Remote's own buttons
(A, B, 1, 2) aren't sent at all (Fakemote), so a game that asks for 1 or 2
needs Wii Remote + Nunchuk mode: △ is 1, □ is 2.

| DualSense | Classic Controller | Wii Remote + Nunchuk |
|---|---|---|
| ✕ / ○ / □ / △ | B / A / Y / X | A / B / 2 / 1 |
| Touchpad click | A | A |
| L1 / L2 | L / ZL | C / Z |
| R1 / R2 | R / ZR | - |
| Create / Options | − / + | − / + |
| PS | HOME | HOME |
| Sticks | Left / right stick | Nunchuk stick / pointer |
| L3 / R3 alone | - | - |
| **L1 + Create + R3** | switch to Nunchuk | switch to Classic |
| **R1 + Options + L3** | pointer: touchpad, right stick (moves), right stick (points) | same |

The combos only reach Fakemote through padmote: it holds back L3 and R3
(Fakemote uses them for nothing else) and, while the three buttons are held,
the other two as well. Holding any button for a game works as usual.

**The light bar** says what the controller is right now: **white** Wii Remote
+ Nunchuk, **orange** Classic Controller, **purple** GameCube mode.

**Buzzes** confirm a combo: one for Classic ⇄ Nunchuk; for the pointer, the
new mode's number: **1** touchpad, **2** right stick moves the pointer (like a
mouse), **3** right stick points (centred when you let go). Every game starts
on 1. The page shows each player's current type and pointer mode too.

**Reconnect** (HOME menu → Wii Remote Settings → Reconnect) drops Fakemote's
Wii Remotes; a second later they connect again by themselves, starting over
like at the start of a game: padmote switches them back to Classic Controller
and pointer mode 1. The console's SYNC button doesn't touch them. The player number is on the DualSense's small
white lights (a DualShock 4 has none). padmote makes every switch itself, so
the light stays right; white outside games is normal (no Fakemote running).

## Limits

- **Menus:** the controllers work in games. The Wii Menu and USB Loader GX's
  own menus use a Wii Remote.
- **Pointer:** from the touchpad or the right stick, not by aiming. Motion is
  tilt and shake.
- **Players:** 2 (Fakemote's own limit in Wii games). A second player can also
  use a real Wii Remote or GameCube controller.
- **Sensor bar:** set *Wii Settings → Sensor Bar Position* to **Below TV**.
  With *Above TV*, Fakemote 0.5.1 aims the pointer too low and the top of the
  screen can't be reached.
- **HOME menu pointer:** in the Wii's HOME menu the pointer only moves in the
  middle of the screen (Fakemote's pointer range); in games it covers it all.

## Troubleshooting

- **Nothing happens in the game:** padmote is in the other mode (GameCube mode
  for GameCube games, Wii mode for Wii games: hold **Create + Options** 3 s), or
  a Wii game isn't using IOS **252** (step 2.3), or the cable is in the Pi's
  `PWR` port, or it's a charge-only cable. The page's top box says when the
  USB side has a problem.
- **The controller won't pair:** put it in pairing mode again; if it was paired
  to a PS5 before, that's fine. Or press **Search now** on the page. padmote
  only searches by itself until a first controller is paired; after that, use
  **Search now** to add another controller.
- **The Wii froze:** padmote never unplugs its controllers from the Wii during
  a game (Fakemote can freeze the Wii on that): updates, mode switches and
  player changes wait until you quit the game. Avoid *Reconnect* in the HOME
  menu: padmote's Wii Remotes reconnect by themselves, and letting the
  Reconnect screen run out without pressing anything can freeze the Wii. If a
  bus-powered USB hard drive freezes mid-game while the Pi is also plugged into
  the Wii's USB port, the two devices may be overloading the Wii's shared 5 V
  USB rail: power the hard drive with a Y-cable / powered USB hub, or power the
  Pi from a wall charger (`PWR`) using a USB data-only cable / 5 V power
  blocker to the Wii (never connect a regular power+data cable to the Wii while
  also powering `PWR`, as the Pi Zero's two 5 V rails are tied together).
- **The controller turns off in a game and PS doesn't bring it back:** the
  Pi's Bluetooth chip got stuck (the log shows `hci0: ... tx timeout`).
  padmote notices within a few seconds and restarts the chip; then PS
  reconnects the controller. If it still doesn't, unplug the Pi and
  plug it back in, and send the log (it includes the Pi's Bluetooth messages).
- **Wrong buttons:** page → **Buttons** → *Set* on each wrong one, or *Back to
  default*.
- **The Wii freezes when you quit a GameCube game:** that's Nintendont going
  back to USB Loader GX, with or without padmote (it happens with a Wii Remote
  + Nunchuk too). The fix others report: in USB Loader GX, set *Settings →
  Global Settings → Loader Settings → Return to* to **Homebrew Channel** (or
  another installed channel) instead of leaving it empty.
- **USB Loader GX stays on a black screen at start:** start it a few seconds
  after turning the Wii on, once the Pi has connected (seen once, when the Pi
  connected while GX was starting).
- **`padmote.local` doesn't open:** use the Pi's IP address from your router's
  device list, or its own Wi-Fi (`padmote`, then http://10.42.0.1).

**Updates:** the first time you open the page, it asks whether padmote should
install its updates by itself (once a day, never while someone is playing).
Until you answer, and if you say no, it only checks and the page shows when a
new version is out: press *Update now*. Change it any time under *Settings →
Install updates automatically*.

## For developers

```
app/padmote/      the bridge (Python 3): USB gadget (DS4s or GameCube adapter), controllers, web page, updates
setup.sh          configures Raspberry Pi OS (run by install.sh, safe to re-run)
tools/            make_wii_pack.py: the Wii SD pack (d2x + Fakemote, ciosmaps.xml edited)
install.sh        fetches the latest release, checks it, runs setup.sh
tests/            pytest; GitHub Actions runs them on every push
```

How it works: the Pi's USB port is a configfs gadget. In Wii mode it is one
DualShock 4 (`054c:05c4`) per player with the real report layout
(`app/padmote/ds4.py` documents it byte by byte), which
[Fakemote](https://github.com/xerpi/fakemote) turns into Wii Remotes inside the
cIOS. In GameCube mode it is Nintendo's Wii U GameCube adapter (`057e:0337`,
full speed like the real one; `gcadapter.py`), which Nintendont reads as up to
four GameCube ports. Controllers are read with evdev (a DualSense's buttons,
motion and touchpad are grouped back into one). Rumble from the Wii goes back
to the controller.

**Releasing:** bump `__version__` in `app/padmote/__init__.py`, commit, push a
tag `vX.Y.Z`. The *Release* workflow tests, builds the Wii pack (from the
latest d2x and Fakemote) and the app tarball, and publishes them; Pis with
automatic updates on install it within a day (checksum-verified, rolled back
if the new version doesn't start), the others show it on the page.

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
- **[skidbladnir](https://github.com/Rev4N1/skidbladnir)** for the Pi setup.

padmote is not affiliated with Nintendo or Sony. "Wii", "DualSense" and
"DualShock" are their trademarks, used only to describe compatibility. The USB
IDs padmote presents are a DualShock 4's and the Wii U GameCube adapter's,
because those are what Fakemote and Nintendont recognise.

## License

[MIT](LICENSE). The Wii pack contains d2x cIOS and Fakemote, under their own
GPL licenses.
