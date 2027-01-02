"""Find the streamer and the webcam box, then build the 9:16 layout (style guide section 3).

Modes:
  stack:  webcam overlay on the stream -> exact webcam box on top, gameplay below
  face:   the face is the content (IRL, just chatting) -> full 9:16 crop on the face
  center: no face -> full 9:16 crop of the middle
  wide:   no face but the streamer burned captions wider than a 9:16 crop ->
          wide middle panel over a blurred fill, so their captions stay readable

Faces come from OpenCV YuNet (assets/face_detection_yunet_2023mar.onnx), with the old
Haar cascade as a fallback if the model file is missing.
"""
import statistics as stats
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
YUNET = ROOT / "assets" / "face_detection_yunet_2023mar.onnx"
N_FRAMES = 16


def _sample_frames(src: Path, n: int = N_FRAMES):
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


# ---- faces -----------------------------------------------------------------
class _Faces:
    def __init__(self):
        self.yunet = None
        self.haar = None
        if YUNET.exists() and hasattr(cv2, "FaceDetectorYN"):
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.72, 0.3, 50)
            except cv2.error as e:
                print(f"YuNet failed to load ({e}), using Haar")
        if self.yunet is None:
            self.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def detect(self, frame) -> list[tuple[float, float, float, float, float]]:
        """[(x, y, w, h, score)] in full frame pixels."""
        H, W = frame.shape[:2]
        if self.yunet is not None:
            scale = min(1.0, 1280 / W)
            img = cv2.resize(frame, (int(W * scale), int(H * scale))) if scale < 1 else frame
            self.yunet.setInputSize((img.shape[1], img.shape[0]))
            _, faces = self.yunet.detect(img)
            if faces is None:
                return []
            return [(f[0] / scale, f[1] / scale, f[2] / scale, f[3] / scale, float(f[14])) for f in faces]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        found = self.haar.detectMultiScale(gray, 1.1, 6, minSize=(int(W * 0.03), int(W * 0.03)))
        return [(float(x), float(y), float(w), float(h), 1.0) for x, y, w, h in found]


# ---- webcam box ------------------------------------------------------------
def _cam_box(frames, fx: float, fy: float, fw: float) -> tuple[int, int, int, int] | None:
    """Find the webcam overlay rectangle around the face.

    A webcam border is a straight edge that stays put across the whole clip, with the
    camera on one side and moving gameplay on the other. We score candidate lines by
    (a) how much of the line is a static edge and (b) how much more the outside changes
    over time than the inside. Works on a half size copy for speed.
    """
    s = 0.5
    small = [cv2.cvtColor(cv2.resize(f, None, fx=s, fy=s), cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames]
    h, w = small[0].shape
    stack = np.stack(small)
    motion = cv2.blur(stack.std(axis=0), (5, 5))
    gx = np.median(np.stack([np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)) for g in small]), axis=0)
    gy = np.median(np.stack([np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)) for g in small]), axis=0)
    cx, cy, r = fx * s, fy * s, fw * s

    def scan(axis: str, direction: int) -> float | None:
        # axis "x": vertical lines (left/right borders); "y": horizontal lines (top/bottom)
        # bands stay close to the face so they never run past the cam box into gameplay
        if axis == "x":
            a0, a1 = int(max(0, cy - 0.9 * r)), int(min(h, cy + 0.5 * r))
            start, limit, size = cx + direction * 0.75 * r, cx + direction * 7 * r, w
            edge, mot = gx, motion
        else:
            a0, a1 = int(max(0, cx - 0.9 * r)), int(min(w, cx + 0.9 * r))
            near = 0.9 if direction < 0 else 0.5  # chin is closer to the center than the hair
            start, limit, size = cy + direction * near * r, cy + direction * 6 * r, h
            edge, mot = gy, motion
        best, best_score = None, 0.0
        pos = int(start)
        stop = int(max(0, min(size - 1, limit)))
        while (pos - stop) * direction < 0 and 3 < pos < size - 4:
            if axis == "x":
                line = edge[a0:a1, pos]
                inside = mot[a0:a1, pos - 6 * direction : pos - 1 * direction : direction].mean() if direction > 0 else mot[a0:a1, pos + 1 : pos + 6].mean()
                outside = mot[a0:a1, pos + 2 : pos + 8].mean() if direction > 0 else mot[a0:a1, max(0, pos - 8) : pos - 1].mean()
            else:
                line = edge[pos, a0:a1]
                inside = mot[pos - 6 : pos - 1, a0:a1].mean() if direction > 0 else mot[pos + 1 : pos + 6, a0:a1].mean()
                outside = mot[pos + 2 : pos + 8, a0:a1].mean() if direction > 0 else mot[max(0, pos - 8) : pos - 1, a0:a1].mean()
            cover = float((line > 30).mean())
            contrast = float(np.clip((outside - inside) / 12.0, 0, 1))
            score = cover + contrast
            if score > best_score:
                best, best_score = pos, score
            pos += direction
        if best is not None and best_score >= 1.05:
            return best / s
        # reached the frame edge without a border: the cam sits flush against it
        if (direction < 0 and limit <= 4) or (direction > 0 and limit >= size - 5):
            return 0.0 if direction < 0 else size / s
        return None

    left, right = scan("x", -1), scan("x", 1)
    top, bottom = scan("y", -1), scan("y", 1)
    if None in (left, right, top, bottom):
        return None
    L, R, T, B = int(left) + 3, int(right) - 3, int(top) + 3, int(bottom) - 3
    bw, bh = R - L, B - T
    if bw < 1.8 * fw or bh < 1.6 * fw or bw > 9 * fw or bh > 9 * fw:
        return None
    if not (0.6 <= bw / bh <= 2.6):
        return None
    return L, T, R, B


def _static_score(frames) -> tuple[float, float]:
    """(median frame to frame change, share of nearly black frames)."""
    small = [cv2.cvtColor(cv2.resize(f, (160, 90)), cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames]
    diffs = [float(np.abs(a - b).mean()) for a, b in zip(small, small[1:])]
    dark = sum(1 for g in small if g.mean() < 18) / len(small)
    return (stats.median(diffs) if diffs else 0.0), dark


# categories where one camera is the whole show, so a face at the side is not a webcam over a game
NOT_GAMES = {"", "just chatting", "irl", "special events", "podcasts", "music", "asmr", "food & drink", "art",
             "travel & outdoors", "sports", "talk shows & podcasts", "pools, hot tubs, and beaches",
             "fitness & health", "always on", "politics", "crypto"}


def analyze(src: Path, game: str = "") -> dict:
    frames = _sample_frames(src)
    if not frames:
        return {"mode": "center", "static": True}
    H, W = frames[0].shape[:2]
    base = {"W": W, "H": H}
    change, dark = _static_score(frames)
    base["change"], base["dark"] = round(change, 2), round(dark, 2)

    det = _Faces()
    boxes, all_faces = [], []
    for f in frames:
        faces = [b for b in det.detect(f) if b[2] >= W * 0.025]
        all_faces.append(faces)
        if faces:
            boxes.append(max(faces, key=lambda b: b[2] * b[3] * b[4]))
    face = None
    if len(boxes) >= max(3, len(frames) * 0.35):
        cx = [b[0] + b[2] / 2 for b in boxes]
        cy = [b[1] + b[3] / 2 for b in boxes]
        mx, my = stats.median(cx), stats.median(cy)
        near = [i for i in range(len(boxes)) if abs(cx[i] - mx) < W * 0.08 and abs(cy[i] - my) < H * 0.12]
        if len(near) >= max(3, len(frames) * 0.3):
            face = {
                "x": stats.median(cx[i] for i in near),
                "y": stats.median(cy[i] for i in near),
                "w": stats.median(boxes[i][2] for i in near),
            }

    static = (change < 1.2 and face is None) or dark > 0.6
    base["static"] = static
    if face is None:
        if (game or "").strip().lower() == "minecraft":
            # an open book or menu with somebody talking. Measured on 74 of our Shorts (2 Jan 2027): the 24
            # with the most views stood still at most 18% of the time, the 4 above 40% got 29 views at most
            base["game_static"] = _region_static(frames, None, 0.1, 0.72)
        return {**base, "mode": "center"}
    # a big webcam in the corner of a game (chess, Siege): a plain crop would cut the game off
    corner = (face["w"] <= W * 0.16 and not 0.25 * W < face["x"] < 0.75 * W
              and (game or "").strip().lower() not in NOT_GAMES)
    if face["w"] > W * 0.11 and not corner:
        return {**base, "mode": "face", "face_x": face["x"], "face_y": face["y"], "face_w": face["w"]}
    box = _cam_box(frames, face["x"], face["y"], face["w"])
    huge = box and (box[2] - box[0]) * (box[3] - box[1]) > 0.45 * W * H
    if huge and corner:
        box = None  # a cut out webcam on a plain page has no border: use the area around the face
    elif huge:
        # the "webcam" is the whole stream (IRL): treat as face content
        return {**base, "mode": "face", "face_x": face["x"], "face_y": face["y"], "face_w": face["w"]}
    found = {**base, "face_x": face["x"], "face_y": face["y"], "face_w": face["w"], "cam_box": box}
    why = _one_camera(found, all_faces)
    if why:
        # no webcam overlay at all, the whole screen is one camera: a split would show the same
        # person twice, so show the scene once
        print(f"One camera scene ({why}), no split")
        return {**base, "mode": "face", "face_x": face["x"], "face_y": face["y"], "face_w": face["w"],
                "one_camera": why, "span": _people_span(all_faces, face["w"], W, H)}
    base["game_static"] = _region_static(frames, box)
    return {**base, "mode": "stack", "face_x": face["x"], "face_y": face["y"], "face_w": face["w"], "cam_box": box}


def _one_camera(a: dict, all_faces: list) -> str:
    """Why this is one camera filling the screen and not a webcam over gameplay ("" if it is a webcam).
    Checked on 50 of our Shorts (23 Dec 2026): real webcams sit at the left or right edge, and the
    streamer's face does not show up in the gameplay half."""
    W = a["W"]
    _, _, (gw, _, gx, _) = stack_rects(a, 1080, 1920)
    twice = sum(any(b[2] >= 0.5 * a["face_w"] and b[0] < gx + gw and b[0] + b[2] > gx for b in faces)
                for faces in all_faces) / max(1, len(all_faces))
    middle = 0.25 * W < a["face_x"] < 0.75 * W
    if middle and (not a.get("cam_box") or twice >= 0.3):
        return f"face in the middle, in the lower half too {twice:.0%} of the time"
    if not a.get("cam_box") and twice >= 0.6:
        return f"face in both halves {twice:.0%} of the time"
    return ""


def _people_span(all_faces: list, face_w: float, W: int, H: int) -> tuple | None:
    """Left and right edge that keep everyone in the picture, when a 9:16 crop would cut someone off."""
    big = [b for faces in all_faces for b in faces if b[2] >= 0.6 * face_w]
    if not big:
        return None
    pad = 0.6 * face_w
    lo = max(0.0, float(np.percentile([b[0] for b in big], 10)) - pad)
    hi = min(float(W), float(np.percentile([b[0] + b[2] for b in big], 90)) + pad)
    return (lo, hi) if hi - lo > H * 9 / 16 else None


def _region_static(frames, cam_box, top: float = 0.0, bottom: float = 1.0) -> float:
    """Share of sampled moments where the gameplay part of the screen does not move.
    The webcam always moves, so a frozen title card or menu behind it is easy to miss otherwise.
    top, bottom: leave out the streamer's own captions, they change over a picture that stands still."""
    H, W = frames[0].shape[:2]
    x0, x1 = int(W * 0.3), int(W * 0.7)
    if cam_box and cam_box[0] < x1 and cam_box[2] > x0:
        x0, x1 = (int(cam_box[2]), W) if W - cam_box[2] > cam_box[0] else (0, int(cam_box[0]))
    if x1 - x0 < W * 0.15:
        return 0.0
    small = [cv2.cvtColor(cv2.resize(f[int(H * top):int(H * bottom), x0:x1], (96, 108)), cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames]
    diffs = [float(np.abs(a - b).mean()) for a, b in zip(small, small[1:])]
    return round(sum(d < 1.5 for d in diffs) / max(1, len(diffs)), 2)


# ---- layout ----------------------------------------------------------------
def even(x: float) -> int:
    return max(2, int(round(x)) // 2 * 2)


def _clamp_rect(x, y, w, h, W, H):
    w, h = min(w, W), min(h, H)
    x = min(max(x, 0), W - w)
    y = min(max(y, 0), H - h)
    return even(w), even(h), even(x), even(y)


def _fit_inside(L, T, R, B, ar, fx, fy):
    """Largest rect of aspect ar inside box (L,T,R,B), centered toward the face."""
    bw, bh = R - L, B - T
    if bw / bh > ar:
        w, h = bh * ar, bh
    else:
        w, h = bw, bw / ar
    x = min(max(fx - w / 2, L), R - w)
    y = min(max(fy - h * 0.45, T), B - h)
    return x, y, w, h


def clock(fps: float) -> str:
    """Number frames 0, 1, 2... Panels must share this clock before they are stacked or overlaid:
    when they differ by a hair ffmpeg repeats frames and the picture drifts behind the sound."""
    return f"settb=1/{fps:g},setpts=N"


def zoom_filter(label_in: str, label_out: str, w: int, h: int, fps: float, fx: float, fy: float,
                punches: list[float], start_settle: bool = True) -> str:
    """Punch ins at the given output times (style guide section 5) plus a quick settle at t=0."""
    T = f"(on/{fps:.3f})"
    terms = []
    for p in punches:
        a = p - 0.12
        terms.append(f"clip(({T}-{a:.3f})/0.12,0,1)*clip(({p + 1.45:.3f}-{T})/0.25,0,1)")
    z = "1"
    if terms:
        m = terms[0]
        for t in terms[1:]:
            m = f"max({m},{t})"
        z += f"+0.14*{m}"
    if start_settle:
        z += f"+0.10*clip(1-{T}/0.35,0,1)"
    x = f"max(0,min(iw-iw/zoom,{fx:.4f}*iw-iw/zoom/2))"
    y = f"max(0,min(ih-ih/zoom,{fy:.4f}*ih-ih/zoom/2))"
    return (f"[{label_in}]zoompan=z='{z}':x='{x}':y='{y}':d=1:s={w}x{h}:fps={fps:g},"
            f"{clock(fps)}[{label_out}]")


# Twitch clips are low bitrate (often 1 to 4 Mbps), so blowing up a small webcam region shows
# every compression block. Smooth the blocks first, upscale with lanczos, then sharpen edges.
CLEAN = "hqdn3d=2:1.5:4:3"


def _up(w: int, h: int, sharp: float) -> str:
    return f"scale={w}:{h}:flags=lanczos,unsharp=5:5:{sharp}:5:5:0,setsar=1"


def face_track(src: Path, segs: list[tuple[float, float]], step: float = 0.4) -> list[tuple[float, float]]:
    """Where the speaker is over time, for a crop that follows them (idea from the open source
    clippers). Returns [(output seconds, face center x in source pixels)], or [] when faces are
    found too rarely to trust. One face on camera: center it. Two people side by side who fit in
    the square together: center between them. Otherwise the biggest face, the one the camera is on."""
    cap = cv2.VideoCapture(str(src))
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 0
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 0
    if not W or not H or W <= H:
        cap.release()
        return []
    det = _Faces()
    crop_w = min(W, H)
    raw, out_t = [], 0.0
    for a, b in segs:
        t = a
        while t < b:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, f = cap.read()
            x = None
            if ok:
                faces = sorted((d for d in det.detect(f) if d[2] >= W * 0.03), key=lambda d: -d[2] * d[3])
                if faces:
                    x = faces[0][0] + faces[0][2] / 2
                    if len(faces) > 1 and faces[1][2] * faces[1][3] >= 0.45 * faces[0][2] * faces[0][3]:
                        lo = min(faces[0][0], faces[1][0])
                        hi = max(faces[0][0] + faces[0][2], faces[1][0] + faces[1][2])
                        if hi - lo < crop_w * 0.85:
                            x = (lo + hi) / 2
            raw.append((out_t + (t - a), x))
            t += step
        out_t += b - a
    cap.release()
    found = sum(x is not None for _, x in raw)
    if found < max(4, 0.5 * len(raw)):
        return []
    # fill misses with the last known spot (the first known one at the start)
    first = next(x for _, x in raw if x is not None)
    filled, last = [], first
    for t, x in raw:
        last = x if x is not None else last
        filled.append((t, last))
    # steady camera: ignore small drift, follow real moves smoothly, jump on camera cuts
    dead, cut = W * 0.04, W * 0.16
    pts, cur = [], filled[0][1]
    for i, (t, x) in enumerate(filled):
        nxt = filled[i + 1][1] if i + 1 < len(filled) else x
        if abs(x - cur) > cut and abs(nxt - cur) > cut:  # a new shot, and it holds for 2 samples
            if pts:
                pts.append((max(pts[-1][0] + 0.01, t - 0.04), cur))
            cur = x
        elif abs(x - cur) > dead:
            cur += 0.35 * (x - cur)
        pts.append((t, cur))
    # keep only points where the motion changes, so the ffmpeg expression stays short
    keep = [pts[0]]
    for i in range(1, len(pts) - 1):
        if abs(pts[i][1] - keep[-1][1]) > 6 or abs(pts[i + 1][1] - pts[i][1]) > 6:
            keep.append(pts[i])
    keep.append(pts[-1])
    return [(round(t, 2), round(x, 1)) for t, x in keep[:120]]


def _track_expr(track: list[tuple[float, float]], W: int, crop_w: int) -> str:
    """ffmpeg crop x expression: straight lines between track points, clamped inside the frame."""
    def left(cx: float) -> float:
        return min(max(cx - crop_w / 2, 0), W - crop_w)

    pts = [(t, left(x)) for t, x in track]
    expr = f"{pts[-1][1]:.1f}"
    for (t0, x0), (t1, x1) in reversed(list(zip(pts, pts[1:]))):
        seg = f"{x0:.1f}+({x1 - x0:.1f})*(t-{t0:.2f})/{max(t1 - t0, 0.01):.2f}"
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    expr = f"if(lt(t,{pts[0][0]:.2f}),{pts[0][1]:.1f},{expr})"
    return f"2*trunc(({expr})/2)"


def stack_rects(a: dict, out_w: int, out_h: int) -> tuple:
    """(top panel height, webcam crop, gameplay crop) for the split layout. Crops are (w, h, x, y)."""
    W, H = a.get("W", 1920), a.get("H", 1080)
    k = out_w / 1080
    fx, fy, fw = a["face_x"], a["face_y"], a["face_w"]
    box = a.get("cam_box")
    if box:
        L, T, R, B = box
        cam_ar = (R - L) / (B - T)
        top_h = even(min(max(out_w / cam_ar, 600 * k), 840 * k))
        x, y, w, h = _fit_inside(L, T, R, B, out_w / top_h, fx, fy)
    else:
        # no clean border found: tight crop around the face so little gameplay leaks in
        top_h = even(720 * k)
        w = fw * 3.4
        h = w / (out_w / top_h)
        x, y = fx - w / 2, fy + fw * 0.25 - h / 2
    cam_crop = cw, ch, cx, cy = _clamp_rect(x, y, w, h, W, H)
    bot_h = out_h - top_h
    gw = min(W, H * out_w / bot_h)
    gx = (W - gw) / 2
    cam = box or (cx, cy, cx + cw, cy + ch)
    if cam[0] < gx + gw and cam[2] > gx and (cam[3] - cam[1]) > 0.15 * H:
        # the webcam would show up again in the gameplay panel: slide the crop off it
        right_room, left_room = W - cam[2], cam[0]
        if right_room >= gw:
            gx = max(gx, cam[2])
        elif left_room >= gw:
            gx = min(gx, cam[0] - gw)
        else:
            gx = cam[2] if right_room > left_room else cam[0] - gw
    game_crop = _clamp_rect(gx, 0, gw, H, W, H)
    return top_h, cam_crop, game_crop


def build(a: dict, out_w: int, out_h: int, fps: float, punches: list[float], burned: dict | None) -> dict:
    """Filter graph from [base] (cut, constant fps video) to [v0].
    Returns {"graph", "caption_y" (fraction of height), "mode"}."""
    mode = a.get("mode", "center")
    W, H = a.get("W", 1920), a.get("H", 1080)
    k = out_w / 1080  # layout numbers below were tuned at 1080 wide

    if a.get("force") == "podcast":
        # framed shot above center on a blurred fill: show name and hook above it, captions below.
        # With a face track the frame is square and follows the speaker; without one it is the
        # 4:3 middle of the shot (podcasts cut between cameras and often show two people)
        track = a.get("track") or []
        if track:
            pw = min(W, H)
            top = even(440 * k)
        else:
            pw = min(W, H * 4 / 3)
            top = even(500 * k)
        pw_, ph_, px_, py_ = _clamp_rect((W - pw) / 2, 0, pw, H, W, H)
        panel_h = even(out_w * ph_ / pw_)
        xexpr = _track_expr(track, W, pw_) if track else str(px_)
        screens = a.get("screens") or []
        src, box = "base", ""
        fgout = "w0"
        if screens:
            # the show puts its Perplexity screen bottom right; show that whole box full width, over
            # the small one, only while it is up
            bx, by, bw, bh = (even(v) for v in (W * 1024 / 1920, H * 622 / 1080, W * 860 / 1920, H * 430 / 1080))
            box_h = even(out_w * bh / bw)
            box_y = even(top + panel_h * by / H)
            when = "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in screens)
            src, fgout = "base1", "w1"
            box = (f"[base]split=2[base1][base2];"
                   f"[base2]crop={bw}:{bh}:{bx}:{by},scale={out_w}:{box_h}:flags=lanczos,setsar=1,{clock(fps)}[box];")
            punches = []  # zooming would cut the edges off the answer
        g = (
            box + f"[{src}]crop={pw_}:{ph_}:'{xexpr}':{py_},split=2[f][b];"
            f"[b]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},"
            f"boxblur=28:2,eq=brightness=-0.18,setsar=1,{clock(fps)}[bg];"
            f"[f]{CLEAN},{_up(out_w, panel_h, 0.6)},{clock(fps)}[fg];"
            f"[bg][fg]overlay=0:{top}[{fgout}];"
            + (f"[w1][box]overlay=0:{box_y}:enable='{when}'[w0];" if screens else "")
            + zoom_filter("w0", "v0", out_w, out_h, fps, 0.5, (top + panel_h / 2) / out_h, punches)
        )
        bottom = max(top + panel_h, box_y + box_h) if screens else top + panel_h
        return {"graph": g, "caption_y": (bottom + (120 if screens else 150) * k) / out_h,
                "mode": "podcast_track" if track else "podcast",
                "label_y": 120 * k, "hook_y": (top + 120 * k) / 2 + 20 * k}

    span = a.get("span")
    if mode == "stack" and burned and burned.get("box"):
        _, _, (gw_, _, gx_, _) = stack_rects(a, out_w, out_h)
        if burned["box"][0] < gx_ or burned["box"][2] > gx_ + gw_:
            # the gameplay panel would cut their captions in half: show the whole picture instead
            mode, span = "wide", (0, W)

    if mode == "stack":
        fx, fy = a["face_x"], a["face_y"]
        box = a.get("cam_box")
        top_h, (cw, ch, cx, cy), (gw_, gh_, gx_, gy_) = stack_rects(a, out_w, out_h)
        bot_h = out_h - top_h
        rel_fx = (fx - cx) / cw
        rel_fy = (fy - cy) / ch
        g = (
            f"[base]split=2[c][g];"
            f"[c]crop={cw}:{ch}:{cx}:{cy},{CLEAN},{_up(out_w, top_h, 1.0)}[top0];"
            + zoom_filter("top0", "top", out_w, top_h, fps, rel_fx, rel_fy, punches) + ";"
            f"[g]crop={gw_}:{gh_}:{gx_}:{gy_},{CLEAN},{_up(out_w, bot_h, 0.6)},{clock(fps)}[bot];"
            f"[top][bot]vstack=inputs=2[v0]"
        )
        return {"graph": g, "caption_y": top_h / out_h, "open_y": top_h / out_h + 0.12,
                "mode": "stack" if box else "stack_tight"}

    if mode == "face" and not span and burned and burned.get("box"):
        crop_w = H * out_w / out_h
        c0 = min(max(a["face_x"] - crop_w / 2, 0), W - crop_w)
        if burned["box"][0] < c0 or burned["box"][2] > c0 + crop_w:
            # the face crop would cut their captions in half: go wide enough for both
            span = (max(0, a["face_x"] - a["face_w"]), min(W, a["face_x"] + a["face_w"]))
    if (mode == "center" and burned and burned.get("box")) or span:
        bx0, bx1 = span or (burned["box"][0], burned["box"][2])
        if span and burned and burned.get("box"):
            bx0, bx1 = min(bx0, burned["box"][0]), max(bx1, burned["box"][2])
        pad = W * 0.03
        crop_w = H * out_w / out_h
        c0 = (W - crop_w) / 2
        if bx0 - pad < c0 or bx1 + pad > c0 + crop_w:
            # their captions would be cut by a 9:16 crop: show a wider panel that holds them
            need = (bx1 - bx0) + 2 * pad
            panel_w = min(W, max(need, H * 0.9))  # as tall as possible while their captions fit
            mid = (bx0 + bx1) / 2 if need > H * 0.9 else min(max(W / 2, bx1 + pad - panel_w / 2), bx0 - pad + panel_w / 2)
            pw, ph, px, py = _clamp_rect(mid - panel_w / 2, 0, panel_w, H, W, H)
            ph_out = even(out_w * ph / pw)
            g = (
                f"[base]crop={pw}:{ph}:{px}:{py},split=2[f][b];"
                f"[b]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},"
                f"boxblur=24:2,eq=brightness=-0.10,setsar=1,{clock(fps)}[bg];"
                f"[f]{CLEAN},{_up(out_w, ph_out, 0.6)},{clock(fps)}[fg];"
                f"[bg][fg]overlay=0:(H-h)/2[w0];"
                + zoom_filter("w0", "v0", out_w, out_h, fps, 0.5, 0.5, punches)
            )
            return {"graph": g, "caption_y": 0.62, "open_y": 0.15, "mode": "wide"}

    cw = H * out_w / out_h
    center = a.get("face_x", W / 2)
    w_, h_, x_, y_ = _clamp_rect(center - cw / 2, 0, cw, H, W, H)
    fy = a.get("face_y", H * 0.45) / H
    g = (
        f"[base]crop={w_}:{h_}:{x_}:{y_},{CLEAN},{_up(out_w, out_h, 0.8)}[f0];"
        + zoom_filter("f0", "v0", out_w, out_h, fps, 0.5, fy, punches)
    )
    return {"graph": g, "caption_y": 0.60, "open_y": 0.17, "mode": mode}
