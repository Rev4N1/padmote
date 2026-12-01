#!/bin/bash -e
# shellcheck disable=SC2154  # ROOTFS_DIR and copy_previous/on_chroot come from pi-gen
# pi-gen: start from the previous stage's root filesystem (stage2 = Lite).
if [ ! -d "${ROOTFS_DIR}" ]; then
	copy_previous
fi
