#!/usr/bin/python3
import runpy
import time
from pathlib import Path
p = Path(__file__).resolve().parents[1] / "overlay/usr/local/sbin/poco-haptic"
m = runpy.run_path(str(p))
flags, events = m["battery_flags"], m["transitions"]
base = dict(updated=time.time(), external=True, suspend=0, current=100000, capacity=50)
assert flags(base)["power"] is False
assert flags(dict(base, power_delivery=True))["power"] is True
assert "power" not in flags(dict(base, suspend=1))
assert flags(dict(base, external=False, capacity=5))["critical"]
assert flags(dict(base, thermal_inhibit=True))["critical"]
assert flags(dict(base, updated=0)) == {}
assert events({"power": False}, {"power": True}) == ["charger-connected"]
assert events({"power": True}, {"power": False}) == ["charger-lost"]
assert events({"power": True}, {}) == []
assert events({"bypass": False}, {"bypass": True}) == ["bypass"]
assert events({}, {"wifi-restored": True}) == []
assert events({"wifi-restored": False}, {"wifi-restored": True}) == ["wifi-restored"]
assert m["PATTERNS"]["button-ready"] == (120,)
assert "button-ready" not in m["OPTIONAL"]
assert all(0 < ms <= 300 for p in m["PATTERNS"].values() for ms in p)
# Verify the urgent lock can wait for prior playback without indefinite blocking.
import configparser
import fcntl
import tempfile
import threading
with tempfile.NamedTemporaryFile() as first, open(first.name, "a") as second:
    fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert m["acquire_playback"](second, 0) is False
    unlock = threading.Timer(0.05, lambda: fcntl.flock(first, fcntl.LOCK_UN))
    unlock.start()
    assert m["acquire_playback"](second, 0.5) is True
    unlock.join()
    fcntl.flock(second, fcntl.LOCK_UN)
    fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert m["acquire_playback"](second, 0.05) is False
    fcntl.flock(first, fcntl.LOCK_UN)
c = configparser.ConfigParser()
c["events"] = {"shutdown": "yes", "reboot": "yes", "button": "yes"}
calls=[]
def fake_emit(event, _):
    calls.append(event)
    return True
func=m["button_ack"]
old=func.__globals__["emit"]
try:
    func.__globals__["emit"]=fake_emit
    func("poweroff", c)
    func("reboot", c)
    c["events"]["reboot"]="no"
    func("reboot", c)
    assert calls == ["shutdown", "reboot", "button"]
finally:
    func.__globals__["emit"]=old
print("17 haptic checks passed")
