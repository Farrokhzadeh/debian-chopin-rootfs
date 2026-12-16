# Haptic notifications

The AW8697 timed continuous mode drives the original phone motor without RAM firmware. No calibration or voltage values are changed.

Use `sudo poco-haptic status` to list notification settings. Optional events are disabled by default: bypass, wifi-restored, button. Enable or disable individual events with `sudo poco-haptic enable bypass` or `sudo poco-haptic disable bypass`. Changes take effect immediately; no service restart is needed. Preview any event with `sudo poco-haptic test boot` (replace boot with the event name). All patterns are bounded and playback is serialized.

Battery and Wi-Fi notifications are based on state transitions observed by the monitor timer. Intentional charging suspension is not treated as a power outage. The boot event indicates completion of the configured Wi-Fi initialization service, not proof of Internet connectivity. Shutdown/reboot feedback covers normal systemd actions, not forced resets or power loss. The power key keeps its two-second hold action; power-off and reboot now use graceful systemd commands.

The motor cannot be physically felt remotely; verify your preferred sensation on the device.
