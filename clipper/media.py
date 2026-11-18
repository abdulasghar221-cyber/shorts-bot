"""Voiceover and images for AI story lanes.

Voice: edge-tts (free), falls back to gTTS.
Images: Pollinations (free, keyless), falls back to a plain colour card.
NOTE: Pollinations' free tier says non commercial use. If the channel earns money,
set IMAGE_PROVIDER to a paid provider or pay for a Pollinations key (POLLINATIONS_API_KEY).
"""
import asyncio
import os
import subprocess
import urllib.parse
from pathlib import Path

import requests


# ---- voice -----------------------------------------------------------
def _edge(text: str, voice: str, out: Path, rate: str) -> None:
    import edge_tts

    async def go():
        await edge_tts.Communicate(text, voice, rate=rate).save(str(out))

    asyncio.run(go())


def _gtts(text: str, out: Path) -> None:
    from gtts import gTTS

    gTTS(text=text, lang="en").save(str(out))


def tts(text: str, voice: str, out: Path, rate: str = "+8%") -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        _edge(text, voice, out, rate)
        if out.exists() and out.stat().st_size > 1000:
            return out
    except Exception as e:
        print(f"edge-tts failed ({e}), trying gTTS")
    _gtts(text, out)
    return out


def duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


# ---- images ----------------------------------------------------------
def _pollinations(prompt: str, w: int, h: int, seed: int) -> bytes:
    q = urllib.parse.quote(prompt)
    key = os.environ.get("POLLINATIONS_API_KEY")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    urls = [
        f"https://image.pollinations.ai/prompt/{q}?width={w}&height={h}&nologo=true&seed={seed}&model=flux",
        f"https://gen.pollinations.ai/image/{q}?width={w}&height={h}&seed={seed}",
    ]
    last = None
    for url in urls:
        for _ in range(2):
            try:
                r = requests.get(url, headers=headers, timeout=120)
                if r.status_code == 200 and r.headers.get("content-type", "").startswith("image") and len(r.content) > 10_000:
                    return r.content
                last = f"{url} -> {r.status_code}"
            except Exception as e:
                last = f"{url} -> {e}"
    raise RuntimeError(f"Pollinations image failed: {last}")


def _fallback_card(out: Path, w: int, h: int, seed: int) -> None:
    colors = ["0x1b1f3b", "0x2b1b3b", "0x1b3b33", "0x3b2b1b", "0x1b2f3b"]
    c = colors[seed % len(colors)]
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={c}:s={w}x{h}", "-frames:v", "1", str(out)],
        check=True,
    )


def image(prompt: str, style: str, out: Path, w: int = 1080, h: int = 1920, seed: int = 1) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    full = f"{prompt}. Style: {style}. No text, no letters, no watermark."
    try:
        out.write_bytes(_pollinations(full, w, h, seed))
    except Exception as e:
        # A plain color card looks terrible. Refuse to make the video instead.
        raise RuntimeError(f"Image generation failed, skipping this story: {e}")
    return out
