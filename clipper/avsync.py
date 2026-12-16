"""Keep the voice locked to the picture, and refuse to post when it is not.

What went wrong before (measured on posted Shorts, 14 Dec 2026):
  * a cut from a VOD can have its sound start up to half a second after its picture. The edit reset
    both to zero, so the sound moved earlier for the whole Short;
  * jump cuts showed up in the picture but not in the sound of Shorts made on GitHub (aselect), so the
    voice fell further behind at every cut (1.3 s and more).

So: sound is always read on the file's real clock, it is cut here with numpy (sample exact, no
ffmpeg version can change it), and every render is compared with what it should sound like.
"""
import subprocess
import wave
from pathlib import Path

import numpy as np

RATE = 48000
CHECK_RATE = 8000
MAX_OFF = 0.045          # seconds the final sound may be away from where it belongs
MAX_SOURCE_OFF = 0.07    # seconds a VOD cut may differ from Twitch's own clip


class OutOfSync(Exception):
    """Sound and picture do not line up. Never post it."""


def read_audio(path: Path, rate: int = RATE, channels: int = 2) -> np.ndarray:
    """Float samples (n, channels). Sample 0 is time 0 of the file: a late start or a hole in the
    sound becomes silence instead of pulling everything after it earlier."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-af", "aresample=async=1:first_pts=0",
         "-ac", str(channels), "-ar", str(rate), "-f", "f32le", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, channels).copy()


def snap(segs: list, fps: float, duration: float) -> list[tuple[int, int]]:
    """Segments as whole frames [first, last + 1), the only unit both picture and sound can hit."""
    total = int(duration * fps + 1e-6)
    out: list[tuple[int, int]] = []
    for a, b in segs:
        i = max(round(a * fps), out[-1][1] if out else 0)
        j = min(round(b * fps), total)
        if j > i:
            out.append((i, j))
    return out


def cut_audio(audio: np.ndarray, frames: list[tuple[int, int]], fps: float, rate: int = RATE) -> np.ndarray:
    """The same frames out of the sound, sample exact, with 4 ms fades so cuts do not click."""
    parts, done, n = [], 0, 0
    fade = int(0.004 * rate)
    for i, j in frames:
        n += j - i
        want = round(n / fps * rate) - done      # from the running total, so rounding never adds up
        done += want
        a = round(i / fps * rate)
        p = audio[a: a + want]
        if len(p) < want:
            p = np.concatenate([p, np.zeros((want - len(p), audio.shape[1]), np.float32)])
        p = p.copy()
        if want > 2 * fade:
            ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
            p[:fade] *= ramp
            p[-fade:] *= ramp[::-1]
        parts.append(p)
    return np.concatenate(parts) if parts else np.zeros((0, audio.shape[1]), np.float32)


def write_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(audio.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def _find(needle: np.ndarray, hay: np.ndarray) -> tuple[int, float]:
    """(index in hay, match 0..1) of the best normalized match. FFT, so any length is fast."""
    n, m = len(needle), len(hay)
    if n == 0 or m < n:
        return 0, 0.0
    x = needle.astype(np.float64) - needle.mean()
    h = hay.astype(np.float64)
    size = 1 << int(np.ceil(np.log2(n + m)))
    c = np.fft.irfft(np.fft.rfft(h, size) * np.conj(np.fft.rfft(x, size)), size)[: m - n + 1]
    cs = np.concatenate([[0.0], np.cumsum(h * h)])
    r = np.abs(c) / (np.sqrt(np.maximum(cs[n:] - cs[:-n], 1e-9)) * np.sqrt((x * x).sum()) + 1e-9)
    k = int(r.argmax())
    return k, float(r[k])


def audio_offsets(got: np.ndarray, want: np.ndarray, rate: int, win: float = 3.0, reach: float = 4.0) -> list:
    """How far (seconds) each window of `got` sits from its place in `want`. Windows that cannot be
    matched (silence) are left out."""
    out, n, step = [], int(win * rate), int(win * rate / 2)
    for s in range(0, len(got) - n + 1, step):
        x = got[s: s + n]
        if x.std() < 1e-3:
            continue
        lo = max(0, s - int(reach * rate))
        near = max(0, s - int(0.1 * rate))
        k0, r0 = _find(x, want[near: s + n + int(0.1 * rate)])
        k, r = _find(x, want[lo: s + n + int(reach * rate)])
        if r0 > r - 0.03:      # music repeats: an equally good match in the right place wins
            lo, k, r = near, k0, r0
        if r > 0.5:
            out.append((s / rate, (s - (lo + k)) / rate))
    return out


def _streams(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_packets", "-show_entries",
         "stream=codec_type,start_time,duration,nb_read_packets", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.split()
    d = {}
    for line in out:
        f = line.split(",")
        d[f[0]] = {"start": float(f[1]), "dur": float(f[2]), "packets": int(f[3])}
    return d


def check_render(dst: Path, wav: np.ndarray, frames: int, fps: float) -> float:
    """Raise OutOfSync unless the finished Short has exactly the frames we asked for and its sound is
    where `wav` (the correctly cut sound) says it must be. Returns the worst offset in seconds."""
    s = _streams(dst)
    v, a = s["video"], s.get("audio")
    if abs(v["packets"] - frames) > 1:
        raise OutOfSync(f"picture has {v['packets']} frames, expected {frames}")
    if a is None:
        raise OutOfSync("sound is missing")
    if abs(v["start"]) > MAX_OFF or abs(a["start"]) > MAX_OFF:
        raise OutOfSync(f"starts at {v['start']:.3f}s (picture) and {a['start']:.3f}s (sound)")
    if abs(v["dur"] - a["dur"]) > 0.1:
        raise OutOfSync(f"picture is {v['dur']:.2f}s but sound is {a['dur']:.2f}s")
    got = read_audio(dst, CHECK_RATE, 1)[:, 0]
    step = RATE // CHECK_RATE
    m = wav.mean(axis=1)
    want = m[: len(m) // step * step].reshape(-1, step).mean(axis=1)
    offs = audio_offsets(got, want, CHECK_RATE)
    worst = max((abs(o) for _, o in offs), default=0.0)
    if worst > MAX_OFF:
        t, o = max(offs, key=lambda x: abs(x[1]))
        raise OutOfSync(f"sound is {o * 1000:+.0f} ms off at {t:.1f}s")
    return worst


def _motion(path: Path, fps: int = 30) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf",
         f"fps={fps}:start_time=0,scale=32:18:flags=area,format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True).stdout
    return np.diff(np.frombuffer(raw, np.uint8).reshape(-1, 32 * 18).astype(np.float32), axis=0)


def source_offset(video: Path, reference: Path, fps: int = 30, reach: float = 4.0) -> float | None:
    """Sound minus picture (seconds) of `video` compared with `reference`, the same footage in the same
    framing. Near 0 is in sync. None when there is too little motion or sound to tell."""
    a, b = read_audio(video, CHECK_RATE, 1)[:, 0], read_audio(reference, CHECK_RATE, 1)[:, 0]
    va, vb = _motion(video, fps), _motion(reference, fps)
    n, offs = int(5 * fps), []
    for s in range(0, len(va) - n + 1, int(2.5 * fps)):
        x = a[int(s / fps * CHECK_RATE): int((s + n) / fps * CHECK_RATE)]
        k, r = _find(x, b)
        if r < 0.6:
            continue
        X = va[s: s + n]
        X = X - X.mean()
        mid = round(k / CHECK_RATE * fps)
        best, at = 0.0, None
        for j in range(max(0, mid - int(reach * fps)), min(len(vb) - n, mid + int(reach * fps)) + 1):
            Y = vb[j: j + n]
            Y = Y - Y.mean()
            c = float((X * Y).sum() / (np.sqrt((X * X).sum() * (Y * Y).sum()) + 1e-9))
            if c > best:
                best, at = c, j
        if at is not None and best > 0.7:
            offs.append(k / CHECK_RATE - at / fps)
    if not offs:
        return None
    return float(max(offs, key=abs))
