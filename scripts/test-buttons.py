#!/usr/bin/python3
"""Release-only keypad tests; no real input events or systemctl calls."""
import runpy
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
m = runpy.run_path(str(ROOT / "overlay/usr/local/sbin/poco-button-control"))
H = m["HoldController"]
KEY, SYN = m["EV_KEY"], m["EV_SYN"]

def check(seq, expected):
    h = H()
    got = [h.event(*event) for event in seq]
    assert [a for a in got if a] == expected, (seq, got)
    # No action may be accepted on a press or autorepeat.
    assert all(action is None for event, action in zip(seq, got)
               if event[0] != KEY or event[2] != 0)

check([(KEY,116,1,0),(KEY,116,0,1.99)], [])
check([(KEY,116,1,0),(KEY,116,0,2.0)], ["poweroff"])
check([(KEY,115,1,0),(KEY,115,0,20)], ["reboot"])
check([(KEY,116,1,0),(KEY,116,2,3),(KEY,116,2,4)], [])
check([(KEY,116,1,0),(KEY,116,2,3),(KEY,116,0,4)], ["poweroff"])
check([(KEY,116,0,50)], [])
check([(KEY,116,1,0),(KEY,116,1,1.5),(KEY,116,0,2.1)], ["poweroff"])
check([(KEY,116,1,0),(KEY,115,1,1),(KEY,116,0,4),(KEY,115,0,4.1)], [])
check([(KEY,116,1,0),(KEY,115,1,1),(KEY,115,0,4),(KEY,116,0,4.1),(KEY,115,1,5),(KEY,115,0,7.1)], ["reboot"])
check([(KEY,116,1,0),(SYN,3,0,2),(KEY,116,0,3),(SYN,0,0,4),(KEY,116,0,5)], [])
check([(KEY,116,1,0),(KEY,114,1,1),(KEY,116,0,2.1)], ["poweroff"])
check([(KEY,116,1,0),(KEY,116,0,2.1),(KEY,116,0,3)], ["poweroff"])
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    for name, label in (("event0", "ACCDET"), ("event42", "mtk-kpd")):
        path = root / name / "device"; path.mkdir(parents=True)
        (path / "name").write_text(label+"\n")
    assert m["keypad_path"](root, Path("/dev/input")) == Path("/dev/input/event42")
print("13 button checks passed")
