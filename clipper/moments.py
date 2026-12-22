"""AI picks the exact moment inside a podcast section, and writes the hook line for the top.

Idea borrowed from the open source Opus Clip alternatives (AutoClip, AI YouTube Shorts Generator,
PeakCut, all MIT): YouTube's "most replayed" graph finds the area, then a language model reads the
transcript and picks the tightest stretch that starts strong and ends on a payoff, with a score
and a reason. Weak picks are skipped instead of posted.
"""
import json
import re

from . import llm

MIN_SCORE = 6  # out of 10: below this the moment is not worth posting

SYSTEM = ("You edit podcast clips for YouTube Shorts. You pick moments strangers keep watching: a bold "
          "claim, a surprising story, a strong opinion, a funny exchange, a useful lesson. Answer with JSON only.")

PROMPT = """Transcript of a podcast section. Each line is [start seconds] text.

{lines}

Pick ONE continuous stretch between {lo} and {hi} seconds long that works on its own as a Short:
it opens with a line that grabs attention (no small talk, no "so", no mid-sentence start) and ends
on a payoff (punchline, answer, conclusion), not mid-thought.

Also write a hook for big text on top of the video: 3 to 7 words, plain natural English, makes people
curious about what is said, never a lie, no emojis, no hashtags, no quotes. Examples: "He Almost Quit At 40",
"Why Diets Fail Most People", "The Worst Advice He Ever Got".

Score 1 to 10 how likely a stranger watches to the end. Be strict: rambling, inside jokes, ads and
sponsor reads, or talk that needs earlier context score 4 or lower.

JSON: {{"start": seconds, "end": seconds, "score": 1-10, "hook": "...", "reason": "one sentence"}}"""


def _lines(words: list[dict]) -> list[tuple[float, str]]:
    """Group words into short timed lines (sentence ends or every ~14 words)."""
    out, cur, t0 = [], [], None
    for w in words:
        if t0 is None:
            t0 = w["s"]
        cur.append(w["t"])
        if re.search(r"[.!?]$", w["t"]) or len(cur) >= 14:
            out.append((t0, " ".join(cur)))
            cur, t0 = [], None
    if cur:
        out.append((t0, " ".join(cur)))
    return out


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in answer")
    return json.loads(m.group(0))


def clean_hook(h: str) -> str:
    h = re.sub(r"(?<=\w)[-\u2010-\u2015](?=\w)", " ", h or "")  # "12-person" is two words
    h = re.sub(r"[\"“”#*]|[^\w\s'’?!,.$%-]", "", h or "").replace("’", "'")
    h = " ".join(h.split()).strip(" .,-")
    n = len(h.split())
    if not 2 <= n <= 8 or len(h) > 44:
        return ""
    small = {"a", "an", "the", "of", "to", "in", "on", "at", "for", "and", "or", "but", "is"}
    ws = h.split()
    return " ".join(w if (i and w.lower() in small) else w[:1].upper() + w[1:] for i, w in enumerate(ws))


def ask(lines: list[tuple[float, str]], lo: float, hi: float, log=print) -> dict | None:
    """Raw AI answer for timed transcript lines: {"start", "end", "score", "hook", "reason"} or None."""
    text = "\n".join(f"[{t:.1f}] {s}" for t, s in lines)
    try:
        d = _json(llm.complete(PROMPT.format(lines=text, lo=int(lo), hi=int(hi)), SYSTEM, max_tokens=400))
        return {"start": float(d["start"]), "end": float(d["end"]), "score": int(round(float(d["score"]))),
                "hook": clean_hook(str(d.get("hook", ""))), "reason": str(d.get("reason", ""))[:200]}
    except Exception as ex:
        log(f"AI moment pick failed: {str(ex)[:160]}")
        return None


def pick(words: list[dict], duration: float, lo: float = 20.0, hi: float = 45.0, log=print) -> dict | None:
    """{"start", "end", "score", "hook", "reason"} in source seconds, or None if the AI could not
    answer (the caller then cuts the old way). Raises nothing."""
    if len(words) < 25:
        return None
    d = ask(_lines(words), lo, hi, log)
    if not d:
        return None
    s, e, score = d["start"], d["end"], d["score"]
    # snap to real word edges: start on the first word at or after s, end on the last word at or before e
    starts = [w for w in words if w["s"] >= s - 0.6]
    ends = [w for w in words if w["e"] <= e + 0.6]
    if not starts or not ends:
        return None
    s = max(0.0, starts[0]["s"] - 0.12)
    e = min(duration, ends[-1]["e"] + 0.45)
    if e - s < lo - 4:
        log(f"AI pick too short ({e - s:.1f}s), cutting the usual way")
        return None
    if e - s > hi:
        e = s + hi
    out = {"start": round(s, 2), "end": round(e, 2), "score": score, "hook": d["hook"], "reason": d["reason"]}
    log(f"AI pick {out['start']}s to {out['end']}s, score {score}/10, hook {out['hook']!r}: {out['reason']}")
    return out


def whole_sentences(words: list[dict], start: float, end: float, lo: float, hi: float) -> tuple[float, float] | None:
    """Move the AI's cut points to real sentence edges, so a clip never starts or stops mid thought.
    Times in seconds, lo <= length <= hi. None if there is no sentence edge close enough."""
    def done(w):
        return w["t"].strip().rstrip("\"')").endswith((".", "?", "!"))

    first = [w["s"] for i, w in enumerate(words) if i and done(words[i - 1])]
    near = [s for s in first if -9 <= s - start <= 5 and end - s >= lo]
    if not near:
        return None
    a = max(0.0, min(near, key=lambda s: abs(s - start)) - 0.1)
    stops = []
    for i, w in enumerate(words):
        if done(w):  # a short breath after the last word, never into the next one
            nxt = words[i + 1]["s"] if i + 1 < len(words) else w["e"] + 0.4
            stops.append(min(w["e"] + 0.4, max(w["e"], nxt - 0.05)))
    stops = [t for t in stops if lo <= t - a <= hi and t <= end + 5]
    later = [t for t in stops if t >= end - 0.5]
    if not stops:
        return None
    return a, later[0] if later else stops[-1]


REVIEW = """A brand pays for this podcast clip. Check it before it is posted.

Guest: {guest}
Everything said in the clip (auto transcript, small errors are fine): {text!r}
Title: {title!r}
Text on the video: {hook!r}

Answer ok=false if ANY of these is true:
- the title or the text on the video says something the guest does not say, or drops a limit that changes
  the meaning ("I prefer X in communication style" shown as "prefers X")
- the title, the text or the clip compares, ranks or judges nationalities, ethnic groups, religions or genders
- politics, sex, violence, insults at a named person, or anything else a careful brand would not pay for
- the title or the text on the video has a broken word or makes no sense
- a stranger could not follow the clip without the rest of the episode

JSON: {{"ok": true or false, "reason": "one sentence"}}"""


def review(guest: str, text: str, title: str, hook: str) -> tuple[bool, str]:
    """Second look at a finished paid clip. Raises if the AI cannot answer: no review, no post."""
    d = _json(llm.complete(REVIEW.format(guest=guest, text=text[:1500], title=title, hook=hook),
                           "You are a strict brand safety reviewer. Answer with JSON only.", max_tokens=300))
    return d.get("ok") is True, str(d.get("reason", ""))[:200]
