"""Turn a landscape Twitch clip into a vertical 9:16 Short with ffmpeg."""
import json
import subprocess
import tempfile
import textwrap
from pathlib import Path

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _font() -> str:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    return ""


def probe(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_streams", "-show_format", str(path),
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    return {
        "duration": float(data["format"].get("duration", 0)),
        "has_audio": any(s["codec_type"] == "audio" for s in streams),
    }


def _drawtext(textfile: Path, font: str, size: int, y: str, border: int) -> str:
    parts = [
        f"textfile='{textfile}'",
        "expansion=none",
        f"fontsize={size}",
        "fontcolor=white",
        f"borderw={border}",
        "bordercolor=black",
        "line_spacing=14",
        "x=(w-text_w)/2",
        f"y={y}",
    ]
    if font:
        parts.insert(0, f"fontfile='{font}'")
    return "drawtext=" + ":".join(parts)


def render_short(
    src: Path,
    dst: Path,
    title: str = "",
    credit: str = "",
    width: int = 1080,
    height: int = 1920,
    layout: str = "auto",
    max_seconds: int = 59,
    loudnorm: bool = True,
) -> Path:
    """Clip channel style edit: facecam on top + gameplay below (or face follow crop),
    word by word captions, no title text burned into the video."""
    from . import captions, reframe

    dst.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    a = reframe.analyze(src)
    print(f"Layout: {a.get('mode')}")
    graph, cap_y = reframe.filter_graph(a, width, height)

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        ass = captions.make(src, tdir / "caps.ass", width, height, cap_y, max_seconds) if info["has_audio"] else None
        if ass:
            fonts = str(Path(_font()).parent) if _font() else ""
            sub = f"subtitles=filename='{ass}'" + (f":fontsdir='{fonts}'" if fonts else "")
            graph += f";[v0]{sub}[v]"
        else:
            graph += ";[v0]null[v]"

        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", str(max_seconds),
               "-filter_complex", graph, "-map", "[v]"]
        if info["has_audio"]:
            cmd += ["-map", "0:a:0"]
            if loudnorm:
                cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        else:
            cmd += ["-an"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                "-fpsmax", "60", "-movflags", "+faststart", str(dst)]
        subprocess.run(cmd, check=True)
    return dst
