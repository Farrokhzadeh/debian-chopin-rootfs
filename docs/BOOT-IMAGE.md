# Boot image integration

A root filesystem is not an Android boot image. The Debian v1.1.1 init
source is included in `boot/initramfs/init`, with network rescue made opt-in.
The complete BusyBox ramdisk, full device tree, boot header and partition
backups are not included. Obtain a known-working Debian base image for your device, plus the
kernel from the [Chopin Docker kernel project](https://github.com/Farrokhzadeh/kernel_xiaomi_chopin_docker).

Obtain a compatible MagiskBoot executable from
[Magisk upstream](https://github.com/topjohnwu/Magisk) or build it from source,
observing its license. The supplied wrapper expects ARM64 MagiskBoot;
on x86-64 it invokes qemu-aarch64-static.

Run from the repository root:

    ./scripts/repack-boot.sh KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT

By default the wrapper preserves the base init, except for its USB_CONTROLLER
patch to detect the UDC dynamically. To explicitly install the repository's
v1.1.1 init into the existing ramdisk instead:

    POCO_USE_REPO_INIT=1 ./scripts/repack-boot.sh KERNEL BASE_BOOT MAGISKBOOT OUTPUT_BOOT

The same UDC patch is applied. This does not assemble a new ramdisk or flash
anything. Verify the base includes the ARM64 BusyBox binary, its required
applets and the expected initramfs filesystem structure. The bundled init
uses `/dev/sdc75` (F2FS) as its original root partition default; inspect and
adapt it to your actual partition layout before use.

Keep verified boot and partition backups. Unpack and compare the candidate's
kernel, DTB, ramdisk and header metadata before trying a boot. The full DTB
must be preserved from the known-working image. Read the kernel project's
[boot packaging guide](https://github.com/Farrokhzadeh/kernel_xiaomi_chopin_docker/blob/main/docs/BOOT-IMAGE.md)
for the separate kernel-only repacking workflow.

Extract the rootfs only onto a verified empty intended Linux root partition,
preserving numeric ownership, ACLs and xattrs. Do not blindly reuse partition
numbers from another phone. No automatic partitioning or flashing is provided.

The included init honors `/etc/poco-disable-rescue-telnet` and supplies
network-mode information expected by the device services. First-boot Telnet
requires an explicit `/etc/poco-enable-rescue-telnet` marker and the absence
of the disable marker. Failed-boot network rescue requires the kernel
command-line flag `poco.rescue_telnet=1`. Both provide unauthenticated root
access; never enable them on an untrusted network. A normal build creates
the disable marker and uses SSH public-key authentication. The opt-in
changes and the repacked image have not been tested on hardware.
