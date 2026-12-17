# Boot image integration

The root filesystem builder does not construct or modify Android boot
initramfs images. Obtain a known-working Android boot header v2 image from
the same device, with its complete Debian ramdisk and full DTB.

## Kernel-only packing

The wrapper requires Bash, Python 3, and a trusted MagiskBoot executable
compatible with your host. Obtain it from the [official Magisk project](https://github.com/topjohnwu/Magisk)
or build it from upstream source. On WSL2, use a Linux x86-64 executable;
on ARM64, use a compatible ARM64 executable. An Android-only binary may
require a compatible runtime. No sudo or rootfs build is required.
Run with regular files on a Linux filesystem:

    ./scripts/repack-boot.sh Image.gz BASE_BOOT OUTPUT_BOOT

MagiskBoot is found on PATH by default. To select a specific executable:

    ./scripts/repack-boot.sh --magiskboot /path/to/magiskboot Image.gz BASE_BOOT OUTPUT_BOOT

The MAGISKBOOT environment variable is also supported.

Use the raw ARM64 Image or the single gzip-compressed Image.gz from a verified
kernel build. Do not supply Image.gz-dtb or the small community DTB. The
packer preserves the base kernel compression format, the compressed ramdisk,
second-stage payload, recovery DTBO, full DTB, command line, load addresses
and other header data. It updates only kernel bytes, kernel size, necessary
section offset, Android boot ID and alignment. No init or USB patch is applied.
The wrapper calls MagiskBoot's unpack -n and repack -n commands in an
isolated temporary directory and checks the resulting raw sections and
header fields. There is no independent boot packing implementation or
fallback engine. The former POCO_USE_REPO_INIT option is not supported.

Both raw flattened device trees and Android DT table version 0 containers
(such as the stock Chopin table with magic 0xd7b7ab1e) are supported. Table
headers, entry bounds and embedded FDT magic/size are checked; the complete
original DTB section is retained byte-for-byte, including its table metadata.

For a base with an AVB footer, packing refuses by default. Choose one of
two explicit, mutually exclusive modes. To prepare an unsigned intermediate
image for a separate signing workflow, use:

    ./scripts/repack-boot.sh --unsigned Image.gz BASE_BOOT unsigned-candidate.img

For an already-unlocked device with a known-working full partition dump
that already tolerates an original boot-digest mismatch, a compatibility
candidate can retain the exact embedded vbmeta blob and partition size:

    ./scripts/repack-boot.sh --preserve-avb-layout Image.gz BASE_BOOT OUTPUT_BOOT

On Chopin this retains the 134217728-byte (128 MiB) layout. The wrapper keeps
the original vbmeta location when possible, relocates it if the new payload
requires more space, updates only the external AVB footer offsets, and
zero-fills the unused space. The signed vbmeta blob is copied unchanged;
its old boot digest is not updated. This is NOT a new signature or an
AVB-verified image, and bootloader acceptance is not guaranteed. Do not
use this mode on a locked device. Neither mode changes the installed
vbmeta partition, configures the bootloader, or flashes anything. A fresh
trusted signature requires a separate signing workflow. Unknown nonzero trailers, unsupported headers and
combined gzip-kernel/DTB inputs are rejected. Never flash the output merely
because component verification passed.

The packer prints SHA-256 hashes for all output sections and the final image.
It will not overwrite an input or existing output, read raw block devices,
or flash anything. Verify the kernel release, vendor-module ABI, signing
requirements, partition capacity and independent recovery access separately.
Run `python3 scripts/test-repack-boot.py` for synthetic wrapper tests using
a simulated MagiskBoot executable. Real MagiskBoot integration and
actual-device boot validation remain necessary.

## Rootfs and initramfs integration

The separately maintained Debian v1.1.1 init source is available at
`boot/initramfs/init`. If building a different initramfs, prepare and verify
that ramdisk explicitly outside the packer. The included init expects the
device-specific F2FS root partition and supplies network-mode information
to the system services. It uses /dev/sdc75 as its original default; inspect
and adapt to the actual device instead of copying partition numbers blindly.
The full BusyBox ramdisk, vendor firmware and private device backups are not
bundled.

The included init honors /etc/poco-disable-rescue-telnet. First-boot Telnet
requires an explicit /etc/poco-enable-rescue-telnet marker and absence of
the disable marker. Failed-boot network rescue requires the kernel flag
poco.rescue_telnet=1. Both provide unauthenticated root access; never enable
them on an untrusted network. A normal build disables rescue and uses SSH
public-key authentication.

Keep verified boot and partition backups off the device and an independent
fastboot/recovery path. Extract rootfs archives only onto the verified intended
Linux partition. No automatic partitioning, signing or flashing is provided.
