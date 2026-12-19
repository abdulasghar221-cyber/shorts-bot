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
        for attempt in range(3):
            try:
                r = requests.get(url, headers=headers, timeout=120)
                if r.status_code == 200 and r.headers.get("content-type", "").startswith("image") and len(r.content) > 10_000:
                    return r.content
                last = f"{url.split('?')[0][:60]} -> {r.status_code}"
                if r.status_code == 429:  # free tier allows one image at a time: wait and retry
                    import time
                    time.sleep(12 * (attempt + 1))
            except Exception as e:
                last = f"{url.split('?')[0][:60]} -> {e}"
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


# ---- Kokoro (natural open voice model, Apache 2.0, free, runs on CPU) ------------------
# Model files from the kokoro-onnx project releases (github.com/thewh1teagle/kokoro-onnx).
# The v1.1 export of the same v1.0 voice also outputs how long each sound lasts, so we know
# exactly when every word is spoken (subtitles match the voice, no guessing with Whisper).
KOKORO_MODEL = "kokoro-v1.0-timed.onnx"
KOKORO_FILES = {
    KOKORO_MODEL: "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx",
    "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}
_kokoro = {}


def kokoro_dir() -> Path:
    return Path(os.environ.get("KOKORO_DIR") or Path.home() / ".cache" / "kokoro")


def _kokoro_model():
    if "k" not in _kokoro:
        from kokoro_onnx import Kokoro

        d = kokoro_dir()
        d.mkdir(parents=True, exist_ok=True)
        for name, url in KOKORO_FILES.items():
            p = d / name
            if not p.exists() or p.stat().st_size < 1_000_000:
                print(f"downloading {name}")
                with requests.get(url, stream=True, timeout=600) as r:
                    r.raise_for_status()
                    with open(p.with_suffix(".part"), "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                p.with_suffix(".part").replace(p)
        _kokoro["k"] = Kokoro(str(d / KOKORO_MODEL), str(d / "voices-v1.0.bin"))
    return _kokoro["k"]


def _sounds(phonemes: str) -> str:
    """Only the sound letters: no spaces, punctuation or stress marks (those differ between a word
    said alone and in a sentence)."""
    return "".join(ch for ch in phonemes if ch.isalpha())


def _word_times(k, text: str, lang: str, timings, offset: float) -> list[dict] | None:
    """Phoneme timings -> one entry per written word, by aligning each word's own phonemes to the
    timed sound sequence (the phonemizer can merge words like "of the", or read 1932 as 4 words).
    None if the alignment is poor; the caller then falls back to Whisper."""
    from difflib import SequenceMatcher

    seq = [(ch, t.start, t.end) for t in timings for ch in t.phoneme if ch.isalpha()]
    words = [w for w in text.split() if any(ch.isalnum() for ch in w)]
    if not seq or not words:
        return None
    spans, flat = [], ""
    for w in words:
        ph = _sounds(k.tokenizer.phonemize(w, lang))
        spans.append((len(flat), len(flat) + len(ph)))
        flat += ph
    target = "".join(ch for ch, _, _ in seq)
    sm = SequenceMatcher(None, flat, target, autojunk=False)
    where = {}
    for i, j, n in sm.get_matching_blocks():
        for x in range(n):
            where[i + x] = j + x
    if len(where) < 0.7 * len(flat):
        return None
    out = []
    for w, (a, b) in zip(words, spans):
        hit = [where[x] for x in range(a, b) if x in where]
        out.append({"t": w, "s": seq[hit[0]][1] - offset, "e": seq[hit[-1]][2] - offset} if hit
                   else {"t": w, "s": None, "e": None})
    # a word with no matched sound sits between its neighbours
    for i, w in enumerate(out):
        if w["s"] is None:
            prev = out[i - 1]["e"] if i else 0.0
            nxt = next((x["s"] for x in out[i + 1:] if x["s"] is not None), prev + 0.25)
            w["s"], w["e"] = prev, max(prev + 0.05, nxt)
    for i in range(1, len(out)):  # never go backwards
        out[i]["s"] = max(out[i]["s"], out[i - 1]["s"])
        out[i]["e"] = max(out[i]["e"], out[i]["s"] + 0.05)
    return [{"t": w["t"], "s": round(w["s"], 3), "e": round(w["e"], 3)} for w in out]


def narrate(lines: list[str], voice: str, out: Path, speed: float = 1.05, gap: float = 0.18,
            words_out: list | None = None, voices: list | None = None) -> list[float]:
    """Read every line with ONE voice into ONE wav file (no per clip joins, so nothing drifts).
    Returns the start time of each line in seconds, measured from the audio itself.
    words_out: filled with [{t, s, e}] for every word in output time, straight from the voice
    model, or left empty if any line could not be timed (callers then fall back to Whisper).
    voices: optional voice per line (a narrator plus characters); defaults to `voice` for every line."""
    import numpy as np
    import soundfile as sf

    k = _kokoro_model()
    pieces, starts, t, sr = [], [], 0.0, 24000
    words, timed = [], True
    for li, line in enumerate(lines):
        v = voices[li] if voices else voice
        lang = "en-gb" if v.startswith("b") else "en-us"
        try:
            samples, sr, timings = k.create_timed(line, voice=v, speed=speed, lang=lang)
        except Exception as e:  # older model file without durations
            print(f"Timed voice failed ({e}), using plain voice")
            samples, sr = k.create(line, voice=v, speed=speed, lang=lang)
            timings = []
        # trim the model's leading/trailing near silence so pauses are ours, not random
        cut = 0
        loud = np.where(np.abs(samples) > 0.01)[0]
        if len(loud):
            cut = max(0, loud[0] - int(0.03 * sr))
            samples = samples[cut: loud[-1] + int(0.08 * sr)]
        line_words = _word_times(k, line, lang, timings, cut / sr) if timings else None
        if line_words is None:
            timed = False
        else:
            dur = len(samples) / sr
            for w in line_words:
                words.append({"t": w["t"], "s": t + max(0.0, min(w["s"], dur)), "e": t + max(0.0, min(w["e"], dur))})
        starts.append(t)
        pieces += [samples, np.zeros(int(gap * sr), dtype=samples.dtype)]
        t += (len(samples) + int(gap * sr)) / sr
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), np.concatenate(pieces), sr)
    if words_out is not None and timed:
        words_out.extend(words)
    return starts
