# Boot image integration

The root filesystem builder does not construct or modify Android boot
initramfs images. Obtain a known-working Android boot header v2 image from
the same device, with its complete Debian ramdisk and full DTB.

## Kernel-only packing

Obtain ARM64 MagiskBoot from [Magisk upstream](https://github.com/topjohnwu/Magisk).
On x86-64 the wrapper uses qemu-aarch64-static; on ARM64 it runs directly.
Use the original four-argument interface:

    ./scripts/repack-boot.sh KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT

The wrapper copies the complete base image into a temporary directory,
runs MagiskBoot unpack, replaces only the extracted kernel file, and runs
MagiskBoot repack using the same complete base image. This restores the
historical packing sequence without the init extraction, USB patch or CPIO
modification. MagiskBoot controls compression, image size and metadata.
There are no custom AVB modes, footer relocation, forced padding or signing.
No partitions are modified.

Use a verified kernel build and a known-working base image. Compare the
repacked kernel, ramdisk, full DTB and boot header independently. A changed
boot image is not guaranteed to pass verified boot. Check compatibility
and keep independent recovery access before flashing.
Run `python3 scripts/test-repack-boot.py` for wrapper command-sequence tests
with a simulated executable; these do not establish hardware bootability.

## Verified kernel upgrade (2026-12-17)

Official ARM64 MagiskBoot v31.1 was extracted from the upstream release APK
and run directly on Chopin. The [verified kernel build](https://github.com/Farrokhzadeh/chopin-linux-kernel/actions/runs/50105309891)
was repacked using this exact wrapper. The output retained the full 128 MiB
size, raw ramdisk, DTB, all non-kernel header fields, embedded vbmeta and AVB
footer. MagiskBoot updated the offsets and boot ID automatically. The device
booted successfully; Wi-Fi, SSH and Docker were operational. The preserved
AVB digest is not a new signature. The tested device was unlocked.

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
