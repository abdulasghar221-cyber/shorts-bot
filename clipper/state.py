"""JSON state: clips already seen, uploads, and which lane every video belongs to."""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "state" / "state.json"
WEIGHTS_PATH = ROOT / "state" / "weights.json"
WEEK = 7 * 86400


def load(path: Path = None) -> dict:
    path = path or STATE_PATH
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            data = {}
    data.setdefault("seen", {})
    data.setdefault("uploads", [])
    data.setdefault("videos", [])   # {id, lane, title, ts}
    data.setdefault("fails", {})
    return data


def save(state: dict, path: Path = None) -> None:
    path = path or STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - 30 * 86400
    state["seen"] = {k: v for k, v in state["seen"].items() if v >= cutoff}
    state["uploads"] = [t for t in state["uploads"] if t >= cutoff]
    # keep 120 days of video records so reports can compare weeks
    vcut = time.time() - 120 * 86400
    state["videos"] = [v for v in state["videos"] if v["ts"] >= vcut]
    path.write_text(json.dumps(state, indent=2, sort_keys=True))


def uploads_last_24h(state: dict) -> int:
    cutoff = time.time() - 86400
    return sum(1 for t in state["uploads"] if t >= cutoff)


def mark_seen(state: dict, key: str) -> None:
    state["seen"][key] = time.time()


def record_upload(state: dict, video_id: str, lane: str, title: str) -> None:
    now = time.time()
    state["uploads"].append(now)
    state["videos"].append({"id": video_id, "lane": lane, "title": title, "ts": now})


def lane_counts_week(state: dict) -> dict:
    cutoff = time.time() - WEEK
    out: dict = {}
    for v in state["videos"]:
        if v["ts"] >= cutoff:
            out[v["lane"]] = out.get(v["lane"], 0) + 1
    return out


def recent_titles(state: dict, lane: str, n: int = 25) -> list:
    return [v["title"] for v in state["videos"] if v["lane"] == lane][-n:]


def load_weights(path: Path = None) -> dict:
    path = path or WEIGHTS_PATH
    if path.exists():
        try:
            return json.loads(path.read_text()).get("weights", {})
        except json.JSONDecodeError:
            return {}
    return {}


def save_weights(weights: dict, path: Path = None) -> None:
    path = path or WEIGHTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"weights": weights, "updated": time.time()}, indent=2))
