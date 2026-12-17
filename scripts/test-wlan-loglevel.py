#!/usr/bin/python3
import runpy
from pathlib import Path

m = runpy.run_path(str(Path(__file__).resolve().parents[1] / "overlay/usr/local/sbin/poco-wlan-loglevel"))
def simulate(mask, fail=None):
    values = {k: mask for k in range(32)}
    def read():
        return "\n".join(f"DBG ({k:#04x}): {v:#04x}" for k,v in values.items())
    def write(s):
        k,v=map(lambda x: int(x,16),s.strip().split(":"))
        values[k]=v
        if k == fail and v == (mask & 3):
            raise OSError("write failed after change")
    return values,read,write
v,r,w=simulate(0x2f)
assert m["reconcile"](r,w)==32 and set(v.values())=={3}
assert m["reconcile"](r,w)==0
assert m["reconcile"](r,w,True)==32 and set(v.values())=={0x2f}
v,r,w=simulate(0x2f,fail=8)
try:
    m["reconcile"](r,w)
except OSError:
    assert set(v.values())=={0x2f}
else:
    raise AssertionError("expected rollback")
try:
    m["parse_levels"]("unexpected")
except ValueError:
    pass
else:
    raise AssertionError("unexpected table accepted")
print("5 WLAN log-level checks passed")
