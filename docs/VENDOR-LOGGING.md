# Vendor log volume

The MTK WLAN module publishes routine INFO/EVENT/STATE output at stock mask
`0x2f`. After WLAN hardware initialization, the rootfs applies the documented
`/proc/net/wlan/dbgLevel` control to retain the warning/error bits only. It
validates the 32-module table and readback, rolls back attempted changes on
failure, and does not affect radio calibration, association or connectivity.

To temporarily restore the tested stock verbose mask for investigation:

```sh
sudo /usr/local/sbin/poco-wlan-loglevel --verbose
```

To opt out across subsequent radio initialization and reboot:

```sh
sudo touch /etc/poco-wlan-verbose
sudo /usr/local/sbin/poco-wlan-loglevel --verbose
```

Remove the opt-out marker and run the helper without arguments to resume
warning/error-only WLAN logging. Other kernel warnings, errors and safety
diagnostics are not globally filtered. Journal storage remains bounded;
the WLAN setting does not suppress unrelated kernel logging.
