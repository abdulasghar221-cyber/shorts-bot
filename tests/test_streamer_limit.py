"""python tests/test_streamer_limit.py : one streamer never fills a run. No network, nothing rendered."""
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import main
from clipper import download

real = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
assert real["upload"]["max_per_streamer"] == 2


def clip(i, name, score):
    return {"id": f"{name}{i}", "url": "", "streamer": name, "streamer_login": name.lower(), "views": 100,
            "score": score, "duration": 30, "title": "t", "created_at": "", "game_name": "Minecraft"}


found = [clip(i, "BigOne", 100 - i) for i in range(12)] + [clip(i, "Small", 5 - i) for i in range(3)] + [clip(0, "Solo", 1)]


class Twitch:
    def find_clips(self, *a):
        return list(found)


download.download_clip = lambda *a, **k: Path("x.mp4")
main.render_short = lambda src, out, *a, **k: {"path": out, "transcript": "", "peak_line": ""}
main.make_metadata = lambda c, *a, **k: {"short_title": c["title"]}
main._moment_seen = lambda c, state: False
main.st.load_streamer_weights = lambda *a: {}
main.st.load_trend_weights = lambda *a: {}


def run(state):
    ctx = {"dry_run": True, "twitch": lambda: Twitch(), "work": Path("."), "out": Path("."), "started": time.time()}
    names = []
    for _ in range(14):
        got = main.produce_clip("minecraft", real["lanes"]["minecraft"], real, state, ctx)
        if not got:
            break
        names.append(got[3]["streamer"])
        main.st.record_upload(state, got[3]["id"], "minecraft", "t", main.pretty_name(got[3]))
        main.st.mark_seen(state, got[3]["id"])
    return names


state = {"seen": {}, "videos": [], "uploads": [], "fails": {}}
first = run(state)
assert sorted(first) == ["BigOne"] * 2 + ["Small"] * 2 + ["Solo"], first
assert len(state["seen"]) == 5, "clips held back by the limit stay available"
for v in state["videos"]:
    v["ts"] -= 3600
assert run(state).count("BigOne") == 2, "the next run may use the held back clips"
# a favorite goes first when the clips are about equal, a much better clip still wins
found[:] = [clip(0, "Huge", 300), clip(0, "Normal", 100), clip(0, "SmallFav", 60)]
lane = {**real["lanes"]["minecraft"], "favorites": ["smallfav"], "favorite_boost": 2}
ctx = {"dry_run": True, "twitch": lambda: Twitch(), "work": Path("."), "out": Path("."), "started": time.time()}
fresh = {"seen": {}, "videos": [], "uploads": [], "fails": {}}
order = [main.produce_clip("minecraft", lane, real, fresh, ctx)[3]["streamer"] for _ in range(3)]
assert order == ["Huge", "SmallFav", "Normal"], order
print("streamer limit OK")
