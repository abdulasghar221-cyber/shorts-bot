"""Render an AI story Short from real AI video clips (Higgsfield) + voiceover + word captions."""
import subprocess
import tempfile
from pathlib import Path

from . import captions, higgsfield, media
from .edit import _font

W, H, FPS = 1080, 1920, 30


def _fit_scene(clip: Path, audio: Path, dur: float, out: Path) -> None:
    """Scale/crop clip to 1080x1920, stretch or trim it to match the narration, add the voice."""
    clip_len = media.duration(clip)
    speed = clip_len / dur  # <1 slows the clip down, >1 speeds it up
    speed = max(0.6, min(speed, 1.6))
    vf = (f"setpts=PTS/{speed:.4f},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"fps={FPS},tpad=stop_mode=clone:stop_duration=3,setsar=1")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-i", str(audio),
         "-filter_complex", f"[0:v]{vf}[v];[1:a]apad[a]", "-map", "[v]", "-map", "[a]",
         "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)],
        check=True,
    )


def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59) -> Path:
    if not higgsfield.available():
        raise RuntimeError("No Higgsfield key (HF_API_KEY_ID / HF_API_KEY_SECRET), story lane skipped")
    out.parent.mkdir(parents=True, exist_ok=True)
    voice = lane_cfg.get("voice", "en-US-AndrewNeural")
    style = lane_cfg.get("style", "cinematic")
    model = lane_cfg.get("model", "bytedance/seedance-2.5/text-to-video")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        scenes = story["scenes"]
        audios, durs = [], []
        for i, sc in enumerate(scenes):
            a = media.tts(sc["narration"], voice, tmp / f"a{i}.mp3")
            audios.append(a)
            durs.append(media.duration(a) + 0.2)
        total = sum(durs)
        print(f"Narration {total:.1f}s, {len(scenes)} scenes")
        if total > max_seconds:
            raise RuntimeError(f"Story too long ({total:.1f}s)")

        prompts = [f"{sc['image_prompt']}. Style: {style}. Vertical 9:16, smooth camera motion, no text, no subtitles."
                   for sc in scenes]
        clips = higgsfield.generate_clips(prompts, model, tmp / "hf", duration=int(lane_cfg.get("clip_seconds", 5)))

        parts = []
        for i in range(len(scenes)):
            p = tmp / f"s{i}.mp4"
            _fit_scene(clips[i], audios[i], durs[i], p)
            parts.append(p)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = tmp / "joined.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", str(joined)], check=True)

        ass = captions.make(joined, tmp / "caps.ass", W, H, 0.70, max_seconds)
        if ass:
            fonts = str(Path(_font()).parent) if _font() else ""
            sub = f"subtitles=filename='{ass}'" + (f":fontsdir='{fonts}'" if fonts else "")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-vf", sub,
                            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "copy", "-movflags", "+faststart", str(out)], check=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-c", "copy",
                            "-movflags", "+faststart", str(out)], check=True)
    return out
