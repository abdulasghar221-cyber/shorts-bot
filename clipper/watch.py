"""The bot watches a streamer clip before it edits it: frames plus the words that were said.

1. A model that can see says what the frames show.
2. A writer says what happens, where the Short should start and end, how good it is, and writes
   titles and a short line for the opening.
3. A strict viewer throws out every title that is not true or that a stranger would not understand.
A clip nobody can explain in one sentence is skipped, because it always ended up with a title like
"But Let Me". When the free AI is used up we stop: no Short goes out with a guessed title.
"""
import json
import re
from pathlib import Path

import cv2
import numpy as np

from . import llm, safety
from .moments import _lines, clean_hook

MIN_SCORE = 5        # out of 10, for the clip
MIN_TITLE = 7        # out of 10, for the title
MIN_CURIOUS = 6      # out of 10, does a stranger want to see it
LO, HI = 17.0, 35.0  # Shorts under 35 s get about twice the daily views of longer ones



class NoAI(RuntimeError):
    """No AI can look at clips right now. Try again in the next run."""


LOOK = """These are {n} frames from one Twitch clip of {name} ({game}), in order, each with its time in seconds.
Say in 3 to 5 short plain sentences what is really visible and what changes from frame to frame: who is on
screen, where they are, what they do, what happens in the game. Name people or places only if text on the
screen names them. Mention big text on the screen if it matters.
Then a last line, exactly one of:
MAIN: streamer (a camera shot of the streamer or of people around them)
MAIN: game (somebody playing a game)
MAIN: other (another person's video, stream, show or trailer fills the picture)
MAIN: waiting (a waiting, starting soon or break screen)"""

OTHERS = """These are {n} frames from one Twitch clip of {name}. Is a recorded video, stream or show made by
somebody else visible: a TikTok, YouTube or Instagram video or player, a clip with its own burned in caption,
a TikTok logo or @name on the picture,
another streamer's stream page
or channel, or another person's camera shown bigger than the streamer's own small camera? Another person sitting next to
the streamer, a call with friends, and a game the streamer plays are not that.
Answer YES or NO first, then one short sentence."""

SYSTEM = ("You edit streamer clips for YouTube Shorts watched by people who have never seen this streamer. "
          "You only state what the pictures and the words clearly show. Answer with JSON only.")

# The rules never change, so they go first (in the system message) and the clip comes last: Groq does
# not count a repeated beginning against the daily limit. Never put anything about the clip in here.
ASK_RULES = """You get one clip: the streamer, what the frames show and what was said. NAME below is the
streamer's name. Answer with these eight things.
1. "what": one plain sentence, what happens in this clip. If you cannot tell, say "unclear".
2. "score": 1 to 10, how likely a stranger keeps watching. A clear funny, shocking or skilful moment is 7
   or more. Small talk, thanking for subs, a waiting screen, or something nobody can follow is 3 or less.
3. "start" and "end" in seconds. Start on the line or action that grabs a stranger right away: the question,
   the claim, the problem, the moment before it goes wrong. No greetings, no "so", no "um", no half sentence.
   End right after the payoff. Between %d and %d seconds long when the clip allows it.
4. "hook": 3 to 6 words shown big on screen in the first seconds, so a stranger wants to see what happens.
   Plain words, true, does not give away the ending, no swear words.
5. "titles": 6 different YouTube titles.
   Say what happens so a stranger gets it at once and wants to see it. Start with NAME, then a verb.
   Describe the situation in your own words. Do NOT copy a random line that was said: a quote is only fine
   when the line is funny or surprising on its own. 30 to 60 characters. No hashtags, no dashes, not all
   caps, no swear words, no empty bait like "you won't believe" or "insane moment".
   Never write "reacts to", "says", "declares" or "shouts" plus a random phrase. Write NAME exactly
   as it is given. Avoid "he", "she", "his" and "her" unless you are sure.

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
   person's video, stream, show or trailer, another streamer's stream is shown on the screen (the
   picture switches to a different streamer, often with a name on it), or a known song is sung or played, also inside a
   music quiz or karaoke game. Not when they play any other game (browser games too), read chat, talk about something, or are outside with other people.
7. "sensitive": true if the clip is about suicide or wanting to die, sex or body parts (also as a joke
   or in slang, like gooning or edging), somebody's sexuality, an insult about a race, country or religion, a real tragedy, or makes fun of a child.

8. "english": false if the people in the clip mostly speak another language, or its own captions are in one.

JSON: {"what": "...", "others": false, "sensitive": false, "english": true, "score": 1-10, "start": seconds, "end": seconds, "hook": "...", "titles": ["..."]}""" % (LO, HI)

ASK = """Streamer: {name}
Game or category: {game}
Name a viewer gave this clip on Twitch (often a joke or useless): {title!r}
Clip length: {dur:.0f} seconds
What the frames show: {looks}
What was said, as [start seconds] text. It comes from speech recognition, so words can be wrong and
several people can be talking:
{lines}
{second}"""

CHECK_RULES = """You get one clip and the titles another editor wrote for a YouTube Short of it.
Be strict. For each title: is every part of it clearly shown or said in the clip, and does somebody who has
never seen this streamer understand it right away?
"best": the number of the title that is true, clear and most makes you want to watch. 0 if none is both true
and clear.
"rating": 1 to 10 for that title. 9: true, and you want to see it. 7: true, clear, it says what happens, and that is
surprising, funny or tense.
5 or less: it only names an activity or a mood ("Plays A Game", "Pours Milk Into A Bowl", "Unleashes Chaos
In Raid"), it reads like two titles glued together, a stranger
asks "what does that mean?", it uses stream slang or an unknown name as if everybody knows it, it is bad
English, or it says something the clip does not show.
"curious": 1 to 10, how much a stranger who scrolls past wants to know what happens after reading that title.
8: something surprising, funny or risky happens. 6: a clear little story. 4 or less: an ordinary thing
("Pours Milk Into A Bowl", "Rushes Through A Cave"), nobody stops for that.
"safe": false if that title or opening line repeats or hints at an insult about a race, country, religion or
sexuality, sex, or suicide.
"hook_ok": true only if the opening line is true and makes sense.

JSON: {"best": 0, "rating": 1-10, "curious": 1-10, "safe": true, "hook_ok": true, "reason": "one sentence"}"""

CHECK = """Streamer: {name}
Game or category: {game}
What the frames show: {looks}
What was said (speech recognition, can be wrong):
{lines}
{second}
Another editor wrote these for a YouTube Short of this clip:
{titles}
Opening line on screen: {hook!r}"""


RETRY = """Streamer: {name}
Game or category: {game}
What happens in this clip: {what}
What the frames show: {looks}
What was said (speech recognition, can be wrong):
{lines}
{second}
These YouTube titles were turned down:
{old}
Because: {why}

Write 6 better ones. Start with {name}, written exactly like that, then a verb, then what happens in plain
everyday words. No slang, no names nobody knows, no random quotes. Explain an unusual thing in simple words
instead of using its name. Only what the clip shows. 30 to 60 characters, no hashtags, no dashes, no swear words.

JSON: {{"titles": ["..."]}}"""


def empty_title(title: str) -> list[str]:
    """Titles that sound like something and say nothing: "'Go Go Go' Raid Moment"."""
    low = re.sub(r"[^a-z0-9' ]", " ", title.lower())
    if re.search(r"\b(moments?|chaos|epic|insane|unleash\w*|hilarious)\b", low) or re.search(r"\b(\w+) \1\b", low):
        return ["says nothing"]
    return []


def frames_sheet(src: Path, n: int = 6, width: int = 512, per_row: int = 2) -> bytes | None:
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
    while len(tiles) % per_row:
        tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i + per_row]) for i in range(0, len(tiles), per_row)])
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


def review(src: Path, words: list[dict], duration: float, clip: dict, log=print) -> dict:
    """{"what", "score", "titles" (checked, best first, can be empty), "hook", "start", "end"}.
    "stop" says why the clip may never be posted. Raises NoAI when the free AI is used up."""
    from .metadata import finish, problems, short_game

    name = clip["name"]
    image = frames_sheet(src)
    if not image:
        return {"what": "no readable picture", "score": 0, "stop": "", "titles": [], "hook": "", "start": None, "end": None}
    game = short_game(clip.get("game_name") or "") or "unknown"
    try:
        looks = llm.see(LOOK.format(n=6, name=name, game=game), image, room=500)[:1500]
    except Exception as e:
        raise NoAI(f"no AI can look at clips now: {str(e)[:600]}")
    log(f"AI sees: {' '.join(looks.split())}")
    lines = "\n".join(f"[{t:.1f}] {s}" for t, s in _lines(words)) or "(nobody talks)"
    heard = llm.hear(src, log) if words else ""
    unsafe = safety.clip_problem(heard)  # it hears words the first one missed
    if unsafe:
        return {"what": unsafe, "score": 0, "stop": "sensitive topic", "titles": [], "hook": "", "start": None, "end": None}
    base = {"name": name, "game": game, "lines": lines, "looks": looks,
            "second": f"A second, better speech recognition heard: {heard!r}\n" if heard else ""}

    def ask(prompt: str, rules: str = "", **kw) -> dict:
        text = prompt.format(**base, **kw)
        for last in (False, True):
            try:
                answer = llm.strong(text, f"{SYSTEM}\n\n{rules}".strip(), max_tokens=900, effort="low")
            except Exception as e:
                raise NoAI(f"no good AI writer now: {str(e)[:600]}")
            try:
                return _json(answer)
            except ValueError:
                if last:
                    raise

    try:
        d = ask(ASK, ASK_RULES, title=clip.get("title", ""), dur=duration)
        score = int(round(float(d["score"])))
        enough = clip.get("min_score") or MIN_SCORE

        def usable(ideas) -> list[str]:
            good = []
            for t in ideas or []:
                t = finish(str(t))
                bad = problems(t, name) + empty_title(t)
                log(f"title idea {t!r}" + (f" rejected ({', '.join(bad)})" if bad else ""))
                if not bad:
                    good.append(t)
            return good

        titles = usable(d.get("titles"))
        hook = clean_hook(str(d.get("hook", "")))
        if safety.has_swear(hook):
            hook = ""  # captions may repeat a swear word, the big opening line never does
        out = {"what": str(d.get("what", ""))[:300], "score": score, "stop": "", "titles": [], "hook": "", "start": None, "end": None}
        try:
            out["start"], out["end"] = window(float(d["start"]), float(d["end"]), words, duration) or (None, None)
        except (KeyError, TypeError, ValueError):
            pass
        if d.get("sensitive") is True:
            out["stop"] = "sensitive topic"
        elif re.search(r"MAIN:\W*waiting", looks, re.I):
            out["stop"] = "waiting screen"
        elif d.get("english") is False:
            out["stop"] = "not in English"
        elif d.get("others") is True:
            out["stop"] = "somebody else's video or song"
        why = "no title followed the rules"
        for again in (False, True):
            if out["titles"] or score < enough or out["stop"]:
                break
            if again:  # a good clip deserves a second try, now the writer knows what was wrong
                titles = usable(ask(RETRY, what=out["what"], old="\n".join(titles), why=why).get("titles"))
            if not titles:
                continue
            c = ask(CHECK, CHECK_RULES, titles="\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)), hook=hook)
            best = int(c.get("best") or 0)
            rating = float(c.get("rating") or 0)
            curious = float(c.get("curious") or 0)
            log(f"title check: {best} of {len(titles)}, {rating:g}/10, curious {curious:g}, safe {c.get('safe')}, hook ok {c.get('hook_ok')}: {str(c.get('reason', ''))[:160]}")
            if c.get("safe") is not True and best:
                out["stop"] = "sensitive topic"
                break
            if 1 <= best <= len(titles) and rating >= MIN_TITLE and curious >= MIN_CURIOUS:
                out["titles"] = [titles[best - 1]]
            why = str(c.get("reason", ""))[:300]
            if c.get("hook_ok") is True:
                out["hook"] = hook
        if out["titles"]:  # one careful look only for this: posting somebody else's video gets a strike
            try:
                said = " ".join(llm.see(OTHERS.format(n=6, name=name), frames_sheet(src, 6, 800) or image,
                                                room=200).split())
            except Exception as e:
                raise NoAI(f"no AI can look at clips now: {str(e)[:600]}")
            log(f"AI on other people's videos: {said[:200]}")
            if not re.match(r"\W*NO\b", said, re.I):
                out["stop"] = "somebody else's video or song"
        log(f"AI watched it, {score}/10, {out['start']} to {out['end']}: {out['what']}")
        return out
    except NoAI:
        raise
    except Exception as e:  # an answer nobody can read: this clip gets another chance in the next run
        raise RuntimeError(f"AI review failed: {str(e)[:200]}")
