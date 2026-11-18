"""Download a Twitch clip with yt-dlp."""
from pathlib import Path

import yt_dlp


def download_clip(url: str, out_dir: Path, clip_id: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / f"{clip_id}.%(ext)s")
    opts = {
        "outtmpl": template,
        "format": "best[height<=1080][ext=mp4]/best[ext=mp4]/best",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))
    if not path.exists():
        raise FileNotFoundError(f"yt-dlp did not produce {path}")
    return path
