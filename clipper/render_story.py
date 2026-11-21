"""Render an AI story Short: AI script + free voice (edge-tts) + video + word captions.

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


def _fit_scene(clip: Path, audio: Path, dur: float, out: Path, stretch: bool = True) -> None:
    """Scale/crop clip to 1080x1920, match it to the narration, add the voice.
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
          f"fps={FPS},tpad=stop_mode=clone:stop_duration=3,setsar=1")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *pre, "-i", str(clip), "-i", str(audio),
         "-filter_complex", f"[0:v]{vf}[v];[1:a]apad[a]", "-map", "[v]", "-map", "[a]",
         "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)],
        check=True,
    )


def render(story: dict, lane_cfg: dict, out: Path, max_seconds: int = 59) -> Path:
    src = source_for(lane_cfg)
    if not src:
        raise RuntimeError("no video source (set PIXABAY_API_KEY for free stock, or the Higgsfield keys)")
    story["source"] = src
    story["footage"] = stock.provider() if src == "stock" else ""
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
            _fit_scene(clips[i], audios[i], durs[i], p, stretch=src == "higgsfield")
            parts.append(p)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        joined = tmp / "joined.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", str(joined)], check=True)

        ass = captions.make(joined, tmp / "caps.ass", W, H, 0.62, max_seconds)
        if ass:
            sub = captions.subtitles_filter(ass)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-vf", sub,
                            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "copy", "-movflags", "+faststart", str(out)], check=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-c", "copy",
                            "-movflags", "+faststart", str(out)], check=True)
    return out
