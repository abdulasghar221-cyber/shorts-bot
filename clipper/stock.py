"""Free real video for the AI story lanes: Pexels stock footage (free key, pexels.com/api).

Pexels license: free to use, including commercially, no attribution required (we credit anyway).
API: GET https://api.pexels.com/videos/search  header Authorization: <key>
     params query, orientation=portrait, size, per_page. Each video has video_files with
     link, width, height. Free limit 200 requests an hour, 20,000 a month.
"""
import os
import random
from pathlib import Path

import requests

API = "https://api.pexels.com/videos/search"


def available() -> bool:
    return bool(os.environ.get("PEXELS_API_KEY"))


def _search(query: str, orientation: str) -> list:
    r = requests.get(API, headers={"Authorization": os.environ["PEXELS_API_KEY"]}, timeout=30,
                     params={"query": query, "orientation": orientation, "per_page": 15})
    if r.status_code >= 400:
        raise RuntimeError(f"Pexels {r.status_code} {r.text[:150]}")
    return r.json().get("videos", [])


def _best_file(video: dict, portrait: bool) -> dict | None:
    files = [f for f in video.get("video_files", []) if f.get("link") and f.get("height") and f.get("width")]
    if portrait:
        files = [f for f in files if f["height"] > f["width"]]
    good = [f for f in files if min(f["width"], f["height"]) >= 1080]
    pool = good or [f for f in files if min(f["width"], f["height"]) >= 720]
    if not pool:
        return None
    # smallest file that is still at least 1080 wide: sharp but quick to download
    return min(pool, key=lambda f: f["width"] * f["height"])


def find(query: str, out: Path, used: set, min_seconds: float) -> Path:
    """Download one sharp clip for this scene. Tries the full query, then shorter versions,
    portrait first. Raises if nothing usable: the story is dropped, never posted with junk."""
    words = query.split()
    tries = [" ".join(words[:n]) for n in (len(words), 2, 1) if n <= len(words)]
    for q in dict.fromkeys(tries):
        for orientation in ("portrait", "landscape"):
            videos = [v for v in _search(q, orientation)
                      if v["id"] not in used and v.get("duration", 0) >= min(min_seconds, 6)]
            top = videos[:5]  # most relevant first, a little variety among them
            random.shuffle(top)
            videos = top + videos[5:]
            for v in videos:
                f = _best_file(v, orientation == "portrait")
                if not f:
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                with requests.get(f["link"], stream=True, timeout=120) as r:
                    r.raise_for_status()
                    with open(out, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            fh.write(chunk)
                used.add(v["id"])
                print(f"stock: '{q}' -> pexels {v['id']} {f['width']}x{f['height']} {v.get('duration')}s")
                return out
    raise RuntimeError(f"no stock footage for '{query}'")
