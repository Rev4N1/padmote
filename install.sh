#!/bin/bash
# ========================================================
# install.sh - set up padmote on a Raspberry Pi, from the
# latest GitHub release. Run on the Pi:
#
#   curl -fsSL https://raw.githubusercontent.com/Rev4N1/padmote/main/install.sh | sudo bash
#
# Players: "sudo env PADS=2 bash" for 2 (default 1, or what
# the web page was last set to). Safe to run again: it
# updates and keeps paired controllers and remaps.
# ========================================================
set -eu

REPO="${PADMOTE_REPO:-Rev4N1/padmote}"
DRY_RUN="${PADMOTE_DRY_RUN:-}"  # 1 = download and check the release, don't install (tests)
die() { printf 'install: %s\n' "$*" >&2; exit 1; }

[ -n "$DRY_RUN" ] || [ "$(id -u)" = 0 ] || die "run it with sudo: curl -fsSL https://raw.githubusercontent.com/$REPO/main/install.sh | sudo bash"
[ -n "$DRY_RUN" ] || [ -f /boot/firmware/config.txt ] || die "this is for Raspberry Pi OS (Trixie) on a Raspberry Pi"
command -v curl >/dev/null || die "curl is missing (sudo apt-get install curl)"

# Players: PADS=..., else what the web page saved, else 1.
if [ -z "${PADS:-}" ] && [ -r /var/lib/padmote/settings.json ]; then
    PADS=$(sed -n 's/.*"pads": *\([1-4]\).*/\1/p' /var/lib/padmote/settings.json | head -n1)
fi
PADS="${PADS:-1}"
case "$PADS" in 1|2|3|4) ;; *) die "PADS must be 1, 2, 3 or 4" ;; esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

printf 'Finding the latest padmote release...\n'
api=$(curl -fsSL --retry 3 "https://api.github.com/repos/$REPO/releases/latest") \
    || die "can't reach GitHub - is the Pi on the internet?"
version=$(printf '%s' "$api" | sed -n 's/.*"tag_name": *"v\{0,1\}\([0-9.]*\)".*/\1/p' | head -n1)
[ -n "$version" ] || die "no release found in $REPO"
base="https://github.com/$REPO/releases/download/v$version"
tarball="padmote-$version.tar.gz"

printf 'Downloading padmote %s...\n' "$version"
curl -fsSL --retry 3 -o "$work/$tarball" "$base/$tarball" || die "download failed"
curl -fsSL --retry 3 -o "$work/SHA256SUMS" "$base/SHA256SUMS" || die "download failed"
(cd "$work" && grep " $tarball\$" SHA256SUMS | sha256sum -c --quiet -) \
    || die "checksum mismatch - not installing"

mkdir "$work/bundle"
tar -xzf "$work/$tarball" -C "$work/bundle" --no-same-owner
[ -f "$work/bundle/setup.sh" ] || die "release $version has no setup.sh - too old for install.sh"
printf "PI_NAME='%s'\nPADS='%s'\n" "$(hostname)" "$PADS" > "$work/bundle/pi.conf"

if [ -n "$DRY_RUN" ]; then
    printf 'dry run: padmote %s downloaded and verified, setup.sh not run\n' "$version"
    exit 0
fi
bash "$work/bundle/setup.sh"
