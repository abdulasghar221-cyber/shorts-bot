"""Write a Shorts story script with an LLM. Returns a dict the renderer can use."""
import json
import random
import re

from . import llm

FORMATS = {
    "what_if": (
        "A 'What if...' hypothetical that escalates. Open with a bold hook question. "
        "Each scene raises the stakes with a surprising, vivid consequence. End with a twist or a punchy final line."
    ),
    "horror": (
        "A tight, creepy micro horror story told in first person or second person. "
        "Build dread fast, end with a twist ending in the last scene. No gore."
    ),
    "weird_history": (
        "A strange but TRUE moment from history. Only include facts you are certain are real and well documented. "
        "Open with the most shocking detail, then explain it. No made up quotes or numbers."
    ),
    "real_facts": (
        "A jaw dropping TRUE fact about nature, space, the ocean, animals or the human body. Open with the most "
        "shocking detail, then build with 4 more real, surprising details, end with the craziest one. "
        "Only facts you are certain are true and well documented. No made up numbers."
    ),
    "what_if_real": (
        "A 'What if...' about the REAL world (the Moon vanished, the oceans drained, all insects disappeared). "
        "Each scene is a believable, scientifically grounded consequence. End with the most surprising one."
    ),
    "cartoon_comedy": (
        "A quick comedy bit starring the recurring cartoon characters. Funny, fast, with a clear setup, escalation "
        "and a punchline in the final scene. Family friendly."
    ),
    "cartoon_moral": (
        "A tiny cartoon fable starring the recurring cartoon characters with an unexpected twist and a clever lesson "
        "in the last scene. Family friendly."
    ),
}

SYSTEM = (
    "You write viral YouTube Shorts scripts. You always reply with ONE JSON object and nothing else. "
    "Never use dashes or hyphens in the narration text. Never use emojis. "
    "Write narration the way a real person talks to a friend on camera, not like a documentary or an essay: "
    "contractions (it's, didn't, they're), plain everyday words, short sentences mixed with a few longer ones, "
    "talk to the viewer as 'you', a little attitude and humor. Start lines with words people actually say "
    "(So, And, But, Okay, Here's the thing, Turns out). "
    "Never use these AI cliches: imagine a world, in a world where, little did they know, delve, tapestry, "
    "testament, embark, unveil, buckle up, journey, mind blowing, it's worth noting, stark reminder."
)


STOCK_RULE = """
The visuals will be REAL stock video found by search, not AI. So every scene must describe something a camera
can actually film in the real world (a stormy ocean, a lion running, a city at night, the Moon in the sky).
No fantasy, no impossible images, no specific people. The "search" words must be concrete, common nouns that a
stock video site has thousands of clips for, and they must match exactly what the narration says in that scene.
"""


def _prompt(fmt: str, lane_cfg: dict, recent: list, stock: bool = False) -> str:
    chars = lane_cfg.get("characters") or []
    char_txt = ("Recurring characters (reuse them, keep their look consistent):\n- " + "\n- ".join(chars)) if chars else ""
    avoid = ("Do NOT repeat or closely resemble these recent titles:\n- " + "\n- ".join(recent)) if recent else ""
    seed = random.randint(1000, 9999)
    return f"""Write one YouTube Short.

Format: {fmt}
Format rules: {FORMATS.get(fmt, FORMATS['what_if'])}
{char_txt}
{avoid}
{STOCK_RULE if stock else ""}
Random seed for variety: {seed}

Hard requirements:
- Total narration between 75 and 95 words (about 35 seconds spoken).
- Exactly 6 scenes. Each scene is one or two short spoken sentences (8 to 18 words total), easy to say aloud.
- Read the whole thing out loud in your head: it must sound like one person telling a story, flowing from
  one scene into the next, not six separate announcements.
- The first scene must hook the viewer in under 3 seconds.
- The last scene must land the twist or punchline cleanly.
- Each scene needs an image_prompt: a vivid description of a 5 second VIDEO shot for that moment: subject,
  action/motion, setting, mood, camera move (push in, orbit, tracking, crane). Describe characters fully every
  time (never say "the same character"). No text or words on screen.
- Each scene also needs "search": 2 or 3 plain words to find REAL stock footage of that moment
  (things a camera can film: "storm ocean night", "empty hallway", "ancient ruins"). No names, no fantasy.

Reply with this JSON shape only:
{{
  "title": "under 60 characters, curiosity driven, no clickbait lies",
  "hashtags": ["#Shorts", "#tag2", "#tag3"],
  "scenes": [
    {{"narration": "...", "image_prompt": "...", "search": "..."}}
  ]
}}"""


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in LLM reply")
    return json.loads(text[start : end + 1])


def _clean(s: str) -> str:
    s = re.sub(r"[‒-―]", " ", s)
    s = s.replace(" - ", " ").replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


def validate(data: dict) -> dict:
    scenes = data.get("scenes") or []
    if not 4 <= len(scenes) <= 8:
        raise ValueError(f"bad scene count {len(scenes)}")
    out = []
    for sc in scenes:
        narr = _clean(str(sc.get("narration", "")))
        prompt = str(sc.get("image_prompt", "")).strip()
        if not narr or not prompt:
            raise ValueError("empty scene")
        search = re.sub(r"[^a-zA-Z ]", " ", str(sc.get("search") or "")).split()[:3]
        search = " ".join(search) or " ".join(re.sub(r"[^a-zA-Z ]", " ", prompt).split()[:3])
        out.append({"narration": narr, "image_prompt": prompt, "search": search.lower()})
    words = sum(len(s["narration"].split()) for s in out)
    if words > 150:
        raise ValueError(f"too long: {words} words")
    title = _clean(str(data.get("title", "")))[:60] or "You will not believe this"
    tags = [t for t in data.get("hashtags", []) if isinstance(t, str) and t.startswith("#")][:4]
    if "#Shorts" not in tags:
        tags.insert(0, "#Shorts")
    return {"title": title, "hashtags": tags, "scenes": out, "words": words}


def generate(lane_cfg: dict, recent_titles: list, stock: bool = False) -> dict:
    """stock=True: the video will be real stock footage, so use formats a camera can film."""
    fmt = random.choice(lane_cfg.get("stock_formats", ["real_facts", "weird_history", "what_if_real"])
                        if stock else lane_cfg["formats"])
    last_err = None
    for attempt in range(3):
        try:
            raw = llm.complete(_prompt(fmt, lane_cfg, recent_titles, stock), system=SYSTEM, max_tokens=2000)
            story = validate(_extract_json(raw))
            story["format"] = fmt
            return story
        except Exception as e:
            last_err = e
            print(f"Story attempt {attempt + 1} failed: {e}")
    raise RuntimeError(f"Could not generate a valid story: {last_err}")
