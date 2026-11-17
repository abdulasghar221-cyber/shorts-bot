"""Render an AI story into a 1080x1920 Short: slow zoom images, voiceover, captions."""
import subprocess
import tempfile
import textwrap
from pathlib import Path

from . import media
from .edit import _font

W, H, FPS = 1080, 1920, 30


def _scene_video(img: Path, audio: Path, caption: str, dur: float, out: Path, tmp: Path, idx: int) -> None:
    cap = tmp / f"cap{idx}.txt"
    cap.write_text("\n".join(textwrap.wrap(caption, 26)[:5]))
    font = _font()
    frames = max(int(dur * FPS), 2)
    font_part = f"fontfile='{font}':" if font else ""
    vf = (
        f"scale={int(W * 1.5)}:{int(H * 1.5)}:force_original_aspect_ratio=increase,"
        f"crop={int(W * 1.5)}:{int(H * 1.5)},"
        f"zoompan=z='min(zoom+0.0009,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},"
        f"drawtext={font_part}textfile='{cap}':expansion=none:fontsize=62:fontcolor=white:borderw=7:"
        f"bordercolor=black:line_spacing=14:x=(w-text_w)/2:y=h*0.60"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-framerate", str(FPS), "-i", str(img),
            "-i", str(audio),
            "-vf", vf,
            "-t", f"{dur:.3f}", "-frames:v", str(frames),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
            "-af", "apad", "-shortest",
            str(out),
        ],
        check=True,
    )


def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    voice = lane_cfg.get("voice", "en-US-AndrewNeural")
    style = lane_cfg.get("style", "cinematic digital art")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        scenes = story["scenes"]
        audios, durs = [], []
        for i, sc in enumerate(scenes):
            a = media.tts(sc["narration"], voice, tmp / f"a{i}.mp3")
            audios.append(a)
            durs.append(media.duration(a) + 0.25)
        total = sum(durs)
        print(f"Narration total {total:.1f}s over {len(scenes)} scenes")
        if total > max_seconds:
            # speed the voice up slightly rather than cutting the ending
            factor = total / (max_seconds - 0.5)
            if factor > 1.3:
                raise RuntimeError(f"Story too long to fit: {total:.1f}s")
            for i, a in enumerate(audios):
                fast = tmp / f"fast{i}.mp3"
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", str(a), "-filter:a", f"atempo={factor:.3f}", str(fast)],
                    check=True,
                )
                audios[i] = fast
                durs[i] = media.duration(fast) + 0.25

        clips = []
        for i, sc in enumerate(scenes):
            img = media.image(sc["image_prompt"], style, tmp / f"img{i}.jpg", W, H, seed=1000 + i * 7)
            clip = tmp / f"scene{i}.mp4"
            _scene_video(img, audios[i], sc["narration"], durs[i], clip, tmp, i)
            clips.append(clip)

        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{c}'\n" for c in clips))
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", "-movflags", "+faststart", str(out)],
            check=True,
        )
    return out
