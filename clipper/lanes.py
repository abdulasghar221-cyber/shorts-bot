"""Decide which lane gets the next upload.

Week 1: equal share per lane (try everything).
Later: weights.json (written by report.py) shifts volume toward the winner,
while every lane keeps an exploration floor.
"""
from . import state as st


def enabled_lanes(cfg: dict) -> list:
    return [name for name, lane in cfg["lanes"].items() if lane.get("enabled", True)]


def shares(cfg: dict, weights: dict) -> dict:
    names = enabled_lanes(cfg)
    if not names:
        return {}
    if cfg.get("experiment", {}).get("optimize") and weights and all(n in weights for n in names):
        total = sum(weights[n] for n in names) or 1.0
        return {n: weights[n] / total for n in names}
    return {n: 1.0 / len(names) for n in names}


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
