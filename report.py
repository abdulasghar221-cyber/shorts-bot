"""Weekly report. Reads view counts, ranks lanes, updates state/weights.json."""
import datetime as dt
import os
import sys
import time
from pathlib import Path

import yaml

from clipper import analytics, keys, lanes as lanes_mod, state as st

ROOT = Path(__file__).resolve().parent


def build(cfg: dict, state: dict, stats: dict, now: float = None):
    names = lanes_mod.enabled_lanes(cfg)
    exp = cfg.get("experiment", {})
    table = analytics.lane_table(state["videos"], stats, names, now)
    weights, reason = analytics.compute_weights(
        table, exp.get("min_videos_per_lane", 5), exp.get("explore_floor", 0.15)
    )
    ranked = sorted(names, key=lambda n: -table[n]["avg_views_per_day"])
    today = dt.date.today()
    lines = [f"# Weekly report {today.isoformat()}", ""]
    lines += ["| Lane | Uploaded | Measured (24h+) | Total views | Avg views per day | Next share |", "|---|---|---|---|---|---|"]
    for n in ranked:
        t = table[n]
        lines.append(
            f"| {n} | {t['uploaded']} | {t['measured']} | {t['total_views']} | "
            f"{t['avg_views_per_day']:.1f} | {weights.get(n, 0) * 100:.0f}% |"
        )
    lines += ["", f"Decision: {reason}.", ""]
    if table[ranked[0]]["measured"] and table[ranked[0]]["avg_views_per_day"] > 0:
        lines.append(f"Current leader: **{ranked[0]}**.")
    for n in ranked:
        b = table[n]["best"]
        if b:
            lines.append(f"- Best in {n}: {b['title']} ({stats[b['id']]['views']} views) https://youtube.com/shorts/{b['id']}")
    return "\n".join(lines) + "\n", weights


def main() -> int:
    keys.load_env()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    state = st.load()
    ids = [v["id"] for v in state["videos"]]
    if not ids:
        print("No uploads recorded yet. Nothing to report.")
        return 0
    from clipper.upload import youtube_client

    stats = analytics.fetch_stats(youtube_client(), ids)
    text, weights = build(cfg, state, stats)
    year, week, _ = dt.date.today().isocalendar()
    out = ROOT / "reports" / f"{year}-W{week:02d}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text)
    st.save_weights(weights)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        Path(summary).write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
