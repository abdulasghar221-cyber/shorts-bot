"""Titles, descriptions and tags. Uses Claude if ANTHROPIC_API_KEY is set."""
import os
import re

SPECIAL_TAGS = {
    "grand theft auto vi": ["#GTA6", "#GTAVI"],
}


def _clean(title: str) -> str:
    title = title.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", "").replace("\u201d", "")
    title = re.sub(r"[\u2012-\u2015]", " ", title)  # no long dashes
    title = title.encode("ascii", "ignore").decode()
    title = title.replace(" - ", " ")
    title = re.sub(r"\s+", " ", title).strip().strip('"').strip("'")
    return title


NAMES = {
    "ishowspeed": "IShowSpeed", "kaicenat": "Kai Cenat", "jynxzi": "Jynxzi", "caseoh_": "CaseOh",
    "zackrawrr": "Asmongold", "xqc": "xQc", "hasanabi": "HasanAbi", "stableronaldo": "Ronaldo",
    "lacy": "Lacy", "sketch": "Sketch",
}


def pretty_name(clip: dict) -> str:
    login = (clip.get("streamer_login") or "").lower()
    return NAMES.get(login) or NAMES.get(clip.get("streamer", "").lower()) or clip.get("streamer", "").strip("_")


def game_hashtags(game: str) -> list[str]:
    if not game:
        return []
    special = SPECIAL_TAGS.get(game.lower())
    if special:
        return special
    slug = re.sub(r"[^A-Za-z0-9]", "", game)
    return [f"#{slug}"] if slug else []


def _ai_title(clip: dict, transcript: str = "") -> str | None:
    try:
        from . import llm

        game = clip.get("game_name") or "a stream"
        raw = llm.complete(
            f"Write ONE viral YouTube Shorts title for a clip from {clip['streamer']}'s stream playing {game}.\n"
            f"The clip's name on Twitch: {clip['title']!r}.\n"
            f"What is said in the clip: {transcript or 'unknown'!r}.\n"
            "Only describe what the clip name and the words actually show. Never invent events. "
            "If unclear, title it around the reaction (for example: Kai Cenat could not stop laughing at this).\n"
            "Rules: start with the streamer's name, under 55 characters, describe the moment so a stranger "
            "wants to watch, honest, no emojis, no hashtags, no quotes, no dashes. Reply with the title only.",
            max_tokens=60,
        )
        title = _clean(raw.splitlines()[0]) if raw else ""
        squash = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
        if 10 <= len(title) <= 70 and squash(clip["streamer"])[:4] in squash(title):
            return title
        print(f"AI title rejected: {title!r}")
    except Exception as e:  # never let a title kill the upload
        print(f"AI title failed, using template: {e}")
    return None


def _fallback_title(clip: dict) -> str:
    t = _clean(clip["title"])
    words = t.split()
    junk = len(t) < 12 or len(set(w.lower() for w in words)) <= 2 or t.isupper()
    game = clip.get("game_name") or ""
    if t.isupper() or sum(c.isupper() for c in t) > 0.6 * max(1, sum(c.isalpha() for c in t)):
        t = t.capitalize()
    if junk:
        return f"{clip['streamer']} can't believe this happened" + (f" in {game}" if game and len(game) < 20 else "")
    return f"{clip['streamer']}: {t}"


def make_metadata(clip: dict, base_tags: list[str], transcript: str = "") -> dict:
    clip = {**clip, "streamer": pretty_name(clip)}
    title = _ai_title(clip, transcript) or _fallback_title(clip)
    if len(title) > 60:
        title = title[:57].rstrip() + "..."
    game_tags = game_hashtags(clip.get("game_name", ""))
    first = game_tags[0] if game_tags else ""
    full_title = f"{title} {first} #Shorts".replace("  ", " ")[:100]

    lines = [title, ""]
    lines.append(f"Clip from {clip['streamer']}'s stream.")
    lines.append(f"Watch them live: https://twitch.tv/{clip['streamer_login']}")
    lines.append(f"Original clip: {clip['url']}")
    lines.append("")
    lines.append(" ".join(game_tags + ["#Shorts"]))
    description = "\n".join(lines)

    extra = [clip["streamer"]] + ([clip["game_name"]] if clip.get("game_name") else [])
    tags = list(dict.fromkeys(base_tags + extra))
    return {"title": full_title, "short_title": title, "description": description, "tags": tags}


def make_story_metadata(story: dict, base_tags: list[str], lane: str) -> dict:
    title = story["title"]
    full_title = f"{title} #Shorts"[:100]
    tag_line = " ".join(story["hashtags"])
    lines = [
        title,
        "",
        "Story, voice and visuals made with AI.",
        "",
        tag_line,
    ]
    tags = list(dict.fromkeys(base_tags + [t.lstrip("#") for t in story["hashtags"]] + [lane, "ai story"]))
    return {"title": full_title, "short_title": title, "description": "\n".join(lines), "tags": tags}
