"""Pull view counts from YouTube and decide what to post more of.

Two levels, both updated daily by report.py:
  lanes      share of uploads per lane (gta6, streamers, ai_story, cartoon)
  streamers  inside the streamers lane, which streamers' clips get picked first

Score = views per day since upload, averaged per group with shrinkage toward the channel
average (a group with 1 lucky Short does not take over), plus an exploration floor so
every lane keeps getting tested.
"""
import time


def fetch_stats(yt, ids: list) -> dict:
    """video id -> {views, likes, comments}. Deleted or missing videos are skipped."""
    out = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        resp = yt.videos().list(part="statistics", id=",".join(chunk)).execute()
        for item in resp.get("items", []):
            s = item.get("statistics", {})
            out[item["id"]] = {
                "views": int(s.get("viewCount", 0)),
                "likes": int(s.get("likeCount", 0)),
                "comments": int(s.get("commentCount", 0)),
            }
    return out


def channel_views(yt) -> int | None:
    try:
        items = yt.channels().list(part="statistics", mine=True).execute().get("items", [])
        return int(items[0]["statistics"]["viewCount"]) if items else None
    except Exception as e:
        print(f"channel views unavailable: {e}")
        return None


def _per_day(v: dict, stats: dict, now: float) -> float:
    age_days = max((now - v["ts"]) / 86400, 1.0)
    return stats[v["id"]]["views"] / age_days


def group_table(videos: list, stats: dict, key: str, now: float = None, min_age_h: float = 24) -> dict:
    """Per group (lane or streamer): uploaded, measured, total views, avg views per day, best."""
    now = now or time.time()
    table: dict = {}
    for v in videos:
        g = v.get(key)
        if not g or v["id"] not in stats:
            continue
        t = table.setdefault(g, {"uploaded": 0, "measured": 0, "total_views": 0, "per_day": [], "best": None})
        t["uploaded"] += 1
        t["total_views"] += stats[v["id"]]["views"]
        if t["best"] is None or stats[v["id"]]["views"] > stats[t["best"]["id"]]["views"]:
            t["best"] = v
        if now - v["ts"] >= min_age_h * 3600:
            t["measured"] += 1
            t["per_day"].append(_per_day(v, stats, now))
    for t in table.values():
        t["avg_views_per_day"] = sum(t["per_day"]) / len(t["per_day"]) if t["per_day"] else 0.0
    return table


def lane_table(videos: list, stats: dict, lanes: list, now: float = None, min_age_h: float = 24) -> dict:
    t = group_table(videos, stats, "lane", now, min_age_h)
    empty = {"uploaded": 0, "measured": 0, "total_views": 0, "per_day": [], "best": None, "avg_views_per_day": 0.0}
    return {l: t.get(l, dict(empty)) for l in lanes}


def shrunk_scores(table: dict, prior_n: float = 3.0) -> dict:
    """Average views per day, pulled toward the overall average until a group has data."""
    all_vals = [x for t in table.values() for x in t["per_day"]]
    prior = (sum(all_vals) / len(all_vals)) if all_vals else 1.0
    return {g: (sum(t["per_day"]) + prior_n * prior) / (len(t["per_day"]) + prior_n) for g, t in table.items()}


def compute_weights(table: dict, min_videos: int, floor: float):
    """Return (weights, reason). Shifts as soon as there is any data; groups without data
    sit at the channel average, so new lanes still get a fair share."""
    groups = list(table)
    if not groups:
        return {}, "no lanes"
    measured = sum(t["measured"] for t in table.values())
    if measured < min_videos:
        return {g: round(1.0 / len(groups), 4) for g in groups}, f"only {measured} Shorts measured so far, equal shares"
    scores = shrunk_scores(table)
    total = sum(scores.values()) or 1.0
    w = {g: max(scores[g] / total, floor) for g in groups}
    s = sum(w.values())
    return {g: round(w[g] / s, 4) for g in groups}, "more uploads to the groups with more views per day"


def streamer_weights(videos: list, stats: dict, now: float = None) -> dict:
    """Multiplier per streamer for picking clips: 1.0 = channel average, 2.0 = twice as good."""
    table = group_table([v for v in videos if v.get("streamer")], stats, "streamer", now)
    if not table:
        return {}
    scores = shrunk_scores(table)
    avg = sum(scores.values()) / len(scores) or 1.0
    return {g: round(max(0.3, min(scores[g] / avg, 3.0)), 3) for g in table}
