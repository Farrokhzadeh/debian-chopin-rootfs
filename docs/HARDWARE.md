# Device services

| Unit | Purpose |
|---|---|
| poco-battery-guard.service | 30–70% charging hysteresis, polls every 30 seconds |
| poco-wifi.service | MediaTek vendor Wi-Fi initialization and association |
| poco-ethernet-dhcp.service | DHCP on the boot-selected USB Ethernet interface |
| poco-button-control.service | Volume Up / Power long-press control |
| poco-boot-ready-haptic.service | Optional boot-ready vibration |

The original Battery Guard is unchanged. Its input_suspend control may cause
battery cycling, not true bypass charging. No new charging behavior is
claimed. The original button helper uses forced reboot/poweroff, so review it
before use on a server.

Wi-Fi expects the stock vendor modules, a compatible kernel, and local NVRAM
calibration. The original vendor mapping helper and haptic executable are
bundled under assets/bin; see the asset provenance and checksum notes. The default paths /dev/sdc6 and /dev/mapper/vendor_a are specific
to the original layout. Do not assume these paths on other installations.
NVRAM is read locally and its temporary payload is restricted and cleaned up
by the helper. Vendor and nvdata are mounted read-only.

The boot environment must provide /run/network-mode and, for Ethernet,
/run/ethernet-interface. The Wi-Fi unit runs only if a Wi-Fi configuration
exists and Ethernet mode is not selected.

Inspect a running device:

    systemctl status poco-battery-guard poco-wifi poco-ethernet-dhcp
    cat /sys/class/power_supply/battery/capacity
    cat /sys/class/power_supply/battery/input_suspend
    ip addr

These integrations require a real Chopin device for validation. Shell syntax
tests and an offline rootfs build cannot prove hardware compatibility.
