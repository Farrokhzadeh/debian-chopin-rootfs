#!/usr/bin/env bash
# Repack a user-supplied Debian v1.1.1 boot image; never flash a device.
set -euo pipefail
if [[ $# != 4 ]]; then
    echo "Usage: $0 KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT" >&2
    exit 2
fi
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
kernel=$(realpath -e -- "$1")
base=$(realpath -e -- "$2")
magiskboot=$(realpath -e -- "$3")
output=$(realpath -m -- "$4")
[[ -f "$kernel" && -f "$base" && -x "$magiskboot" ]] || exit 1
[[ ! -e "$output" ]] || { echo "Output already exists" >&2; exit 1; }
runner=()
if [[ $(uname -m) != aarch64 ]]; then
    runner=(qemu-aarch64-static)
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
cp -- "$base" base.img
"${runner[@]}" "$magiskboot" unpack base.img
[[ -s ramdisk.cpio ]] || exit 1
case "${POCO_USE_REPO_INIT:-0}" in
    0) "${runner[@]}" "$magiskboot" cpio ramdisk.cpio "extract init init-patch" ;;
    1) cp -- "$repo_dir/boot/initramfs/init" init-patch ;;
    *) echo "POCO_USE_REPO_INIT must be 0 or 1" >&2; exit 2 ;;
esac
sh -n init-patch
sed -i 's|^readonly USB_CONTROLLER=.*|USB_CONTROLLER="$(ls /sys/class/udc 2>/dev/null \| head -n 1)"|' init-patch
"${runner[@]}" "$magiskboot" cpio ramdisk.cpio "add 0750 init init-patch"
cp -- "$kernel" kernel
"${runner[@]}" "$magiskboot" repack base.img "$output"
[[ -s "$output" ]]
sha256sum "$output"
echo "Nothing was flashed."
