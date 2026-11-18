"""Word level burned in captions (what every big clip channel uses). Free, runs on CPU."""
import re
from pathlib import Path

_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel

        _MODEL = WhisperModel("base.en", device="cpu", compute_type="int8")
    return _MODEL


def words(audio_or_video: Path, max_seconds: float) -> list[dict]:
    segs, _ = _model().transcribe(str(audio_or_video), word_timestamps=True, vad_filter=True, language="en")
    out = []
    for s in segs:
        for w in s.words or []:
            if w.start >= max_seconds:
                break
            t = w.word.strip()
            if t:
                out.append({"t": t, "s": w.start, "e": min(w.end, max_seconds)})
    return out


def _group(ws: list[dict], max_words: int = 3, max_len: float = 1.1) -> list[dict]:
    groups, cur = [], []
    for w in ws:
        if cur and (len(cur) >= max_words or w["e"] - cur[0]["s"] > max_len or w["s"] - cur[-1]["e"] > 0.4):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,]$", w["t"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    out = []
    for i, g in enumerate(groups):
        end = g[-1]["e"]
        if i + 1 < len(groups):
            end = min(max(end, g[-1]["e"] + 0.15), groups[i + 1][0]["s"])
        text = " ".join(x["t"] for x in g)
        text = re.sub(r"[^\w' !?]", "", text).upper().strip()
        if text:
            out.append({"s": g[0]["s"], "e": max(end, g[0]["s"] + 0.2), "text": text})
    return out


def _ts(t: float) -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def write_ass(groups: list[dict], path: Path, w: int, h: int, y_frac: float) -> Path:
    y = int(h * y_frac)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        "Style: Cap,DejaVu Sans,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,5,60,60,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for i, g in enumerate(groups):
        color = r"\c&H00F2FF&" if i % 4 == 3 else ""  # every 4th group yellow for rhythm
        pop = r"\fscx115\fscy115\t(0,90,\fscx100\fscy100)"
        lines.append(
            f"Dialogue: 0,{_ts(g['s'])},{_ts(g['e'])},Cap,,0,0,0,,{{\\an5\\pos({w // 2},{y}){pop}{color}}}{g['text']}"
        )
    path.write_text("\n".join(lines) + "\n")
    return path


def make(src: Path, ass_path: Path, w: int, h: int, y_frac: float, max_seconds: float) -> Path | None:
    try:
        groups = _group(words(src, max_seconds))
        if len(groups) < 2:
            return None
        return write_ass(groups, ass_path, w, h, y_frac)
    except Exception as e:
        print(f"Captions skipped: {e}")
        return None
