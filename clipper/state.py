"""JSON state: clips already seen, uploads, and which lane every video belongs to."""
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# a second channel keeps its own memory in its own folder
STATE_DIR = ROOT / os.environ.get("SHORTS_STATE_DIR", "state")
STATE_PATH = STATE_DIR / "state.json"
WEIGHTS_PATH = STATE_DIR / "weights.json"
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
    data.setdefault("channel_views", {})  # date -> channel total views, for the monthly goal
    data.setdefault("ai_runs", [])  # {lane, ts}: every paid AI generation attempt, posted or not
    return data


def save(state: dict, path: Path = None) -> None:
    path = path or STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - 30 * 86400
    state["seen"] = {k: v for k, v in state["seen"].items() if v >= cutoff or k.startswith("camp_")}  # campaign clips: never twice
    state["uploads"] = [t for t in state["uploads"] if t >= cutoff]
    # keep 120 days of video records so reports can compare weeks
    vcut = time.time() - 120 * 86400
    state["videos"] = [v for v in state["videos"] if v["ts"] >= vcut]
    state["ai_runs"] = [r for r in state.get("ai_runs", []) if r["ts"] >= cutoff]
    state["series"] = [x for x in state.get("series", []) if x["parts"][-1]["ts"] >= cutoff]
    path.write_text(json.dumps(state, indent=2, sort_keys=True))


def uploads_last_24h(state: dict) -> int:
    cutoff = time.time() - 86400
    return sum(1 for t in state["uploads"] if t >= cutoff)


def mark_seen(state: dict, key: str) -> None:
    state["seen"][key] = time.time()


def record_upload(state: dict, video_id: str, lane: str, title: str, streamer: str = "",
                  features: dict = None) -> None:
    now = time.time()
    state["uploads"].append(now)
    v = {"id": video_id, "lane": lane, "title": title, "ts": now}
    if streamer:
        v["streamer"] = streamer
    # what kind of video it was, so the monthly trend check can compare kinds (see clipper/trends.py)
    v.update({k: x for k, x in (features or {}).items() if x not in (None, "")})
    state["videos"].append(v)


def load_trend_weights(path: Path = None) -> dict:
    path = path or WEIGHTS_PATH
    try:
        return json.loads(path.read_text()).get("trends", {})
    except (OSError, json.JSONDecodeError):
        return {}


def recent_streamers(state: dict, hours: float = 24) -> set:
    cutoff = time.time() - hours * 3600
    return {v.get("streamer", "") for v in state["videos"] if v["ts"] >= cutoff and v.get("streamer")}


def record_ai_run(state: dict, lane: str) -> None:
    state.setdefault("ai_runs", []).append({"lane": lane, "ts": time.time()})


def ai_runs_last_24h(state: dict, lane: str) -> int:
    cutoff = time.time() - 86400
    return sum(1 for r in state.get("ai_runs", []) if r["lane"] == lane and r["ts"] >= cutoff)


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


def save_weights(weights: dict, path: Path = None, streamers: dict = None, trends: dict = None) -> None:
    path = path or WEIGHTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text())
        except json.JSONDecodeError:
            old = {}
    data = {"weights": weights, "streamers": streamers or {}, "trends": trends if trends is not None else old.get("trends", {}),
            "updated": time.time()}
    path.write_text(json.dumps(data, indent=2))


def load_streamer_weights(path: Path = None) -> dict:
    path = path or WEIGHTS_PATH
    try:
        return json.loads(path.read_text()).get("streamers", {})
    except (OSError, json.JSONDecodeError):
        return {}
