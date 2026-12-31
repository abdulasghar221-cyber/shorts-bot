"""python tests/test_ranking_once.py : a ranking that fails is not tried again in the same run, and
its rejected clips are not downloaded again in the next one. No network, nothing rendered."""
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import main
from clipper import download
from clipper.analyze import SkipClip

real = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
found = [{"id": f"{n}{i}", "url": "", "streamer": n, "streamer_login": n.lower(), "views": v - i, "score": v - i,
          "duration": 30, "title": "t", "created_at": "", "game_name": "Minecraft"}
         for n, v in (("Frozen", 100), ("Other", 50)) for i in range(5)]
downloads = []


class Twitch:
    def find_clips(self, *a):
        return list(found)


def render(src, *a, **k):
    if downloads[-1] == "Frozen4":
        raise OSError("network")  # not the clip's fault
    raise SkipClip("gameplay is a frozen screen 100% of the time")


download.download_clip = lambda url, work, cid, c: downloads.append(cid) or Path("x.mp4")
main.render_short = render
main._moment_seen = lambda c, state: False
main.st.load_streamer_weights = lambda *a: {}
state = {"seen": {}, "videos": [], "uploads": [], "fails": {}}


def run():
    ctx = {"dry_run": True, "twitch": lambda: Twitch(), "work": Path(tempfile.gettempdir()),
           "out": Path(tempfile.gettempdir()), "started": time.time()}
    for _ in range(24):
        assert main.produce_ranking("ranking", real["lanes"]["ranking"], real, state, ctx) is None


run()
assert downloads == [f"Frozen{i}" for i in range(5)], f"{len(downloads)} downloads in one run"
assert set(state["seen"]) == {f"Frozen{i}" for i in range(4)}, "a network error does not throw a clip away"
downloads.clear()
run()
assert downloads == [f"Other{i}" for i in range(5)], "the next run tries another streamer"
print("ranking once OK")
