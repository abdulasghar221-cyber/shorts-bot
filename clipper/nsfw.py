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
# a Short that is mostly a close up of a chest is out too, clothes on or not. Measured on 29 preview
# Shorts: the 3 cleavage clips had it in 6 to 8 of 8 frames, every other clip in 3 or fewer.
CHEST = ("FEMALE_BREAST_EXPOSED", "FEMALE_BREAST_COVERED")
CHEST_AREA = 0.05   # share of the picture
CHEST_TIME = 0.5    # share of the Short
_det = {}


def _detector():
    if "d" not in _det:
        from nudenet import NudeDetector

        _det["d"] = NudeDetector()
    return _det["d"]


def chest_time(areas: list[float]) -> float:
    """Share of the frames where the chest fills at least CHEST_AREA of the picture."""
    return sum(a >= CHEST_AREA for a in areas) / len(areas) if areas else 0.0


def scan(video: Path, fps: float = 3.0) -> tuple[list[dict], float]:
    """Every blocked detection, [{"t": seconds, "class": ..., "score": ...}], and the chest_time."""
    hits, areas = [], []
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps={fps},scale=720:-2",
                        "-q:v", "3", str(Path(t) / "f%05d.jpg")], check=True)
        det = _detector()
        for i, f in enumerate(sorted(Path(t).glob("f*.jpg"))):
            img = cv2.imread(str(f))
            if img is None:
                continue
            # check the whole frame and both halves: in stacked layouts the game is only part of it
            h, w = img.shape[:2]
            for n, part in enumerate((img, img[: h // 2], img[h // 2:])):
                found = det.detect(part)
                if n == 0:
                    areas.append(max([d["box"][2] * d["box"][3] / (w * h) for d in found
                                      if d["class"] in CHEST], default=0.0))
                for d in found:
                    limit = BLOCK.get(d["class"])
                    if limit is not None and d["score"] >= limit:
                        hits.append({"t": round(i / fps, 2), "class": d["class"], "score": round(d["score"], 2)})
    return hits, chest_time(areas)


def check(video: Path) -> None:
    """Raise SkipClip if the video shows nudity anywhere, or is mostly a close up of a chest."""
    hits, chest = scan(video)
    if hits:
        worst = max(hits, key=lambda h: h["score"])
        raise SkipClip(f"nudity on screen ({len(hits)} hits, e.g. {worst['class']} {worst['score']} "
                       f"at {worst['t']}s)")
    if chest >= CHEST_TIME:
        raise SkipClip(f"close up of a chest for {chest:.0%} of the Short")
