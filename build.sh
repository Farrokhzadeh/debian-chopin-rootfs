#!/usr/bin/env bash
set -Eeuo pipefail
umask 022

# Build a Debian 12 (bookworm) ARM64 rootfs for a POCO X3 GT from Ubuntu on
# Windows 11 WSL2 or native Linux. Never flashes a device.
#
# Usage: ./build.sh
# Optional environment variables:
#   POCO_BUILD_DIR       Build/output directory (default: repository dist/)
#   POCO_ASSET_DIR       Local override for bundled ARM64 helpers (default: assets/bin/)
#   WIFI_CONFIG_FILE     Existing wpa_supplicant configuration to install
#   WIFI_COUNTRY         Two-letter regulatory country code, e.g. US or GB
#   SSH_PUBLIC_KEY_FILE  Public key authorized for the Debian user "poco"

readonly SCRIPT_VERSION='1.0.0'
readonly DEBIAN_SUITE='bookworm'
readonly DEBIAN_ARCH='arm64'
readonly DEBIAN_MIRROR='https://deb.debian.org/debian'

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
BUILD_DIR="${POCO_BUILD_DIR:-$SCRIPT_DIR/dist}"
ROOTFS="$BUILD_DIR/rootfs"
OUT="$BUILD_DIR/debian12-chopin-rootfs.tar.gz"
ASSET_DIR="${POCO_ASSET_DIR:-$SCRIPT_DIR/assets/bin}"
MOUNTS_ACTIVE=0
GENERATED_SSH_PRIVATE_KEY=''
PROVISIONED_SSH_PUBLIC_KEY=''

log()  { printf '[*] %s\n' "$*"; }
warn() { printf '[!] %s\n' "$*" >&2; }
die()  { printf '[!] ERROR: %s\n' "$*" >&2; exit 1; }

cleanup() {
    if (( MOUNTS_ACTIVE )); then
        for target in \
            "$ROOTFS/dev/pts" \
            "$ROOTFS/dev" \
            "$ROOTFS/sys" \
            "$ROOTFS/proc"
        do
            if mountpoint -q "$target" 2>/dev/null; then
                sudo umount -R "$target" 2>/dev/null || \
                    warn "Could not unmount $target; close processes using it and unmount manually."
            fi
        done
    fi


}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

write_root_file() {
    local path=$1 mode=$2
    sudo install -D -m "$mode" /dev/stdin "$ROOTFS$path"
}

require_normal_wsl_user() {
    (( EUID != 0 )) || die 'Run this script as your normal WSL user, not with sudo.'

    grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null || \
        warn 'This does not look like WSL2. It may still work on native Ubuntu.'

    [[ "$BUILD_DIR" = /* ]] || die 'POCO_BUILD_DIR must be an absolute path.'
    [[ "$BUILD_DIR" != / && "$BUILD_DIR" != /mnt && "$BUILD_DIR" != /home ]] || \
        die 'Refusing an unsafe POCO_BUILD_DIR.'

    mkdir -p "$BUILD_DIR"
    BUILD_DIR="$(realpath -- "$BUILD_DIR")"
    [[ "$BUILD_DIR" != / && "$BUILD_DIR" != /mnt && "$BUILD_DIR" != /home ]] || die "Refusing an unsafe resolved build directory."
    ROOTFS="$BUILD_DIR/rootfs"
    OUT="$BUILD_DIR/debian12-chopin-rootfs.tar.gz"
    [[ ! -e "$ROOTFS" && ! -L "$ROOTFS" && ! -e "$OUT" && ! -L "$OUT" ]] || die "Build outputs already exist; choose a new POCO_BUILD_DIR."
    case "$(stat -f -c %T "$BUILD_DIR")" in
        9p|drvfs)
            die 'Build on the WSL Linux filesystem (for example under $HOME), not /mnt/c.'
            ;;
    esac
}

resolve_assets() {
    local helper
    (cd "$SCRIPT_DIR/assets/bin" && sha256sum -c SHA256SUMS) || die "Bundled helper integrity check failed."
    for helper in poco-dm-vendor-a haptic-periodic-aarch64; do
        if [[ -e "$ASSET_DIR/$helper" ]]; then
            [[ -f "$ASSET_DIR/$helper" && ! -L "$ASSET_DIR/$helper" ]] || die "Invalid local asset: $helper"
            readelf -h "$ASSET_DIR/$helper" | grep -q 'AArch64' || die "Asset is not AArch64 ELF: $helper"
        else
            die "Hardware helper missing: $ASSET_DIR/$helper"
        fi
    done
}

enable_arm64_binfmt() {
    local status=/proc/sys/fs/binfmt_misc/qemu-aarch64

    [[ "$(uname -m)" != aarch64 ]] || return 0
    if [[ ! -e /proc/sys/fs/binfmt_misc/register ]]; then
        sudo mkdir -p /proc/sys/fs/binfmt_misc
        sudo mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc
    fi

    sudo update-binfmts --enable qemu-aarch64 >/dev/null 2>&1 || true

    if [[ ! -e "$status" && -f /usr/lib/binfmt.d/qemu-aarch64.conf ]]; then
        sudo sh -c 'cat /usr/lib/binfmt.d/qemu-aarch64.conf > /proc/sys/fs/binfmt_misc/register'
    fi

    [[ -e "$status" ]] || die 'The qemu-aarch64 binfmt handler was not registered.'
    grep -q '^enabled' "$status" || {
        printf '1\n' | sudo tee "$status" >/dev/null
    }
    grep -q '^enabled' "$status" || die 'The qemu-aarch64 binfmt handler is disabled.'
}

mount_chroot_vfs() {
    sudo mkdir -p "$ROOTFS/proc" "$ROOTFS/sys" "$ROOTFS/dev/pts"
    MOUNTS_ACTIVE=1
    sudo mount -t proc proc "$ROOTFS/proc"
    sudo mount --rbind /sys "$ROOTFS/sys"
    sudo mount --make-rslave "$ROOTFS/sys"
    sudo mount --rbind /dev "$ROOTFS/dev"
    sudo mount --make-rslave "$ROOTFS/dev"
}

unmount_chroot_vfs() {
    for target in "$ROOTFS/dev/pts" "$ROOTFS/dev" "$ROOTFS/sys" "$ROOTFS/proc"; do
        mountpoint -q "$target" 2>/dev/null && sudo umount -R "$target"
    done
    MOUNTS_ACTIVE=0
}

install_base_system() {
    log 'Creating clean Debian ARM64 rootfs'
    sudo mkdir -- "$ROOTFS"

    sudo debootstrap \
        --arch="$DEBIAN_ARCH" \
        --foreign \
        --variant=minbase \
        --include=ca-certificates \
        "$DEBIAN_SUITE" \
        "$ROOTFS" \
        "$DEBIAN_MIRROR"

    if [[ "$(uname -m)" != aarch64 ]]; then
        sudo install -m 0755 /usr/bin/qemu-aarch64-static "$ROOTFS/usr/bin/qemu-aarch64-static"
    fi
    sudo chroot "$ROOTFS" /debootstrap/debootstrap --second-stage

    mount_chroot_vfs
    sudo cp -L /etc/resolv.conf "$ROOTFS/etc/resolv.conf"

    write_root_file /etc/apt/sources.list 0644 <<'EOF'
deb https://deb.debian.org/debian bookworm main contrib non-free-firmware
deb https://deb.debian.org/debian bookworm-updates main contrib non-free-firmware
deb https://security.debian.org/debian-security bookworm-security main contrib non-free-firmware
EOF

    printf '#!/bin/sh\nexit 101\n' | write_root_file /usr/sbin/policy-rc.d 0755
    sudo chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
        apt-get update
    sudo chroot "$ROOTFS" /usr/bin/env DEBIAN_FRONTEND=noninteractive \
        apt-get install -y --no-install-recommends \
            systemd-sysv dbus openssh-server sudo python3 \
            ca-certificates kmod iproute2 iw rfkill wireless-regdb \
            wpasupplicant udhcpc busybox-static \
            util-linux procps psmisc f2fs-tools \
            nano less curl dmsetup

    printf 'poco-x3-gt\n' | write_root_file /etc/hostname 0644
    write_root_file /etc/hosts 0644 <<'EOF'
127.0.0.1 localhost
127.0.1.1 poco-x3-gt
::1       localhost ip6-localhost ip6-loopback
ff02::1   ip6-allnodes
ff02::2   ip6-allrouters
EOF

    # DHCP replaces this after a lease. It is deliberately not copied from WSL.
    printf 'nameserver 1.1.1.1\nnameserver 8.8.8.8\n' | \
        write_root_file /etc/resolv.conf 0644
}

install_overlay() {
    local file rel mode helper
    while IFS= read -r -d '' file; do
        rel=${file#"$SCRIPT_DIR/overlay"}
        mode=$(stat -c %a "$file")
        sudo install -D -m "$mode" "$file" "$ROOTFS$rel"
    done < <(find "$SCRIPT_DIR/overlay" -type f -print0)
    for helper in poco-dm-vendor-a haptic-periodic-aarch64; do
        if [[ -f "$ASSET_DIR/$helper" ]]; then
            sudo install -D -m 0755 "$ASSET_DIR/$helper" "$ROOTFS/usr/local/libexec/$helper"
        fi
    done
}

configure_wifi() {
    local config=${WIFI_CONFIG_FILE:-}
    local ssid='' psk='' country=${WIFI_COUNTRY:-}
    local generated

    if [[ -n "$config" ]]; then
        [[ -f "$config" ]] || die "WIFI_CONFIG_FILE does not exist: $config"
        sudo install -D -m 0600 "$config" \
            "$ROOTFS/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"
        log 'Installed the supplied Wi-Fi configuration'
        return
    fi

    if [[ -t 0 && -t 1 ]]; then
        printf '\nWi-Fi setup (credentials are read locally and are not placed in shell history).\n'
        read -r -p 'Wi-Fi SSID (leave empty to configure later): ' ssid
    fi

    if [[ -z "$ssid" ]]; then
        write_root_file /etc/wpa_supplicant/wpa_supplicant-wlan0.conf.example 0600 <<'EOF'
ctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev
update_config=0
country=US

network={
    ssid="YOUR_WIFI_SSID"
    psk="YOUR_WIFI_PASSPHRASE"
}
EOF
        warn 'Wi-Fi credentials were not configured; an example file was installed.'
        return
    fi

    read -r -s -p 'Wi-Fi passphrase: ' psk
    printf '\n'
    (( ${#psk} >= 8 && ${#psk} <= 63 )) || \
        die 'Wi-Fi passphrase must contain 8 to 63 characters.'

    if [[ -z "$country" ]]; then
        read -r -p 'Two-letter Wi-Fi country code (example US): ' country
    fi
    country=${country^^}
    [[ "$country" =~ ^[A-Z]{2}$ ]] || die 'WIFI_COUNTRY must be exactly two letters.'

    generated="$(mktemp "$BUILD_DIR/wpa_supplicant-wlan0.conf.XXXXXXXX")"
    (
        umask 077
        printf 'ctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev\n'
        printf 'update_config=0\n'
        printf 'country=%s\n\n' "$country"
        printf '%s\n' "$psk" | sudo chroot "$ROOTFS" \
            /usr/bin/wpa_passphrase "$ssid" | sed '/^[[:space:]]*#psk=/d'
    ) > "$generated"
    unset psk

    sudo install -D -m 0600 "$generated" \
        "$ROOTFS/etc/wpa_supplicant/wpa_supplicant-wlan0.conf"
    rm -f -- "$generated"
    log 'Configured Wi-Fi locally'
}

configure_secure_access() {
    local public_key=${SSH_PUBLIC_KEY_FILE:-}
    local dedicated_key="$HOME/.ssh/poco_x3_gt_ed25519"
    local poco_uid poco_gid

    if [[ -z "$public_key" && -f "$HOME/.ssh/id_ed25519.pub" ]]; then
        public_key="$HOME/.ssh/id_ed25519.pub"
    fi

    if [[ -z "$public_key" ]]; then
        mkdir -p "$HOME/.ssh"
        chmod 0700 "$HOME/.ssh"
        if [[ ! -f "$dedicated_key.pub" ]]; then
            log "Generating a dedicated SSH key: $dedicated_key"
            ssh-keygen -q -t ed25519 -N '' -C 'poco-x3-gt' -f "$dedicated_key"
            GENERATED_SSH_PRIVATE_KEY="$dedicated_key"
        fi
        public_key="$dedicated_key.pub"
    fi

    [[ -f "$public_key" ]] || die "SSH public key does not exist: $public_key"
    grep -Eq '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521))[[:space:]]' \
        "$public_key" || die 'SSH_PUBLIC_KEY_FILE is not a recognized OpenSSH public key.'
    PROVISIONED_SSH_PUBLIC_KEY="$public_key"

    sudo chroot "$ROOTFS" useradd --create-home --shell /bin/bash \
        --groups sudo poco
    sudo chroot "$ROOTFS" passwd --lock poco >/dev/null
    poco_uid="$(sudo chroot "$ROOTFS" id -u poco)"
    poco_gid="$(sudo chroot "$ROOTFS" id -g poco)"
    sudo install -d -m 0700 -o "$poco_uid" -g "$poco_gid" "$ROOTFS/home/poco/.ssh"
    sudo install -m 0600 -o "$poco_uid" -g "$poco_gid" "$public_key" \
        "$ROOTFS/home/poco/.ssh/authorized_keys"

    write_root_file /etc/ssh/sshd_config.d/10-poco-server.conf 0644 <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
EOF

    write_root_file /etc/sudoers.d/90-poco 0440 <<'EOF'
poco ALL=(ALL:ALL) NOPASSWD: ALL
EOF
    sudo chroot "$ROOTFS" visudo -cf /etc/sudoers.d/90-poco >/dev/null

    # The Debian init honors this marker and does not expose its temporary,
    # unauthenticated root Telnet service once SSH has been provisioned.
    sudo touch "$ROOTFS/etc/poco-disable-rescue-telnet"
}

enable_services_and_pack() {
    sudo systemctl --root="$ROOTFS" enable \
        ssh.service \
        poco-ethernet-dhcp.service \
        poco-wifi.service \
        poco-battery-guard.service \
        poco-button-control.service \
        poco-boot-ready-haptic.service \
        poco-haptic-monitor.timer \
        poco-haptic-shutdown@poweroff.service \
        poco-haptic-shutdown@reboot.service >/dev/null

    sudo rm -f "$ROOTFS/usr/sbin/policy-rc.d"
    sudo truncate -s 0 "$ROOTFS/etc/machine-id"
    sudo rm -f "$ROOTFS/var/lib/dbus/machine-id"
    sudo chroot "$ROOTFS" apt-get clean
    sudo rm -rf -- "$ROOTFS/var/lib/apt/lists/"*
    sudo rm -f "$ROOTFS/usr/bin/qemu-aarch64-static"

    unmount_chroot_vfs

    log 'Creating rootfs archive with numeric ownership, ACLs and xattrs'
    sudo sh -c 'umask 077; exec tar "$@"' sh --numeric-owner --xattrs --acls --one-file-system \
        -C "$ROOTFS" -czpf "$OUT" .
    sudo chmod 0600 "$OUT"
    sudo chown "$(id -u):$(id -g)" "$OUT"
    (cd "$BUILD_DIR"; sha256sum "$(basename "$OUT")" > SHA256SUMS)
}

main() {
    printf '== POCO X3 GT Debian rootfs builder v%s ==\n' "$SCRIPT_VERSION"
    [[ $# -eq 0 ]] || die "Usage: ./build.sh (configure with environment variables)"
    require_normal_wsl_user

    log 'Installing WSL host requirements'
    sudo apt-get update
    sudo apt-get install -y debootstrap ca-certificates tar gzip openssh-client binutils
    if [[ "$(uname -m)" != aarch64 ]]; then
        sudo apt-get install -y qemu-user-static binfmt-support
        [[ -x /usr/bin/qemu-aarch64-static ]] || die 'Missing qemu-aarch64-static.'
    fi

    resolve_assets
    enable_arm64_binfmt
    install_base_system
    install_overlay
    configure_wifi
    configure_secure_access
    enable_services_and_pack

    printf '\nSUCCESS\n'
    printf 'Rootfs directory: %s\n' "$ROOTFS"
    printf 'Rootfs archive:   %s\n' "$OUT"
    printf 'SSH user:         poco (key authentication only)\n'
    if [[ -n "$GENERATED_SSH_PRIVATE_KEY" ]]; then
        printf 'SSH private key:  %s\n' "$GENERATED_SSH_PRIVATE_KEY"
    else
        printf 'SSH public key:   %s\n' "$PROVISIONED_SSH_PUBLIC_KEY"
    fi
    printf '\nExtract on the empty F2FS root partition with:\n'
    printf '  tar --numeric-owner --xattrs --acls -xzpf %q -C /mnt/debian\n' "$OUT"
    printf '\nUse a compatible, separately supplied Debian boot image.\n'
}

main "$@"
