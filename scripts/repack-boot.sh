#!/usr/bin/env bash
# Replace only the kernel in a user-supplied boot image; never flash a device.
set -euo pipefail
if [[ $# != 4 ]]; then
    echo "Usage: $0 KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT" >&2
    exit 2
fi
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
cp -- "$kernel" kernel
"${runner[@]}" "$magiskboot" repack base.img "$output"
[[ -s "$output" ]]
sha256sum "$output"
echo "Nothing was flashed."
