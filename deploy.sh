#!/usr/bin/env bash
# ========================================================
# deploy.sh - the one command you run on the PC.
# Linux, macOS or Git Bash on Windows; README.md also
# shows every step by hand. Settings: padmote.conf.
#
#   ./deploy.sh
#
# No options. It finds the Pi over Wi-Fi, copies setup.sh
# and the padmote app from this checkout, and runs the
# whole setup. The same command sets up a freshly flashed
# Pi and updates an existing one; every step is safe to
# re-run.
# ========================================================
set -euo pipefail
cd "$(dirname "$0")"

CONF=padmote.conf

# What the Pi gets from padmote.conf. Everything else stays on the PC.
PI_VARS="PI_NAME PADS"

say()  { printf '\n>>> %s\n' "$*"; }
warn() { printf 'deploy: %s\n' "$*" >&2; }
die()  { printf 'deploy: %s\n' "$*" >&2; exit 1; }

[ "$#" -eq 0 ] || die "deploy.sh takes no arguments - it always runs the full setup"

# ---- config ---------------------------------------------------------

[ -f "$CONF" ] || die "$CONF is missing: cp -n $CONF.example $CONF, then fill it in"
set +u
# shellcheck source=/dev/null  # the user's file, not in this repo
. "./$CONF"
set -u
: "${PI_USER:=}" "${PI_HOST:=}" "${PI_PASSWORD:=}" "${PADS:=2}"
[ -n "$PI_HOST" ] || PI_HOST="${PI_NAME:-}.local"

require() {
    local v
    for v in "$@"; do
        [ -n "${!v:-}" ] && [ "${!v}" != CHANGE_ME ] || die "set $v in $CONF"
    done
}

valid_config() {
    require PI_USER PI_NAME
    case "$PI_NAME" in
        ""|-*|*-|*[!a-z0-9-]*) die "PI_NAME must be a hostname: a-z, 0-9 and -" ;;
    esac
    case "$PI_USER" in
        ""|-*|*[!a-z0-9_-]*) die "PI_USER must be a lowercase username" ;;
    esac
    case "$PADS" in
        1|2|3|4) ;;
        *) die "PADS must be 1, 2, 3 or 4" ;;
    esac
}

# sq <value> - single-quoted for any POSIX shell
sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# emit VAR... - shell assignments setup.sh can source
emit() {
    local v
    for v in "$@"; do printf '%s=%s\n' "$v" "$(sq "${!v-}")"; done
}

# ---- ssh ------------------------------------------------------------

# Passwords only. With sshpass installed, PI_PASSWORD is typed for you;
# without it (Windows), ssh asks. Host keys aren't pinned: every reflash
# makes new ones.
SSH_OPTS=(-o ConnectTimeout=10 -o ServerAliveInterval=5 -o ServerAliveCountMax=3
          -o PubkeyAuthentication=no -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
          -o LogLevel=ERROR)

pw() {
    if [ -n "$PI_PASSWORD" ] && command -v sshpass >/dev/null; then
        SSHPASS=$PI_PASSWORD sshpass -e "$@"
    else
        "$@"
    fi
}

# ---- deploy ---------------------------------------------------------

# 1. setup.sh, the app and pi.conf travel as one tarball on SSH's stdin
#    into a private temp dir on the Pi (no length limit, works on Windows).
# 2. A second SSH session runs setup.sh with sudo and deletes the dir,
#    also on a signal. With PI_PASSWORD set, sudo is answered from it.
cmd_deploy() {
    valid_config
    local login="$PI_USER@$PI_HOST" stage dir unlock="" rc=0
    stage=$(mktemp -d)
    trap 'rm -rf "$stage"' EXIT
    mkdir -p "$stage/bundle"
    cp -R setup.sh app systemd "$stage/bundle/"
    emit $PI_VARS > "$stage/bundle/pi.conf"
    find "$stage/bundle" -name __pycache__ -type d -prune -exec rm -rf {} +

    say "copying to $login"
    dir=$(tar -C "$stage/bundle" -czf - . | pw ssh "${SSH_OPTS[@]}" "$login" '
        h=$(hostname); d=$(mktemp -d) && chmod 700 "$d" && tar -xzf - -C "$d" && printf "%s %s" "$h" "$d"') \
        || die "can't reach $login - is the Pi on your Wi-Fi? (check PI_HOST and PI_PASSWORD)"
    [ "${dir%% *}" = "$PI_NAME" ] \
        || die "$PI_HOST answered as '${dir%% *}', not $PI_NAME - not touching it"
    dir=${dir#* }

    [ -n "$PI_PASSWORD" ] && \
        unlock="{ echo $(printf '%s\n' "$PI_PASSWORD" | base64 | tr -d '\n') | base64 -d | sudo -S -p '' -v 2>/dev/null || true; } &&"
    say "full setup on $login"
    pw ssh -t "${SSH_OPTS[@]}" "$login" "
        trap \"rm -rf $(sq "$dir")\" EXIT HUP INT TERM &&
        $unlock sudo bash $(sq "$dir/setup.sh")" || rc=$?
    case "$rc" in
        0)   say "done - open http://$PI_HOST on your phone" ;;
        255) die "SSH to $login failed (wrong PI_PASSWORD, or the connection dropped) - re-run" ;;
        *)   die "setup failed on the Pi (exit $rc)" ;;
    esac
}

cmd_deploy
