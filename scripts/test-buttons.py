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

check([(KEY,116,1,0),(KEY,116,0,4.99)], [])
check([(KEY,116,1,0),(KEY,116,0,5.0)], ["poweroff"])
check([(KEY,115,1,0),(KEY,115,0,20)], ["reboot"])
check([(KEY,116,1,0),(KEY,116,2,3),(KEY,116,2,4)], [])
check([(KEY,116,1,0),(KEY,116,2,3),(KEY,116,0,5.1)], ["poweroff"])
check([(KEY,116,0,50)], [])
check([(KEY,116,1,0),(KEY,116,1,1.5),(KEY,116,0,5.1)], ["poweroff"])
check([(KEY,116,1,0),(KEY,115,1,1),(KEY,116,0,6),(KEY,115,0,6.1)], [])
check([(KEY,116,1,0),(KEY,115,1,1),(KEY,115,0,6),(KEY,116,0,6.1),(KEY,115,1,7),(KEY,115,0,12.1)], ["reboot"])
check([(KEY,116,1,0),(SYN,3,0,2),(KEY,116,0,3),(SYN,0,0,4),(KEY,116,0,5)], [])
check([(KEY,116,1,0),(KEY,114,1,1),(KEY,116,0,5.1)], ["poweroff"])
check([(KEY,116,1,0),(KEY,116,0,5.1),(KEY,116,0,6)], ["poweroff"])
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    for name, label in (("event0", "ACCDET"), ("event42", "mtk-kpd")):
        path = root / name / "device"; path.mkdir(parents=True)
        (path / "name").write_text(label+"\n")
    assert m["keypad_path"](root, Path("/dev/input")) == Path("/dev/input/event42")
# A timer-driven, one-shot cue must occur before release without auto-repeat.
for code, action in ((116, "poweroff"), (115, "reboot")):
    h = H()
    assert h.event(KEY, code, 1, 0) is None
    assert h.deadline() == 5.0
    assert h.ready(4.999) is None
    assert h.ready(5.0) == action
    assert h.ready(5.1) is None and h.deadline() is None
    assert h.event(KEY, code, 2, 6) is None
    assert h.event(KEY, code, 0, 7) == action
    assert h.ready(8) is None
    assert h.event(KEY, code, 1, 9) is None
    assert h.ready(14) == action
# Cancellation, dropped input and a released short press suppress the cue.
h = H()
h.event(KEY, 116, 1, 0); h.event(KEY, 115, 1, 4)
assert h.deadline() is None and h.ready(5) is None
assert h.event(KEY, 115, 0, 6) is None
assert h.event(KEY, 116, 0, 7) is None
h.event(KEY, 116, 1, 8); h.event(SYN, 3, 0, 12)
assert h.ready(13) is None
h.event(SYN, 0, 0, 14)
assert h.event(KEY, 116, 0, 15) is None
h.event(KEY, 115, 1, 16)
assert h.event(KEY, 115, 0, 20.9) is None and h.ready(21) is None
print("Button release and five-second readiness checks passed")
