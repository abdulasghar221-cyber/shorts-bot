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


def detect(src: Path, words: list[dict], max_samples: int = 12) -> dict | None:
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
    # live caption tools lag the voice by about a second, so look a little after each word
    times = [w["s"] + 0.8 for w in picks[::step]][:max_samples]

    cap = cv2.VideoCapture(str(src))
    hits, boxes, lines = 0, [], []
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
            spoken = {_norm(w["t"]) for w in words if t - 4.0 <= w["s"] <= t + 0.5}
            spoken = {x for x in spoken if len(x) >= 3}
            matched, matched_words = [], []
            for i, txt in enumerate(data["text"]):
                n = _norm(txt)
                try:
                    conf = float(data["conf"][i])
                except ValueError:
                    conf = -1
                if len(n) >= 3 and conf > 45 and n in spoken:
                    x, y, bw, bh = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
                    matched.append((x / scale, y / scale, (x + bw) / scale, (y + bh) / scale))
                    matched_words.append(n)
            # live captions show only 1 to 3 words: one solid word (4+ letters) or two short ones
            if len(matched) >= 2 or any(len(m) >= 4 for m in matched_words):
                hits += 1
                boxes += matched
                lines.append(sorted((b[1] + b[3]) / 2 for b in matched)[len(matched) // 2])
    finally:
        cap.release()
    # several separate moments must agree, so a sign that happens to say a spoken word is not enough
    # two are enough when both sit on the same line, captions never move up and down
    same_line = hits == 2 and abs(lines[0] - lines[1]) < 25
    if (hits >= max(3, len(times) // 4) or same_line) and boxes:
        import numpy as np

        # keep the boxes near the typical caption line, so one stray hit (a sign, chat) is ignored
        ys = np.array([(b[1] + b[3]) / 2 for b in boxes])
        line = float(np.median(ys))
        tall = float(np.median([b[3] - b[1] for b in boxes]))
        core = [b for b, y in zip(boxes, ys) if abs(y - line) <= 2.5 * tall] or boxes
        x0 = float(np.percentile([b[0] for b in core], 5))
        x1 = float(np.percentile([b[2] for b in core], 95))
        y0 = min(b[1] for b in core)
        y1 = max(b[3] for b in core)
        return {"box": (int(x0), int(y0), int(x1), int(y1)), "hits": hits, "samples": len(times)}
    return None
