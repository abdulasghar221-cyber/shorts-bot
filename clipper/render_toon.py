"""Render an AI animated story: 3D animated style stills of a fixed cast, brought to life.

  pictures  one AI image per shot; every prompt repeats each visible character's full look and the
            whole story shares one seed, so the same people show up shot after shot
  motion    every frame is drawn here with sub pixel camera moves (push in, pull out, pans, tilts),
            a slow breathing zoom so nothing is ever still, long lines split into a wide shot and a
            punch in close up, shake + flash + zoom punch on the big moments, rain or snow particles
  voices    a narrator plus a different Kokoro voice for every character
  sound     a music bed that fits the mood (chords, plucks, pulse) ducked under the voices,
            whooshes on cuts, booms on impacts, a riser before the twist. All synthesized, nothing licensed
  graphics  hook banner, speaker name tags, word captions, ending question card
"""
import random
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

from . import imagegen, media
from .render_choice import (BLACK, BLUE, RED, SR, WHITE, YEL, _add, _box, _env, _lowpass, _noise, _sfx, _text,
                            _write_ass)
from .render_story import FPS, H, W

STYLE = ("3D animated feature film still, stylized 3D characters with expressive faces and big eyes, "
         "soft cinematic lighting, rich warm colors, detailed background, shallow depth of field, "
         "vertical composition, fully clothed, family friendly")
FEMALE = ["af_heart", "af_bella", "af_nicole", "af_sarah", "bf_emma", "af_nova"]
MALE = ["am_michael", "am_fenrir", "am_puck", "am_adam", "bm_george", "bm_lewis", "am_eric"]
OUTRO = 2.8
SPLIT_AT = 3.4         # lines longer than this get a second, closer shot
TAG_COLORS = [RED, BLUE, "&H4CB043&"]


# ---- cast and voices --------------------------------------------------------------------------
def cast_voices(cast: list, narrator: str, rng: random.Random) -> dict:
    """A different voice for the narrator and every character."""
    used, out = {narrator}, {"Narrator": narrator}
    for c in cast:
        pool = [v for v in (FEMALE if c["voice"] == "f" else MALE) if v not in used]
        v = rng.choice(pool)
        used.add(v)
        out[c["name"]] = v
    return out


def image_prompt(shot: dict, cast: list) -> str:
    looks = {c["name"]: c["look"] for c in cast}
    who = " ".join(f"{n}: {looks[n]}." for n in shot["in_frame"] if n in looks)
    return f"{shot['shot']} {who}".strip()


# ---- motion -----------------------------------------------------------------------------------
def _ease(p: float) -> float:
    return p * p * (3 - 2 * p)


def _cover(img: np.ndarray) -> np.ndarray:
    """Resize once so the image covers the frame with room to move (sharper than scaling per frame)."""
    ih, iw = img.shape[:2]
    k = max(W / iw, H / ih) * 1.32
    return cv2.resize(img, (round(iw * k), round(ih * k)), interpolation=cv2.INTER_LANCZOS4)


def _path(cam: str, close: bool, rng: random.Random):
    """(zoom_from, zoom_to, (fx0, fy0), (fx1, fy1)): zoom relative to cover, focus point as fractions."""
    if close:  # punch in on the upper middle, where faces usually are
        f = (0.5 + rng.uniform(-0.08, 0.08), 0.38)
        return 1.30, 1.40, f, (f[0] + rng.uniform(-0.03, 0.03), 0.40)
    return {
        "push_in": (1.0, 1.16, (0.5, 0.48), (0.5, 0.42)),
        "pull_out": (1.18, 1.02, (0.5, 0.42), (0.5, 0.48)),
        "pan_left": (1.12, 1.14, (0.62, 0.46), (0.38, 0.46)),
        "pan_right": (1.12, 1.14, (0.38, 0.46), (0.62, 0.46)),
        "tilt_up": (1.12, 1.14, (0.5, 0.60), (0.5, 0.36)),
        "tilt_down": (1.12, 1.14, (0.5, 0.36), (0.5, 0.60)),
    }[cam]


class Weather:
    def __init__(self, kind: str, seed: int):
        self.kind, self.rng = kind, np.random.default_rng(seed)
        n = 260 if kind == "rain" else 170
        self.x = self.rng.uniform(0, W, n)
        self.y = self.rng.uniform(0, H, n)
        self.z = self.rng.uniform(0.4, 1.0, n)  # depth: near drops are bigger and faster

    def draw(self, frame: np.ndarray, t: float) -> None:
        if self.kind == "none":
            return
        layer = np.zeros_like(frame)
        if self.kind == "rain":
            y = (self.y + t * 2600 * self.z) % (H + 120) - 60
            x = (self.x + t * 260 * self.z) % W
            for xi, yi, zi in zip(x, y, self.z):
                cv2.line(layer, (int(xi), int(yi)), (int(xi - 9 * zi), int(yi - 70 * zi)), (200, 200, 210),
                         1 if zi < 0.75 else 2, cv2.LINE_AA)
            cv2.addWeighted(frame, 1.0, layer, 0.35, 0, frame)
        else:
            y = (self.y + t * 140 * self.z) % (H + 40) - 20
            x = (self.x + 40 * np.sin(t * 0.9 + self.x * 0.01) * self.z) % W
            for xi, yi, zi in zip(x, y, self.z):
                cv2.circle(layer, (int(xi), int(yi)), int(2 + 5 * zi), (255, 255, 255), -1, cv2.LINE_AA)
            cv2.addWeighted(frame, 1.0, layer, 0.6, 0, frame)


def _draw(img: np.ndarray, zoom: float, fx: float, fy: float, dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
    """Sub pixel accurate view of `img` (already covering the frame at zoom 1)."""
    ih, iw = img.shape[:2]
    s = zoom * max(W / iw, H / ih) / 1.0
    s = max(s, max(W / iw, H / ih))
    hw, hh = W / (2 * s), H / (2 * s)  # half the view, in image pixels
    cx = min(max(fx * iw, hw), iw - hw)
    cy = min(max(fy * ih, hh), ih - hh)
    m = np.float32([[s, 0, W / 2 - s * cx + dx], [0, s, H / 2 - s * cy + dy]])
    return cv2.warpAffine(img, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)


def render_frames(segments: list, total: float, weather: str, out: Path, seed: int) -> None:
    """segments: [{img, start, end, cam, close, impact}] covering 0..total. Writes a silent video."""
    rng = random.Random(seed)
    plans = [(_path(sg["cam"], sg["close"], rng), sg) for sg in segments]
    wx = Weather(weather, seed)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-vf", "eq=contrast=1.05:saturation=1.08,vignette=angle=PI/5,noise=alls=5:allf=t",
         "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE)
    n = round(total * FPS)
    k = 0
    for i in range(n):
        t = i / FPS
        while k + 1 < len(plans) and t >= plans[k + 1][1]["start"]:
            k += 1
        (z0, z1, f0, f1), sg = plans[k]
        dur = max(sg["end"] - sg["start"], 0.1)
        local = t - sg["start"]
        p = _ease(min(max(local / dur, 0), 1))
        zoom = z0 + (z1 - z0) * p + 0.006 * np.sin(2 * np.pi * t / 4.5)  # breathing
        fx, fy = f0[0] + (f1[0] - f0[0]) * p, f0[1] + (f1[1] - f0[1]) * p
        dx = dy = 0.0
        if sg["impact"] and local < 0.7:  # shake and zoom punch that settle
            amp = (1 - local / 0.7) ** 2
            dx, dy = 22 * amp * np.sin(local * 71), 16 * amp * np.cos(local * 53)
            zoom += 0.10 * amp
        frame = _draw(sg["img"], zoom, fx, fy, dx, dy)
        if sg.get("outside"):
            wx.draw(frame, t)
        if sg["impact"] and local < 0.16:  # white flash
            a = 1 - local / 0.16
            frame = cv2.addWeighted(frame, 1 - 0.85 * a, np.full_like(frame, 255), 0.85 * a, 0)
        if t < 0.25:  # fade in from black
            frame = (frame * (t / 0.25)).astype(np.uint8)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("frame encode failed")


# ---- music ------------------------------------------------------------------------------------
NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11, "Bb": 10, "Eb": 3, "Ab": 8}
PROGRESSIONS = {  # (chord roots, minor?) per mood
    "sad": [("A", 1), ("F", 0), ("C", 0), ("G", 0)],
    "hopeful": [("C", 0), ("G", 0), ("A", 1), ("F", 0)],
    "happy": [("C", 0), ("F", 0), ("G", 0), ("C", 0)],
    "mystery": [("D", 1), ("Bb", 0), ("F", 0), ("A", 1)],
    "tense": [("E", 1), ("C", 0), ("E", 1), ("B", 0)],
}


def _hz(semi: float) -> float:
    return 440.0 * 2 ** ((semi - 9) / 12)  # semitone 0 = C4


def music(mood: str, total: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(total * SR)
    tt = np.arange(n) / SR
    bar = 3.2 if mood in ("sad", "mystery") else 2.6
    prog = PROGRESSIONS.get(mood, PROGRESSIONS["tense"])
    pad = np.zeros(n, np.float32)
    pluck = np.zeros(n, np.float32)
    ci = 0
    t0 = 0.0
    while t0 < total:
        root, minor = prog[ci % len(prog)]
        notes = [NOTE[root] - 12, NOTE[root], NOTE[root] + (3 if minor else 4), NOTE[root] + 7]
        a, b = int(t0 * SR), min(n, int((t0 + bar + 0.6) * SR))
        seg = tt[a:b] - t0
        env = np.minimum(1, seg / 0.5) * np.minimum(1, np.maximum(0, (bar + 0.6 - seg) / 0.6))
        chord = sum(np.sin(2 * np.pi * _hz(s) * seg) + 0.35 * np.sin(2 * np.pi * _hz(s) * 2.003 * seg)
                    + 0.18 * np.sin(2 * np.pi * _hz(s) * 3.01 * seg) for s in notes)
        pad[a:b] += (chord * env).astype(np.float32)
        if mood != "tense":  # soft arpeggio, eighth notes
            step = bar / 8
            for j in range(8):
                s0 = t0 + j * step
                semi = notes[1:][j % 3] + (12 if j >= 4 else 0)
                m = int(0.9 * SR)
                pt = np.arange(m) / SR
                tone = np.sin(2 * np.pi * _hz(semi) * pt) * np.exp(-pt / 0.28)
                _add(pluck, s0, tone.astype(np.float32), 1.0)
        t0 += bar
        ci += 1
    pad = _lowpass(pad, 0.08)
    bed = pad * 0.55
    if np.abs(pluck).max() > 0:
        bed += pluck / np.abs(pluck).max() * 0.35
    if mood in ("tense", "mystery"):  # low pulse like a heartbeat
        beat = _sfx(rng)["beat"]
        k = 0.0
        while k < total:
            _add(bed, k, beat, 0.5)
            k += 0.9
    bed += _lowpass(_noise(n, rng), 0.01) * 0.08
    return (bed / (np.abs(bed).max() + 1e-9)).astype(np.float32)


def mix(voice: np.ndarray, total: float, mood: str, cuts: list, impacts: list, twist_at: float | None,
        seed: int) -> np.ndarray:
    n = int(total * SR)
    out = np.zeros(n, np.float32)
    out[: min(n, len(voice))] += voice[:n]
    bed = music(mood, total, seed)[:n]
    # duck the music under speech
    env = np.convolve(np.abs(np.pad(voice, (0, max(0, n - len(voice))))[:n]), np.ones(2400) / 2400, "same")
    env = np.clip(env / (env.max() + 1e-9) * 3, 0, 1)
    out += bed * 0.20 * (1 - 0.5 * env)
    fx = _sfx(np.random.default_rng(seed))
    for c in cuts:
        _add(out, max(0, c - 0.18), fx["whoosh"], 0.16)
    for c in impacts:
        _add(out, c, fx["boom"], 0.55)
    if twist_at:
        _add(out, max(0, twist_at - 1.6), fx["riser"], 0.28)
    return out


# ---- graphics --------------------------------------------------------------------------------
def overlay(story: dict, total: float, end_at: float, tags: list) -> list:
    ev = [_box(0, 3.0, W // 2 - 450, 145, 900, 140, RED, "00",
               "\\fad(0,250)\\fscx60\\fscy60\\t(0,180,\\fscx100\\fscy100)", layer=4, r=40),
          _text(0, 3.0, W // 2, 215, story["hook"], 96 if len(story["hook"]) <= 14 else 74, WHITE,
                "\\fad(0,250)\\fscx60\\fscy60\\t(0,180,\\fscx100\\fscy100)", layer=5, bord=0)]
    for s, e, name, color in tags:  # who is talking, right above the captions
        w = 90 + 50 * len(name)
        ev.append(_box(s, e, W // 2 - w // 2, 1060, w, 104, color, "00", "\\fad(80,80)", layer=4, r=52))
        ev.append(_text(s, e, W // 2, 1112, name.upper(), 72, WHITE, "\\fad(80,80)", layer=5, bord=0))
    q = story["ending_question"]
    ev.append(_box(end_at, total, 70, 700, W - 140, 300, BLACK, "35", "\\fad(200,0)", layer=4))
    ev.append(_text(end_at, total, W // 2, 820, q, 96 if len(q) <= 18 else 78, YEL,
                    "\\fscx140\\fscy140\\t(0,200,\\fscx100\\fscy100)", layer=5, bord=8))
    ev.append(_text(end_at + 0.5, total, W // 2, 940, "COMMENT BELOW", 60, WHITE, "\\fad(200,0)", layer=5, bord=5))
    return ev


# ---- main -------------------------------------------------------------------------------------
def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59, images_dir: Path | None = None) -> Path:
    import soundfile as sf

    seed = abs(hash(story["title"])) % 2**31
    rng = random.Random(seed)
    narrator = lane_cfg.get("voice") or "am_michael"
    voices = cast_voices(story["cast"], narrator, rng)
    story["voices"] = voices
    story["source"] = "ai_images"
    shots = story["shots"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        wav = tmp / "voice.wav"
        spoken: list = []
        starts = media.narrate([s["line"] for s in shots], narrator, wav, gap=0.28, words_out=spoken,
                               voices=[voices[s["speaker"]] for s in shots])
        vlen = media.duration(wav)
        total = vlen + OUTRO
        if total > max_seconds:
            raise RuntimeError(f"too long ({total:.1f}s)")
        snap = lambda x: round(x * FPS) / FPS  # noqa: E731
        bounds = [snap(x) for x in starts] + [snap(total)]
        print(f"Voices {voices}, {vlen:.1f}s, {len(shots)} shots")

        # pictures: one per shot, the same seed for the whole story keeps the look steady
        idir = images_dir or tmp / "img"
        imgs = []
        img_seed = rng.randint(1, 10**6)
        # a portrait of every character first; each shot passes the portraits of who is in it as
        # reference pictures, so faces and outfits stay the same from shot to shot
        refs = {}
        for c in story["cast"]:
            p = idir / f"cast_{c['name']}.jpg"
            if not p.exists():
                imagegen.make(f"Character portrait, waist up, facing the camera, plain soft background. "
                              f"{c['name']}: {c['look']}. Style: {STYLE}. No text.", p, img_seed)
            refs[c["name"]] = p
        for i, sh in enumerate(shots):
            p = idir / f"shot{i}.jpg"
            if not p.exists():
                imagegen.make(f"{image_prompt(sh, story['cast'])}. Style: {STYLE}. No text, no letters.", p,
                              img_seed + i, refs=[refs[n] for n in sh["in_frame"] if n in refs])
            im = cv2.imread(str(p))
            if im is None or im.std() < 8:
                raise RuntimeError(f"bad image for shot {i}")
            imgs.append(_cover(im))
        print(f"{len(imgs)} images ready")

        segments, cuts, impacts, tags = [], [], [], []
        colors = {c["name"]: TAG_COLORS[i % 3] for i, c in enumerate(story["cast"])}
        for i, sh in enumerate(shots):
            a, b = bounds[i], bounds[i + 1]
            if i:
                cuts.append(a)
            if sh["impact"]:
                impacts.append(a)
            if b - a > SPLIT_AT and not sh["impact"]:
                mid = snap(a + (b - a) * 0.52)
                segments += [dict(img=imgs[i], start=a, end=mid, cam=sh["camera"], close=False, impact=False,
                                  outside=sh["outside"]),
                             dict(img=imgs[i], start=mid, end=b, cam=sh["camera"], close=True, impact=False,
                                  outside=sh["outside"])]
                cuts.append(mid)
            else:
                segments.append(dict(img=imgs[i], start=a, end=b, cam=sh["camera"], close=False,
                                     impact=sh["impact"], outside=sh["outside"]))
            if sh["speaker"] != "Narrator":
                line_words = [w for w in spoken if a - 0.01 <= w["s"] < b - 0.01]
                end = line_words[-1]["e"] + 0.1 if line_words else b
                tags.append((a, min(end, b), sh["speaker"], colors[sh["speaker"]]))
        video = tmp / "video.mp4"
        render_frames(segments, total, story["weather"], video, seed)

        v, sr = sf.read(str(wav), dtype="float32")
        if v.ndim > 1:
            v = v.mean(1)
        if sr != SR:
            x = np.arange(int(len(v) * SR / sr)) * sr / SR
            v = np.interp(x, np.arange(len(v)), v).astype(np.float32)
        v = v / (np.abs(v).max() + 1e-9) * 0.85
        twist_at = bounds[len(shots) - 2] if len(shots) > 3 else None
        audio = mix(v, total, story["mood"], cuts, impacts, twist_at, seed)
        audio = audio / max(1.0, np.abs(audio).max() / 0.98)
        sf.write(str(tmp / "mix.wav"), audio, SR)

        last_words = [w for w in spoken if w["s"] >= bounds[-2] - 0.01]
        end_at = snap((last_words[-1]["e"] + 0.2) if last_words else vlen)
        story["caption_timing"] = "voice" if spoken else "none"
        ass = _write_ass(spoken, tmp / "caps.ass", overlay(story, total, end_at, tags))
        from . import captions
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(tmp / "mix.wav"),
                        "-map", "0:v", "-map", "1:a", "-vf", captions.subtitles_filter(ass),
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-t", f"{total:.3f}",
                        "-movflags", "+faststart", str(out)], check=True)
    story["duration"] = round(total, 1)
    return out
