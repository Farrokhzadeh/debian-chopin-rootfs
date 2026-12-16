# Boot image integration

A root filesystem is not an Android boot image. This project does not include
the original working Debian v1.1.1 ramdisk, full device tree or partition
backups. Obtain a known-working Debian base image for your device, plus the
kernel from the [Chopin Docker kernel project](https://github.com/Farrokhzadeh/kernel_xiaomi_chopin_docker).

Obtain a compatible MagiskBoot executable from
[Magisk upstream](https://github.com/topjohnwu/Magisk) or build it from source,
observing its license. The supplied wrapper expects ARM64 MagiskBoot;
on x86-64 it invokes qemu-aarch64-static.

Run from the repository root:

    ./scripts/repack-boot.sh KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT

This wrapper also patches the base init's USB_CONTROLLER definition to detect
the UDC dynamically. It does not flash anything. It is intended for the
previously used Debian v1.1.1 init format, not arbitrary Android images.

Keep verified boot and partition backups. Unpack and compare the candidate's
kernel, DTB, ramdisk and header metadata before trying a boot. The full DTB
must be preserved from the known-working image. Read the kernel project's
[boot packaging guide](https://github.com/Farrokhzadeh/kernel_xiaomi_chopin_docker/blob/main/docs/BOOT-IMAGE.md)
for the separate kernel-only repacking workflow.

Extract the rootfs only onto a verified empty intended Linux root partition,
preserving numeric ownership, ACLs and xattrs. Do not blindly reuse partition
numbers from another phone. No automatic partitioning or flashing is provided.

Ensure the base init honors /etc/poco-disable-rescue-telnet and supplies the
network-mode information expected by the device services. Never expose an
unauthenticated recovery shell.
