"""On screen nudity check for every finished Short, before anything is uploaded.

Two rankings got age restricted (18+) because GTA 6 clips showed nude NPCs: the old safety
checks only read what streamers SAID. This looks at the picture itself.

Model: NudeNet 3 (MIT license, 12 MB ONNX model shipped inside the pip package, runs on CPU).
We sample 3 frames per second of the finished video and refuse it if any frame shows exposed
breasts, genitals, buttocks or anus. Strict on purpose: a skipped clip costs nothing, an 18+
label hurts the whole channel.
"""
import re
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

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
_passed = set()  # finished files that were checked: the last gate in main.py does not pay for a second look


def _detector():
    if "d" not in _det:
        from nudenet import NudeDetector

        _det["d"] = NudeDetector()
    return _det["d"]


def chest_time(areas: list[float]) -> float:
    """Share of the frames where the chest fills at least CHEST_AREA of the picture."""
    return sum(a >= CHEST_AREA for a in areas) / len(areas) if areas else 0.0


def says_no(answer: str) -> bool:
    """A clear NO that does not go on to describe nudity anyway ("no the view includes bare breasts")."""
    m = re.match(r"\W*NO\W*([.,:;*\n]|\s[-\u2013\u2014]\s|$)", answer, re.I)
    if not m:
        return False
    rest = answer[m.end():]
    for part in re.split(r"[.!?;\n]|\bbut\b|\bhowever\b|\balthough\b", rest, flags=re.I):
        if re.search(r"breast|buttock|genital|naked|nude|lingerie|underwear|bikini|cleavage|nipple", part, re.I) \
                and not re.search(r"\b(no|not|without|none|nor|never|neither)\b|n't\b", part, re.I):
            return False
    return True


def false_alarm(video: Path, hits: list[dict]) -> bool:
    """The small model often sees nudity in a cat, a monster or a hoodie. When it is only a few weak hits,
    a second model looks at exactly those frames. Anything but a clear NO keeps the Short blocked."""
    times = sorted({h["t"] for h in hits})
    if len(times) > 3 or max(h["score"] for h in hits) > 0.7:
        return False
    try:
        from . import llm

        pics = []
        for t in times:
            jpg = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", "-vf",
                                  "scale=720:-2", "-f", "mjpeg", "-q:v", "3", "-"], capture_output=True, check=True).stdout
            pics.append(cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR))
        ok, buf = cv2.imencode(".jpg", np.hstack(pics))
        said = llm.see("Safety check for a family friendly channel. Does any of these frames show a naked or nearly "
                       "naked person or character, real or drawn or in a game: bare breasts, genitals or buttocks, "
                       "underwear, lingerie, a bikini, or a close up of a cleavage? Look at the whole picture. "
                       "Answer YES or NO first, then one short sentence.", buf.tobytes(), room=200)
        print(f"nudity second look: {' '.join(said.split())[:200]}")
        return says_no(said)
    except Exception as e:
        print(f"nudity second look not possible, blocked: {str(e)[:160]}")
        return False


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
    st = Path(video).stat()
    file = (str(Path(video).resolve()), st.st_size, st.st_mtime_ns)
    if file in _passed:  # exactly this file, not changed since
        return
    hits, chest = scan(video)
    if hits and not false_alarm(video, hits):
        worst = max(hits, key=lambda h: h["score"])
        raise SkipClip(f"nudity on screen ({len(hits)} hits, e.g. {worst['class']} {worst['score']} "
                       f"at {worst['t']}s)")
    if chest >= CHEST_TIME:
        raise SkipClip(f"close up of a chest for {chest:.0%} of the Short")
    _passed.add(file)
