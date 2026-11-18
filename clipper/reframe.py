"""Find the streamer's face so the Short can be framed like real clip channels do it.

Modes:
  stack:  small facecam in a corner -> facecam on top, gameplay below (most common clip format)
  face:   big face (IRL / just chatting) -> full height 9:16 crop that follows the face
  center: no face found -> full height 9:16 crop of the middle of the frame (no blurred bars)
"""
import statistics as stats
from pathlib import Path

import cv2


def _sample_frames(src: Path, n: int = 12):
    cap = cv2.VideoCapture(str(src))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    frames = []
    if total <= 0:
        ok, f = cap.read()
        while ok and len(frames) < n:
            frames.append(f)
            for _ in range(30):
                ok, f = cap.read()
    else:
        for i in range(n):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + 0.5) / n))
            ok, f = cap.read()
            if ok:
                frames.append(f)
    cap.release()
    return frames


def analyze(src: Path) -> dict:
    frames = _sample_frames(src)
    if not frames:
        return {"mode": "center"}
    H, W = frames[0].shape[:2]
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if det.empty():
        print("Face model missing, using center crop")
        return {"W": W, "H": H, "mode": "center"}
    boxes = []
    for f in frames:
        gray = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        faces = det.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(int(W * 0.03), int(W * 0.03)))
        if len(faces):
            boxes.append(max(faces, key=lambda b: b[2] * b[3]))
    base = {"W": W, "H": H}
    if len(boxes) < max(3, len(frames) * 0.4):
        return {**base, "mode": "center"}
    cx = [b[0] + b[2] / 2 for b in boxes]
    cy = [b[1] + b[3] / 2 for b in boxes]
    fw = stats.median(b[2] for b in boxes)
    mx, my = stats.median(cx), stats.median(cy)
    # keep only detections near the median (drops random game faces)
    near = [i for i in range(len(boxes)) if abs(cx[i] - mx) < W * 0.08 and abs(cy[i] - my) < H * 0.12]
    if len(near) < max(3, len(frames) * 0.35):
        return {**base, "mode": "center"}
    mx = stats.median(cx[i] for i in near)
    my = stats.median(cy[i] for i in near)
    if fw > W * 0.11:
        return {**base, "mode": "face", "face_x": mx}
    return {**base, "mode": "stack", "face_x": mx, "face_y": my, "face_w": fw}


def even(x: float) -> int:
    return max(2, int(x) // 2 * 2)


def filter_graph(a: dict, out_w: int = 1080, out_h: int = 1920, top_h: int = 700) -> tuple[str, float]:
    """Returns (ffmpeg filter for [0:v] -> [v0], caption_y as a fraction of height)."""
    mode = a.get("mode", "center")
    W, H = a.get("W", 1920), a.get("H", 1080)
    if mode == "stack":
        bot_h = out_h - top_h
        top_ar = out_w / top_h
        cw = min(max(a["face_w"] * 4.2, W * 0.16), W * 0.5)
        ch = cw / top_ar
        if ch > H * 0.6:
            ch = H * 0.6
            cw = ch * top_ar
        cx = min(max(a["face_x"] - cw / 2, 0), W - cw)
        cy = min(max(a["face_y"] + a["face_w"] * 0.25 - ch / 2, 0), H - ch)
        gw = H * out_w / bot_h
        gx = (W - gw) / 2
        g = (
            f"[0:v]split=2[c][g];"
            f"[c]crop={even(cw)}:{even(ch)}:{even(cx)}:{even(cy)},scale={out_w}:{top_h},setsar=1[top];"
            f"[g]crop={even(gw)}:{even(H)}:{even(gx)}:0,scale={out_w}:{bot_h},setsar=1[bot];"
            f"[top][bot]vstack=inputs=2[v0]"
        )
        return g, top_h / out_h
    cw = H * out_w / out_h
    center = a.get("face_x", W / 2)
    cx = min(max(center - cw / 2, 0), W - cw)
    g = f"[0:v]crop={even(cw)}:{even(H)}:{even(cx)}:0,scale={out_w}:{out_h},setsar=1[v0]"
    return g, 0.68
