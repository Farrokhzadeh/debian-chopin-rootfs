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
requires local/manual recovery. The read-only CLI supports status, list and logs;
interactive credential and priority management are deferred. Saved credentials
are not migrated or rewritten.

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
boot-time decision. The new Wi-Fi code is not yet device-activated. The service reports startup
ready on its first DHCP lease or after a 45-second association window; this
is not an Internet-readiness guarantee. Repeated fatal startup failures
are bounded by systemd start limits and require local intervention.
