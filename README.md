# Debian Chopin RootFS

Debian 12 (Bookworm) ARM64 root filesystem builder and device integration for
the **POCO X3 GT / Redmi Note 10 Pro 5G** (`chopin`, MediaTek MT6891/MT6893).

This project builds the Debian userspace used with the
[Chopin Linux kernel](https://github.com/Farrokhzadeh/chopin-linux-kernel).
It is not a replacement kernel, Android ROM or universal flashable image.

## What it provides

- Debian 12 ARM64 minimal userspace, built with debootstrap
- systemd, OpenSSH with public-key authentication, and USB Ethernet DHCP
- POCO Battery Guard v2: 60–65% power-path hold, temperature protection and 30–70% fallback
- MediaTek vendor Wi-Fi integration, persistent DHCP supervision and hardware button control
- Wi-Fi diagnostics and staged WPA2 profile management (see [network supervision](docs/NETWORK.md))
- Bundled ARM64 vendor mapping and haptic helpers, plus a MagiskBoot-based kernel-only boot-image packer
- Debian v1.1.1 init source with opt-in network rescue
- A single supported builder, a reviewable filesystem overlay and local automated checks

The original deployment used a Chopin phone and a compatible Xiaomi Android
vendor firmware. Hardware compatibility depends on the kernel, firmware,
partition layout and boot init. Wi-Fi supervision, DHCP recovery and the shared Bluetooth/WLAN calibration
sequence have been tested on a running Chopin installation, including a
reboot. Full rootfs installation, the latest serial-device timeout change,
physical multi-AP failover and real configuration rollback across power loss
still require hardware validation.

## Quick build (Ubuntu / WSL2)

Use a normal user with sudo access on a Linux filesystem, not a Windows-mounted
drive. The builder installs its host dependencies automatically. Internet
access to Debian and host package mirrors is required. Package versions are
resolved from the current Debian Bookworm repositories; the output is not
guaranteed to be bit-for-bit reproducible.

```bash
git clone https://github.com/Farrokhzadeh/debian-chopin-rootfs.git
cd debian-chopin-rootfs
make check
SSH_PUBLIC_KEY_FILE="$HOME/.ssh/id_ed25519.pub" make build
```

On x86-64 the builder uses QEMU user-mode emulation. Native ARM64 is supported
by the script without emulation. A full build requires sudo, working
binfmt_misc on x86-64, and sufficient storage for the rootfs and archive.

The builder creates a new rootfs and refuses to overwrite existing output.
Choose a fresh directory for repeat builds. If no public key is provided,
it uses an existing Ed25519 public key or generates a dedicated key locally.
The provisioned `poco` user has passwordless sudo; protect its SSH key.

| Environment variable | Purpose |
|---|---|
| `POCO_BUILD_DIR` | Output directory (default: repository `dist/`) |
| `SSH_PUBLIC_KEY_FILE` | Public key authorized for user `poco` |
| `WIFI_CONFIG_FILE` | Optional local wpa_supplicant configuration |
| `WIFI_COUNTRY` | Wi-Fi regulatory country code |
| `POCO_ASSET_DIR` | Override bundled ARM64 helpers (default: `assets/bin/`) |

The builder prompts for Wi-Fi locally if interactive; an unattended build
without a Wi-Fi config leaves Wi-Fi unconfigured.

## Build outputs

| Path | Purpose |
|---|---|
| `dist/rootfs/` | Unpacked Debian ARM64 filesystem |
| `dist/debian12-chopin-rootfs.tar.gz` | Archive with numeric ownership, ACLs and xattrs |
| `dist/SHA256SUMS` | Archive integrity checksum |

The archive is private by design: it may contain authorized keys, host keys
and Wi-Fi credentials. Do not distribute it as a public artifact.

## Hardware assets and boot prerequisites

A fresh clone includes the two original ARM64 hardware executables. Their
SHA-256 hashes are checked at build time. A complete bootable phone image
still requires the device-specific boot and firmware inputs below.

| Component | Source / requirement |
|---|---|
| Kernel | [Chopin Linux kernel](https://github.com/Farrokhzadeh/chopin-linux-kernel) |
| Debian boot init | Included: `boot/initramfs/init` (v1.1.1, opt-in rescue) |
| Full DTB, BusyBox ramdisk and boot header | Known-working device-specific base boot image |
| Vendor mapping helper | Bundled ARM64 executable; device layout must match |
| Haptic helper | Bundled ARM64 executable |
| Vendor modules and calibration | Stock firmware and the actual device |
| Kernel-only boot packer | Bash, Python 3 and host-compatible [MagiskBoot](https://github.com/topjohnwu/Magisk); Android boot header v2 |

See [bundled assets](assets/README.md), [hardware integration](docs/HARDWARE.md)
and [boot image packaging](docs/BOOT-IMAGE.md). Only the two original custom hardware helpers are bundled, unchanged.
Other binary artifacts and raw device backups are not redistributed.

## Repack a boot image (kernel upgrade)

Download and verify the kernel build from the
[Chopin Linux kernel repository](https://github.com/Farrokhzadeh/chopin-linux-kernel/actions).
Use a known-working Android boot header v2 image from your own device.

```bash
./scripts/repack-boot.sh Image.gz boot-original.img boot-new.img
```

The wrapper uses Bash, Python 3 and the upstream MagiskBoot executable.
Install a trusted host-compatible MagiskBoot on PATH, or supply it with
`--magiskboot /path/to/magiskboot` (or `MAGISKBOOT`). A Linux x86-64 build
can run in WSL2; a compatible ARM64 build can run on ARM64 Linux. No Magisk
app installation, sudo or rootfs build is required. It replaces the kernel while preserving
the original compressed ramdisk, full DTB, command line, load addresses and
other non-kernel components. It updates kernel-dependent header fields,
alignment and the Android boot ID. It does not patch init, change USB
configuration, sign images or flash partitions.

AVB-footer images require an explicit choice. `--unsigned` omits the
metadata for separate signing. For a known-working, unlocked device that
already tolerates an original boot-digest mismatch, `--preserve-avb-layout`
retains the original embedded vbmeta bytes, footer and full partition size
(e.g. 128 MiB on Chopin). This is a compatibility test, not re-signing:
the old boot digest can remain stale. Do not use it on a locked device. The wrapper has synthetic tests with a simulated engine, but has not yet
been validated with real MagiskBoot and a real device boot image.
Keep off-device partition backups and independent recovery access.

See [boot image packaging](docs/BOOT-IMAGE.md) for supported inputs and
verification details.

## Installing the root filesystem

Boot a compatible Chopin Linux recovery environment with F2FS support and
GNU tar. On the stock partition layout, reuse Android `userdata`
(`/dev/sdc75`); no GPT changes are needed. Preserve the other partitions,
including `super` and device calibration data.

**Warning:** Formatting userdata erases all Android user data. Back up data,
verify the partition identity and ensure it is unmounted and unused in
recovery before formatting it as F2FS (`mkfs.f2fs /dev/sdc75`). Use tools
and filesystem features compatible with the target kernel. Mount the new
filesystem, verify the rootfs archive checksum and extract it with GNU tar
using `--numeric-owner --acls --xattrs -xzpf` into the verified mountpoint.
Sync and unmount it before booting. See [boot image integration](docs/BOOT-IMAGE.md).
This procedure has not been retested end to end.

## Repository layout

```text
build.sh                 Main rootfs builder
Makefile                 Build and validation entry points
boot/initramfs/init      Debian v1.1.1 boot init source
overlay/
  etc/systemd/system/    Device service units
  usr/local/sbin/        Device scripts and DHCP hooks
scripts/
  check.sh               Syntax and service path checks
  repack-boot.sh          Kernel-only boot packing
assets/                   Bundled helpers, checksums and provenance
docs/                    Hardware and boot notes
```

## Local validation

Run `make check` locally to validate boot-packer, battery, haptic and network tests, script syntax,
service executable paths and bundled binary checksums. Run `make build` to
build the rootfs. No GitHub Actions workflows are configured.

Source checks do not replace a device boot test. The rootfs build and
physical hardware functionality must be verified separately.

## Scope and credits

This is an enthusiast project, not an official Xiaomi or Debian release.
Debian packages retain their original licenses. Thanks to the Debian,
MediaTek/Linux and [ChopinKernels](https://github.com/ChopinKernels)
communities, and [Magisk](https://github.com/topjohnwu/Magisk) for MagiskBoot, the boot-image packing engine.
No new license is asserted for the imported device scripts until their
ownership and licensing are confirmed.

Keep independent backups and a working recovery path. The project does not
automatically repartition or flash a phone.
