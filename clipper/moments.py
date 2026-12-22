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


def whole_sentences(words: list[dict], start: float, end: float, lo: float, hi: float) -> tuple[float, float]:
    """Move the AI's cut points to real sentence edges, so a clip never starts or stops mid thought.
    Times in seconds; keeps lo <= length <= hi, and leaves a cut alone if no edge is close."""
    def done(w):
        return w["t"].strip().rstrip("\"')").endswith((".", "?", "!"))

    a, b = start, end
    first = [w["s"] for i, w in enumerate(words) if i and done(words[i - 1])]
    near = [s for s in first if abs(s - start) <= 4 and end - s >= lo]
    if near:
        a = max(0.0, min(near, key=lambda s: abs(s - start)) - 0.1)
    stops = []
    for i, w in enumerate(words):
        if done(w):  # a short breath after the last word, never into the next one
            nxt = words[i + 1]["s"] if i + 1 < len(words) else w["e"] + 0.4
            stops.append(min(w["e"] + 0.4, max(w["e"], nxt - 0.05)))
    stops = [t for t in stops if lo <= t - a <= hi and t <= end + 5]
    later = [t for t in stops if t >= end - 0.5]
    if stops:
        b = later[0] if later else stops[-1]
    return a, min(b, a + hi)
