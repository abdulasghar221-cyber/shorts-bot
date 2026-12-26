"""Decide which lane gets the next upload.

Week 1: equal share per lane (try everything).
Later: weights.json (written by report.py) shifts volume toward the winner,
while every lane keeps an exploration floor.
"""
import datetime as dt

from . import state as st


def _active(lane: dict) -> bool:
    """Lanes can start on a date (active_from: 2026-11-19), e.g. a game launch."""
    start = lane.get("active_from")
    if not start:
        return True
    if isinstance(start, str):
        start = dt.date.fromisoformat(start)
    return dt.datetime.now(dt.timezone.utc).date() >= start


def enabled_lanes(cfg: dict) -> list:
    return [name for name, lane in cfg["lanes"].items() if lane.get("enabled", True) and _active(lane)]


def shares(cfg: dict, weights: dict) -> dict:
    names = enabled_lanes(cfg)
    if not names:
        return {}
    w = {n: 1.0 for n in names}
    if cfg.get("experiment", {}).get("optimize") and any(n in weights for n in names):
        known = [weights[n] for n in names if n in weights]
        w = {n: weights.get(n, sum(known) / len(known)) for n in names}  # a new lane starts at the average
    total = sum(w.values()) or 1.0
    w = {n: x / total for n, x in w.items()}
    # min_share: lanes we decided to focus on. The others split what is left
    focus = {n: max(w[n], cfg["lanes"][n]["min_share"]) for n in names if cfg["lanes"][n].get("min_share")}
    rest = sum(x for n, x in w.items() if n not in focus)
    left = max(0.0, 1.0 - sum(focus.values()))
    return {n: focus.get(n, w[n] / rest * left if rest else 0.0) for n in names}


def pick_order(cfg: dict, state: dict, weights: dict) -> list:
    """Lanes sorted by how far they are below their target share this week."""
    counts = st.lane_counts_week(state)
    total = sum(counts.values())
    target = shares(cfg, weights)
    names = list(target)
    order = {n: i for i, n in enumerate(names)}

    def deficit(n: str) -> float:
        return target[n] * (total + 1) - counts.get(n, 0)

    return sorted(names, key=lambda n: (-deficit(n), order[n]))
