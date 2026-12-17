#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash -n build.sh scripts/repack-boot.sh scripts/check.sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-repack-boot.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-battery-guard.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-haptics.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-network.py
sh -n boot/initramfs/init
test -x boot/initramfs/init
while IFS= read -r -d '' f; do
    case "$(head -n 1 "$f")" in
        "#!/usr/bin/python3"|"#!/usr/bin/env python3")
            python3 -c 'import sys; p=sys.argv[1]; compile(open(p, "rb").read(), p, "exec")' "$f" ;;
        "#!/bin/bash"|"#!/usr/bin/env bash") bash -n "$f" ;;
        "#!/bin/sh"|"#!/usr/bin/env sh") sh -n "$f" ;;
        *) echo "Unknown script interpreter: $f" >&2; exit 1 ;;
    esac
done < <(find overlay/usr/local/sbin -type f -print0)
for f in poco-battery-guard poco-haptic poco-button-control poco-boot-ready-haptic poco-wifi-start poco-ethernet-dhcp poco-udhcpc-script poco-wifi-supervise poco-wifi-dhcp-hook poco-wifi; do
    test -x "overlay/usr/local/sbin/$f"
done
for unit in overlay/etc/systemd/system/*.service; do
    while IFS= read -r path; do
        test -x "overlay$path" || { echo "Missing ExecStart: $path" >&2; exit 1; }
    done < <(sed -n 's|^ExecStart=-\{0,1\}\(/usr/local/[^ ]*\).*|\1|p' "$unit")
done
(cd assets/bin && sha256sum -c SHA256SUMS)
for f in assets/bin/poco-dm-vendor-a assets/bin/haptic-periodic-aarch64; do
    test -x "$f"
done
printf '%s\n' 'Script syntax, battery/haptic/network tests, service paths and bundled asset hashes OK'
