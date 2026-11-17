"""Pull view counts from YouTube and decide which lane is winning."""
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


def lane_table(videos: list, stats: dict, lanes: list, now: float = None, min_age_h: float = 24) -> dict:
    """Per lane: videos counted, avg views per day since upload (only videos old enough)."""
    now = now or time.time()
    table = {}
    for lane in lanes:
        vids = [v for v in videos if v["lane"] == lane and v["id"] in stats]
        old = [v for v in vids if now - v["ts"] >= min_age_h * 3600]
        per_day = []
        for v in old:
            age_days = max((now - v["ts"]) / 86400, 1.0)
            per_day.append(stats[v["id"]]["views"] / age_days)
        table[lane] = {
            "uploaded": len(vids),
            "measured": len(old),
            "total_views": sum(stats[v["id"]]["views"] for v in vids),
            "avg_views_per_day": (sum(per_day) / len(per_day)) if per_day else 0.0,
            "best": max(vids, key=lambda v: stats[v["id"]]["views"], default=None),
        }
    return table


def compute_weights(table: dict, min_videos: int, floor: float):
    """Return (weights, reason). Weights stay equal until every lane has enough data."""
    lanes = list(table)
    if not lanes:
        return {}, "no lanes"
    short = [l for l in lanes if table[l]["measured"] < min_videos]
    if short:
        return {l: 1.0 / len(lanes) for l in lanes}, f"not enough data yet for: {', '.join(short)}"
    total = sum(table[l]["avg_views_per_day"] for l in lanes)
    if total <= 0:
        return {l: 1.0 / len(lanes) for l in lanes}, "no views yet"
    raw = {l: table[l]["avg_views_per_day"] / total for l in lanes}
    w = {l: max(raw[l], floor) for l in lanes}
    s = sum(w.values())
    return {l: round(w[l] / s, 4) for l in lanes}, "shifted toward the lanes with more views per day"
