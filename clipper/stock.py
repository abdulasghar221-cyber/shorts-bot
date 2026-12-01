"""Free real video for the AI story lanes. Pixabay (PIXABAY_API_KEY) first, then Pexels (PEXELS_API_KEY).

Pixabay (pixabay.com/api/docs, checked 19 Nov 2026): GET https://pixabay.com/api/videos/?key=..&q=..
  hits[].videos.large|medium|small|tiny {url, width, height, size}; large is usually 4K, empty if missing.
  Free, Content License allows commercial use; 100 requests a minute; we credit the source.

Pexels license: free to use, including commercially, no attribution required (we credit anyway).
API: GET https://api.pexels.com/videos/search  header Authorization: <key>
     params query, orientation=portrait, size, per_page. Each video has video_files with
     link, width, height. Free limit 200 requests an hour, 20,000 a month.
"""
import os
import random
import re
from pathlib import Path

import requests

API = "https://api.pexels.com/videos/search"


PIXABAY = "https://pixabay.com/api/videos/"


def available() -> bool:
    return bool(os.environ.get("PIXABAY_API_KEY") or os.environ.get("PEXELS_API_KEY"))


def provider() -> str:
    return "Pixabay" if os.environ.get("PIXABAY_API_KEY") else "Pexels"


def _download(url: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(out, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)


# a story about thin ice once got a bikini clip for "shallow water": never pick body focused footage
BLOCK_TAGS = {"bikini", "swimsuit", "swimwear", "lingerie", "underwear", "sexy", "sensual", "topless", "nude",
              "naked", "erotic", "bra", "bathing", "model", "fashion", "bodybuilder", "fitness", "yoga", "massage"}


def _blocked(tags: str) -> bool:
    return bool(BLOCK_TAGS & set(re.split(r"[,\s]+", tags.lower())))


def _pixabay(q: str, out: Path, used: set, min_seconds: float) -> bool:
    r = requests.get(PIXABAY, timeout=30, params={"key": os.environ["PIXABAY_API_KEY"], "q": q[:100],
                     "video_type": "film", "safesearch": "true", "min_height": 1080, "per_page": 20})
    if r.status_code >= 400:
        raise RuntimeError(f"Pixabay {r.status_code} {r.text[:150]}")
    hits = [h for h in r.json().get("hits", []) if h["id"] not in used and h.get("duration", 0) >= min(min_seconds, 6)
            and not _blocked(h.get("tags", ""))]
    # most relevant first: clips whose own tags contain the most of our words (Pixabay's order alone
    # put a sailboat in an ice story)
    words = {w for w in q.lower().split() if len(w) > 2}
    hits.sort(key=lambda h: -len(words & set(re.split(r"[,\s]+", h.get("tags", "").lower()))))
    top = hits[:5]
    random.shuffle(top)
    for h in top + hits[5:]:
        v = h.get("videos", {})
        # 4K lets a 9:16 crop stay sharp; fall back to 1080p
        for name in ("large", "medium"):
            f = v.get(name) or {}
            if f.get("url") and f.get("height", 0) >= 1080 and f.get("size", 0) < 150_000_000:
                _download(f["url"], out)
                used.add(h["id"])
                print(f"stock: '{q}' -> pixabay {h['id']} {f['width']}x{f['height']} {h.get('duration')}s")
                return True
    return False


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
        if os.environ.get("PIXABAY_API_KEY"):
            if _pixabay(q, out, used, min_seconds):
                return out
            continue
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
