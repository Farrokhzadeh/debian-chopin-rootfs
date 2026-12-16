# Device services

| Unit | Purpose |
|---|---|
| poco-battery-guard.service | 60–65% power-path hold, temperature protection and 30–70% fallback |
| poco-wifi.service | MediaTek vendor Wi-Fi initialization and association |
| poco-ethernet-dhcp.service | DHCP on the boot-selected USB Ethernet interface |
| poco-button-control.service | Volume Up / Power long-press control |
| poco-boot-ready-haptic.service | Optional boot-ready vibration |

Battery Guard v2 uses the independent MT6360 charger control on compatible
Chopin kernels. It maintains the external power path while inhibiting
charging at 65%, resuming charging at 60%. Short hardware tests measured
0 mA at idle, 0–17 mA during moderate CPU load, and successful charge/hold
transitions with the safety timer enabled. Extended operation, physical
unplug/replug and reboot testing remain necessary. This is power-path hold,
not proof of complete electrical battery isolation.

Configure thresholds in `/etc/default/poco-battery-guard` (INI format).
Defaults: stop charging at 40°C, resume at 37°C; cold inhibit at 10°C,
resume at 12°C. A 20% outage warning and graceful shutdown at 5% require
valid readings; shutdown additionally requires repeated outage readings
and a final external-power check. Sampling is every 30 seconds.
Missing controls or repeated verification failures select the original
30–70% input-suspend fallback until service restart. Hold is considered
verified when the power path and charger control agree, USB is online,
and absolute battery current is at most 100 mA. Hardware thermal and
safety timer protections are not disabled.

The service publishes readable `/run/poco-battery-guard/status.json`;
the timestamp must be checked before interpreting it. Cumulative mode
durations and transitions are saved in `/var/lib/battery-guard/stats-v2.json`.
Logs use the bounded system journal:

    journalctl -u poco-battery-guard
    cat /run/poco-battery-guard/status.json

Do not run another charger-control script concurrently. For rollback,
stop v2, restore the previous script and service unit, clear the independent
charging inhibit only when temperatures and external power permit, reload
systemd and start the previous service. Verify the actual controls and
battery current after rollback.

The original button helper uses forced reboot/poweroff, so review it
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
