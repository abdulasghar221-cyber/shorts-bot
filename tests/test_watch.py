"""The opening cut and the opening line. No network."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import captions, llm, watch

words = [{"t": t, "s": s, "e": s + 0.4} for t, s in
         [("um", 0.2), ("so", 0.7), ("yeah.", 1.2), ("Did", 6.0), ("you", 6.5), ("steal", 7.0), ("it?", 7.5)]
         + [(f"w{i}", 8.5 + i * 0.5) for i in range(50)]]
a, b = watch.window(6.3, 24, words, 40)
assert abs(a - 5.88) < 0.01 and 15 <= b - a <= 35, (a, b)       # starts on "Did", not on "you"
a, b = watch.window(30, 38, words, 40)
assert 40 - a >= 14.5, "always enough left to watch"
a, b = watch.window(0, 60, words, 60)
assert b - a <= 35.5
assert watch.window(5, 20, [], 40) is None and watch.window(20, 5, words, 40) is None

# the whole review with a fake AI
good = {"what": "He is accused of stealing.", "others": False, "score": 8, "start": 6, "end": 24, "hook": "Did He Steal It",
        "titles": ["Lacy Gets Accused Of Stealing On Stream", "Someone Gets Accused Of Stealing", "Lacy: um"]}
watch.frames_sheet = lambda src: b"jpg"


def fake(first, second, looks="He sits at a desk.\nMAIN: streamer"):
    answers = [json.dumps(first), json.dumps(second)]
    llm.complete = lambda *a, **k: answers.pop(0)
    llm.see = lambda *a, **k: looks
    llm.hear = lambda *a, **k: ""
    return watch.review(Path("none.mp4"), words, 40, {"name": "Lacy", "title": "{x}", "game_name": ""}, lambda *_: None)


r = fake(good, {"best": 1, "rating": 8, "hook_ok": True})
assert r["titles"][0].startswith("Lacy Gets Accused") and r["hook"] == "Did He Steal It" and r["start"] == 5.88 and not r["stop"]
assert fake(good, {"best": 1, "rating": 5, "hook_ok": True})["titles"] == [], "true but nobody understands it"
r = fake(good, {"best": 0, "rating": 9, "hook_ok": False})
assert r["titles"] == [] and r["hook"] == ""
assert fake({**good, "others": True}, {})["stop"] and fake({**good, "sensitive": True}, {})["stop"]
assert fake(good, {}, "A page.\nMAIN: other")["stop"] and fake(good, {}, "Text.\n**MAIN:** waiting")["stop"]


def broken(*a, **k):
    raise RuntimeError("used up")


llm.see = broken
try:
    watch.review(Path("x"), words, 40, {"name": "Lacy", "title": "", "game_name": ""}, lambda *_: None)
    raise SystemExit("must stop when no AI can see")
except watch.NoAI:
    pass

with tempfile.TemporaryDirectory() as t:
    f = captions.empty_ass(Path(t) / "a.ass", 1440, 2560)
    captions.add_opening(f, "Did He Steal It", 1440, 900)
    last = f.read_text(encoding="utf-8").strip().splitlines()[-1]
    assert ",0:00:03.00,Open," in last and "DID HE STEAL IT" in last.replace("\\N", " "), last
    for text in ("Strange Outfit Glitch!", "Cutoff Announcement Mystery!", "One Two Three Four Five Six Seven Eight"):
        captions.add_opening(f, text, 1440, 900)
        last = f.read_text(encoding="utf-8").strip().splitlines()[-1].replace("\\N", " ")
        assert last.endswith(text.upper()), last  # every word is on screen
print("watch OK")
