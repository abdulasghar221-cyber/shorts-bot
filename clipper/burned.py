"""Detect captions the streamer already burned into the stream, so we never double caption.

Method: grab frames while someone is talking, OCR them with Tesseract, and check whether
the words on screen match the words being said at that moment. Game UI text almost never
matches speech, real captions do. Needs the tesseract binary (apt: tesseract-ocr); if it is
missing, detection is skipped and we caption as usual.
"""
import re
import shutil
from pathlib import Path

import cv2


def _norm(t: str) -> str:
    return re.sub(r"[^a-z']", "", t.lower())


def _frame_at(cap, t: float):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = cap.read()
    return f if ok else None


def detect(src: Path, words: list[dict], max_samples: int = 8) -> dict | None:
    """Returns {"box": (x0, y0, x1, y1), "hits": n} in source pixels, or None."""
    if not words or not shutil.which("tesseract"):
        return None
    try:
        import pytesseract
    except ImportError:
        return None
    # sample moments in the middle of speech, spread over the clip
    picks = words[1:-1] if len(words) > 4 else words
    step = max(1, len(picks) // max_samples)
    times = [w["s"] + 0.25 * (w["e"] - w["s"]) for w in picks[::step]][:max_samples]

    cap = cv2.VideoCapture(str(src))
    hits, boxes = 0, []
    try:
        for t in times:
            f = _frame_at(cap, t)
            if f is None:
                continue
            H, W = f.shape[:2]
            scale = 1280 / W if W > 1280 else 1.0
            img = cv2.resize(f, None, fx=scale, fy=scale) if scale != 1.0 else f
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            # captions are bright text with a dark outline: keep bright, invert to black on white
            _, mask = cv2.threshold(gray, 185, 255, cv2.THRESH_BINARY)
            mask = cv2.bitwise_not(mask)
            data = pytesseract.image_to_data(mask, config="--psm 11", output_type=pytesseract.Output.DICT)
            spoken = {_norm(w["t"]) for w in words if abs(w["s"] - t) < 2.5}
            spoken = {x for x in spoken if len(x) >= 3}
            matched = []
            for i, txt in enumerate(data["text"]):
                n = _norm(txt)
                try:
                    conf = float(data["conf"][i])
                except ValueError:
                    conf = -1
                if len(n) >= 3 and conf > 45 and n in spoken:
                    x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
                    matched.append((x / scale, y / scale, (x + w) / scale, (y + h) / scale))
            if len(matched) >= 2:
                hits += 1
                boxes += matched
    finally:
        cap.release()
    if hits >= 2 and boxes:
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        y1 = max(b[3] for b in boxes)
        # caption lines are centered: make the box symmetric around its own middle
        return {"box": (int(x0), int(y0), int(x1), int(y1)), "hits": hits, "samples": len(times)}
    return None
