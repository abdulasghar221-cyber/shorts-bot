"""Word captions in the clip channel style (style guide section 4).

ALL CAPS Anton, white with a thick black outline, up to 3 words on screen, and the word
being spoken turns yellow and pops. Transcription: faster-whisper on CPU (free).
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "assets"
FONT_NAME = "Anton"
WHISPER_MODEL = "small.en"

_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel

        _MODEL = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return _MODEL


def transcribe(audio, hint: str = "") -> tuple[list[dict], str]:
    """audio: 16 kHz mono float32 array. Returns (words [{t, s, e}], full text)."""
    segs, _ = _model().transcribe(
        audio, word_timestamps=True, vad_filter=True, language="en",
        initial_prompt=hint or None, condition_on_previous_text=False,
    )
    segs = list(segs)
    text = " ".join(s.text.strip() for s in segs).strip()
    out = []
    for s in segs:
        for w in s.words or []:
            t = w.word.strip()
            if out and re.match(r"[,.%-]\w|%", t):  # "661" + ",000" is one number
                out[-1]["t"] += t
                out[-1]["e"] = max(out[-1]["e"], float(w.end))
                continue
            if t:  # short words like "you" often come back with no length at all
                out.append({"t": t, "s": float(w.start), "e": max(float(w.end), float(w.start) + 0.06), "p": float(w.probability)})
    return out, text


def _clean_word(t: str) -> str:
    t = t.replace("’", "'").replace("‘", "'").replace("ʼ", "'")  # curly apostrophes (I’VE)
    return re.sub(r"(?<=\d)([,.])(?=\d)|[^\w'!?%]", r"\1", t).upper()


def group(ws: list[dict], max_words: int = 3, max_chars: int = 16, max_len: float = 1.3) -> list[list[dict]]:
    groups, cur = [], []
    for w in ws:
        word = _clean_word(w["t"])
        if not word:
            continue
        w = {**w, "c": word}
        chars = sum(len(x["c"]) + 1 for x in cur) + len(word)
        if cur and (len(cur) >= max_words or chars > max_chars or w["e"] - cur[0]["s"] > max_len
                    or w["s"] - cur[-1]["e"] > 0.35):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,]$", w["t"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


YELLOW = r"&H0000E6FF&"  # ASS colours are BGR: this is a warm yellow


def _head(w: int, h: int, size: int = 104) -> list[str]:
    k = w / 1080  # sizes were designed at 1080 wide
    return [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Cap,{FONT_NAME},{round(size * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,"
        f"{round(9 * k)},{round(2 * k)},5,{round(40 * k)},{round(40 * k)},0,1",
        # black on a white box (BorderStyle 3 draws the box in the outline colour)
        f"Style: Open,{FONT_NAME},{round(84 * k)},&H00101010,&H00101010,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,1,0,3,"
        f"{round(16 * k)},0,5,{round(40 * k)},{round(40 * k)},0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


def empty_ass(path: Path, w: int, h: int) -> Path:
    """No word captions, only the lines added later."""
    path.write_text("\n".join(_head(w, h)) + "\n", encoding="utf-8")
    return path


def write_ass(words: list[dict], path: Path, w: int, h: int, y_frac: float, size: int = 104) -> Path | None:
    """words must already be in OUTPUT time. Returns None if there is too little speech."""
    groups = group(words)
    if len(groups) < 2:
        return None
    y = int(h * y_frac)
    lines = _head(w, h, size)
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"]
        if gi + 1 < len(groups):
            g_end = min(max(g_end, g[-1]["e"] + 0.2), groups[gi + 1][0]["s"])
        for wi, word in enumerate(g):
            s = g[0]["s"] if wi == 0 else word["s"]
            e = g[wi + 1]["s"] if wi + 1 < len(g) else g_end
            if e - s < 0.04:
                continue
            parts = []
            for k, x in enumerate(g):
                if k == wi:
                    parts.append(f"{{\\c{YELLOW}\\fscx112\\fscy112}}{x['c']}{{\\r}}")
                else:
                    parts.append(x["c"])
            pop = r"\fscx88\fscy88\t(0,70,\fscx100\fscy100)" if wi == 0 else ""
            lines.append(
                f"Dialogue: 0,{_ts(s)},{_ts(e)},Cap,,0,0,0,,{{\\an5\\pos({w // 2},{y}){pop}}}" + " ".join(parts)
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def add_label(path: Path, text: str, w: int, y: int, big: bool = False) -> None:
    """A fixed line over the whole video (the podcast's name above the framed shot)."""
    text = re.sub(r"[{}\\]", "", text).strip().upper()
    if not text:
        return
    if big:  # no hook line: the show name is the headline
        size = round((92 if len(text) <= 18 else 72 if len(text) <= 26 else 58) * w / 1080)
    else:  # small, the hook below it is the headline
        size = round((66 if len(text) <= 26 else 54) * w / 1080)
    line = (f"Dialogue: 1,0:00:00.00,9:59:59.00,Cap,,0,0,0,,{{\\an5\\pos({w // 2},{y})\\fs{size}"
            f"\\1c&H1FA5FF&\\bord{round(8 * w / 1080)}}}{text}")
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def add_opening(path: Path, text: str, w: int, y: int, seconds: float = 3.0) -> None:
    """The hook line in the first seconds only: black on a white box, so nobody mixes it up with captions."""
    add_hook(path, text, w, y, until=seconds)


def add_hook(path: Path, text: str, w: int, y: int, until: float | None = None) -> None:
    """Big white hook line over the whole video, up to 2 lines, centered on y."""
    text = re.sub(r"[{}\\]", "", text).strip().upper()
    if not text:
        return
    ws, lines, cur = text.split(), [], ""
    per_line = max(10, (len(text) + 1) // 2 + 2) if len(text) > 16 else 99
    for word in ws:
        if cur and len(cur) + 1 + len(word) > per_line:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    lines.append(cur)
    longest = max(len(x) for x in lines[:2])
    size = round((116 if longest <= 12 else 100 if longest <= 17 else 84) * w / 1080)
    body = r"\N".join(lines[:2])
    style, end, look = "Cap", "9:59:59.00", f"\\fs{size}\\bord{round(9 * w / 1080)}"
    if until:
        style, end, look = "Open", _ts(until), f"\\fs{round(size * 1.15)}\\fad(0,150)"
    line = f"Dialogue: 1,0:00:00.00,{end},{style},,0,0,0,,{{\\an5\\pos({w // 2},{y}){look}}}{body}"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def subtitles_filter(ass: Path) -> str:
    """ffmpeg subtitles filter with our font folder (escape for the filter graph)."""
    def esc(p: Path) -> str:
        return str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")

    return f"subtitles=filename='{esc(ass)}':fontsdir='{esc(FONT_DIR)}'"


def make(src: Path, ass_path: Path, w: int, h: int, y_frac: float, max_seconds: float) -> Path | None:
    """Captions for an already finished video (AI story lanes). No cutting involved."""
    from . import analyze

    try:
        words, _ = transcribe(analyze.decode_audio(src, max_seconds))
        words = [x for x in words if x["s"] < max_seconds]
        return write_ass(words, ass_path, w, h, y_frac)
    except Exception as e:
        print(f"Captions skipped: {e}")
        return None
