"""python tests/test_still.py : a Minecraft clip that only shows an open book is skipped, a moving game is not. No network."""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import edit, reframe
from clipper.analyze import SkipClip

rng = np.random.default_rng(1)
world = cv2.resize(rng.integers(40, 200, (90, 320, 3), np.uint8), (2560, 720), interpolation=cv2.INTER_NEAREST)
reframe._Faces = lambda: type("F", (), {"detect": lambda self, f: []})()


def clip(still: int):
    """16 frames, the last `still` of them without movement, but with new captions at the bottom every time."""
    out = []
    for i in range(16):
        x = 60 * min(i, 16 - still)
        f = world[:, x:x + 1280].copy()
        cv2.putText(f, f"word {i * 37}", (420, 640), 0, 3, (255, 255, 255), 14)
        out.append(f)
    return out


def check(still: int, game: str = "Minecraft"):
    reframe._sample_frames = lambda src: clip(still)
    vis = reframe.analyze(Path("x.mp4"), game)
    try:
        edit.reject_still({**vis, "static": False})
    except SkipClip as e:
        return str(e)
    return ""


assert "frozen" in check(16), "an open book all the time"
assert "frozen" in check(9), "a menu for more than half of it"
assert check(0) == "" and check(4) == "", "a short look at the inventory is fine"
assert check(16, "Valorant") == "", "only measured for Minecraft"
print("still OK")
