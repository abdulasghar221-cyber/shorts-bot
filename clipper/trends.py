"""Monthly trend check: which KINDS of Shorts get views, and post more of those.

Every upload is tagged with what kind of video it was (features below). Once a month (and
whenever the report runs, using the last 30 days) the views per day of every kind are
compared, with shrinkage toward the channel average so one viral Short does not decide
everything. Results:
  * written to reports/trends-YYYY-MM.md in plain words (what wins, what loses)
  * stored in state/weights.json under "trends", which the bot uses when picking clips:
      game          boost clips from games that do well (e.g. GTA 6 vs Minecraft)
      length        target Short length bucket that holds attention best
  * lanes and streamers are already shifted daily by analytics.py
"""
import time

from . import analytics

FEATURES = ["lane", "streamer", "game", "length", "layout", "title_style", "hour", "captions", "voice"]


def _length_bucket(sec) -> str:
    if not sec:
        return ""
    sec = float(sec)
    return "15 to 25s" if sec < 25 else "25 to 35s" if sec < 35 else "35s+"


def _title_style(title: str, lane: str) -> str:
    if lane == "ranking":
        return "ranking"
    if lane in ("ai_story", "cartoon"):
        return "ai story"
    if lane == "choice":
        return "you decide"
    if lane == "toon":
        return "animated story"
    if ':' in title and '"' in title:
        return "quote"
    return "statement"


def features(lane: str, clip: dict | None, info: dict, meta: dict) -> dict:
    hour = time.gmtime().tm_hour
    return {
        "game": (clip or {}).get("game_name", ""),
        "length": _length_bucket(info.get("duration")),
        "layout": info.get("layout", ""),
        "title_style": _title_style(meta.get("short_title", ""), lane),
        "hour": f"{hour // 4 * 4:02d} to {hour // 4 * 4 + 4:02d} UTC",
        "voice": info.get("voice", ""),
        "captions": "ours" if info.get("captioned") else "streamer's" if info.get("burned_captions") else "none",
    }


def analyze(videos: list, stats: dict, days: int = 30, now: float = None) -> dict:
    """{feature: {value: {"n", "avg", "score", "vs_avg"}}} over the last `days`."""
    now = now or time.time()
    recent = [v for v in videos if now - v["ts"] <= days * 86400 and v["id"] in stats]
    out = {}
    for f in FEATURES:
        table = analytics.group_table(recent, stats, f, now)
        table = {k: t for k, t in table.items() if t["measured"]}
        if len(table) < 2:
            continue
        scores = analytics.shrunk_scores(table)
        avg = sum(scores.values()) / len(scores) or 1.0
        out[f] = {k: {"n": table[k]["measured"], "avg": round(table[k]["avg_views_per_day"], 1),
                      "vs_avg": round(scores[k] / avg, 2)} for k in table}
    return out


def weights_from(result: dict) -> dict:
    """What the bot acts on. Clamped so no single month swings things too far."""
    w = {}
    if "game" in result:
        w["game"] = {k: max(0.5, min(v["vs_avg"], 2.0)) for k, v in result["game"].items()}
    if "length" in result:
        best = max(result["length"].items(), key=lambda kv: kv[1]["vs_avg"])
        if best[1]["n"] >= 3:
            w["length"] = best[0]
    return w


def report(result: dict, month: str) -> str:
    names = {"lane": "Lane", "streamer": "Streamer", "game": "Game", "length": "Length", "layout": "Layout",
             "title_style": "Title style", "hour": "Posting time", "captions": "Captions",
             "voice": "AI voice"}
    lines = [f"# Trend check {month}", "",
             "Views per day by kind of Short over the last 30 days. 1.0 = channel average.", ""]
    if not result:
        return "\n".join(lines + ["Not enough measured Shorts yet (each kind needs Shorts older than 24 h).", ""])
    for f, rows in result.items():
        ranked = sorted(rows.items(), key=lambda kv: -kv[1]["vs_avg"])
        lines += [f"## {names.get(f, f)}", "", "| Kind | Shorts | Views per day | vs average |", "|---|---|---|---|"]
        lines += [f"| {k} | {r['n']} | {r['avg']} | {r['vs_avg']}x |" for k, r in ranked]
        best, worst = ranked[0], ranked[-1]
        lines += ["", f"Winner: **{best[0]}** ({best[1]['vs_avg']}x). Weakest: {worst[0]} ({worst[1]['vs_avg']}x).", ""]
    return "\n".join(lines)
