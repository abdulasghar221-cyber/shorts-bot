"""Kick clips: the same idea as twitch.py, for streamers (and podcasts) that stream on Kick.

Kick's public clip list (kick.com/api/v2/channels/<slug>/clips) needs no key. Every clip is
credited and linked in the description like the Twitch ones. Gambling streams are never used
(YouTube limits gambling content and most of Kick's top clips are slots).
"""
import datetime as dt

import requests

from .twitch import dedupe_moments, score

API = "https://kick.com/api/v2/channels/{slug}/clips"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0 Safari/537.36", "Accept": "application/json"}
BLOCKED_CATEGORIES = ("slots", "casino", "gambling", "poker", "blackjack", "roulette", "pools, hot tubs")


def _time(s: str) -> str:
    """Kick gives 2026-11-28T02:39:03.308611Z; the rest of the bot uses 2026-11-28T02:39:03Z."""
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, AttributeError):
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm(c: dict, slug: str) -> dict:
    ch = c.get("channel") or {}
    return {
        "id": c["id"],
        "url": f"https://kick.com/{ch.get('slug') or slug}/clips/{c['id']}",
        "title": c.get("title") or "",
        "views": int(c.get("views") or c.get("view_count") or 0),
        "duration": float(c.get("duration") or 0),
        "streamer": ch.get("username") or slug,
        "streamer_login": (ch.get("slug") or slug).lower(),
        "game_id": str(c.get("category_id") or ""),
        "game_name": (c.get("category") or {}).get("name", ""),
        "creator": (c.get("creator") or {}).get("username", ""),
        "created_at": _time(c.get("created_at", "")),
        "permitted": True,
        "language": "en",
        # same moment clipped twice: Kick gives the livestream id, not an offset, so dedupe by id
        "video_id": "",
        "vod_offset": None,
        "platform": "kick",
        "mature": bool(c.get("is_mature")),
    }


def find_clips(cfg: dict, blocklist=None) -> list[dict]:
    block = {b.lower() for b in (blocklist or [])}
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=cfg.get("lookback_hours", 48))
    clips, errors = [], []
    for slug in cfg.get("streamers", []):
        slug = slug.lower()
        if slug in block:
            continue
        try:
            r = requests.get(API.format(slug=slug), params={"sort": "view", "time": "week"}, headers=HEADERS,
                             timeout=20)
            r.raise_for_status()
            items = r.json().get("clips") or []
        except Exception as e:  # one channel failing never stops the lane
            errors.append(f"{slug}: {str(e)[:80]}")
            continue
        for c in items:
            n = _norm(c, slug)
            cat = n["game_name"].lower()
            if any(b in cat for b in BLOCKED_CATEGORIES):
                continue
            if n["views"] < cfg.get("min_views", 300):
                continue
            if not cfg.get("min_clip_seconds", 12) <= n["duration"] <= cfg.get("max_clip_seconds", 60):
                continue
            if dt.datetime.strptime(n["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc) < since:
                continue
            n["score"] = score(n)
            clips.append(n)
    if errors:
        print(f"Kick: {len(errors)} channel(s) failed: {'; '.join(errors[:3])}")
        if len(errors) == len(cfg.get("streamers", [])):
            raise RuntimeError("every Kick channel failed (blocked?)")
    clips = dedupe_moments(clips)
    clips.sort(key=lambda c: c["score"], reverse=True)
    return clips
