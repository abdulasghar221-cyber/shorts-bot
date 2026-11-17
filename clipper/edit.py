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
    title: str,
    credit: str,
    width: int = 1080,
    height: int = 1920,
    layout: str = "fit",
    max_seconds: int = 59,
    loudnorm: bool = True,
) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    font = _font()

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        title_txt = tdir / "title.txt"
        credit_txt = tdir / "credit.txt"
        title_txt.write_text("\n".join(textwrap.wrap(title, 24)[:3]))
        credit_txt.write_text(credit)

        if layout == "zoom":
            base = f"[0:v]scale=-2:{height},crop={width}:{height}[v0]"
        else:
            base = (
                f"[0:v]split=2[a][b];"
                f"[a]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=30:3,eq=brightness=-0.1[bg];"
                f"[b]scale={width}:-2[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]"
            )

        text = (
            f"[v0]{_drawtext(title_txt, font, 66, '150', 5)},"
            f"{_drawtext(credit_txt, font, 40, 'h-250', 4)}[v]"
        )
        filter_complex = f"{base};{text}"

        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(src),
            "-t", str(max_seconds),
            "-filter_complex", filter_complex,
            "-map", "[v]",
        ]
        if info["has_audio"]:
            cmd += ["-map", "0:a:0"]
            if loudnorm:
                cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
            cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "44100"]
        else:
            cmd += ["-an"]
        cmd += [
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-movflags", "+faststart",
            str(dst),
        ]
        subprocess.run(cmd, check=True)
    return dst
