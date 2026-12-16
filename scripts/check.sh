#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash -n build.sh scripts/repack-boot.sh scripts/check.sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-battery-guard.py
sh -n boot/initramfs/init
test -x boot/initramfs/init
while IFS= read -r -d '' f; do
    sh -n "$f"
done < <(find overlay/usr/local/sbin -type f -print0)
for f in poco-battery-guard poco-button-control poco-boot-ready-haptic poco-wifi-start poco-ethernet-dhcp poco-udhcpc-script; do
    test -x "overlay/usr/local/sbin/$f"
done
for unit in overlay/etc/systemd/system/*.service; do
    while IFS= read -r path; do
        test -x "overlay$path" || { echo "Missing ExecStart: $path" >&2; exit 1; }
    done < <(sed -n 's|^ExecStart=\(/usr/local/[^ ]*\).*|\1|p' "$unit")
done
(cd assets/bin && sha256sum -c SHA256SUMS)
for f in assets/bin/poco-dm-vendor-a assets/bin/haptic-periodic-aarch64; do
    test -x "$f"
done
printf '%s\n' 'Shell syntax, service paths and bundled asset hashes OK'
