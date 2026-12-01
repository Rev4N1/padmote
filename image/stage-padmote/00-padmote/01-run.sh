#!/bin/bash -e
# shellcheck disable=SC2154  # ROOTFS_DIR and copy_previous/on_chroot come from pi-gen
# pi-gen: run padmote's setup.sh inside the image. The release workflow puts
# setup.sh, app/ and systemd/ in files/ first.
install -d "${ROOTFS_DIR}/tmp/padmote-setup"
cp -R files/. "${ROOTFS_DIR}/tmp/padmote-setup/"
on_chroot <<CHROOT
bash /tmp/padmote-setup/setup.sh
rm -rf /tmp/padmote-setup
CHROOT
