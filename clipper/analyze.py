"""Find the moment in a clip: loudness, speech, dead air, punch in points.

Everything here works on a mono 16 kHz float array and the word list from the
transcript, so it is cheap and needs no extra models. See docs/style_guide.md,
sections 1, 2, 5, 7 and 8 for the rules this implements.
"""
import subprocess
from pathlib import Path

import numpy as np

SR = 16000
HOP = 0.05  # seconds per loudness frame


class SkipClip(Exception):
    """The clip is not worth posting (static, too short, no moment). Never retry it."""


def decode_audio(src: Path, max_seconds: float | None = None) -> np.ndarray:
    """ffmpeg decode to 16 kHz mono float32 (no PyAV version problems). Sample 0 is time 0 of the
    file: sound that starts late is padded, so word times match the picture (see avsync.py)."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(src)]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=300).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def envelope(audio: np.ndarray) -> np.ndarray:
    """Loudness in dB per HOP seconds."""
    n = int(SR * HOP)
    frames = len(audio) // n
    if frames == 0:
        return np.zeros(1)
    x = audio[: frames * n].reshape(frames, n)
    rms = np.sqrt((x.astype(np.float64) ** 2).mean(axis=1))
    return 20 * np.log10(rms + 1e-6)


def _smooth(env: np.ndarray, seconds: float) -> np.ndarray:
    k = max(1, int(seconds / HOP))
    return np.convolve(env, np.ones(k) / k, mode="same")


def _levels(env: np.ndarray) -> tuple[float, float, float]:
    lo, mid, hi = np.percentile(env, [20, 50, 90])
    return float(lo), float(mid), float(hi)


def _speech_mask(words: list[dict], frames: int) -> np.ndarray:
    m = np.zeros(frames, dtype=bool)
    for w in words:
        a, b = int(w["s"] / HOP), int(np.ceil(w["e"] / HOP))
        m[max(a, 0) : min(b, frames)] = True
    return m


def peaks(env: np.ndarray, start: float, end: float, n: int = 3, gap: float = 4.0) -> list[float]:
    """Loudest reaction moments in [start, end] (seconds), clearly above the clip's typical level."""
    if len(env) < 10:
        return []
    sm = _smooth(env, 0.4)
    lo, mid, hi = _levels(env)
    need = max(mid + 7.0, lo + 0.75 * (hi - lo))
    order = np.argsort(sm)[::-1]
    out: list[float] = []
    for i in order:
        t = i * HOP
        if sm[i] < need or len(out) >= n:
            break
        if t < start + 0.6 or t > end - 0.3:
            continue
        if all(abs(t - p) >= gap for p in out):
            out.append(t)
    return sorted(out)


def plan_cut(
    duration: float,
    env: np.ndarray,
    words: list[dict],
    min_len: float = 12.0,
    max_len: float = 45.0,
    long_target: float = 34.0,
) -> dict:
    """Pick what to keep. Returns {"segments": [(a, b), ...], "peak": t or None}.

    1. Start on the first word or sound onset (no dead air before the hook).
    2. End shortly after the last word or loud moment (hard cut, loops cleanly).
    3. If still too long, keep the window that ends just after the loudest reaction.
    4. Squeeze internal silent gaps (no speech, quiet) over 1.1 s down to 0.35 s.
    """
    frames = len(env)
    if frames < 10:
        return {"segments": [(0.0, min(duration, max_len))], "peak": None}
    lo, mid, hi = _levels(env)
    loud_line = lo + 0.5 * (hi - lo)
    sm = _smooth(env, 0.3)
    loud = sm > loud_line
    speech = _speech_mask(words, frames)
    active = speech | loud

    idx = np.flatnonzero(active)
    if len(idx) == 0:
        return {"segments": [(0.0, min(duration, max_len))], "peak": None}
    start = max(0.0, idx[0] * HOP - 0.15)
    end = min(duration, idx[-1] * HOP + 0.8)
    if words:
        start = min(start, max(0.0, words[0]["s"] - 0.15))
        end = max(end, min(duration, words[-1]["e"] + 0.5))

    big = float(np.argmax(_smooth(env, 0.5)) * HOP)
    peak = big if sm[int(big / HOP)] > mid + 6.0 else None

    if end - start > max_len:
        # window that ends 1 to 4 s after the loudest moment, finished on a speech pause
        anchor = peak if peak is not None else end
        stop = min(end, anchor + 1.0)
        for w_i, w in enumerate(words):
            if w["s"] > anchor and w["e"] - anchor < 4.0:
                nxt = words[w_i + 1]["s"] if w_i + 1 < len(words) else duration
                stop = max(stop, w["e"] + 0.5)
                if nxt - w["e"] > 0.5:
                    break
        stop = min(stop, end)
        if stop - start < long_target:
            # the big moment is early: keep going after it instead of shrinking the clip
            stop = min(end, start + long_target)
            after = [w["e"] + 0.5 for w in words if stop - 3 <= w["e"] <= stop + 3]
            if after:
                stop = min(end, after[-1])
        begin = max(start, stop - long_target)
        begin = _snap_start(begin, stop, words, max_len, start)
        start, end = begin, min(stop, begin + max_len)

    segs = _squeeze(start, end, speech | (sm > lo + 0.3 * (hi - lo)))
    return {"segments": segs, "peak": peak}


def _squeeze(start: float, end: float, alive: np.ndarray, min_gap: float = 1.5, keep: float = 0.5,
             budget: float = 0.3) -> list[tuple[float, float]]:
    """Shorten real dead air (no speech AND quiet) longer than min_gap down to `keep` seconds.
    Longest gaps go first and we never remove more than `budget` of the window, so the clip
    never turns into a choppy run of jump cuts."""
    frames = len(alive)
    gaps = []
    i0, i1 = int(start / HOP), min(int(end / HOP), frames)
    run = None
    for i in range(i0, i1):
        if not alive[i]:
            run = i if run is None else run
        elif run is not None:
            if (i - run) * HOP > min_gap:
                gaps.append((run * HOP, i * HOP))
            run = None
    allowed = budget * (end - start)
    chosen, removed = [], 0.0
    for g in sorted(gaps, key=lambda g: g[0] - g[1]):
        cut = (g[1] - g[0]) - keep
        if removed + cut > allowed:
            continue
        chosen.append(g)
        removed += cut
    segs, cur = [], start
    for gs, ge in sorted(chosen):
        segs.append((cur, gs + keep / 2))
        cur = ge - keep / 2
    segs.append((cur, end))
    # a flash of a fraction of a second before the first cut kills the hook: start after it
    while len(segs) > 1 and segs[0][1] - segs[0][0] < 1.0:
        segs.pop(0)
    out = [(round(a, 3), round(b, 3)) for a, b in segs if b - a > 0.2]
    return out or [(round(start, 3), round(max(end, start + 0.5), 3))]


def _snap_start(begin: float, stop: float, words: list[dict], max_len: float, floor: float) -> float:
    """Never start mid sentence. Prefer the start of a phrase (word after a pause) at or before
    `begin` if the result still fits max_len, else the first word starting after `begin`."""
    phrase_starts = [
        w["s"] for i, w in enumerate(words)
        if i == 0 or w["s"] - words[i - 1]["e"] > 0.3
    ]
    earlier = [s for s in phrase_starts if s <= begin + 0.05 and stop - (s - 0.15) <= max_len]
    if earlier:
        return max(floor, earlier[-1] - 0.15)
    later = [w["s"] for w in words if w["s"] >= begin]
    if later:
        return max(floor, later[0] - 0.15)
    return begin


def steady_sound(env: np.ndarray) -> float:
    """Share of the clip with sound close to its loudest level. Music, a trailer or a video
    playing is near 1.0; normal gameplay with pauses is much lower."""
    if len(env) < 10:
        return 0.0
    top = np.percentile(env, 95)
    return float((_smooth(env, 0.5) > top - 15).mean())


def kept_length(segs: list[tuple[float, float]]) -> float:
    return sum(b - a for a, b in segs)


def map_time(t: float, segs: list[tuple[float, float]]) -> float | None:
    """Source time -> output time after cutting. None if t was cut away."""
    out = 0.0
    for a, b in segs:
        if a <= t <= b:
            return out + (t - a)
        out += b - a
    return None


def select_expr(frames: list[tuple[int, int]]) -> str:
    """ffmpeg select expression for whole frames [first, last + 1), see avsync.snap."""
    return "+".join(f"between(n,{i},{j - 1})" for i, j in frames)
