"""Download a Twitch moment with yt-dlp, at the best quality available.

Twitch re-encodes clips at a low bitrate (often 1 to 4 Mbps). The streamer's VOD keeps the
original stream quality (about 6 to 8 Mbps at 1080p60), which makes a big difference once a
small webcam is blown up for the top panel. So we cut the same seconds out of the VOD first
and only fall back to the clip file when the VOD is not available (sub only, deleted, not
processed yet).
"""
import os
import signal
import subprocess
import sys
from pathlib import Path

VOD_FORMAT = "1080p60/1080p/1080p30/best[height<=1080][height>=720]"
CLIP_FORMAT = "1080/best[height<=1080][ext=mp4]/best[ext=mp4]/best"
MARGIN = 90
CLIP_LIMIT = 180  # seconds. A normal download takes well under a minute
VOD_LIMIT = 240   # one stuck VOD held a whole run up for 76 minutes (27 Dec 2026)


def _probe(path: Path) -> tuple[float, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height:format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    ).stdout.split()
    height = int(out[0].strip(",")) if out else 0
    dur = float(out[-1]) if len(out) > 1 else 0.0
    return dur, height


def run_limited(cmd: list, limit: float) -> str:
    """Run a command and return what it prints. After limit seconds it is stopped together with
    everything it started (yt-dlp leaves ffmpeg running otherwise) and TimeoutError is raised."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", start_new_session=True)
    try:
        out, err = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        if hasattr(os, "killpg"):
            os.killpg(p.pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        p.communicate()
        raise TimeoutError(f"stuck, stopped after {limit:.0f}s")
    if p.returncode != 0:
        raise RuntimeError(err.strip()[-300:] or f"exit code {p.returncode}")
    return out


def _fetch(url: str, out: str, fmt: str, limit: float, extra: tuple = ()) -> Path:
    lines = run_limited([sys.executable, "-m", "yt_dlp", "--ignore-config", "--quiet", "--no-warnings",
                         "--no-progress", "--socket-timeout", "30", "-f", fmt, "-o", out, *extra,
                         "--no-simulate", "--print", "after_move:filepath", url], limit).split("\n")
    path = next((Path(x.strip()) for x in reversed(lines) if x.strip()), None)
    if not path or not path.exists():
        raise FileNotFoundError(f"yt-dlp did not produce {out}")
    return path


def _env(path: Path):
    from .analyze import decode_audio, envelope

    return envelope(decode_audio(path))


def _align(clip_path: Path, vod_path: Path) -> tuple[float, float]:
    """Where the clip starts inside the VOD section, by matching loudness over time.
    Returns (offset seconds, match strength 0..1)."""
    import numpy as np

    from .analyze import HOP

    a, b = _env(clip_path), _env(vod_path)
    n = len(a)
    if n < 20 or len(b) < n:
        return 0.0, 0.0
    a = (a - a.mean()) / (a.std() + 1e-6)
    # normalized cross correlation for every lag at once (sliding std via cumulative sums)
    num = np.correlate(b, a, mode="valid")
    c1 = np.concatenate([[0.0], np.cumsum(b)])
    c2 = np.concatenate([[0.0], np.cumsum(b * b)])
    s1 = c1[n:] - c1[:-n]
    s2 = c2[n:] - c2[:-n]
    std = np.sqrt(np.maximum(s2 / n - (s1 / n) ** 2, 1e-9))
    r = num / (n * std)
    lag = int(np.argmax(r))
    return lag * HOP, float(r[lag])


def download_vod_section(clip: dict, clip_path: Path, out_dir: Path) -> Path | None:
    """Same seconds as the clip, cut from the VOD at source quality. None if anything is off."""
    vid, off, dur = clip.get("video_id"), clip.get("vod_offset"), float(clip.get("duration") or 0)
    if not vid or off is None or dur <= 0:
        return None
    # Twitch's vod_offset is not exact (seen off by more than 8 s), so search 90 s either side
    start, end = max(0, int(off) - MARGIN), int(off) + dur + MARGIN
    try:
        raw = _fetch(f"https://www.twitch.tv/videos/{vid}", str(out_dir / f"{clip['id']}_vodraw.%(ext)s"),
                     VOD_FORMAT, VOD_LIMIT,
                     ("--download-sections", f"*{start}-{end}", "--merge-output-format", "mp4"))
    except Exception as e:
        print(f"VOD source not available ({str(e)[:120]}), using the clip file")
        return None
    _, height = _probe(raw)
    lag, strength = _align(clip_path, raw)
    if height < 720 or strength < 0.6:
        print(f"VOD does not match the clip (match {strength:.2f}, {height}p), using the clip file")
        return None
    out = out_dir / f"{clip['id']}_vod.mp4"
    # near lossless trim: the real encode happens later in edit.py
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{lag:.3f}", "-i", str(raw), "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "10",
         "-af", "aresample=async=1:first_pts=0", "-c:a", "aac", "-b:a", "256k", str(out)],
        capture_output=True, text=True, timeout=600,
    )
    if r.returncode != 0 or not out.exists():
        print(f"VOD trim failed, using the clip file: {r.stderr[-200:]}")
        return None
    from . import avsync
    sync = avsync.source_offset(out, clip_path)
    if sync is None or abs(sync) > avsync.MAX_SOURCE_OFF:
        why = "cannot be checked" if sync is None else f"is {sync * 1000:+.0f} ms off"
        print(f"VOD sound and picture sync {why}, using the clip file")
        return None
    print(f"VOD sync checked against the clip: {sync * 1000:+.0f} ms")
    print(f"Using VOD source quality ({height}p, strength {strength:.2f}, "
          f"real start {start + lag - int(off):+.1f}s from Twitch's offset)")
    return out


def download_clip(url: str, out_dir: Path, clip_id: str, clip: dict | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    clip_path = _fetch(url, str(out_dir / f"{clip_id}.%(ext)s"), CLIP_FORMAT, CLIP_LIMIT)
    if clip:
        try:
            vod = download_vod_section(clip, clip_path, out_dir)
        except Exception as e:  # the clip file is always a safe fallback
            print(f"VOD source failed ({e}), using the clip file")
            vod = None
        if vod:
            return vod
    return clip_path
