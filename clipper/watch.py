"""The bot watches a streamer clip before it edits it: frames plus the words that were said.

One AI call says what happens, where the Short should start and end, how good it is, and writes
titles and a short line for the opening. A second call plays a strict viewer: it throws out every
title that is not true or that a stranger would not understand. A clip nobody can explain in one
sentence is skipped, because it always ended up with a title like "But Let Me".
"""
import json
import re
from pathlib import Path

import cv2
import numpy as np

from . import llm
from .moments import _lines, clean_hook

MIN_SCORE = 4        # out of 10
LO, HI = 15.0, 35.0  # Shorts under 35 s get about twice the daily views of longer ones

SYSTEM = ("You edit streamer clips for YouTube Shorts watched by people who have never seen this streamer. "
          "You only state what the pictures and the words clearly show. Answer with JSON only.")

ASK = """Streamer: {name}
Game or category: {game}
Name a viewer gave this clip on Twitch (often a joke or useless): {title!r}
Clip length: {dur:.0f} seconds
{pics}
What was said, as [start seconds] text. It comes from speech recognition, so words can be wrong and
several people can be talking:
{lines}
{second}
1. "what": one plain sentence, what happens in this clip. If you cannot tell, say "unclear".
2. "score": 1 to 10, how likely a stranger keeps watching. A clear funny, shocking or skilful moment is 7
   or more. Small talk, thanking for subs, a waiting screen, or something nobody can follow is 3 or less.
3. "start" and "end" in seconds. Start on the line or action that grabs a stranger right away: the question,
   the claim, the problem, the moment before it goes wrong. No greetings, no "so", no "um", no half sentence.
   End right after the payoff. Between {lo} and {hi} seconds long when the clip allows it.
4. "hook": 3 to 6 words shown big on screen in the first seconds, so a stranger wants to see what happens.
   Plain words, true, does not give away the ending.
5. "titles": 6 different YouTube titles.
   Say what happens so a stranger gets it at once and wants to see it. Start with {name}, then a verb.
   Describe the situation in your own words. Do NOT copy a random line that was said: a quote is only fine
   when the line is funny or surprising on its own. 30 to 60 characters. No hashtags, no dashes, not all
   caps, no swear words, no empty bait like "you won't believe" or "insane moment".
   Never write "reacts to" plus a random phrase.

Good titles:
- Kai Cenat Gets Forced To Take Care Of A Baby On Stream
- Jynxzi didn't realize he got sent his own clip
- Lacy Thinks Tyla Has a Crush on Him
- CaseOh's Dumbest Hiding Spot Ever
Bad titles (nobody knows what they mean):
- Bonnie: "Don't Know Oh Yeah Are"
- Liam Says Guys By The Way The Only Thing You're Allowed To
- flowtives Bang Baby Epax Down

6. "others": true if the main thing in this clip is somebody else's work: the streamer watches another
   person's video, stream, show or trailer, or a known song is sung or played. Playing a game is not.

JSON: {{"what": "...", "others": false, "score": 1-10, "start": seconds, "end": seconds, "hook": "...", "titles": ["..."]}}"""

CHECK = """Streamer: {name}
Game or category: {game}
{pics}
What was said (speech recognition, can be wrong):
{lines}
{second}
Another editor wrote these for a YouTube Short of this clip:
{titles}
Opening line on screen: {hook!r}

Be strict. For each title: is every part of it clearly shown or said in the clip, and does somebody who has
never seen this streamer understand it right away?
"best": the number of the title that is true, clear and most makes you want to watch. 0 if none is both true
and clear.
"hook_ok": true only if the opening line is true and makes sense.

JSON: {{"best": 0, "hook_ok": true, "reason": "one sentence"}}"""


def frames_sheet(src: Path, n: int = 6, width: int = 512) -> bytes | None:
    """n frames spread over the clip on one picture, each with its time in seconds."""
    cap = cv2.VideoCapture(str(src))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    tiles = []
    for i in range(n):
        at = int(total * (i + 0.5) / n)
        cap.set(cv2.CAP_PROP_POS_FRAMES, at)
        ok, f = cap.read()
        if not ok:
            continue
        f = cv2.resize(f, (width, round(f.shape[0] * width / f.shape[1])))
        cv2.rectangle(f, (0, 0), (84, 30), (0, 0, 0), -1)
        cv2.putText(f, f"{at / fps:.0f}s", (8, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
        tiles.append(f)
    cap.release()
    if len(tiles) < 2:
        return None
    if len(tiles) % 2:
        tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)])
    ok, buf = cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ok else None


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no JSON in answer")
    return json.loads(m.group(0))


def window(start: float, end: float, words: list[dict], duration: float) -> tuple[float, float] | None:
    """The AI's cut on real word edges, 15 to 35 s long. None: cut the usual way."""
    if not words or not 0 <= start < end:
        return None
    lo = min(LO, duration)
    start = min(start, max(0.0, duration - lo))  # always leave enough to watch
    # begin where somebody begins to talk: a word after a pause or after the end of a sentence
    begins = [w["s"] for i, w in enumerate(words)
              if i == 0 or w["s"] - words[i - 1]["e"] > 0.3 or re.search(r"[.!?]$", words[i - 1]["t"])]
    begins = [b for b in begins if duration - b >= lo - 0.5] or [0.0]
    a = max(0.0, min(begins, key=lambda b: abs(b - start)) - 0.12)
    b = min(duration, max(end, a + lo), a + HI)
    inside = [w for w in words if w["s"] >= a and w["e"] <= b + 0.6]
    if inside and inside[-1]["e"] + 0.45 - a >= lo - 0.5:
        b = min(duration, inside[-1]["e"] + 0.45)
    return (round(a, 2), round(b, 2)) if b - a >= lo - 0.6 else None


def review(src: Path, words: list[dict], duration: float, clip: dict, log=print) -> dict | None:
    """{"what", "score", "titles" (checked, best first, can be empty), "hook", "start", "end"}.
    None when no AI answered: the caller then works the old way."""
    from .metadata import finish, problems, short_game

    name = clip["name"]
    image = frames_sheet(src)
    lines = "\n".join(f"[{t:.1f}] {s}" for t, s in _lines(words)) or "(nobody talks)"
    heard = llm.hear(src, log) if words else ""
    base = {"name": name, "game": short_game(clip.get("game_name") or "") or "unknown", "lines": lines,
            "second": f"A second, better speech recognition heard: {heard!r}\n" if heard else ""}
    pics = "The picture shows frames of the clip in order, each with its time in seconds.\n"

    def ask(prompt: str, **kw) -> dict:
        if image:
            try:
                return _json(llm.see(prompt.format(**base, **kw, pics=pics), image, SYSTEM))
            except Exception as e:
                log(f"AI could not look at the clip, words only: {str(e)[:160]}")
        return _json(llm.complete(prompt.format(**base, **kw, pics=""), SYSTEM, max_tokens=900))

    try:
        d = ask(ASK, title=clip.get("title", ""), dur=duration, lo=int(LO), hi=int(HI))
        score = int(round(float(d["score"])))
        titles = []
        for t in d.get("titles") or []:
            t = finish(str(t))
            bad = problems(t, name)
            log(f"title idea {t!r}" + (f" rejected ({', '.join(bad)})" if bad else ""))
            if not bad:
                titles.append(t)
        hook = clean_hook(str(d.get("hook", "")))
        out = {"what": str(d.get("what", ""))[:300], "score": score, "others": d.get("others") is True, "titles": [], "hook": "", "start": None, "end": None}
        try:
            out["start"], out["end"] = window(float(d["start"]), float(d["end"]), words, duration) or (None, None)
        except (KeyError, TypeError, ValueError):
            pass
        if titles and score >= MIN_SCORE and not out["others"]:
            c = ask(CHECK, titles="\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)), hook=hook)
            best = int(c.get("best") or 0)
            log(f"title check: {best} of {len(titles)}, hook ok {c.get('hook_ok')}: {str(c.get('reason', ''))[:160]}")
            if 1 <= best <= len(titles):
                out["titles"] = [titles[best - 1]]
            if c.get("hook_ok") is True:
                out["hook"] = hook
        log(f"AI watched it, {score}/10, {out['start']} to {out['end']}: {out['what']}")
        return out
    except Exception as e:
        log(f"AI review failed: {str(e)[:200]}")
        return None
