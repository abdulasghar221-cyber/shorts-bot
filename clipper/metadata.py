"""Titles, descriptions and tags. Uses Claude if ANTHROPIC_API_KEY is set."""
import os
import re

SPECIAL_TAGS = {
    "grand theft auto vi": ["#GTA6", "#GTAVI"],
}


def _clean(title: str) -> str:
    title = re.sub(r"[‒-―]", " ", title)  # no long dashes
    title = title.replace(" - ", " ")
    title = re.sub(r"\s+", " ", title).strip().strip('"').strip("'")
    return title


def game_hashtags(game: str) -> list[str]:
    if not game:
        return []
    special = SPECIAL_TAGS.get(game.lower())
    if special:
        return special
    slug = re.sub(r"[^A-Za-z0-9]", "", game)
    return [f"#{slug}"] if slug else []


def _ai_title(clip: dict) -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=key)
        model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
        game = clip.get("game_name") or "a video game"
        msg = client.messages.create(
            model=model,
            max_tokens=60,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Write one YouTube Shorts title for a {game} gameplay clip.\n"
                        f"Streamer: {clip['streamer']}\n"
                        f"Original clip title: {clip['title']}\n"
                        "Rules: under 60 characters, punchy, honest, no clickbait lies, "
                        "no dashes or hyphens, no emojis, no hashtags, no quotes. "
                        "Reply with the title only."
                    ),
                }
            ],
        )
        return _clean(msg.content[0].text)
    except Exception as e:  # never let a title kill the upload
        print(f"AI title failed, using template: {e}")
        return None


def make_metadata(clip: dict, base_tags: list[str]) -> dict:
    title = _ai_title(clip) or _clean(clip["title"]) or "Wild gaming moment"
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
