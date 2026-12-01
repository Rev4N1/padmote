#!/bin/bash
# ========================================================
# setup.sh - Raspberry Pi Zero 2 W as a controller bridge
# for a Wii: Bluetooth controllers in, USB DualShock 4s
# out. Runs as root, with the app next to it, in either:
#
#   - the image build (GitHub Actions, pi-gen chroot):
#     writes files only, the Pi does the rest at first boot
#   - a running Pi (install.sh, from the latest release):
#     also installs packages and restarts services
#
#   setup.sh                                   everything
#   setup.sh system|wifi|gadget|bluetooth|app  one step
#
# Every step converges: re-running it changes only what
# differs, and keeps paired controllers and remaps.
# ========================================================
set -eu

DIR=$(cd "$(dirname "$0")" && pwd)
ok()   { printf '  [ ok ] %s\n' "$*"; }
warn() { printf '  [warn] %s\n' "$*"; }
hdr()  { printf '\n== %s\n' "$*"; }
die()  { printf '  [FAIL] %s\n' "$*"; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root (sudo)"

# Booted Pi, or an image being built (no systemd running there)?
LIVE=0
if [ -d /run/systemd/system ] && ! systemd-detect-virt --chroot --quiet 2>/dev/null; then
    LIVE=1
fi
live() { [ "$LIVE" = 0 ] || "$@"; }

# Optional settings from install.sh: PADS (players).
if [ -r "$DIR/pi.conf" ]; then
    # shellcheck source=/dev/null  # written by install.sh next to this script
    . <(tr -d '\r' < "$DIR/pi.conf")
fi
: "${PADS:=1}"

NEED_REBOOT=0
CFG=/boot/firmware/config.txt
[ -f "$CFG" ] || die "$CFG not found - this needs Raspberry Pi OS Lite (Trixie)"
APP_ROOT=/opt/padmote
STATE=/var/lib/padmote

# write_if_changed <path> - stdin is the wanted content. Returns 0 when the
# file was (re)written, 1 when it already matched.
write_if_changed() {
    local want
    want=$(cat)
    [ "$(cat "$1" 2>/dev/null)" = "$want" ] && return 1
    mkdir -p "$(dirname "$1")"
    printf '%s\n' "$want" > "$1"
}

# config_line <line> - make sure config.txt's [all] section has it
config_line() {
    grep -qxF "$1" "$CFG" || echo "$1" >> "$CFG"
}

# ---- system: packages, updates, and a card that survives power cuts --
phase_system() {
    hdr "Packages"
    export DEBIAN_FRONTEND=noninteractive
    if [ "$LIVE" = 0 ]; then
        # The image build installs them from image/stage-padmote/00-packages.
        python3 -c 'import evdev, aiohttp' 2>/dev/null || die "python3-evdev/python3-aiohttp missing from the image"
    elif apt-get -qq -o Acquire::Retries=3 -o DPkg::Lock::Timeout=600 update; then
        apt-get -qq -o Acquire::Retries=3 -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confdef \
            -o Dpkg::Options::=--force-confold full-upgrade \
            || warn "package upgrade failed - re-run once online"
        apt-get -qq -o Acquire::Retries=3 -o DPkg::Lock::Timeout=600 install unattended-upgrades bluez \
            python3-evdev python3-aiohttp \
            || die "couldn't install padmote's packages - re-run once online"
        apt-get -qq -o DPkg::Lock::Timeout=600 autoremove || true
    else
        python3 -c 'import evdev, aiohttp' 2>/dev/null \
            || die "no internet, and padmote's packages aren't installed yet - connect the Pi to Wi-Fi first"
        warn "no internet - package updates skipped; re-run once online"
    fi
    printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\nAPT::Periodic::AutocleanInterval "7";\n' \
        > /etc/apt/apt.conf.d/20auto-upgrades
    # Debian security and stable updates plus the Raspberry Pi archive
    # (kernel, firmware). A reboot an update needs happens at 04:30, when
    # nobody is playing. Old kernels go, or the card fills up over the years.
    write_if_changed /etc/apt/apt.conf.d/52padmote <<'EOF' || true
// Written by padmote's setup.sh.
Unattended-Upgrade::Origins-Pattern {
        "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
        "origin=Debian,codename=${distro_codename},label=Debian";
        "origin=Debian,codename=${distro_codename}-updates";
        "origin=Raspberry Pi Foundation,codename=${distro_codename}";
};
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
EOF
    systemctl enable unattended-upgrades >/dev/null 2>&1 || true
    live systemctl start unattended-upgrades >/dev/null 2>&1 || true
    [ -e /run/reboot-required ] && NEED_REBOOT=1
    ok "updates install themselves, rebooting at 04:30 if needed"

    hdr "Name"
    # The page is promised at http://padmote.local, so the Pi is called padmote
    # (the image already is). PADMOTE_KEEP_HOSTNAME=1 keeps the current name.
    if [ "$LIVE" = 1 ] && [ -z "${PADMOTE_KEEP_HOSTNAME:-}" ] && [ "$(hostname)" != padmote ]; then
        old=$(hostname)
        hostnamectl set-hostname padmote
        if grep -q "^127\.0\.1\.1" /etc/hosts; then
            sed -i "s/^127\.0\.1\.1.*/127.0.1.1\tpadmote/" /etc/hosts
        else
            printf '127.0.1.1\tpadmote\n' >> /etc/hosts
        fi
        NEED_REBOOT=1
        ok "renamed $old -> padmote"
    else
        ok "$(hostname)"
    fi

    hdr "Watchdog"
    if write_if_changed /etc/systemd/system.conf.d/watchdog.conf <<'EOF'
[Manager]
RuntimeWatchdogSec=14s
RebootWatchdogSec=2min
EOF
    then live systemctl daemon-reexec; fi
    ok "a hang reboots it within 14 s"

    hdr "SD card"
    # Logs in RAM only. The Pi loses power whenever the Wii turns off, so
    # writing as little as possible also protects the card.
    if write_if_changed /etc/systemd/journald.conf.d/volatile.conf <<'EOF'
[Journal]
Storage=volatile
RuntimeMaxUse=20M
EOF
    then live systemctl restart systemd-journald; fi
    systemctl disable man-db.timer >/dev/null 2>&1 || true
    ok "logs in RAM, no daily man-db rebuild"

    hdr "Unused hardware"
    systemctl disable getty@tty1.service serial-getty@ttyAMA0.service >/dev/null 2>&1 || true
    before=$(md5sum < "$CFG")
    sed -i -e 's/^dtoverlay=vc4-kms-v3d/#&/' \
           -e 's/^dtparam=audio=on$/dtparam=audio=off/' \
           -e 's/^camera_auto_detect=1$/camera_auto_detect=0/' \
           -e 's/^display_auto_detect=1$/display_auto_detect=0/' \
           -e '/^dtoverlay=disable-bt$/d' "$CFG"
    [ -z "$(tail -c1 "$CFG")" ] || echo >> "$CFG"
    [ "$(awk '/^\[/ {s=$0} END {print s}' "$CFG")" = "[all]" ] || echo "[all]" >> "$CFG"
    for l in gpu_mem=16 dtparam=act_led_trigger=none dtparam=act_led_activelow=on; do
        config_line "$l"
    done
    [ "$(md5sum < "$CFG")" = "$before" ] || NEED_REBOOT=1
    ok "LED, display, audio, consoles off; Bluetooth on"
}

# ---- wifi: home network, or padmote's own hotspot --------------------
phase_wifi() {
    hdr "Wi-Fi"
    # Power saving adds up to ~100 ms of latency; a dropped Wi-Fi is
    # retried forever.
    if write_if_changed /etc/NetworkManager/conf.d/padmote.conf <<'EOF'
[connection]
wifi.powersave = 2
connection.autoconnect-retries = 0
EOF
    then live nmcli general reload conf >/dev/null 2>&1 || true; fi
    # The hotspot the app opens when no home network answers (app/padmote/wifi.py).
    # Never started by NetworkManager itself: autoconnect=false.
    local f=/etc/NetworkManager/system-connections/padmote-hotspot.nmconnection
    if write_if_changed "$f" <<'EOF'
# Written by padmote's setup.sh.
[connection]
id=padmote-hotspot
type=wifi
interface-name=wlan0
autoconnect=false

[wifi]
mode=ap
ssid=padmote
band=bg
channel=6

[wifi-security]
key-mgmt=wpa-psk
psk=padmote123

[ipv4]
method=shared
address1=10.42.0.1/24

[ipv6]
method=ignore
EOF
    then
        chmod 600 "$f"
        live nmcli connection reload >/dev/null 2>&1 || true
    fi
    chmod 600 "$f"
    ok "home Wi-Fi if set, else its own: padmote / padmote123, page at http://10.42.0.1"
}

# ---- gadget: the Pi's USB port becomes DualShock 4 controllers -----
phase_gadget() {
    hdr "USB gadget"
    before=$(md5sum < "$CFG")
    # dwc2 in peripheral mode: the inner micro-USB port acts as a device.
    sed -i -e '/^dtoverlay=dwc2/d' "$CFG"
    config_line "dtoverlay=dwc2,dr_mode=peripheral"
    [ "$(md5sum < "$CFG")" = "$before" ] || NEED_REBOOT=1
    write_if_changed /etc/modules-load.d/padmote.conf <<'EOF' || true
# Written by padmote's setup.sh.
dwc2
libcomposite
EOF
    # Raspberry Pi OS's own USB gadget (network over the cable, enabled by
    # Imager's "USB gadget mode") would take the same port first: remove its
    # package, which loads g_ether at every boot, and never load g_ether.
    if dpkg -s rpi-usb-gadget >/dev/null 2>&1; then
        local u
        for u in $(systemctl list-unit-files --no-legend 'rpi-usb-gadget*' 2>/dev/null | awk '{print $1}'); do
            systemctl disable "$u" >/dev/null 2>&1 || true
        done
        DEBIAN_FRONTEND=noninteractive apt-get -qq -o DPkg::Lock::Timeout=600 purge rpi-usb-gadget >/dev/null 2>&1 \
            || warn "couldn't remove rpi-usb-gadget"
        NEED_REBOOT=1
    fi
    if [ -f /etc/modules-load.d/usb-gadget.conf ]; then
        rm -f /etc/modules-load.d/usb-gadget.conf
        NEED_REBOOT=1
    fi
    write_if_changed /etc/modprobe.d/padmote.conf <<'EOF' && NEED_REBOOT=1 || true
# Written by padmote's setup.sh: the USB port belongs to padmote's gadget.
install g_ether /bin/false
EOF
    if grep -q 'modules-load=dwc2,g_' /boot/firmware/cmdline.txt 2>/dev/null; then
        sed -i 's/ *modules-load=dwc2,g_[a-z_]*//' /boot/firmware/cmdline.txt
        NEED_REBOOT=1
    fi
    ok "USB port = DualShock 4 controller(s) for the Wii"
}

# ---- bluetooth: where the controllers connect ----------------------
phase_bluetooth() {
    hdr "Bluetooth"
    systemctl enable bluetooth.service >/dev/null 2>&1 || die "can't enable bluetooth.service"
    # Controllers reconnect quickly on their own; re-pairing a controller
    # that forgot the Pi just works.
    local changed=0 kv key
    for kv in "FastConnectable = true" "JustWorksRepairing = always" "AutoEnable = true"; do
        key=${kv%% =*}
        if grep -qE "^#?\s*$key\s*=" /etc/bluetooth/main.conf; then
            grep -qxF "$kv" /etc/bluetooth/main.conf || {
                sed -i -E "s|^#?\s*$key\s*=.*|$kv|" /etc/bluetooth/main.conf; changed=1; }
        fi
    done
    if [ "$LIVE" = 1 ]; then
        rfkill unblock bluetooth 2>/dev/null || true
        if [ "$changed" = 1 ]; then systemctl restart bluetooth.service; else systemctl start bluetooth.service; fi \
            || die "bluetooth.service didn't start (journalctl -u bluetooth)"
    fi
    ok "on, reconnects controllers automatically"
}

# ---- app: the bridge, its web page and its updater -----------------
phase_app() {
    hdr "padmote"
    [ -d "$DIR/app/padmote" ] || die "app/ not found next to $0 - use install.sh"
    version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$DIR/app/padmote/__init__.py")
    [ -n "$version" ] || die "can't read the app version"
    rel="$APP_ROOT/releases/$version"
    rm -rf "$rel.new"
    mkdir -p "$rel.new"
    cp -R "$DIR/app" "$DIR/systemd" "$rel.new/"
    find "$rel.new" -name __pycache__ -type d -prune -exec rm -rf {} +
    rm -rf "$rel"
    mv "$rel.new" "$rel"
    ln -sfn "$rel" "$APP_ROOT/current.new" && mv -T "$APP_ROOT/current.new" "$APP_ROOT/current"
    # Keep the newest three releases for rollback.
    # shellcheck disable=SC2012  # release dir names are plain version numbers
    ls -1dt "$APP_ROOT"/releases/*/ 2>/dev/null | tail -n +4 | xargs -r rm -rf

    mkdir -p "$STATE"
    python3 - "$STATE/settings.json" "$PADS" <<'EOF'
import json, sys, os
path, pads = sys.argv[1], int(sys.argv[2])
s = {}
if os.path.exists(path):
    with open(path) as f:
        s = json.load(f)
if s.get("pads") != pads:
    s["pads"] = pads
    with open(path + ".tmp", "w") as f:
        json.dump(s, f, indent=2)
    os.replace(path + ".tmp", path)
EOF

    for u in padmote.service padmote-update.service padmote-update.timer; do
        install -m 644 "$APP_ROOT/current/systemd/$u" "/etc/systemd/system/$u"
    done
    systemctl enable padmote.service padmote-update.timer >/dev/null 2>&1 \
        || die "couldn't enable padmote at boot"
    if [ "$LIVE" = 1 ]; then
        systemctl daemon-reload
        if [ "$NEED_REBOOT" = 0 ]; then
            systemctl restart padmote.service padmote-update.timer \
                || die "padmote didn't start (journalctl -u padmote)"
        fi
    fi
    ok "padmote $version: http://$(hostname).local, updates itself daily"
}

# ---- main ----------------------------------------------------------
case "${1:-all}" in
    system)    phase_system ;;
    wifi)      phase_wifi ;;
    gadget)    phase_gadget ;;
    bluetooth) phase_bluetooth ;;
    app)       phase_app ;;
    all)
        phase_system
        phase_wifi
        phase_gadget
        phase_bluetooth
        phase_app
        ;;
    *) die "usage: setup.sh [system|wifi|gadget|bluetooth|app|all]" ;;
esac

if [ "$LIVE" = 0 ]; then
    hdr "Done (image build: the Pi finishes setting up at first boot)"
elif [ "$NEED_REBOOT" = 1 ]; then
    hdr "Done - rebooting in 5 s to apply changes"
    systemd-run --quiet --collect --on-active=5 --unit=padmote-reboot systemctl reboot
else
    hdr "Done"
fi
