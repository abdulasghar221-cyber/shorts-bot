"""Daily report. Reads view counts, tracks the monthly goal, and updates state/weights.json
so tomorrow's uploads lean toward the lanes and streamers that are getting views."""
import datetime as dt
import os
import sys
from pathlib import Path

import yaml

from clipper import analytics, keys, lanes as lanes_mod, state as st

ROOT = Path(__file__).resolve().parent


def goal_lines(cfg: dict, state: dict, channel_total: int | None, today: dt.date) -> list:
    goal = cfg.get("experiment", {}).get("monthly_view_goal", 100_000)
    snaps = state.setdefault("channel_views", {})
    if channel_total is not None:
        snaps[today.isoformat()] = channel_total
    month = today.strftime("%Y-%m")
    in_month = sorted((d, v) for d, v in snaps.items() if d.startswith(month))
    before = sorted((d, v) for d, v in snaps.items() if d < f"{month}-01")
    if not in_month:
        return [f"Monthly goal: {goal:,} views. No channel numbers yet."]
    start = before[-1][1] if before else in_month[0][1]
    so_far = in_month[-1][1] - start
    days_in = today.day
    days_total = (dt.date(today.year + today.month // 12, today.month % 12 + 1, 1) - dt.timedelta(days=1)).day
    pace = so_far / max(days_in, 1) * days_total
    note = "" if before else " (counting from the first day the bot measured)"
    return [
        f"Monthly goal: {goal:,} views. This month so far: {so_far:,}{note}.",
        f"On pace for about {pace:,.0f} this month ({pace / goal * 100:.0f}% of goal).",
    ]


def build(cfg: dict, state: dict, stats: dict, channel_total=None, now: float = None):
    names = lanes_mod.enabled_lanes(cfg)
    exp = cfg.get("experiment", {})
    table = analytics.lane_table(state["videos"], stats, names, now)
    weights, reason = analytics.compute_weights(table, exp.get("min_videos_per_lane", 5), exp.get("explore_floor", 0.1))
    s_weights = analytics.streamer_weights(state["videos"], stats, now)
    ranked = sorted(names, key=lambda n: -table[n]["avg_views_per_day"])
    today = dt.date.today()
    lines = [f"# Daily report {today.isoformat()}", ""]
    lines += goal_lines(cfg, state, channel_total, today) + [""]
    lines += ["| Lane | Uploaded | Measured (24h+) | Total views | Avg views per day | Next share |",
              "|---|---|---|---|---|---|"]
    for n in ranked:
        t = table[n]
        lines.append(f"| {n} | {t['uploaded']} | {t['measured']} | {t['total_views']} | "
                     f"{t['avg_views_per_day']:.1f} | {weights.get(n, 0) * 100:.0f}% |")
    lines += ["", f"Decision: {reason}.", ""]
    if s_weights:
        lines += ["Streamer pick boost (1.0 = average):",
                  ", ".join(f"{k} {v}" for k, v in sorted(s_weights.items(), key=lambda kv: -kv[1])), ""]
    for n in ranked:
        b = table[n]["best"]
        if b:
            lines.append(f"- Best in {n}: {b['title']} ({stats[b['id']]['views']} views) https://youtube.com/shorts/{b['id']}")
    return "\n".join(lines) + "\n", weights, s_weights


def main() -> int:
    keys.load_env()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    state = st.load()
    ids = [v["id"] for v in state["videos"] if not v["id"].startswith("dry_")]
    if not ids:
        print("No uploads recorded yet. Nothing to report.")
        return 0
    from clipper.upload import youtube_client

    yt = youtube_client()
    stats = analytics.fetch_stats(yt, ids)
    text, weights, s_weights = build(cfg, state, stats, analytics.channel_views(yt))
    out = ROOT / "reports" / f"{dt.date.today().isoformat()}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    # monthly trend check (rolling 30 days, refreshed daily; the file for the month is the summary)
    from clipper import trends

    result = trends.analyze(state["videos"], stats)
    month = dt.date.today().strftime("%Y-%m")
    trend_text = trends.report(result, month)
    (ROOT / "reports" / f"trends-{month}.md").write_text(trend_text, encoding="utf-8")
    text += "\n" + trend_text
    st.save_weights(weights, streamers=s_weights, trends=trends.weights_from(result))
    st.save(state)  # keeps the channel view snapshots for the monthly goal
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        Path(summary).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
