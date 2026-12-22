"""On screen nudity check for every finished Short, before anything is uploaded.

Two rankings got age restricted (18+) because GTA 6 clips showed nude NPCs: the old safety
checks only read what streamers SAID. This looks at the picture itself.

Model: NudeNet 3 (MIT license, 12 MB ONNX model shipped inside the pip package, runs on CPU).
We sample 3 frames per second of the finished video and refuse it if any frame shows exposed
breasts, genitals, buttocks or anus. Strict on purpose: a skipped clip costs nothing, an 18+
label hurts the whole channel.
"""
import subprocess
import tempfile
from pathlib import Path

import cv2

from .analyze import SkipClip

BLOCK = {
    "FEMALE_BREAST_EXPOSED": 0.35,
    "FEMALE_GENITALIA_EXPOSED": 0.30,
    "MALE_GENITALIA_EXPOSED": 0.30,
    "BUTTOCKS_EXPOSED": 0.40,
    "ANUS_EXPOSED": 0.30,
}
# A channel can ask for more certainty (podcast_channel.yaml): studio podcasts set off false alarms at
# 0.4 on hoodies and microphones. 0 keeps the strict limits above, which the streamer channel uses.
MIN_SCORE = 0.0
_det = {}


def _detector():
    if "d" not in _det:
        from nudenet import NudeDetector

        _det["d"] = NudeDetector()
    return _det["d"]


def scan(video: Path, fps: float = 3.0) -> list[dict]:
    """Every blocked detection: [{"t": seconds, "class": ..., "score": ...}]."""
    hits = []
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps={fps},scale=720:-2",
                        "-q:v", "3", str(Path(t) / "f%05d.jpg")], check=True)
        det = _detector()
        for i, f in enumerate(sorted(Path(t).glob("f*.jpg"))):
            img = cv2.imread(str(f))
            if img is None:
                continue
            # check the whole frame and both halves: in stacked layouts the game is only part of it
            h = img.shape[0]
            for part in (img, img[: h // 2], img[h // 2:]):
                for d in det.detect(part):
                    limit = BLOCK.get(d["class"])
                    if limit is not None and d["score"] >= max(limit, MIN_SCORE):
                        hits.append({"t": round(i / fps, 2), "class": d["class"], "score": round(d["score"], 2)})
    return hits


def check(video: Path) -> None:
    """Raise SkipClip if the video shows nudity anywhere."""
    hits = scan(video)
    if hits:
        worst = max(hits, key=lambda h: h["score"])
        raise SkipClip(f"nudity on screen ({len(hits)} hits, e.g. {worst['class']} {worst['score']} "
                       f"at {worst['t']}s)")
