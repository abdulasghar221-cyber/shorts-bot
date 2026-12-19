"""AI animated stories with people: a small cast with fixed looks, a narrator plus character voices,
and a full story with a twist, like the 3D animated story Shorts on Instagram and TikTok.

The LLM writes the cast (each person's look is written once and pasted into every image prompt, so
the same people show up shot after shot), the shots, and who says each line. render_toon turns it into
moving shots with music, sound and captions.
"""
import random
import re

from . import llm
from .story import SYSTEM, _clean, _extract_json

PLOTS = [
    "karma: someone rude or cruel gets exactly what they deserve in a satisfying, surprising way",
    "kindness pays off: a small kind act to a stranger comes back huge at the end",
    "a secret comes out at the worst possible moment",
    "everyone underestimates the quiet one, and the ending proves them all wrong",
    "a wedding, birthday or family dinner goes wrong and the truth comes out",
    "a rich, arrogant customer insults a worker who turns out to be someone important",
    "a mystery: something strange keeps happening and the reveal is not what anyone expected",
    "a betrayal by a best friend, and a clever comeback",
    "a parent sacrifices something big and the child finds out years later",
    "a job interview, first day at work or big test where nothing goes as planned",
    "a neighbor dispute that escalates and ends with a twist",
    "a lost item, pet or letter leads to a surprising reunion",
]

SETTINGS = ["a small town diner", "a busy city street", "a school hallway", "a fancy restaurant",
            "a suburban house", "an office", "a hospital waiting room", "an airport", "a rainy bus stop",
            "a supermarket", "a park in autumn", "a wedding hall", "a rooftop at sunset", "a snowy cabin"]

CAMERAS = ["push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down"]
MOODS = ["tense", "sad", "hopeful", "mystery", "happy"]
WEATHER = ["none", "rain", "snow"]


def _prompt(recent: list) -> str:
    plot, place = random.choice(PLOTS), random.choice(SETTINGS)
    avoid = ("Do NOT repeat or resemble these recent titles:\n- " + "\n- ".join(recent)) if recent else ""
    return f"""Write one short animated story for YouTube Shorts, told like the viral 2D cartoon story
videos on Instagram: real people, real emotions, a clear beginning, middle and twist ending.

Story idea (make it your own, add specific details): {plot}
Main setting idea: {place}
{avoid}

Cast:
- 2 or 3 characters, all ADULTS. Give each a first name and a "look": age, gender, body build, skin tone,
  hair (color and style), face detail, and one outfit that stays the same in every shot. Be very specific
  (40 to 60 words), because an image model draws them from this text every single time.
- "voice": "m" or "f".

Lines:
- 9 to 12 shots. Each shot has ONE spoken line, said by "Narrator" or by one of the characters by name.
- Mix them: the narrator tells the story in past tense ("She had no idea..."), the characters speak
  short, natural dialogue in their own words. At least 4 lines are character dialogue.
- 95 to 125 words of spoken lines in total (about 45 seconds). Lines are 4 to 18 words.
- Shot 1 hooks in under 3 seconds (start in the middle of the drama).
- The last 2 shots land the twist, the final line is short and punchy.
- PG: no violence shown, no romance beyond a hug, nothing sexual, no brands, no real people.

Each shot also has:
- "shot": what the camera sees in a WIDE landscape frame (it is drawn as a 2D cartoon), as one vivid image
  description: who is in frame (by name), what they are doing, their facial expression, the place with
  a few concrete objects, the lighting (warm lamp, blue night, sunset...). One moment, not a sequence.
  Mix wide establishing shots with medium shots; never two near identical shots in a row.
  The picture can't show written words, so never mention signs, posters, name tags, labels, screens or
  logos. Characters always wear their one outfit from "look" (never say they change clothes). No glowing,
  magic or light effects on people; show feelings with the face and body.
- "in_frame": list of the character names visible in the shot (can be empty for places or objects).
- "camera": one of {", ".join(CAMERAS)}.
- "impact": true only for the 1 to 3 biggest moments (the reveal, the shock). Gives a flash and a boom.
- "outside": true if the shot is outdoors (rain or snow only shows on outdoor shots).

Story level fields:
- "name": the story's name shown big at the top of the screen all video long, 2 to 4 words, max 20
  characters, like The Midnight Offer / The Last Delivery / Room 404.
- "hook": 2 to 5 words shown under the name, a natural English teaser a person would really say, like
  She Had No Idea / Wait For It / Watch His Face / He Picked The Wrong Girl. Never broken grammar.
- "mood": one of {", ".join(MOODS)}. "weather": one of {", ".join(WEATHER)}.
- "ending_question": 3 to 6 words that makes people comment, like WHAT WOULD YOU DO? / WAS SHE RIGHT?

Reply with this JSON shape only:
{{
  "title": "under 55 characters, curiosity driven, no lies",
  "name": "...",
  "hook": "...",
  "hashtags": ["#Shorts", "#tag2", "#tag3"],
  "mood": "...",
  "weather": "...",
  "ending_question": "...",
  "cast": [{{"name": "...", "voice": "m", "look": "..."}}],
  "shots": [{{"speaker": "Narrator", "line": "...", "shot": "...", "in_frame": ["..."], "camera": "push_in",
             "impact": false, "outside": false}}]
}}"""


def validate(data: dict) -> dict:
    cast = []
    for c in (data.get("cast") or [])[:3]:
        name = re.sub(r"[^A-Za-z]", "", str(c.get("name", "")))[:14].title()
        look = " ".join(str(c.get("look", "")).split())
        if not name or len(look.split()) < 12 or name.lower() == "narrator":
            raise ValueError(f"bad cast member {c!r}")
        cast.append({"name": name, "voice": "f" if str(c.get("voice", "m")).lower().startswith("f") else "m",
                     "look": look})
    if not 2 <= len(cast) <= 3 or len({c["name"] for c in cast}) != len(cast):
        raise ValueError("need 2 or 3 named characters")
    names = {c["name"].lower(): c["name"] for c in cast}
    shots = []
    for sh in data.get("shots") or []:
        line = _clean(str(sh.get("line", "")))
        line = re.sub(r"\s+", " ", line.replace('"', "")).strip()
        desc = " ".join(str(sh.get("shot", "")).split())
        if not line or not desc:
            raise ValueError("empty shot")
        spk = str(sh.get("speaker", "Narrator")).strip()
        spk = names.get(re.sub(r"[^A-Za-z]", "", spk).lower(), "Narrator")
        frame = [names[n.lower()] for n in (re.sub(r"[^A-Za-z]", "", str(x)) for x in sh.get("in_frame") or [])
                 if n.lower() in names]
        cam = sh.get("camera") if sh.get("camera") in CAMERAS else random.choice(CAMERAS)
        shots.append({"speaker": spk, "line": line, "shot": desc, "in_frame": frame[:3], "camera": cam,
                      "impact": bool(sh.get("impact")), "outside": bool(sh.get("outside"))})
    if not 7 <= len(shots) <= 14:
        raise ValueError(f"bad shot count {len(shots)}")
    words = sum(len(s["line"].split()) for s in shots)
    if not 70 <= words <= 150:
        raise ValueError(f"bad length: {words} words")
    if sum(1 for s in shots if s["speaker"] != "Narrator") < 3:
        raise ValueError("needs character dialogue")
    if sum(s["impact"] for s in shots) > 3:
        for s in shots[:-2]:
            s["impact"] = False
    title = _clean(str(data.get("title", "")))[:55] or "She Had No Idea"
    hook = " ".join(_clean(str(data.get("hook", ""))).replace("’", "'").split()).upper()
    if not hook or len(hook) > 28 or len(hook.split()) > 5:  # cutting it would leave broken grammar
        hook = "WAIT FOR IT"
    name = " ".join(_clean(str(data.get("name", ""))).split()[:4])[:22].strip().title()
    if len(name) < 3:
        name = " ".join(title.split()[:3]).title()
    q = _clean(str(data.get("ending_question", "")))[:30].upper().rstrip("?") + "?"
    if len(q) < 6:
        q = "WHAT WOULD YOU DO?"
    tags = [t for t in data.get("hashtags", []) if isinstance(t, str) and t.startswith("#")][:4]
    if "#Shorts" not in tags:
        tags.insert(0, "#Shorts")
    return {"title": title, "name": name, "hook": hook, "hashtags": tags, "cast": cast, "shots": shots, "words": words,
            "mood": data.get("mood") if data.get("mood") in MOODS else "tense",
            "weather": data.get("weather") if data.get("weather") in WEATHER else "none",
            "ending_question": q, "format": "animated_story"}


def generate(recent: list) -> dict:
    last_err = None
    for attempt in range(3):
        try:
            return validate(_extract_json(llm.complete(_prompt(recent), system=SYSTEM, max_tokens=3000)))
        except Exception as e:
            last_err = e
            print(f"Animated story attempt {attempt + 1} failed: {e}")
    raise RuntimeError(f"Could not write the animated story: {last_err}")
