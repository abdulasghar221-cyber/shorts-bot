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
strong = llm.strong
watch.frames_sheet = lambda src, *a: b"jpg"


def fake(first, *rest, other="NO. Only a desk.", min_score=None, looks="He sits at a desk.\nMAIN: streamer"):
    answers = [json.dumps(x) for x in (first, *rest)]
    llm.strong = lambda *a, **k: answers.pop(0)
    llm.see = lambda p, *a, **k: other if "Answer YES or NO" in p else looks
    llm.hear = lambda *a, **k: ""
    return watch.review(Path("none.mp4"), words, 40, {"name": "Lacy", "title": "{x}", "game_name": "", "min_score": min_score}, lambda *_: None)


r = fake(good, {"best": 1, "rating": 8, "curious": 7, "safe": True, "hook_ok": True})
assert r["titles"][0].startswith("Lacy Gets Accused") and r["hook"] == "Did He Steal It" and r["start"] == 5.88 and not r["stop"]
poor, none = {"best": 1, "rating": 5, "curious": 7, "safe": True, "hook_ok": True, "reason": "slang"}, {"titles": []}
assert fake(good, poor, none)["titles"] == [], "true but nobody understands it"
r = fake(good, poor, {"titles": ["Lacy Is Blamed For A Missing Car"]}, {"best": 1, "rating": 8, "curious": 7, "safe": True, "hook_ok": True})
assert r["titles"][0].startswith("Lacy Is Blamed"), "a second try after a no"
r = fake(good, {"best": 0, "rating": 9, "curious": 7, "safe": True, "hook_ok": False}, none)
assert r["titles"] == [] and r["hook"] == ""
assert fake({**good, "others": True}, {})["stop"] and fake({**good, "sensitive": True}, {})["stop"]
assert fake(good, looks="Text.\n**MAIN:** waiting")["stop"]


ok = {"best": 1, "rating": 8, "curious": 7, "safe": True, "hook_ok": True}
assert fake({**good, "score": 3}, ok)["titles"] == []
assert fake({**good, "score": 3}, ok, min_score=3)["titles"], "a lane can be less strict"
assert fake(good, ok, other="YES, a TikTok video.")["stop"] and fake(good, ok, other="Not sure")["stop"]
assert not fake(good, ok, other="**NO**. Only a game.")["stop"]
assert watch.empty_title("Pikabooirl Unleashes Chaos in Raid")


assert fake(good, {**ok, "safe": False})["stop"], "an insult never goes in a title"
dull = {**ok, "curious": 4, "reason": "ordinary"}
assert fake(good, dull, {"titles": []})["titles"] == [], "true and boring is not enough"


def broken(*a, **k):
    raise RuntimeError("used up")


from clipper import nsfw

assert watch.empty_title("Pikabooirl's 'Go Go Go' Raid Moment") and not watch.empty_title("Lacy Is Blamed For A Missing Car")

assert fake({**good, "english": False}, ok)["stop"] == "not in English"
assert fake({**good, "hook": "What The Fuck"}, ok)["hook"] == ""
for said, fine in (("NO. A man at a desk.", True), ("**No**, there are no bare breasts.", True), ("NO, nobody is naked or nude here, not even close.", True),
                   ("No\nthe view includes bare breasts and buttocks.", False), ("no the view includes bare breasts", False),
                   ("NO, but one frame shows a bikini.", False), ("YES", False), ("Not sure", False)):
    assert nsfw.says_no(said) is fine, said
assert not nsfw.false_alarm(Path("x"), [{"t": 1.0, "score": 0.9}]), "a strong hit is never argued with"
assert not nsfw.false_alarm(Path("x"), [{"t": float(i), "score": 0.4} for i in range(4)]), "many hits neither"
llm.see = broken
assert not nsfw.false_alarm(Path("x"), [{"t": 1.0, "score": 0.4}]), "no second look: stays blocked"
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
# a used up strong model is never replaced by a weaker one
import os

os.environ.update(GROQ_API_KEY="k")
for k in ("GEMINI_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN"):
    os.environ.pop(k, None)
asked = []


def used_up(base, key, model, *a):
    asked.append(model)
    raise llm.Spent("429")


llm._openai_compat = used_up
llm.strong = strong
llm._listed[llm.OPENAI_COMPAT[0][1]] = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "llama-3.3-70b-versatile", "qwen/qwen3.8-27b"]
try:
    llm.strong("x")
    raise SystemExit("must fail")
except RuntimeError:
    assert asked == ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"], asked
# the fixed rules come first and are the same for every clip: Groq does not count a repeated beginning
sent = []


def note(prompt, system="", max_tokens=0, effort=""):
    sent.append((system, prompt))
    return json.dumps(ok if "Another editor" in prompt else {**good, "titles": [f"{prompt.splitlines()[0][10:]} Gets Accused Of Stealing"]})


for who in ("Lacy", "Bonnie"):
    llm.strong, llm.see, llm.hear = note, lambda p, *a, **k: "NO." if "Answer YES or NO" in p else "A desk.\nMAIN: streamer", lambda *a, **k: ""
    watch.review(Path("none.mp4"), words, 40, {"name": who, "title": "{x} 50%", "game_name": ""}, lambda *_: None)
rules = [s for s, p in sent if "Another editor" not in p]
assert len(set(rules)) == 1 and "Between 17 and 35 seconds" in rules[0] and '{"what"' in rules[0]
assert len({s for s, _ in sent}) == 2 and all("Lacy" not in s.replace("Lacy Thinks Tyla", "") for s, _ in sent)
llm._count("m", {"prompt_tokens": 9, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 4}})
llm._count("m", {"prompt_tokens": 1, "prompt_tokens_details": None})
assert llm.tally["m"] == [2, 10, 4, 2]
# a TikTok on a black screen, and pictures that only look a bit like it
import numpy as np
from clipper import burned

rng = np.random.default_rng(1)
busy = lambda h, w: rng.integers(60, 220, (h, w, 3), dtype=np.uint8)
tik = np.zeros((1080, 1920, 3), np.uint8)
tik[:, 80:688] = busy(1080, 608)
tik[:270, 1300:1780] = busy(270, 480)
assert burned.phone_video(tik)
mid = np.zeros_like(tik)
mid[:, 656:1264] = busy(1080, 608)
assert burned.phone_video(mid)
wide = np.zeros_like(tik)
wide[:, 200:1500] = busy(1080, 1300)
cam = np.zeros_like(tik)  # dark game with a webcam in the corner
cam[:270, :480] = busy(270, 480)
for x in (busy(1080, 1920), wide, cam, np.zeros_like(tik)):
    assert not burned.phone_video(x)
print("watch OK")
