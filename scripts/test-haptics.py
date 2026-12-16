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
assert all(0 < ms <= 300 for p in m["PATTERNS"].values() for ms in p)
print("13 haptic checks passed")
