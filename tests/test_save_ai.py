"""Stuck downloads are stopped, and the AI is only asked about clips that can be posted. No network."""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import burned, download, edit, reframe, watch
from clipper.analyze import SkipClip

# a stuck program is stopped, and so is the one it started
with tempfile.TemporaryDirectory() as tmp:
    mark = Path(tmp) / "alive"
    child = f"import time; time.sleep(6); open({str(mark)!r}, 'w').write('x')"
    parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    t = time.time()
    try:
        download.run_limited([sys.executable, "-c", parent], 2)
        raise AssertionError("must stop")
    except TimeoutError:
        pass
    assert time.time() - t < 5
    time.sleep(6)
    assert not mark.exists(), "the program it started kept running"
assert download.run_limited([sys.executable, "-c", "print('ok')"], 20).strip() == "ok"
try:
    download.run_limited([sys.executable, "-c", "raise SystemExit('broken')"], 20)
    raise AssertionError("must fail")
except RuntimeError as e:
    assert "broken" in str(e)

# a stuck VOD falls back to the clip file, a stuck clip is an error (tried again in a later run)
with tempfile.TemporaryDirectory() as tmp:
    def fetch(url, out, fmt, limit, extra=()):
        if "videos" in url:
            raise TimeoutError("stuck")
        p = Path(out.replace("%(ext)s", "mp4"))
        p.write_bytes(b"x")
        return p
    download._fetch = fetch
    got = download.download_clip("https://clips.twitch.tv/a", Path(tmp), "a",
                                 {"id": "a", "video_id": "1", "vod_offset": 50, "duration": 30})
    assert got.name == "a.mp4"

# our own checks run before the AI
asked = []


def review(*a, **k):
    asked.append(1)
    raise SkipClip("asked the AI")


watch.review = review
burned.watching_phone_video = lambda src: False
burned.watching_page = lambda src: None
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "s.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=20", str(src)], check=True)

    def why(vis):
        reframe.analyze = lambda *a: vis
        try:
            edit.render_short(src, Path(tmp) / "o.mp4", clip={"name": "x"})
        except SkipClip as e:
            return str(e)

    assert "frozen" in why({"game_static": 0.53}) and not asked
    assert "black" in why({"static": True}) and not asked
    burned.watching_page = lambda src: {"subscribe"}
    assert "someone else" in why({}) and not asked
    burned.watching_page = lambda src: None
    assert why({"game_static": 0.1}) == "asked the AI" and len(asked) == 1
print("save ai OK")
