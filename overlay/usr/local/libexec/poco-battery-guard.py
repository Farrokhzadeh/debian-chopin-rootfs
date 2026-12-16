#!/usr/bin/env python3
"""Chopin power-path battery controller. No raw register access."""
import configparser
import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import time

LOG = logging.getLogger("battery-guard")
DEFAULTS = dict(low=60, high=65, fallback_low=30, fallback_high=70,
                hot=40, cool=37, cold=10, warm=12, warning=20, critical=5,
                interval=30, hold_current_ma=100, failures=3)
CONFIG = Path("/etc/default/poco-battery-guard")
RUNTIME = Path("/run/poco-battery-guard")
STATE = Path("/var/lib/battery-guard")
STOP = False


def config(path=CONFIG):
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_dict({"battery": {k: str(v) for k, v in DEFAULTS.items()}})
    if path.exists():
        with path.open() as f:
            cfg.read_file(f)
    if set(cfg.sections()) != {"battery"} or set(cfg["battery"]) != set(DEFAULTS):
        raise ValueError("Unknown battery configuration field")
    c = {k: cfg.getint("battery", k) for k in DEFAULTS}
    if not (1 <= c["critical"] < c["warning"] < c["fallback_low"] < c["fallback_high"] <= 90
            and c["warning"] < c["low"] < c["high"] <= 90
            and 0 <= c["cold"] < c["warm"] < c["cool"] < c["hot"] <= 45
            and 5 <= c["interval"] <= 60 and 10 <= c["hold_current_ma"] <= 200
            and 2 <= c["failures"] <= 10):
        raise ValueError("Unsafe or inconsistent battery configuration")
    return c


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def number(value, low, high):
    try:
        n = int(value)
        return n if low <= n <= high else None
    except (TypeError, ValueError):
        return None


def load_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_json(path, value):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        os.fchmod(f.fileno(), 0o644)
        json.dump(value, f, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


class Hardware:
    def __init__(self, sys=Path("/sys/class/power_supply"), proc=Path("/proc/mtk_battery_cmd")):
        self.sys, self.proc = sys, proc
        self.bat = sys / "battery"

    def pump_active(self):
        states = [number(read(self.sys / p / "charging_enabled"), 0, 1)
                  for p in ("bq2597x-master", "bq2597x-slave")]
        return True if 1 in states else False if states == [0, 0] else None

    def wait_for(self, condition, seconds=15):
        deadline = time.monotonic() + seconds
        while not condition():
            if STOP or time.monotonic() >= deadline:
                raise OSError("Timed out waiting for charger handover")
            time.sleep(0.25)

    def snapshot(self):
        b = self.bat
        def n(name, lo, hi):
            return number(read(b / name), lo, hi)
        present = number(read(self.sys / "usb/present"), 0, 1)
        online = number(read(self.sys / "usb/online"), 0, 1)
        ac = number(read(self.sys / "ac/online"), 0, 1)
        # USB present remains true during intentional input suspension.
        external = True if 1 in (present, online, ac) else False if present == 0 and online == 0 and ac == 0 else None
        return dict(capacity=n("capacity", 0, 100), temp=n("temp", -400, 1000),
                    current=n("current_now", -20000000, 20000000),
                    health=read(b / "health"), status=read(b / "status"),
                    full=n("charge_full", 1, 20000000),
                    design=n("charge_full_design", 1, 20000000),
                    cycles=n("cycle_count", 0, 100000),
                    voltage=n("voltage_now", 0, 6000000),
                    external=external, online=online, ac_online=ac,
                    pump_active=self.pump_active(),
                    input_current_ua=number(read(self.sys / "usb/input_current_now"), 0, 10000000),
                    cp_current_ma=number(read(self.sys / "usb/cp_ibus_total"), 0, 10000),
                    suspend=number(read(b / "input_suspend"), 0, 1),
                    cmd=read(self.proc / "current_cmd"),
                    path=number(read(self.proc / "en_power_path"), 0, 1),
                    timer=number(read(self.proc / "en_safety_timer"), 0, 1))

    def put(self, path, value, force=False):
        if not force and read(path) == value:
            return
        with path.open("w") as f:
            f.write(value + "\n")
        if read(path) != value:
            raise OSError("Control readback failed: " + path.name)

    def supports_hold(self, s):
        return s["cmd"] in ("0 0", "0 1") and s["path"] in (0, 1) and s["timer"] == 1

    def apply(self, mode, force=False):
        if mode == "outage":
            return  # No writes with external power absent.
        suspend = self.bat / "input_suspend"
        cmd = self.proc / "current_cmd"
        if mode in ("fallback_hold", "fault"):
            self.put(suspend, "1")
            return
        if mode == "hold":
            # Direct charging can leave the main path disabled even when
            # input_suspend is already zero. Ask the stock manager to stop
            # charging and exit direct mode, not the raw PMIC registers.
            path = self.proc / "en_power_path"
            handover = read(path) != "1" or self.pump_active() is True
            if handover:
                LOG.info("Stopping direct charging for main power-path handover")
                self.put(cmd, "0 1", force=True)
                self.put(suspend, "1")
                self.wait_for(lambda: self.pump_active() is False)
            was_suspended = read(suspend) != "0"
            if was_suspended:
                # Never restore input on invalid or unsafe telemetry.
                s = self.snapshot()
                c = config()
                if (s["external"] is not True or s["health"] != "Good" or s["timer"] != 1
                        or s["temp"] is None or not c["warm"] * 10 <= s["temp"] <= c["cool"] * 10):
                    raise OSError("Unsafe telemetry during power-path handover")
                self.put(cmd, "0 1", force=True)
            self.put(suspend, "0")
            self.put(cmd, "0 1", force=was_suspended or force or handover)
            if read(path) != "1" or self.pump_active() is True:
                self.wait_for(lambda: read(path) == "1" and self.pump_active() is False)
            if handover:
                LOG.info("Main power path restored; direct charging stopped")
        elif mode in ("charge", "fallback_charge", "recover"):
            self.put(suspend, "0")
            current_cmd = read(cmd)
            if current_cmd is not None:
                if current_cmd not in ("0 0", "0 1"):
                    raise OSError("Unexpected current_cmd value")
                self.put(cmd, "0 0", force=force)
        else:
            raise ValueError("Unknown control mode")


class Policy:
    def __init__(self, c, saved=None):
        self.c = c
        self.fallback = False
        self.hold = None
        self.thermal = None
        self.bad_current = 0
        self.critical_count = 0
        self.last_mode = None
        self.warned = False
        self.saved = saved or {}
        self.recovering = False
        self.recovery_attempts = 0

    def decide(self, s, supported):
        c = self.c
        cap, temp = s["capacity"], s["temp"]
        valid = cap is not None and temp is not None
        if valid:
            # Conservative hysteresis on startup, including after a reboot.
            if self.thermal is None:
                self.thermal = temp >= c["cool"] * 10 or temp <= c["warm"] * 10
            if temp >= c["hot"] * 10 or temp <= c["cold"] * 10:
                self.thermal = True
            elif c["warm"] * 10 <= temp <= c["cool"] * 10:
                self.thermal = False
        safe = valid and not self.thermal and s["health"] == "Good" and s["timer"] != 0
        if s["external"] is False:
            self.critical_count = self.critical_count + 1 if valid and cap <= c["critical"] else 0
            self.last_mode = "outage"
            self.bad_current = 0
            return "outage", self.critical_count >= c["failures"]
        # A physically connected cable is not proof that it powers the system.
        critical_unpowered = valid and cap <= c["critical"] and draining(s)
        self.critical_count = self.critical_count + 1 if critical_unpowered else 0
        if s["external"] is None:
            self.last_mode = "fault"
            return "fault", False
        if not supported:
            self.fallback = True
        elif self.last_mode in (None, "outage", "fault") and not self.fallback:
            self.recovering = (self.last_mode == "outage" or not power_ok(s)) and not (
                self.last_mode is None and cap is not None and cap >= c["high"] and s["cmd"] == "0 1")
            self.recovery_attempts = 0
        if self.last_mode == "hold":
            bad = (s["current"] is None or not online(s) or s["path"] != 1
                   or s["cmd"] != "0 1" or s.get("pump_active") is True
                   or s.get("input_current_ua") == 0 or abs(s["current"]) > c["hold_current_ma"] * 1000)
            self.bad_current = self.bad_current + 1 if bad else 0
            if self.bad_current >= c["failures"]:
                if self.recovery_attempts >= 2 and power_ok(s):
                    self.fallback = True
                else:
                    self.recovering = True
                    self.recovery_attempts += 1
                self.bad_current = 0
        else:
            self.bad_current = 0
        low, high = (c["fallback_low"], c["fallback_high"]) if self.fallback else (c["low"], c["high"])
        if cap is not None:
            if cap >= high:
                self.hold = True
            elif cap <= low:
                self.hold = False
            elif self.hold is None:
                self.hold = s["cmd"] == "0 1" or s["suspend"] == 1
        if not safe:
            # Do not re-enable the path from input suspend when charging
            # is unsafe: the hardware may briefly start charging.
            mode = "hold" if supported and not self.fallback and s["suspend"] == 0 and s["timer"] == 1 and s["path"] == 1 and s.get("pump_active") is not True else "fault"
        elif self.fallback:
            mode = "fallback_hold" if self.hold else "fallback_charge"
        elif self.recovering and cap < c["fallback_high"]:
            # Permit normal negotiation with the stock charger protections intact.
            # Stop the recovery charge at the existing fallback upper bound.
            if self.last_mode == "recover" and power_ok(s):
                self.recovering = False
                mode = "hold" if self.hold else "charge"
            else:
                mode = "recover"
        else:
            mode = "hold" if self.hold else "charge"
        self.last_mode = mode
        return mode, self.critical_count >= c["failures"] and mode in ("recover", "charge", "fallback_charge", "fault")


def online(s):
    return s.get("online") == 1 or s.get("ac_online") == 1


def power_ok(s):
    # Positive fuel-gauge current is discharge on Chopin.
    return online(s) and s["current"] is not None and s["current"] <= 20000


def draining(s):
    return s["current"] is not None and s["current"] > 20000


def safe_shutdown(hw, c):
    s = hw.snapshot()
    return ((s["external"] is False or (s["external"] is True and draining(s))) and s["capacity"] is not None
            and s["temp"] is not None and s["capacity"] <= c["critical"])


def stop(*_):
    global STOP
    STOP = True


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        c = config()
    except (OSError, ValueError, configparser.Error) as e:
        LOG.error("Configuration rejected: %s", e)
        return 2
    RUNTIME.mkdir(mode=0o755, parents=True, exist_ok=True)
    STATE.mkdir(mode=0o755, parents=True, exist_ok=True)
    lock = (RUNTIME / "controller.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    hw = Hardware()
    policy = Policy(c)
    stats_path = STATE / "stats-v2.json"
    stats = load_json(stats_path)
    seconds = stats.get("seconds", {})
    seconds = {k: int(v) for k, v in seconds.items() if isinstance(v, int) and v >= 0} if isinstance(seconds, dict) else {}
    transitions = number(stats.get("transitions"), 0, 1000000000) or 0
    previous = None
    last = time.monotonic()
    last_save = last
    shutdown_requested = False
    LOG.info("Battery Guard v2 started (hold %d–%d%%)", c["low"], c["high"])
    try:
        while not STOP:
            now = time.monotonic()
            if previous:
                seconds[previous] = seconds.get(previous, 0) + int(min(now - last, c["interval"] * 2))
            last = now
            s = hw.snapshot()
            mode, shutdown = policy.decide(s, hw.supports_hold(s))
            try:
                hw.apply(mode, force=previous != mode)
            except (OSError, ValueError) as e:
                LOG.error("Control failure in %s: %s", mode, e)
                policy.fallback = True
                mode = "fault"
                try:
                    hw.apply("fault")
                except OSError as failure:
                    LOG.error("Cannot inhibit charging: %s", failure)
            actual = hw.snapshot()
            verified = (mode == "hold" and actual["cmd"] == "0 1" and actual["path"] == 1
                        and actual["external"] is True and online(actual) and actual["timer"] == 1 and actual["current"] is not None
                        and actual["suspend"] == 0 and actual["pump_active"] is False
                        and actual["input_current_ua"] is not None and actual["input_current_ua"] > 0
                        and abs(actual["current"]) <= c["hold_current_ma"] * 1000)
            if previous != mode:
                transitions += 1
                LOG.info("Mode %s -> %s; capacity=%s temp=%s external=%s", previous, mode,
                         actual["capacity"], actual["temp"], actual["external"])
            if (actual["external"] is False or (mode in ("recover", "charge", "fallback_charge", "fault") and draining(actual))) and actual["capacity"] is not None and actual["capacity"] <= c["warning"]:
                if not policy.warned:
                    LOG.warning("Low battery without effective external power: %d%%", actual["capacity"])
                    policy.warned = True
            else:
                policy.warned = False
            atomic_json(RUNTIME / "status.json", dict(version=2, updated=int(time.time()),
                        mode=mode, bypass_verified=verified, fallback=policy.fallback,
                        thermal_inhibit=bool(policy.thermal), power_delivery=power_ok(actual), low=c["fallback_low"] if policy.fallback else c["low"],
                        high=c["fallback_high"] if policy.fallback else c["high"], **actual))
            previous = mode
            if now - last_save >= 300:
                atomic_json(stats_path, dict(seconds=seconds, transitions=transitions))
                last_save = now
            if power_ok(actual):
                shutdown_requested = False
            if shutdown and not shutdown_requested and safe_shutdown(hw, c):
                LOG.warning("Critical battery without effective external power; requesting graceful shutdown")
                result = subprocess.run(["systemctl", "poweroff"], check=False)
                shutdown_requested = result.returncode == 0
            for _ in range(c["interval"]):
                if STOP:
                    break
                time.sleep(1)
    finally:
        atomic_json(stats_path, dict(seconds=seconds, transitions=transitions))
        LOG.info("Battery Guard stopped; hardware state retained for handover")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
