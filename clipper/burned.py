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


# words on a Twitch or YouTube player page. Stream overlays use a few of them too, so one is never enough
PAGE_ONLY = {"twitch", "following", "followers", "browse", "bits", "gift", "save", "subscribe", "autoplay", "views"}
PAGE_ANY = PAGE_ONLY | {"about", "live", "watch", "search", "chat", "share", "clip", "viewers", "subs", "comments"}


def page_words(texts: list[set]) -> set:
    """Words that stay on screen in at least 3 of every 4 frames."""
    need = max(2, round(len(texts) * 0.75))
    return {w for w in PAGE_ANY if sum(w in t for t in texts) >= need}


def is_page(stay: set) -> bool:
    return len(stay & PAGE_ONLY) >= 2 and len(stay) >= 4


def phone_video(frame) -> bool:
    """A tall 9:16 video on a black screen: somebody's TikTok, Reel or Short open in a player."""
    g = cv2.cvtColor(cv2.resize(frame, (320, 180)), cv2.COLOR_BGR2GRAY)
    dark = (g < 18).mean(axis=0)       # per column, the part that is black
    empty = dark > 0.45                # the sides: black, maybe with a webcam or chat on top
    x = 0
    while x < 320:
        if empty[x]:
            x += 1
            continue
        end = x
        while end < 320 and not empty[end]:
            end += 1
        # 9:16 at full height is 101 of these 320 columns
        if 88 <= end - x <= 114 and dark[x + 2:end - 2].mean() < 0.12:
            left, right = dark[max(0, x - 12):max(0, x - 2)], dark[end + 2:end + 12]
            sides = [s.mean() > 0.55 for s in (left, right) if len(s) >= 5]
            if sides and all(sides) and empty.mean() > 0.4:
                return True
        x = end
    return False


def watching_phone_video(src: Path, n: int = 5) -> bool:
    cap = cv2.VideoCapture(str(src))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    hits = 0
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + 0.5) / n))
        ok, f = cap.read()
        hits += bool(ok and phone_video(f))
    cap.release()
    return hits >= 3


def watching_page(src: Path, n: int = 4) -> set | None:
    """The page words when the streamer has somebody else's stream or video open, else None.
    Checked on 60 clips (23 Dec 2026): found all 3 bad ones and none of the good ones."""
    if not shutil.which("tesseract"):
        return None
    try:
        import pytesseract
    except ImportError:
        return None
    cap = cv2.VideoCapture(str(src))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    texts = []
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + 0.6) / n))
        ok, f = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        found = set()
        for im in (g, cv2.bitwise_not(g)):  # dark text and light text
            im = cv2.resize(im, None, fx=1.5, fy=1.5)
            found |= {w.lower().strip(".,:;|()") for w in pytesseract.image_to_string(im, config="--psm 11").split()}
        texts.append(found)
    cap.release()
    stay = page_words(texts) if len(texts) >= 3 else set()
    return stay if is_page(stay) else None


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
