"""Ranking compilations: "Ranking Kai Cenat's Top Moments This Week".

Research (docs/style_guide.md) found ranking and compilation Shorts among the biggest in the
niche (5M to 127M views). This builds one from our own Twitch clips: the streamer with the
strongest week, their best 4 distinct moments, each cut to its peak (about 12 s), counted
down from #4 to #1 so the best moment comes last and viewers stay to the end.
Every clip goes through the same edit and safety checks as a single clip.
"""
import subprocess
import time
from pathlib import Path

from .analyze import SkipClip
from .captions import FONT_DIR
from .metadata import hashtag_line

FONT = FONT_DIR / "Anton-Regular.ttf"


def pick_streamer(clips: list[dict], state: dict, boost: dict, name_of, cooldown_days: float = 3) -> tuple:
    """(streamer name, their clips by score) for the streamer with the strongest week who has
    not had a ranking recently and has enough distinct moments."""
    recent = {v.get("streamer") for v in state["videos"]
              if v["lane"] == "ranking" and time.time() - v["ts"] < cooldown_days * 86400}
    groups: dict = {}
    for c in clips:
        groups.setdefault(name_of(c), []).append(c)
    best, best_score = None, 0.0
    for name, cs in groups.items():
        if name in recent or len(cs) < 4:
            continue
        cs.sort(key=lambda c: -c.get("score", c["views"]))
        score = sum(c.get("score", c["views"]) for c in cs[:4]) * boost.get(name, 1.0)
        if score > best_score:
            best, best_score = name, score
    return (best, groups[best]) if best else (None, [])


def _escape(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", r"\:")


def assemble(parts: list[Path], dst: Path, width: int, height: int) -> float:
    """Join the ranked parts (already in #N..#1 order) and stamp a big rank number on each."""
    starts, t = [], 0.0
    for p in parts:
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(p)], capture_output=True, text=True).stdout.strip())
        starts.append((t, d))
        t += d
    dst.parent.mkdir(parents=True, exist_ok=True)
    k = width / 1080
    n = len(parts)
    stamps = []
    for i, (s, _) in enumerate(starts):
        rank = n - i
        stamps.append(
            f"drawtext=fontfile='{_escape(FONT)}':text='#{rank}':fontsize={int(230 * k)}:fontcolor=0xFFE600:"
            f"borderw={int(12 * k)}:bordercolor=black:x=(w-text_w)/2:y=h*0.06:"
            f"enable='between(t,{s:.2f},{s + 1.4:.2f})'"
        )
    # concat FILTER, not the file list: it lines sound and picture up again at the start of every part
    joined = "".join(f"[{i}:v:0][{i}:a:0]" for i in range(n)) + f"concat=n={n}:v=1:a=1[j][a]"
    graph = f"{joined};[j]{','.join(stamps) if stamps else 'null'}[v]"
    r = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *[x for p in parts for x in ("-i", str(p))],
         "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-profile:v", "high", "-level:v", "5.1",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(dst)],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"ranking assemble failed: {r.stderr[-800:]}")
    return t


def build(name: str, clips: list[dict], work: Path, out: Path, cfg: dict, download, render, hint: str,
          want: int = 4) -> dict:
    """Render the best `want` moments (skipping any that fail checks) and assemble the countdown."""
    v = cfg["video"]
    good, bad = [], []
    for c in clips:
        if len(good) >= want:
            break
        try:
            src = download(c["url"], work, c["id"], c)
            info = render(src, work / f"rank_{c['id']}.mp4", v["width"], v["height"], 13.0, 7.0,
                          v["loudness_normalize"], hint=hint, extra_text=c["title"], fps_out=30.0)
            good.append((c, info))
        except SkipClip as e:
            print(f"[ranking] skipped {c['id']}: {e}")
            bad.append(c["id"])
        except Exception as e:
            print(f"[ranking] failed on {c['id']}: {e}")
    if len(good) < 3:
        e = SkipClip(f"only {len(good)} usable moments for {name}")
        e.rejected = bad  # the caller remembers these, so the next run does not download them again
        raise e
    # countdown: weakest first, the most viewed moment last
    good.sort(key=lambda ci: ci[0].get("score", ci[0]["views"]))
    total = assemble([info["path"] for _, info in good], out, v["width"], v["height"])
    return {"path": out, "duration": round(total, 1), "clips": [c for c, _ in good], "layout": "ranking",
            "transcript": " ".join(i["transcript"] for _, i in good)[:600]}


def metadata(name: str, clips: list[dict], base_tags: list[str], hashtag: str) -> dict:
    title = f"Ranking {name}'s Top Moments This Week 😭"
    lines = [f"Ranking {name}'s most clipped moments from this week on Twitch.", ""]
    for i, c in enumerate(reversed(clips), 1):
        lines.append(f"#{i}: {c['url']}")
    lines += ["", f"All clips from {name}'s Twitch stream: https://twitch.tv/{clips[0]['streamer_login']}", "",
              hashtag_line([hashtag, "#Twitch", "#Ranking"], "ranking")]
    tags = list(dict.fromkeys(base_tags + [name, f"{name} clips", "ranking", "top moments"]))
    return {"title": title, "short_title": title, "description": "\n".join(lines), "tags": tags,
            "title_source": "ranking"}
