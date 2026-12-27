"""Turn a landscape Twitch clip into a vertical Short, following docs/style_guide.md.

Pipeline:
  1. transcribe + loudness envelope        (analyze.py, captions.py)
  2. pick the window, trim dead air         (analyze.plan_cut)
  3. find the facecam box / layout          (reframe.py)
  4. reject static or black screens, too short results
  5. detect captions the streamer burned in (burned.py) -> skip ours if found
  6. one ffmpeg pass: cut, layout, punch ins, captions, loudness
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import analyze, avsync, burned as burned_mod, captions, reframe, safety
from .analyze import SkipClip

FONT_CANDIDATES = [
    str(Path(__file__).resolve().parent.parent / "assets" / "Anton-Regular.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def _font() -> str:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    return ""


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video"), {})
    fps = 30.0
    try:
        n, d = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
        fps = float(n) / float(d) if float(d) else 30.0
    except (ValueError, ZeroDivisionError):
        pass
    total = float(data["format"].get("duration", 0))
    try:
        picture_end = min(total, float(v.get("start_time") or 0) + float(v["duration"]))
    except (KeyError, ValueError):
        picture_end = total
    return {
        "duration": total,
        "picture_end": picture_end,  # sound often runs a little longer than the picture
        "has_audio": any(s["codec_type"] == "audio" for s in streams),
        "fps": 60.0 if fps > 45 else 30.0,
        "W": int(v.get("width", 0)),
        "H": int(v.get("height", 0)),
    }


def reject_still(vis: dict) -> None:
    if vis.get("static"):
        raise SkipClip(f"static or black screen (change {vis.get('change')}, dark {vis.get('dark')})")
    if vis.get("game_static", 0) > 0.4:
        raise SkipClip(f"gameplay is a frozen screen {vis['game_static']:.0%} of the time")


def reject_page(src: Path) -> None:
    page = burned_mod.watching_page(src)
    if page:
        raise SkipClip(f"streamer has someone else's stream or video open ({', '.join(sorted(page))})")


def render_short(
    src: Path,
    dst: Path,
    width: int = 1080,
    height: int = 1920,
    max_seconds: float = 45,
    min_seconds: float = 12,
    loudnorm: bool = True,
    hint: str = "",
    log=print,
    extra_text: str = "",
    fps_out: float | None = None,
    target_seconds: float = 34.0,
    layout: str = "",
    label: str = "",
    pick: dict | None = None,
    exact: dict | None = None,
    game: str = "",
    clip: dict | None = None,
) -> dict:
    """Render the Short. Raises SkipClip if the clip should never be posted.
    Returns facts about the edit (used for titles and the preview report).

    exact: a cut chosen by hand (campaign clips): {"parts": [[start, end]], "screens": [[start, end]],
    "hook", "fix": {heard word: right word}}, seconds in src. Used as is, nothing is trimmed."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    fps = fps_out or info["fps"]

    words, text, env = [], "", None
    if info["has_audio"]:
        audio = analyze.decode_audio(src)
        env = analyze.envelope(audio)
        try:
            words, text = captions.transcribe(audio, hint)
        except Exception as e:  # captions are nice to have, the clip still works
            log(f"Transcription failed: {e}")
    if exact:
        if not words:  # these clips are all talk: no captions means something broke
            raise RuntimeError("no transcript for a campaign clip")
        words = [w for w in words if any(a - 0.05 <= (w["s"] + w["e"]) / 2 <= b + 0.05 for a, b in exact["parts"])]
        fix = {k.lower(): v for k, v in (exact.get("fix") or {}).items()}
        for w in words:
            w["t"] = re.sub(r"[\w']+", lambda m: fix.get(m.group(0).lower(), m.group(0)), w["t"])
        text = " ".join(w["t"] for w in words)
    unsafe = (safety.clip_problem(text, extra_text) or safety.watching_media(extra_text)
              or (None if exact else safety.thirsty_title(extra_text)))
    if unsafe:
        raise SkipClip(unsafe)
    if info["has_audio"] and info["duration"] >= 12 and not exact:
        # a streamer who barely talks over constant sound is usually watching a trailer, video or
        # music: reposting that is someone else's content and gets Content ID claims
        rate = len(words) / info["duration"]
        steady = analyze.steady_sound(env)
        log(f"Speech {rate:.2f} words/s, steady sound {steady:.0%}")
        if rate < 0.5 and steady > 0.8:
            raise SkipClip(f"streamer barely talks ({len(words)} words in {info['duration']:.0f}s), "
                           "likely watching a video or music")

    seen = vis = None
    if clip and not exact and not pick and layout != "podcast":
        # the AI watches the clip first: what happens, where to start, is it any good, a true title
        from . import watch
        # everything we can check ourselves comes before the AI, whose free answers run out every day
        if burned_mod.watching_phone_video(src):
            raise SkipClip("streamer is watching somebody's TikTok or Reel")
        reject_page(src)
        vis = reframe.analyze(src, game)
        reject_still(vis)
        seen = watch.review(src, words, info["duration"], clip, log)
        if seen["stop"]:
            raise SkipClip(f"{seen['stop']}: {seen['what']}")
        if seen["score"] < (clip.get("min_score") or watch.MIN_SCORE):
            raise SkipClip(f"weak clip, {seen['score']}/10: {seen['what']}")
        if not seen["titles"]:
            raise SkipClip(f"no title that is true and clear: {seen['what']}")
        if seen["start"] is not None:
            pick = {"start": seen["start"], "end": seen["end"], "score": seen["score"], "hook": ""}

    ai = {"hook": exact.get("hook", "")} if exact else pick  # already chosen (campaign episodes are scanned whole), times relative to src
    if ai is None and layout == "podcast" and words:
        # AI reads the transcript and picks the moment and hook (open source clipper idea)
        from . import moments
        ai = moments.pick(words, info["duration"], lo=max(min_seconds + 6, 20.0), hi=max_seconds, log=log)
        if ai and ai["score"] < moments.MIN_SCORE:
            raise SkipClip(f"AI rated this moment {ai['score']}/10: {ai['reason']}")
    if exact:
        plan = {"segments": [(float(a), float(b)) for a, b in exact["parts"]], "peak": None}
    elif env is not None and ai:
        # cut inside the AI's window only: shift words and loudness to start at 0, then back
        a, b = ai["start"], ai["end"]
        sub_env = env[int(a / analyze.HOP):int(b / analyze.HOP) + 1]
        sub_words = [{**w, "s": w["s"] - a, "e": w["e"] - a} for w in words if a <= w["s"] and w["e"] <= b + 0.3]
        plan = analyze.plan_cut(b - a, sub_env, sub_words, min_len=min_seconds, max_len=max_seconds,
                                long_target=max_seconds)
        if seen and analyze.kept_length(plan["segments"]) < min_seconds + 0.5 <= b - a:
            plan["segments"] = [(0.0, b - a)]  # cutting the pauses would make it too short: keep them
        plan = {"segments": [(x + a, y + a) for x, y in plan["segments"]],
                "peak": plan["peak"] + a if plan["peak"] is not None else None}
    elif env is not None:
        plan = analyze.plan_cut(info["duration"], env, words, min_len=min_seconds, max_len=max_seconds,
                                long_target=min(target_seconds, max_seconds))
    else:
        plan = {"segments": [(0.0, min(info["duration"], max_seconds))], "peak": None}
    # whole frames from here on: picture, sound and captions all use these exact cut points
    frames = avsync.snap(plan["segments"], fps, info["picture_end"])
    if not frames:
        raise SkipClip("nothing left after cutting")
    segs = [(i / fps, j / fps) for i, j in frames]
    out_len = analyze.kept_length(segs)
    if exact and out_len > max_seconds:
        raise SkipClip(f"the chosen parts run {out_len:.1f}s, over {max_seconds}s")

    if vis is None:
        if not exact and layout != "podcast":
            reject_page(src)
        vis = reframe.analyze(src, game)
    if layout:
        vis["force"] = layout  # e.g. "podcast": framed shot instead of a face crop
    if layout == "podcast":
        try:
            vis["track"] = reframe.face_track(src, segs)  # the frame follows the speaker
        except Exception as e:
            log(f"Face tracking failed, using a fixed frame: {e}")
    if exact and exact.get("screens"):
        # when the answer box is on camera, in output time: it gets blown up so phones can read it
        vis["screens"], t = [], 0.0
        for a, b in segs:
            vis["screens"] += [(t + max(a, x) - a, t + min(b, y) - a) for x, y in exact["screens"]
                               if min(b, y) - max(a, x) > 0.1]
            t += b - a
        if not vis["screens"]:
            raise SkipClip("the answer screen is not in the chosen parts")
    reject_still(vis)

    punches = []
    if env is not None:
        start, end = segs[0][0], segs[-1][1]
        for p in analyze.peaks(env, start, end):
            o = analyze.map_time(p, segs)
            if o is not None and o > 0.6:
                punches.append(round(o, 2))
    if out_len < min_seconds:
        raise SkipClip(f"only {out_len:.1f}s of real content")

    # text in a campaign clip is the sponsor's screen, not captions
    burned = burned_mod.detect(src, words) if words and not exact else None
    lay = reframe.build(vis, width, height, fps, punches, burned)
    log(f"Layout {lay['mode']}, keep {len(segs)} part(s) {out_len:.1f}s of {info['duration']:.1f}s, "
        f"punch ins at {punches}, burned captions: {bool(burned)}")

    # words in output time, only the ones we keep
    out_words = []
    for w in words:
        s, e = analyze.map_time(w["s"], segs), analyze.map_time(w["e"], segs)
        if s is not None:
            out_words.append({**w, "s": s, "e": e if e is not None else s + 0.25})
    kept_text = " ".join(w["t"] for w in out_words).strip()

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        ass = None
        if out_words and not burned:
            ass = captions.write_ass(out_words, tdir / "caps.ass", width, height, lay["caption_y"])
            hook = (ai or {}).get("hook", "")
            if ass and hook and lay.get("hook_y"):
                captions.add_hook(ass, hook, width, int(lay["hook_y"]))
            if ass and label and lay.get("label_y"):
                if hook or not lay.get("hook_y"):
                    captions.add_label(ass, label, width, int(lay["label_y"]))
                else:
                    captions.add_label(ass, label, width, int(lay["hook_y"]), big=True)
        if seen and seen["hook"]:
            # a line for strangers in the first seconds, also on clips without our captions
            ass = ass or captions.empty_ass(tdir / "caps.ass", width, height)
            captions.add_opening(ass, seen["hook"], width, int(height * lay["open_y"]))
        sel = analyze.select_expr(frames)
        graph = (
            f"[0:v]fps={fps:g}:start_time=0,select='{sel}',settb=1/{fps:g},setpts=N[base];"
            + lay["graph"]
            + f";[v0]settb=1/{fps:g},setpts=N,"
            + (f"{captions.subtitles_filter(ass)},format=yuv420p[v]" if ass else "format=yuv420p[v]")
        )
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
        maps = ["-map", "[v]"]
        sound = None
        if info["has_audio"]:
            # cut the sound ourselves, never with ffmpeg's aselect (see avsync.py)
            sound = avsync.cut_audio(avsync.read_audio(src), frames, fps)
            cmd += ["-i", str(avsync.write_wav(tdir / "sound.wav", sound))]
            a = "[1:a]" + ("loudnorm=I=-14:TP=-1.5:LRA=11," if loudnorm else "") + "aresample=48000[a]"
            graph += ";" + a
            maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            maps += ["-an"]
        (tdir / "graph.txt").write_text(graph)  # kept for debugging
        cmd += ["-filter_complex", graph] + maps
        # high quality master: YouTube re-encodes anyway, and gives 1440p+ uploads its better codec
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-profile:v", "high", "-level:v", "5.1",
                "-pix_fmt", "yuv420p", "-r", f"{fps:g}",
                "-movflags", "+faststart", str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {r.stderr[-1500:]}")

    if sound is not None:
        try:
            off = avsync.check_render(dst, sound, sum(j - i for i, j in frames), fps)
        except avsync.OutOfSync as e:
            dst.unlink(missing_ok=True)
            raise SkipClip(f"voice and picture out of sync: {e}")
        log(f"Sync check passed, sound within {off * 1000:.0f} ms")

    final = probe(dst)["duration"]
    if final < min_seconds - 0.5:
        raise SkipClip(f"rendered only {final:.1f}s")
    from . import nsfw
    nsfw.check(dst)  # what is ON SCREEN, not just what is said (GTA 6 has nude NPCs)
    return {
        "path": dst,
        "transcript": kept_text or text,
        "words": out_words,
        "duration": round(final, 1),
        "layout": lay["mode"],
        "burned_captions": bool(burned),
        "captioned": bool(out_words and not burned and ass),
        "punch_ins": punches,
        "hook": seen["hook"] if seen else (ai or {}).get("hook", ""),
        "titles": seen["titles"] if seen else [],
        "what": seen["what"] if seen else "",
        "ai_score": (ai or {}).get("score"),
        "segments": segs,
        "peak_line": _peak_line(out_words, analyze.map_time(plan["peak"], segs) if plan["peak"] else None),
    }


def _peak_line(words: list[dict], peak: float | None) -> str:
    """The sentence said around the biggest reaction (used for quote titles)."""
    if not words:
        return ""
    t = peak if peak is not None else words[len(words) // 2]["s"]
    near = [w for w in words if t - 3.0 <= w["s"] <= t + 1.5]
    return " ".join(w["t"] for w in near).strip()
