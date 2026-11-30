"""Render an AI story Short: AI script + free voice (Kokoro) + video + word captions.

Video source per lane (config "source"):
  higgsfield  AI generated clips (paid)
  stock       real footage from Pixabay or Pexels (free)
  auto        Higgsfield if its key is set, else Pexels
"""
import subprocess
import tempfile
from pathlib import Path

from . import captions, higgsfield, media, stock

W, H, FPS = 1080, 1920, 30


def source_for(lane_cfg: dict) -> str | None:
    want = lane_cfg.get("source", "auto")
    if want in ("higgsfield", "auto") and higgsfield.available():
        return "higgsfield"
    if want in ("stock", "auto") and stock.available():
        return "stock"
    return None


def _fit_scene(clip: Path, dur: float, out: Path, stretch: bool = True) -> None:
    """Video only: scale/crop clip to 1080x1920 and make it exactly `dur` seconds long.
    AI clips are stretched to fit; stock clips play at normal speed from a random start."""
    clip_len = media.duration(clip)
    pre = []
    if stretch:
        speed = max(0.6, min(clip_len / dur, 1.6))  # <1 slows the clip down, >1 speeds it up
        head = f"setpts=PTS/{speed:.4f},"
    else:
        head = "setpts=PTS-STARTPTS,"
        spare = clip_len - dur - 0.5
        if spare > 1:
            import random
            pre = ["-ss", f"{random.uniform(0, min(spare, 8)):.2f}"]
    vf = (f"{head}scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},"
          f"fps={FPS},tpad=stop_mode=clone:stop_duration=5,setsar=1")
    frames = round(dur * FPS)  # exact frame count, so scene cuts land on the narration
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *pre, "-i", str(clip), "-vf", vf, "-frames:v", str(frames), "-an",
         "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )


def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59) -> Path:
    src = source_for(lane_cfg)
    if not src:
        raise RuntimeError("no video source (set PIXABAY_API_KEY for free stock, or the Higgsfield keys)")
    story["source"] = src
    story["footage"] = stock.provider() if src == "stock" else ""
    out.parent.mkdir(parents=True, exist_ok=True)
    voice = lane_cfg.get("voice") or "am_michael"
    story["voice"] = voice
    style = lane_cfg.get("style", "cinematic")
    model = lane_cfg.get("model", "bytedance/seedance-2.5/text-to-video")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        scenes = story["scenes"]
        # the whole story in ONE take: one audio file, scene times measured from it
        narration = tmp / "voice.wav"
        spoken: list = []  # exact word times from the voice model, for subtitles
        starts = media.narrate([sc["narration"] for sc in scenes], voice, narration, words_out=spoken)
        total = media.duration(narration)
        bounds = [round(x * FPS) / FPS for x in starts] + [total]
        durs = [bounds[i + 1] - bounds[i] for i in range(len(scenes))]
        print(f"Narration {total:.1f}s, {len(scenes)} scenes, voice {voice}")
        if total > max_seconds:
            raise RuntimeError(f"Story too long ({total:.1f}s)")

        if src == "higgsfield":
            prompts = [f"{sc['image_prompt']}. Style: {style}. Vertical 9:16, smooth camera motion, no text, "
                       "no subtitles." for sc in scenes]
            clips = higgsfield.generate_clips(prompts, model, tmp / "hf",
                                              duration=int(lane_cfg.get("clip_seconds", 5)))
        else:
            used: set = set()
            clips = [stock.find(sc.get("search") or sc["image_prompt"], tmp / "stock" / f"c{i}.mp4", used, durs[i])
                     for i, sc in enumerate(scenes)]

        parts = []
        for i in range(len(scenes)):
            p = tmp / f"s{i}.mp4"
            _fit_scene(clips[i], durs[i], p, stretch=src == "higgsfield")
            parts.append(p)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts))
        joined = tmp / "joined.mp4"
        # video parts have no audio, so joining them cannot shift anything; then add the one voice track
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-i", str(narration), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
                        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-shortest", str(joined)], check=True)

        if spoken:
            ass = captions.write_ass(spoken, tmp / "caps.ass", W, H, 0.62)
            story["caption_timing"] = "voice"
        else:
            ass = captions.make(joined, tmp / "caps.ass", W, H, 0.62, max_seconds)
            story["caption_timing"] = "whisper"
        print(f"Captions timed from {story['caption_timing']}")
        if ass:
            sub = captions.subtitles_filter(ass)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-vf", sub,
                            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "copy", "-movflags", "+faststart", str(out)], check=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-c", "copy",
                            "-movflags", "+faststart", str(out)], check=True)
    return out
