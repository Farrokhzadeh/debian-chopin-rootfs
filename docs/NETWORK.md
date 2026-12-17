# POCO network supervision

This candidate preserves the existing vendor module, firmware and NVRAM
initialization sequence, runs wpa_supplicant in the foreground, and supervises
a persistent DHCP client. It uses association state rather than Internet pings.
A transient disassociation is tolerated for 15 seconds. A configured network
change causes a fresh DHCP acquisition; BSSID roaming alone does not. DHCP
renewals avoid removing unchanged addresses/routes. The hook owns only its
recorded IPv4 address and metric-100 default route; the existing Ethernet
hook is unchanged. Resolver management assumes the stock rootfs configuration
(a regular /etc/resolv.conf, no other active manager); symlinks are left alone.

The supervisor refuses to take over an already-running supplicant. It never
unloads vendor modules, resets the radio, or reboots the phone. Driver failure
requires local/manual recovery. The CLI supports read-only status, list, logs and scan, plus staged WPA2-Personal
profile management. Existing credentials are not migrated or printed.

## Rollout and recovery

Do not replace the sole active SSH transport remotely. Stage the files and
run make check first. Keep a copy of the existing service and scripts and
verify a local USB/RNDIS SSH or serial console before activation. The running
legacy supplicant must be stopped locally before starting the new supervisor.
A fresh rootfs boots the new unit directly. Confirm association, IP address,
default route, DNS, inbound SSH, DHCP renewal and reconnection after an AP
outage. Restore the original files and reboot locally if the candidate fails.
Do not enable unauthenticated rescue Telnet.

The Ethernet service uses Restart=on-failure so a successful exit in RNDIS
mode cannot cause an endless restart loop. Network mode selection remains a
boot-time decision. Cold boot and physical multi-AP failover must be verified separately. The service reports startup
ready on its first DHCP lease or after a 45-second association window; this
is not an Internet-readiness guarantee. Repeated fatal startup failures
are bounded by systemd start limits and require local intervention.


## Wi-Fi management

Use `sudo poco-wifi status`, `list`, `scan`, or `logs` for diagnostics.
To add a WPA2-Personal profile run `sudo poco-wifi add "SSID"`; the password
is entered privately in a terminal and converted into a derived PSK.
`sudo poco-wifi priority "SSID" 20` changes preference (higher wins).
`sudo poco-wifi remove "SSID"` refuses the active or uncertain profile.
`sudo poco-wifi pending` lists staged SSIDs and priorities, never keys.
Edits are private and staged, not applied to the running connection. Run
`sudo poco-wifi discard` to abandon them.

`sudo poco-wifi apply` starts an independent systemd job with a three-minute
rollback timer. Reconnect and run `sudo poco-wifi confirm` only after checking
the intended network and SSH access. Otherwise the old config is restored.
`sudo poco-wifi rollback` requests immediate restoration during a trial.
An unconfirmed trial is restored from a durable private backup before the
next Wi-Fi startup on a different boot ID, even if the transient timer is lost.
Avoid deliberate reboot during a trial unless testing recovery locally.
Keep a local recovery path for the first real configuration change.
`sudo poco-wifi reconnect` requests reconnection without editing profiles.

Unsupported SSID encodings, enterprise security and WPA3-only profile creation
must be configured manually. The password and derived PSK are sensitive;
all candidate and backup configurations are root-owned private files.


## Shared MediaTek radio calibration

On Chopin, the stock conninfra driver waits for both the Bluetooth and WLAN
pre-calibration callbacks. When Bluetooth is not registered, it can wait
60 seconds before proceeding with Wi-Fi alone. Initialize the stock
`bt_drv_6893.ko` after conninfra/connfem and before the WLAN module.
This retains the normal calibration mode and does not start Bluetooth
userspace or make the radio discoverable. If the module is missing or
insmod returns an error, continue the existing Wi-Fi startup sequence.

The opt-out marker `/etc/poco-wifi-disable-bt-precal` restores the previous
driver loading sequence on the next boot. Use local recovery to set it if a
device cannot boot normally.

On one device, a controlled reboot with this driver order completed both
calibrations successfully (BT and WIFI return code 0). The Wi-Fi service
startup decreased from 75.2 seconds to 13.2 seconds; full boot target timing
remained about 103 seconds because of other startup dependencies. Vendor
modules remain out-of-tree and this result is not a guarantee for every
firmware or kernel version.

## Headless serial-device startup timeout

When the headless system runs without udev readiness notifications, the
kernel's ttyS0 can exist while systemd still waits for dev-ttyS0.device.
The generated serial getty then delays getty.target by the default
90-second device timeout. Bound that one device job to 10 seconds;
do not mask the serial getty or change the kernel console parameters.
The timeout does not create an interactive serial login on a system where
the device is not registered. UART access can be configured separately
when a physical serial connection is available.
