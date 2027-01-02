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
assert on["minecraft"] >= 0.85 and abs(sum(on.values()) - 1) < 1e-9, on
assert "streamers" in real["lanes"], "the ranking lane reads its streamers"
# a week like the one before 2 Jan 2027: Minecraft far ahead, two lanes that never have anything to post
import time
week = {"videos": [{"lane": n, "ts": time.time() - 3600} for n, k in (("minecraft", 207), ("trending", 27), ("ranking", 2)) for _ in range(k)]}
w = {"minecraft": 0.4509, "trending": 0.1016, "campaigns": 0.1189, "ranking": 0.0963, "cartoon": 0.2323}
made = []
for _ in range(300):
    lane = next(n for n in lanes.pick_order(real, week, w) if n in ("minecraft", "trending"))
    made.append(lane)
    week["videos"].append({"lane": lane, "ts": time.time()})
assert made[:20] == ["minecraft"] * 20, made[:20]
assert 0.02 < made.count("trending") / len(made) < 0.15, "the other lane still gets a small share"
print("lanes OK", {k: round(v, 2) for k, v in on.items()})
