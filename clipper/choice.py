"""'You Decide' series: interactive POV stories where the comments pick what happens next.

Part 1 drops you into a tense real world moment and ends on a choice: comment A or B.
About a day later the bot counts the REAL comments on that Short, and the next part opens
with the result ("71% of you picked B") and plays that choice out. The last part ends the
story: you make it, or you don't. Comments are the strongest engagement signal a Short has,
and every part sends people back to the one before it.

Votes: commentThreads.list (1 quota unit a page), readable with the youtube.readonly scope.
We only ever say what the comments really said; with too few votes the next part says
"you picked B" without making up a percentage.
"""
import json
import random
import re
import time

from . import llm
from .story import SYSTEM, _clean, _extract_json

SCENARIOS = [
    "your car breaks down on an empty highway at night and headlights stop behind you",
    "someone knocks on your door at 3am and says your name",
    "you get lost on a hiking trail as the sun goes down and you hear footsteps",
    "the elevator stops between floors and the lights go out",
    "the boat engine dies far offshore and a storm is coming",
    "a car has followed you for the last ten minutes",
    "you wake up on a plane and everyone else is asleep",
    "the power goes out during a huge storm and your phone is at 2 percent",
    "you find a wallet full of cash and the owner's address is two streets away",
    "a stranger at the gas station says do not go home tonight",
    "you are the last one in the office and the doors just locked",
    "the ice under you starts cracking in the middle of a frozen lake",
    "your friend dares you to go into the abandoned hospital and the door shuts behind you",
    "a wild bear is between you and your car at the campsite",
    "your flight is boarding, you hear your name over the speakers, and security walks toward you",
    "you win a contest you never entered and they want you there tonight",
]

STOCK_RULE = (
    "The visuals are REAL stock video found by search. Every scene must show something a camera can film "
    "(an empty road at night, a dark hallway, a forest trail, rain on a window). Nothing supernatural, no "
    "specific people, no gore, no weapons in focus. The 'search' words must be 2 or 3 plain, common nouns a "
    "stock video site has many clips for, matching exactly what that scene says. Always include the setting "
    "word so every clip looks like the same place (\"frozen lake ice\", \"frozen lake shore\", not just \"water\"). "
    "Never search for people or bodies; show places, objects, weather, vehicles, animals."
)


def _part_rules(part: int, last: int) -> str:
    if part >= last:
        return ("This is the FINAL part. End with a clear, surprising outcome that pays off the choices: either "
                "you make it out or you do not. A twist people want to argue about. Set \"outcome\" to "
                "\"survived\" or \"failed\". Do not include options.")
    return ("End on a NEW cliffhanger where you must choose right now between two options. Both must sound "
            "reasonable AND risky, no obvious right answer, so people argue in the comments. Options A and B are "
            "2 to 4 words each, imperative (\"Open the door\", \"Run to the car\"). Each option must make complete "
            "sense to someone who only reads the card, no vague words like \"it\" or \"there\". "
            "Set \"outcome\" to \"\".")


def _shape(with_hook: bool) -> str:
    hook = ('"hook": "2 to 4 word banner for the top of the screen that makes people stop scrolling, like '
            'WOULD YOU SURVIVE? / 99% GET THIS WRONG / ONE CHANCE ONLY / YOU HAVE 5 SECONDS. Never generic '
            'like WHAT NEXT?",' if with_hook else "")
    return f"""{{
  "title": "under 55 characters, curiosity driven, no lies",
  {hook}
  "hashtags": ["#Shorts", "#tag2", "#tag3"],
  "scenes": [{{"narration": "...", "search": "..."}}],
  "options": {{"A": "...", "B": "..."}},
  "outcome": ""
}}"""


def _prompt_first(recent: list, last: int) -> str:
    seed = random.choice(SCENARIOS)
    avoid = ("Do NOT repeat these recent titles:\n- " + "\n- ".join(recent)) if recent else ""
    return f"""Write PART 1 of a "You Decide" YouTube Shorts series.
The viewer is the main character: second person, "you", present tense, like a friend telling you what is
happening to you right now. Tense, grounded, real world. PG 13 tension, nothing graphic.
Situation idea (make it your own, add specific details): {seed}
{avoid}
{STOCK_RULE}

Hard requirements:
- 4 or 5 scenes, 55 to 75 words of narration in total (about 25 seconds).
- Scene 1 hooks in under 3 seconds and starts in the middle of the action.
- Every scene adds a concrete, specific detail that raises the stakes.
- {_part_rules(1, last)}

Reply with this JSON shape only:
{_shape(True)}"""


def _prompt_next(series: dict, chosen: str, votes: dict, part: int, last: int) -> str:
    story_so_far = []
    for p in series["parts"]:
        story_so_far.append(f"Part {p['part']}: " + " ".join(p["lines"]))
        if p.get("chosen"):
            story_so_far.append(f"Viewers chose {p['chosen']}: {p['options'][p['chosen']]}")
    prev = series["parts"][-1]
    return f"""Continue a "You Decide" YouTube Shorts series. Second person, "you", present tense.
Story so far:
{chr(10).join(story_so_far)}

The viewers just chose {chosen}: "{prev['options'][chosen]}" (the other option was
"{prev['options']['B' if chosen == 'A' else 'A']}").
Write PART {part} of {last}.
{STOCK_RULE}

Hard requirements:
- 4 or 5 scenes, 55 to 75 words of narration in total.
- Scene 1 starts IMMEDIATELY with what happens because you chose to {prev['options'][chosen].lower()}.
  No recap, no "last time".
- Keep every detail consistent with the story so far.
- {_part_rules(part, last)}

Reply with this JSON shape only:
{_shape(False)}"""


def _opt(s: str) -> str:
    s = _clean(re.sub(r"[^\w' ]", " ", str(s or ""))).strip()
    return " ".join(s.split()[:5])


def validate(data: dict, final: bool) -> dict:
    scenes = data.get("scenes") or []
    if not 3 <= len(scenes) <= 6:
        raise ValueError(f"bad scene count {len(scenes)}")
    out = []
    for sc in scenes:
        narr = _clean(str(sc.get("narration", "")))
        search = " ".join(re.sub(r"[^a-zA-Z ]", " ", str(sc.get("search") or "")).split()[:3]).lower()
        if not narr or not search:
            raise ValueError("empty scene")
        out.append({"narration": narr, "search": search, "image_prompt": search})
    words = sum(len(s["narration"].split()) for s in out)
    if not 35 <= words <= 110:
        raise ValueError(f"bad length: {words} words")
    opts = data.get("options") or {}
    options = {"A": _opt(opts.get("A")), "B": _opt(opts.get("B"))}
    if not final and (not options["A"] or not options["B"] or options["A"].lower() == options["B"].lower()):
        raise ValueError("missing options")
    outcome = str(data.get("outcome") or "").lower().strip()
    if final and outcome not in ("survived", "failed"):
        outcome = "survived" if "surviv" in json.dumps(data).lower() else "failed"
    title = _clean(str(data.get("title", "")))[:55] or "What Would You Do?"
    hook = _clean(str(data.get("hook", "")))[:24].upper()
    if not hook or hook.rstrip("?! ") in ("WHAT NEXT", "WHAT NOW", "YOUR MOVE", "WHAT HAPPENS"):
        hook = "WOULD YOU SURVIVE?"
    tags = [t for t in data.get("hashtags", []) if isinstance(t, str) and t.startswith("#")][:4]
    if "#Shorts" not in tags:
        tags.insert(0, "#Shorts")
    return {"title": title, "hook": hook, "hashtags": tags, "scenes": out, "words": words,
            "options": None if final else options, "outcome": outcome if final else ""}


def _write(prompt: str, final: bool) -> dict:
    last_err = None
    for attempt in range(3):
        try:
            return validate(_extract_json(llm.complete(prompt, system=SYSTEM, max_tokens=1500)), final)
        except Exception as e:
            last_err = e
            print(f"Choice script attempt {attempt + 1} failed: {e}")
    raise RuntimeError(f"Could not write the choice story: {last_err}")


def first_part(recent: list, last: int) -> dict:
    s = _write(_prompt_first(recent, last), final=last <= 1)
    s.update(part=1, last=last, format="you_decide")
    return s


def next_part(series: dict, chosen: str, votes: dict) -> dict:
    part = len(series["parts"]) + 1
    last = series["last"]
    s = _write(_prompt_next(series, chosen, votes, part, last), final=part >= last)
    s.update(part=part, last=last, format="you_decide", hook=series["hook"], chosen=chosen, votes=votes,
             chosen_text=series["parts"][-1]["options"][chosen])
    s["title"] = series["title"]
    return s


# ---- votes ----------------------------------------------------------------------------------
# "option b" / "I pick a" always count; a bare letter only when it stands alone ("A", "b!!", "B obviously"),
# so "a bear would eat you" is not a vote for A
_PICK = re.compile(r"^\W*(?:option|i\s*(?:pick|choose|chose|vote|go|say|would\s*(?:pick|choose|go|say))"
                   r"(?:\s*for)?)\s*([ab])\b", re.I)
_BARE = re.compile(r"^\W*([ab])(?:\s*$|\s*[^\w\s]|\s+(?:obviously|for sure|all day|easy|duh|100)\b)", re.I)


def vote_of(text: str, options: dict) -> str | None:
    """'A', 'b!!', 'Option B', 'I pick a', or the option text itself ('open the door')."""
    t = (text or "").strip()
    m = _PICK.match(t) or _BARE.match(t)
    if m:
        return m.group(1).upper()
    low = t.lower()
    hits = [k for k, v in options.items() if v and v.lower() in low]
    return hits[0] if len(hits) == 1 else None


def count_votes(yt, video_id: str, options: dict, pages: int = 5) -> dict:
    """One vote per commenter (their latest top level comment counts)."""
    by_author, token = {}, None
    for _ in range(pages):
        res = yt.commentThreads().list(part="snippet", videoId=video_id, maxResults=100, textFormat="plainText",
                                       order="time", pageToken=token).execute()
        for item in res.get("items", []):
            c = item["snippet"]["topLevelComment"]["snippet"]
            who = (c.get("authorChannelId") or {}).get("value") or c.get("authorDisplayName")
            v = vote_of(c.get("textOriginal", ""), options)
            if v and who not in by_author:  # newest first, so the first one seen is their latest
                by_author[who] = v
        token = res.get("nextPageToken")
        if not token:
            break
    return {"A": sum(1 for v in by_author.values() if v == "A"),
            "B": sum(1 for v in by_author.values() if v == "B")}


def winner(votes: dict) -> str:
    a, b = votes.get("A", 0), votes.get("B", 0)
    if a == b:
        return random.choice("AB")
    return "A" if a > b else "B"


# ---- series bookkeeping (lives in state.json under "series") ---------------------------------
def open_series(state: dict) -> list:
    return [s for s in state.setdefault("series", []) if not s.get("done")]


def due(state: dict, wait_hours: float, give_up_hours: float = 96) -> dict | None:
    """The oldest series whose newest part has been out long enough to count votes."""
    now = time.time()
    for s in sorted(open_series(state), key=lambda s: s["parts"][-1]["ts"]):
        age = (now - s["parts"][-1]["ts"]) / 3600
        if age > give_up_hours:
            s["done"] = True  # too old, people moved on
            continue
        if age >= wait_hours:
            return s
    return None


def start(state: dict, video_id: str, story: dict) -> None:
    state.setdefault("series", []).append({
        "id": f"ser_{int(time.time())}", "title": story["title"], "hook": story["hook"], "last": story["last"],
        "parts": [_part_record(video_id, story)], "done": story["last"] <= 1,
    })


def add_part(series: dict, video_id: str, story: dict) -> None:
    series["parts"][-1]["chosen"] = story["chosen"]
    series["parts"][-1]["votes"] = story["votes"]
    series["parts"].append(_part_record(video_id, story))
    series["done"] = story["part"] >= series["last"]


def _part_record(video_id: str, story: dict) -> dict:
    return {"part": story["part"], "video": video_id, "ts": time.time(), "options": story.get("options"),
            "lines": [sc["narration"] for sc in story["scenes"]]}


def prune(state: dict, days: int = 20) -> None:
    cut = time.time() - days * 86400
    state["series"] = [s for s in state.get("series", []) if s["parts"][-1]["ts"] >= cut]
