"""python tests/test_lanes.py : the lanes we focus on get their share, new lanes start at the average."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from clipper import lanes

L = {"a": {}, "b": {}, "c": {"min_share": 0.5}, "off": {"enabled": False}}
cfg = {"lanes": L, "experiment": {"optimize": True}}
s = lanes.shares(cfg, {"a": 0.6, "b": 0.2})
assert s["c"] == 0.5 and abs(sum(s.values()) - 1) < 1e-9 and abs(s["a"] - 0.375) < 1e-9 and "off" not in s
assert lanes.shares(cfg, {"a": 0.1, "b": 0.1, "c": 0.8})["c"] == 0.8, "a winner may get more than its minimum"
assert lanes.shares({"lanes": {"a": {}, "b": {}}}, {}) == {"a": 0.5, "b": 0.5}
assert lanes.shares({"lanes": {"c": L["c"]}}, {}) == {"c": 1.0}
real = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
on = lanes.shares(real, {})
assert on["minecraft"] >= 0.5 and abs(sum(on.values()) - 1) < 1e-9, on
assert "streamers" in real["lanes"], "the ranking lane reads its streamers"
print("lanes OK", {k: round(v, 2) for k, v in on.items()})
