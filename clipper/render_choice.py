"""Render a 'You Decide' Short: stock footage with motion and grade, one Kokoro voice take,
voice timed word captions, and motion graphics drawn as ASS subtitles (no extra tools):

  top       urgency bar that fills up, "PART 1 OF 3" tag and the series hook
  cuts      white flash + whoosh on every scene change
  part 2+   opens on the vote result: "YOU PICKED B", real percentages as bars
  choice    footage blurs, "WHAT DO YOU DO?", A and B cards slide in, ticking 5 4 3 2 1,
            "COMMENT A OR B"
  ending    "YOU SURVIVED" or "GAME OVER" stamp

Sound: tension drone, whooshes, impacts, ticks and a heartbeat, all synthesized here with numpy
(nothing licensed, nothing that can get a Content ID claim).
"""
import random
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import captions, media, stock
from .render_story import FPS, H, W

SR = 24000             # the voice model's rate; the final mix is resampled to 48 kHz
COUNTDOWN = 5          # seconds of ticking after the question
OUTRO = 2.2            # seconds after the last word of a final part
RED, BLUE, GREEN, YEL, WHITE, BLACK = "&H3D3DE8&", "&HE5861E&", "&H4CB043&", "&H00E6FF&", "&HFFFFFF&", "&H000000&"


# ---- video ---------------------------------------------------------------------------------
def _fit(clip: Path, dur: float, out: Path, look: str, pan: int) -> None:
    """Scale/crop to 1080x1920, slow pan for motion, film grade. look: scene | dim | blur."""
    clip_len = media.duration(clip)
    pre = []
    spare = clip_len - dur - 0.5
    if spare > 1:
        pre = ["-ss", f"{random.uniform(0, min(spare, 8)):.2f}"]
    zw, zh = int(W * 1.12) // 2 * 2, int(H * 1.12) // 2 * 2
    x = f"(iw-{W})*t/{max(dur, 0.1):.3f}" if pan > 0 else f"(iw-{W})*(1-t/{max(dur, 0.1):.3f})"
    grade = "eq=contrast=1.08:saturation=1.12:gamma=0.97,vignette=angle=PI/4.5"
    if look == "dim":
        grade += ",gblur=sigma=14,eq=brightness=-0.22:saturation=0.7"
    elif look == "blur":
        grade += ",gblur=sigma=22,eq=brightness=-0.08:saturation=0.75"
    vf = (f"setpts=PTS-STARTPTS,scale={zw}:{zh}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={W}:{H}:x='max(0,min(iw-{W},{x}))':y=(ih-{H})/2,fps={FPS},{grade},"
          f"tpad=stop_mode=clone:stop_duration=8,setsar=1")
    subprocess.run(["ffmpeg", "-y", "-v", "error", *pre, "-i", str(clip), "-vf", vf,
                    "-frames:v", str(max(1, round(dur * FPS))), "-an", "-c:v", "libx264", "-preset", "medium",
                    "-crf", "17", "-pix_fmt", "yuv420p", str(out)], check=True)


# ---- sound ---------------------------------------------------------------------------------
def _env(n: int, attack: float, release: float) -> np.ndarray:
    a = max(1, int(attack * SR))
    e = np.exp(-np.arange(n) / (release * SR))
    e[:a] *= np.linspace(0, 1, a)
    return e


def _noise(n: int, rng) -> np.ndarray:
    return rng.standard_normal(n).astype(np.float32)


def _lowpass(x: np.ndarray, a: float) -> np.ndarray:
    """gentle low pass like a one pole filter, a in 0..1 (smaller = darker). FFT, numpy only."""
    fc = max(a * SR / (2 * np.pi), 5.0)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    y = np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (f / fc) ** 2), n=len(x))
    return (y / (np.abs(y).max() + 1e-9)).astype(np.float32)


def _add(buf: np.ndarray, t: float, snd: np.ndarray, gain: float) -> None:
    i = int(t * SR)
    if i >= len(buf):
        return
    j = min(len(buf), i + len(snd))
    buf[i:j] += snd[: j - i] * gain


def _sfx(rng) -> dict:
    t = lambda d: np.arange(int(d * SR)) / SR  # noqa: E731
    boom_t = t(1.2)
    boom = np.sin(2 * np.pi * (70 * boom_t - 18 * boom_t ** 2)) * _env(len(boom_t), 0.004, 0.35)
    boom += _lowpass(_noise(len(boom_t), rng), 0.05) * _env(len(boom_t), 0.002, 0.12) * 2
    wt = t(0.45)
    whoosh = _lowpass(_noise(len(wt), rng), 0.25) * np.sin(np.pi * wt / wt[-1]) ** 2
    tick_t = t(0.06)
    tick = np.sin(2 * np.pi * 1800 * tick_t) * _env(len(tick_t), 0.001, 0.012)
    hb_t = t(0.18)
    thump = np.sin(2 * np.pi * 52 * hb_t) * _env(len(hb_t), 0.003, 0.05)
    beat = np.zeros(int(0.5 * SR), np.float32)
    beat[: len(thump)] += thump
    beat[int(0.17 * SR): int(0.17 * SR) + len(thump)] += thump * 0.7
    rt = t(1.6)
    ramp = rt / rt[-1]
    nz = _noise(len(rt), rng)
    riser = (_lowpass(nz, 0.03) * (1 - ramp) + _lowpass(nz, 0.35) * ramp) * ramp ** 2.5
    dt = t(0.9)
    ding = (np.sin(2 * np.pi * 880 * dt) + 0.5 * np.sin(2 * np.pi * 1320 * dt)) * _env(len(dt), 0.002, 0.25)
    norm = lambda x: (x / (np.abs(x).max() + 1e-9)).astype(np.float32)  # noqa: E731
    return {k: norm(v) for k, v in dict(boom=boom, whoosh=whoosh, tick=tick, beat=beat, riser=riser,
                                        ding=ding).items()}


def _mix(voice: np.ndarray, total: float, cuts: list, q_start: float | None, intro_end: float | None,
         end_at: float | None, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(total * SR)
    tt = np.arange(n) / SR
    root = rng.choice([49.0, 55.0, 58.27])
    swell = 0.55 + 0.45 * np.sin(2 * np.pi * 0.07 * tt) ** 2
    bed = (np.sin(2 * np.pi * root * tt) + 0.5 * np.sin(2 * np.pi * root * 1.5 * tt)
           + 0.3 * np.sin(2 * np.pi * root * 2.02 * tt)) * swell
    bed += _lowpass(_noise(n, rng), 0.01) * 0.6
    bed = bed / (np.abs(bed).max() + 1e-9) * 0.16
    rise = np.clip(tt / max(q_start or total, 1), 0, 1)  # gets tenser toward the choice
    bed *= 0.6 + 0.6 * rise
    fx = _sfx(rng)
    out = np.zeros(n, np.float32)
    out[: min(n, len(voice))] += voice[:n]
    out += bed.astype(np.float32)
    _add(out, 0.0, fx["boom"], 0.55)
    for c in cuts:
        _add(out, max(0, c - 0.2), fx["whoosh"], 0.28)
    if intro_end:
        _add(out, 0.05, fx["ding"], 0.3)
    if q_start is not None:
        _add(out, max(0, q_start - 1.6), fx["riser"], 0.35)
        _add(out, q_start, fx["boom"], 0.6)
        k = q_start + 0.4
        while k < total - 0.3:
            _add(out, k, fx["beat"], 0.5)
            k += 0.75
        for s in range(COUNTDOWN):
            _add(out, total - COUNTDOWN + s, fx["tick"], 0.45)
    if end_at is not None:
        _add(out, end_at, fx["boom"], 0.7)
    return out


# ---- graphics (ASS) --------------------------------------------------------------------------
def _ts(t: float) -> str:
    return captions._ts(t)


def _rrect(w: int, h: int, r: int) -> str:
    return (f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} "
            f"l {r} {h} b 0 {h} 0 {h} 0 {h - r} l 0 {r} b 0 0 0 0 {r} 0")


def _box(s: float, e: float, x: int, y: int, w: int, h: int, color: str, alpha: str = "00", extra: str = "",
         layer: int = 1, r: int = 28) -> str:
    return (f"Dialogue: {layer},{_ts(s)},{_ts(e)},Ov,,0,0,0,,{{\\an7\\pos({x},{y})\\bord0\\shad0\\1c{color}"
            f"\\1a&H{alpha}&{extra}\\p1}}{_rrect(w, h, r)}")


def _text(s: float, e: float, x: int, y: int, txt: str, size: int, color: str = WHITE, extra: str = "",
          layer: int = 3, bord: int = 8, an: int = 5) -> str:
    return (f"Dialogue: {layer},{_ts(s)},{_ts(e)},Ov,,0,0,0,,{{\\an{an}\\pos({x},{y})\\fs{size}\\1c{color}"
            f"\\3c{BLACK}\\bord{bord}\\shad3{extra}}}{txt}")


def _overlay(story: dict, total: float, story_end: float, cuts: list, intro_end: float | None,
             q_start: float | None, end_at: float | None) -> list:
    ev = []
    part, last = story["part"], story["last"]
    # urgency bar fills up until the choice (or the end)
    ev.append(_box(0, story_end, 0, 0, W, 16, BLACK, "60", layer=1, r=0))
    ev.append(_box(0, story_end, 0, 0, W, 16, YEL, "00", r=0, layer=2,
                   extra=f"\\fscx0\\t(0,{int(story_end * 1000)},\\fscx100)"))
    # series tag and hook, top of the screen
    tag = f"PART {part} OF {last}"
    ev.append(_box(0, story_end, W // 2 - 170, 96, 340, 76, RED, extra="\\fad(150,150)", r=38))
    ev.append(_text(0, story_end, W // 2, 136, tag, 52, WHITE, "\\fad(150,150)", bord=0))
    ev.append(_text(0, story_end, W // 2, 246, story["hook"], 88, WHITE,
                    "\\fad(150,150)\\fscx70\\fscy70\\t(0,180,\\fscx100\\fscy100)", bord=9))
    # flash on every cut
    for c in cuts:
        ev.append(_box(c, c + 0.22, 0, 0, W, H, WHITE, "50", "\\fad(0,200)", layer=6, r=0))
    if intro_end:
        votes, chosen = story.get("votes") or {}, story["chosen"]
        n = votes.get("A", 0) + votes.get("B", 0)
        ev.append(_box(0, intro_end, 70, 560, W - 140, 760 if n >= 5 else 520, BLACK, "40",
                       "\\fad(120,200)", layer=4))
        ev.append(_text(0, intro_end, W // 2, 660, "YOU PICKED", 72, WHITE, "\\fad(120,200)", layer=5))
        color = RED if chosen == "A" else BLUE
        ev.append(_text(0, intro_end, W // 2, 800, chosen, 190, color,
                        "\\fad(0,200)\\fscx160\\fscy160\\t(0,220,\\fscx100\\fscy100)", layer=5, bord=10))
        opt = story.get("chosen_text", "").upper()
        ev.append(_text(0, intro_end, W // 2, 960, opt, 64, YEL, "\\fad(120,200)", layer=5))
        if n >= 5:
            for i, k in enumerate("AB"):
                pct = round(100 * votes.get(k, 0) / n)
                y = 1060 + i * 110
                ev.append(_box(0, intro_end, 150, y, 780, 80, "&H404040&", "30", "\\fad(120,200)", layer=5, r=40))
                ev.append(_box(0, intro_end, 150, y, max(80, int(780 * pct / 100)), 80, RED if k == "A" else BLUE,
                               "00", f"\\fad(120,200)\\fscx0\\t(150,750,\\fscx100)", layer=6, r=40))
                ev.append(_text(0, intro_end, 190, y + 40, f"{k}  {pct}%", 56, WHITE, "\\fad(120,200)", layer=7,
                                bord=4, an=4))
    if q_start is not None:
        opts = story["options"]
        ev.append(_text(q_start, total, W // 2, 520, "WHAT DO YOU DO?", 104, YEL,
                        "\\fscx150\\fscy150\\t(0,200,\\fscx100\\fscy100)", layer=5, bord=10))
        for i, (k, color) in enumerate((("A", RED), ("B", BLUE))):
            y = 700 + i * 250
            x0 = -W if k == "A" else W
            s = q_start + 0.25 + i * 0.35
            mv = f"\\move({x0 + 70},{y},70,{y},0,260)"
            ev.append(f"Dialogue: 4,{_ts(s)},{_ts(total)},Ov,,0,0,0,,{{\\an7{mv}\\bord0\\shad0\\1c{color}\\p1}}"
                      + _rrect(W - 140, 200, 36))
            ev.append(f"Dialogue: 5,{_ts(s)},{_ts(total)},Ov,,0,0,0,,{{\\an4\\move({x0 + 110},{y + 100},110,"
                      f"{y + 100},0,260)\\fs110\\1c{WHITE}\\bord0\\shad0}}{k}")
            ev.append(f"Dialogue: 5,{_ts(s)},{_ts(total)},Ov,,0,0,0,,{{\\an4\\move({x0 + 230},{y + 100},230,"
                      f"{y + 100},0,260)\\fs{104 if len(opts[k]) <= 13 else 90 if len(opts[k]) <= 16 else 76 if len(opts[k]) <= 20 else 64}\\1c{WHITE}\\bord0\\shad2}}"
                      f"{opts[k].upper()}")
        cd0 = total - COUNTDOWN
        ev.append(_text(q_start + 1.0, total, W // 2, 1290, "COMMENT A OR B", 92, WHITE,
                        "\\fad(200,0)", layer=5, bord=9))
        for i in range(COUNTDOWN):
            s = cd0 + i
            ev.append(_text(s, s + 0.98, W // 2, 1520, str(COUNTDOWN - i), 230, RED if i >= COUNTDOWN - 2 else WHITE,
                            "\\fscx170\\fscy170\\t(0,160,\\fscx100\\fscy100)\\fad(0,120)", layer=5, bord=12))
        if story["part"] < story["last"]:
            ev.append(_text(q_start + 1.6, total, W // 2, 1760, f"PART {part + 1} DROPS TOMORROW", 56, YEL,
                            "\\fad(200,0)", layer=5, bord=6))
    if end_at is not None:
        won = story.get("outcome") == "survived"
        word, color = ("YOU SURVIVED", GREEN) if won else ("GAME OVER", RED)
        ev.append(_box(end_at, total, 60, 760, W - 120, 260, color, "00",
                       "\\frz4\\fscx140\\fscy140\\t(0,160,\\fscx100\\fscy100)", layer=5))
        ev.append(_text(end_at, total, W // 2, 890, word, 130, WHITE,
                        "\\frz4\\fscx140\\fscy140\\t(0,160,\\fscx100\\fscy100)", layer=6, bord=0))
        ev.append(_box(end_at + 0.6, total, 90, 1100, W - 180, 110, BLACK, "30", "\\fad(200,0)", layer=5))
        ev.append(_text(end_at + 0.6, total, W // 2, 1155, "WOULD YOU DO IT DIFFERENTLY?", 64, YEL,
                        "\\fad(200,0)", layer=6, bord=0))
    return ev


def _write_ass(words: list, path: Path, events: list, y_frac: float = 0.66) -> Path:
    base = captions.write_ass(words, path, W, H, y_frac) if words else None
    if base:
        text = path.read_text(encoding="utf-8")
    else:
        text = "\n".join([
            "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2",
            "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding", "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])
    style = (f"Style: Ov,{captions.FONT_NAME},80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,"
             "6,2,5,0,0,0,1")
    text = text.replace("\n\n[Events]", f"\n{style}\n\n[Events]", 1)
    path.write_text(text.rstrip("\n") + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return path


# ---- main ----------------------------------------------------------------------------------
def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59) -> Path:
    import soundfile as sf

    if not stock.available():
        raise RuntimeError("no stock footage key (PIXABAY_API_KEY or PEXELS_API_KEY)")
    story["source"], story["footage"] = "stock", stock.provider()
    voice = lane_cfg.get("voice") or "am_michael"
    story["voice"] = voice
    scenes = story["scenes"]
    lines = [sc["narration"] for sc in scenes]
    intro = None
    if story.get("chosen"):
        votes = story.get("votes") or {}
        n = votes.get("A", 0) + votes.get("B", 0)
        k = story["chosen"]
        intro = (f"{round(100 * votes.get(k, 0) / n)} percent of you picked {k}." if n >= 5
                 else f"You picked {k}.")
        lines = [intro] + lines
    question = None
    if story.get("options"):
        o = story["options"]
        question = f"So what do you do? A, {o['A'].lower()}. Or B, {o['B'].lower()}."
        lines = lines + [question]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        wav = tmp / "voice.wav"
        spoken: list = []
        starts = media.narrate(lines, voice, wav, words_out=spoken)
        vlen = media.duration(wav)
        tail = COUNTDOWN if question else OUTRO
        total = vlen + tail
        if total > max_seconds:
            raise RuntimeError(f"too long ({total:.1f}s)")
        snap = lambda x: round(x * FPS) / FPS  # noqa: E731
        bounds = [snap(x) for x in starts] + [snap(total)]
        i0 = 1 if intro else 0
        q_i = len(lines) - 1 if question else None
        intro_end = bounds[1] if intro else None
        q_start = bounds[q_i] if question else None
        story_end = q_start if question else total
        end_at = None
        if not question:
            last_words = [w for w in spoken if w["s"] >= bounds[-2] - 0.01]
            end_at = snap((last_words[-1]["e"] + 0.15) if last_words else vlen)
        print(f"Narration {vlen:.1f}s + {tail}s, {len(scenes)} scenes, voice {voice}")

        used: set = set()
        clips = [stock.find(sc["search"], tmp / "stock" / f"c{i}.mp4", used, 6) for i, sc in enumerate(scenes)]
        parts, cuts = [], []
        for li in range(len(lines)):
            dur = bounds[li + 1] - bounds[li]
            if li < i0:
                clip, look = clips[0], "dim"
            elif q_i is not None and li == q_i:
                clip, look = clips[-1], "blur"
            else:
                clip, look = clips[li - i0], "scene"
                if li > 0:
                    cuts.append(bounds[li])
            p = tmp / f"p{li}.mp4"
            _fit(clip, dur, p, look, 1 if li % 2 == 0 else -1)
            parts.append(p)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
        joined = tmp / "joined.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                        str(joined)], check=True)

        v, sr = sf.read(str(wav), dtype="float32")
        if v.ndim > 1:
            v = v.mean(1)
        if sr != SR:
            x = np.arange(int(len(v) * SR / sr)) * sr / SR
            v = np.interp(x, np.arange(len(v)), v).astype(np.float32)
        v = v / (np.abs(v).max() + 1e-9) * 0.85
        mix = _mix(v, total, cuts, q_start, intro_end, end_at, seed=abs(hash(story["title"])) % 2**31)
        mix = mix / max(1.0, np.abs(mix).max() / 0.98)
        sf.write(str(tmp / "mix.wav"), mix, SR)

        # captions only for the story lines; the vote card and the choice cards carry their own text
        cap_words = [w for w in spoken if (intro_end is None or w["s"] >= intro_end - 0.01)
                     and (q_start is None or w["s"] < q_start - 0.01)]
        story["caption_timing"] = "voice" if spoken else "none"
        if story.get("chosen"):
            story["chosen_text"] = story.get("chosen_text", "")
        ass = _write_ass(cap_words, tmp / "caps.ass",
                         _overlay(story, total, story_end, cuts, intro_end, q_start, end_at))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-i", str(tmp / "mix.wav"),
                        "-map", "0:v", "-map", "1:a", "-vf", captions.subtitles_filter(ass),
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-t", f"{total:.3f}",
                        "-movflags", "+faststart", str(out)], check=True)
    story["duration"] = round(total, 1)
    return out
