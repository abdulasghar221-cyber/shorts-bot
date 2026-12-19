"""Podcast moments from YouTube, ONLY where reuse is allowed:

  creative_commons: search YouTube with the Creative Commons filter, and check every video's own
                    license says "Creative Commons" before touching it (CC BY: reuse with credit).
  program:          channels that run a clipping program you joined (they give permission and pay
                    per view). Listed by hand in config.yaml under `programs`.

The best moment comes from YouTube's "most replayed" graph (the heatmap yt-dlp reads), so we cut
what viewers already rewatch, then edit.py trims it, reframes and captions it like a Twitch clip.
"""
import re
import time

import yt_dlp

CC_FILTER = "EgIwAQ%253D%253D"  # YouTube search filter: Creative Commons only
BASE = {"quiet": True, "no_warnings": True, "noprogress": True, "socket_timeout": 30}
FORMAT = "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]"
LEAD, TAIL = 30, 40          # seconds kept before and after the most replayed slice
MIN_GAP = 240                # two moments from one episode must be this far apart


def _flat(url: str, n: int) -> list[dict]:
    with yt_dlp.YoutubeDL({**BASE, "extract_flat": True, "playlistend": n}) as y:
        r = y.extract_info(url, download=False)
    return [e for e in (r.get("entries") or []) if e and e.get("id") and len(e["id"]) == 11]


def _info(vid: str) -> dict:
    with yt_dlp.YoutubeDL(BASE) as y:
        return y.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)


def is_cc(info: dict) -> bool:
    return "creative commons" in (info.get("license") or "").lower()


def peaks(info: dict, n: int = 3, min_value: float = 0.45) -> list[tuple[float, float, float]]:
    """[(start, end, value)] of the most replayed slices, skipping intros, outros and ad reads at
    the very start, and never two within MIN_GAP of each other."""
    heat = info.get("heatmap") or []
    dur = float(info.get("duration") or 0)
    if len(heat) < 20 or dur < 300:
        return []
    out = []
    for h in sorted(heat, key=lambda x: -x["value"]):
        s, e, v = float(h["start_time"]), float(h["end_time"]), float(h["value"])
        if v < min_value or len(out) >= n:
            break
        if s < max(90, dur * 0.04) or e > dur * 0.97:
            continue
        if any(abs(s - o[0]) < MIN_GAP for o in out):
            continue
        out.append((s, e, v))
    return out


def _show(info: dict) -> str:
    name = info.get("channel") or info.get("uploader") or "Podcast"
    return re.sub(r"\s+", " ", name).strip()[:40]


def _moment(info: dict, s: float, e: float, v: float, lane_cfg: dict, program: dict | None) -> dict:
    vid = info["id"]
    start = max(0.0, s - LEAD)
    end = min(float(info["duration"]), e + TAIL)
    return {
        "id": f"yt_{vid}_{int(s)}",
        "url": f"https://www.youtube.com/watch?v={vid}",
        "title": info.get("title") or "",
        "views": int(info.get("view_count") or 0),
        "duration": round(end - start, 1),
        "streamer": (program or {}).get("name") or _show(info),
        "streamer_login": info.get("channel_id") or vid,
        "channel_url": info.get("channel_url") or "",
        "game_id": "",
        "game_name": "Podcast",
        "creator": "",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "permitted": True,
        "language": "en",
        # moment_keys() uses these, so the same minute of an episode is never posted twice
        "video_id": vid,
        "vod_offset": s,
        "platform": "youtube",
        "section": (round(start, 1), round(end, 1)),
        "license": "program" if program else "cc-by",
        "program": program,
        "score": int(info.get("view_count") or 0) * v,
    }


def _candidates(lane_cfg: dict) -> list[tuple[dict, dict | None]]:
    """(flat video entry, program or None) to look at, most viewed first."""
    out = []
    if lane_cfg.get("mode") != "program" and lane_cfg.get("channels"):
        # official show channels only: a reupload channel can mark someone else's show CC, which
        # gives no real permission. Each episode's own license is still checked later.
        for url in lane_cfg["channels"]:
            url = url.rstrip("/") + ("" if url.rstrip("/").endswith("/videos") else "/videos")
            try:
                out += [(e, None) for e in _flat(url, lane_cfg.get("per_channel", 15))]
            except Exception as ex:
                print(f"Channel {url} failed: {str(ex)[:100]}")
    elif lane_cfg.get("mode") == "program":
        for p in lane_cfg.get("programs") or []:
            url = p.get("channel", "").rstrip("/")
            if not url:
                continue
            if "/videos" not in url and "list=" not in url:
                url += "/videos"
            try:
                out += [(e, p) for e in _flat(url, lane_cfg.get("per_channel", 12))]
            except Exception as ex:
                print(f"Program channel {p.get('name')} failed: {str(ex)[:100]}")
    else:
        for q in lane_cfg.get("searches") or ["podcast"]:
            url = f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}&sp={CC_FILTER}"
            try:
                out += [(e, None) for e in _flat(url, lane_cfg.get("per_search", 20))]
            except Exception as ex:
                print(f"Search {q!r} failed: {str(ex)[:100]}")
    seen, uniq = set(), []
    for e, p in out:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        mins = (e.get("duration") or 0) / 60
        if mins and mins < lane_cfg.get("min_minutes", 12):
            continue
        if (e.get("view_count") or 0) < lane_cfg.get("min_views", 20000):
            continue
        uniq.append((e, p))
    uniq.sort(key=lambda x: -(x[0].get("view_count") or 0))
    return uniq


def find_moments(lane_cfg: dict, blocklist=None, skip=lambda vid: False) -> list[dict]:
    """Moments to try, best first. `skip(video_id)` lets the caller drop episodes it has used up."""
    block = {b.lower() for b in (blocklist or [])}
    cands = _candidates(lane_cfg)
    print(f"Podcasts: {len(cands)} episodes pass views and length")
    moments, looked = [], 0
    for e, prog in cands:
        if looked >= lane_cfg.get("max_lookups", 10) or skip(e["id"]):
            continue
        looked += 1
        try:
            info = _info(e["id"])
        except Exception as ex:
            print(f"Episode {e['id']} failed: {str(ex)[:120]}")
            continue
        if prog is None and not is_cc(info):
            print(f"Episode {e['id']} is not Creative Commons ({info.get('license')!r}), skipping")
            continue
        if _show(info).lower() in block or info.get("age_limit"):
            continue
        lang = (info.get("language") or "en").lower()
        if not lang.startswith(lane_cfg.get("language", "en")):  # dubbed episodes show English titles
            print(f"Episode {e['id']} is in {lang}, skipping")
            continue
        for s, en, v in peaks(info, lane_cfg.get("moments_per_episode", 2)):
            moments.append(_moment(info, s, en, v, lane_cfg, prog))
    moments.sort(key=lambda m: -m["score"])
    return moments


def download_section(m: dict, out_dir) -> "Path":  # noqa: F821
    from pathlib import Path

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    s, e = m["section"]
    opts = {**BASE, "format": FORMAT, "merge_output_format": "mp4",
            "outtmpl": str(out_dir / f"{m['id']}.%(ext)s"),
            "download_ranges": yt_dlp.utils.download_range_func(None, [(s, e)]),
            "force_keyframes_at_cuts": True}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(m["url"], download=True)
        path = Path(y.prepare_filename(info))
    if m.get("license") == "cc-by" and not is_cc(info):  # checked again on the copy we actually use
        raise RuntimeError("license is no longer Creative Commons")
    for p in (path, path.with_suffix(".mp4")):
        if p.exists():
            return p
    raise FileNotFoundError(f"yt-dlp did not produce {path}")
