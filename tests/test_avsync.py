"""Voice and picture must stay locked. Run: python tests/test_avsync.py (needs ffmpeg and numpy)

Builds a source with a white flash and a click at the same instants, cuts it like the bot does, and
measures how far every click lands from its flash. Also proves the check rejects both old bugs."""
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import analyze, avsync  # noqa: E402

FPS, DUR = 60, 30.0
SEGS = [(1.237, 6.913), (8.081, 11.452), (12.919, 17.004), (18.733, 23.381), (24.517, 28.5)]


def make(src: Path, late: float):
    """flash and click every 22 frames, over noise so windows can be matched; sound missing before `late`"""
    sr = 48000
    t = np.arange(int(DUR * sr)) / sr
    rng = np.random.default_rng(1)
    a = rng.standard_normal(len(t)) * 0.02 * (1.2 + np.sin(t * 1.7))
    a[(t % (22 / FPS)) < 0.004] = 0.9
    wav = avsync.write_wav(src.with_suffix(".wav"), a[int(late * sr):, None].astype(np.float32).repeat(2, 1))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=160x120:r={FPS}:d={DUR}",
                    "-itsoffset", str(late), "-i", str(wav), "-vf",
                    "geq=lum='if(eq(mod(N,22),0),235,16)':cb=128:cr=128", "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k", str(src)], check=True)


def render(src: Path, sound: np.ndarray, frames: list, out: Path):
    wav = avsync.write_wav(out.with_suffix(".wav"), sound)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-i", str(wav), "-filter_complex",
                    f"[0:v]fps={FPS}:start_time=0,select='{analyze.select_expr(frames)}',setpts=N/{FPS}/TB[v]",
                    "-map", "[v]", "-map", "1:a", "-r", str(FPS), "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k",
                    str(out)], check=True)


def flash_to_click(out: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=8:8,format=gray", "-f", "rawvideo",
                          "-"], capture_output=True, check=True).stdout
    lum = np.frombuffer(raw, np.uint8).reshape(-1, 64).mean(1)
    flashes = np.flatnonzero(lum > 128) / FPS
    a = np.abs(avsync.read_audio(out, 48000, 1)[:, 0])
    on = np.flatnonzero(a > 0.45) / 48000
    clicks = on[np.concatenate([[True], np.diff(on) > 0.1])]
    off = np.array([clicks[np.argmin(np.abs(clicks - f))] - f for f in flashes if f > 1])
    return off[np.abs(off) < 0.18] if np.mean(np.abs(off) < 0.18) > 0.9 else off


def main():
    with tempfile.TemporaryDirectory() as d:
        for late in (0.0, 0.574):
            src, out = Path(d) / f"s{late}.mp4", Path(d) / f"o{late}.mp4"
            make(src, late)
            frames = avsync.snap(SEGS, FPS, DUR)
            n = sum(j - i for i, j in frames)
            audio = avsync.read_audio(src)
            good = avsync.cut_audio(audio, frames, FPS)
            render(src, good, frames, out)
            avsync.check_render(out, good, n, FPS)
            worst = np.abs(flash_to_click(out)).max() * 1000
            print(f"late start {late}s, {len(frames)} parts: click to flash within {worst:.1f} ms")
            assert worst < 20

            bad = {"sound not cut": audio[frames[0][0] * 800:][: len(good)],
                   "late start dropped": np.concatenate([good[int(0.574 * 48000):],
                                                         np.zeros((int(0.574 * 48000), 2), np.float32)])}
            for name, snd in bad.items():
                render(src, snd, frames, out)
                try:
                    avsync.check_render(out, good, n, FPS)
                except avsync.OutOfSync as e:
                    print(f"  rejected ({name}): {e}")
                else:
                    raise AssertionError(f"check missed: {name}")
    print("OK")


if __name__ == "__main__":
    main()
