"""Clipping campaign footage from Google Drive (Whop Content Rewards, Clip Farm and similar).

Campaigns that pay per view share their raw episodes as a public Google Drive folder or file link.
GitHub downloads those directly (YouTube blocks GitHub's servers, Drive does not), so this lane runs
fully in the cloud. You join the campaign and list it in config.yaml under the `campaigns` lane:

  - name: Show Name                      shown on the clip and in the description
    drive: https://drive.google.com/drive/folders/...   or a single file link
    credit: "the exact credit line the campaign asks for"
    caption: "text the campaign requires in the description"   (optional)
    hashtags: ["#ShowName"]              (optional)
    source_url: https://www.youtube.com/@ShowHandle             (optional, "Full episode" link)

There is no "most replayed" graph for raw footage, so each new episode is transcribed once (fast
small model) and the AI picks the best moments in 6 minute windows. The picks are kept in the bot
state, so later runs only download the episode again to cut the next moment.
"""
import re
import subprocess
import time
from pathlib import Path

from . import moments

VIDEO_EXT = (".mp4", ".mov", ".mkv", ".m4v", ".webm")
WINDOW = 360          # seconds of transcript the AI looks at per question
SCAN_MODEL = "base.en"
PAD = 10               # seconds kept around the AI's pick so the editor can trim cleanly


def _file_id(link: str) -> str | None:
    m = re.search(r"/file/d/([\w-]{20,})|[?&]id=([\w-]{20,})", link or "")
    return (m.group(1) or m.group(2)) if m else None


def list_videos(link: str) -> list[tuple[str, str]]:
    """[(drive file id, file name)] of the videos behind a public folder or file link."""
    import gdown

    fid = _file_id(link)
    if fid:
        return [(fid, "")]
    files = gdown.download_folder(url=link, skip_download=True, quiet=True, use_cookies=False) or []
    out = [(f.id, Path(f.path).name) for f in files if Path(f.path).suffix.lower() in VIDEO_EXT]
    return sorted(out, key=lambda x: x[1])


_SHARED = {}  # episode id -> (secret name, file name) for footage on a Frame.io share page


def fetch(fid: str, out_dir) -> Path:
    """The whole episode, downloaded once per run into the work folder."""
    if fid in _SHARED:
        from . import frameio
        return frameio.fetch(*_SHARED[fid], out_dir)
    import gdown

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in out_dir.glob(f"drive_{fid}.*"):
        if p.stat().st_size > 1_000_000:
            return p
    path = out_dir / f"drive_{fid}.mp4"
    got = gdown.download(id=fid, output=str(path), quiet=True, use_cookies=False)
    if not got or not path.exists() or path.stat().st_size < 1_000_000:
        raise RuntimeError("Drive download failed (is the link shared as 'anyone with the link'?)")
    return path


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True).stdout.strip()
    return float(out or 0)


def scan(path: Path, per_episode: int = 4, log=print) -> list[dict]:
    """Best moments of a whole episode: [{"start", "end", "score", "hook", "reason"}], best first."""
    from faster_whisper import WhisperModel

    from . import analyze

    model = WhisperModel(SCAN_MODEL, device="cpu", compute_type="int8")
    audio = analyze.decode_audio(path)  # ffmpeg decode, same as the clip lanes
    segs, _ = model.transcribe(audio, language="en", vad_filter=True, condition_on_previous_text=False,
                               beam_size=1)
    lines = [(float(s.start), s.text.strip()) for s in segs if s.text.strip()]
    dur = _duration(path)
    log(f"Scanned {dur / 60:.0f} min episode, {len(lines)} transcript lines")
    found = []
    skip_until = max(60.0, dur * 0.03)  # intros and ad reads
    t = skip_until
    while t < dur * 0.97:
        chunk = [x for x in lines if t <= x[0] < t + WINDOW]
        if len(chunk) >= 15:
            d = moments.ask(chunk, 25, 55, log)
            if d is None:  # free AI limits are per minute: wait and ask once more
                time.sleep(45)
                d = moments.ask(chunk, 25, 55, log)
            if d and d["score"] >= moments.MIN_SCORE and 15 <= d["end"] - d["start"] <= 70 \
                    and t - 5 <= d["start"] < d["end"] <= t + WINDOW + 30:
                found.append(d)
            elif d:
                log(f"Skipped window at {t:.0f}s: {d['start']:.0f}s to {d['end']:.0f}s, "
                    f"score {d['score']}/10, {d['reason'][:120]}")
        t += WINDOW
    found.sort(key=lambda d: -d["score"])
    log(f"AI found {len(found)} good moments: " + ", ".join(f"{d['start']:.0f}s {d['score']}/10" for d in found))
    return found[:per_episode]


def find_moments(lane_cfg: dict, state: dict, work, blocklist=None, log=print) -> list[dict]:
    """Clip candidates from every campaign, best first. New episodes are scanned (at most
    `scans_per_run` per run, they take minutes); picks are cached in state["drive"]."""
    cache = state.setdefault("drive", {})
    scans, budget = 0, lane_cfg.get("scans_per_run", 1)
    block = {b.lower() for b in (blocklist or [])}
    out = []
    for camp in lane_cfg.get("campaigns") or []:
        name, link = camp.get("name", "").strip(), camp.get("drive", "").strip()
        if camp.get("clips") and name.lower() not in block:
            out += ready_clips(camp)
            continue
        eps = {}
        if camp.get("link_env"):
            eps = {f"fio_{re.sub(r'[^A-Za-z0-9]+', '_', x['file'])}": x for x in camp["episodes"]}
            _SHARED.update({fid: (camp["link_env"], x["file"]) for fid, x in eps.items()})
        if not name or not (link or eps) or name.lower() in block:
            continue
        try:
            videos = [(fid, x["title"]) for fid, x in eps.items()] or list_videos(link)
        except Exception as e:
            log(f"Campaign {name}: Drive listing failed: {str(e)[:150]}")
            continue
        for fid, fname in videos:
            if fid not in cache:
                if scans >= budget:
                    continue
                scans += 1
                try:
                    cache[fid] = scan(fetch(fid, work), lane_cfg.get("moments_per_episode", 4), log)
                except Exception as e:
                    log(f"Campaign {name}: episode {fid} failed: {str(e)[:150]}")
                    continue
            for d in cache[fid]:
                s, e = max(0.0, d["start"] - PAD), d["end"] + PAD
                out.append({
                    "id": f"gd_{fid}_{int(d['start'])}",
                    "url": camp.get("source_url") or "",
                    "title": fname if eps else Path(fname).stem.replace("_", " ") if fname else name,
                    "guest": eps[fid]["guest"] if eps else "",
                    "views": 0,
                    "duration": round(e - s, 1),
                    "streamer": name,
                    "streamer_login": f"drive_{re.sub(r'[^a-z0-9]', '', name.lower())}",
                    "channel_url": camp.get("source_url") or "",
                    "game_id": "", "game_name": "Podcast", "creator": "", "created_at": "",
                    "permitted": True, "language": "en",
                    "video_id": fid, "vod_offset": d["start"],
                    "platform": "drive",
                    "file_id": fid,
                    "section": (round(s, 1), round(e, 1)),
                    "license": "program",
                    "program": camp,
                    "score": d["score"],
                    "hook": d.get("hook", ""),
                    # the scan's pick, in seconds from the start of the cut section
                    "pick": {**d, "start": round(d["start"] - s, 2), "end": round(d["end"] - s, 2)},
                })
    out.sort(key=lambda m: -m["score"])
    return out


def ready_clips(camp: dict) -> list[dict]:
    """Campaigns that hand out finished clips: each one is listed in config.yaml with a direct link,
    the parts to keep, the hook, title and caption, all checked by hand against the campaign rules."""
    name, out = camp["name"].strip(), []
    for i, c in enumerate(camp["clips"]):
        out.append({
            "id": f"camp_{c['id']}", "url": "", "title": c["title"], "views": 0,
            "duration": round(sum(b - a for a, b in c["parts"]), 1),
            "streamer": name, "streamer_login": f"camp_{re.sub(r'[^a-z0-9]', '', name.lower())}",
            "channel_url": "", "game_id": "", "game_name": "Podcast", "creator": "", "created_at": "",
            "permitted": True, "language": "en", "platform": "drive", "license": "program", "program": camp,
            "direct": c["url"], "ready": c, "score": 100 - i,
            "exact": {"parts": c["parts"], "screens": c.get("screens"), "hook": c["hook"], "fix": camp.get("fix")},
        })
    return out


def download_ready(m: dict, out_dir) -> Path:
    import requests

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{m['id']}.mp4"
    with requests.get(m["direct"], stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    if _duration(dst) < max(b for _, b in m["ready"]["parts"]) - 0.1:
        raise RuntimeError("campaign clip is missing or shorter than expected")
    return dst


def download_section(m: dict, out_dir) -> Path:
    """Cut the moment out of the episode (re-encoded so the cut lands on the exact frame)."""
    if m.get("direct"):
        return download_ready(m, out_dir)
    src = fetch(m["file_id"], out_dir)
    s, e = m["section"]
    dst = Path(out_dir) / f"{m['id']}.mp4"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{s:.2f}", "-i", str(src), "-t", f"{e - s:.2f}",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                        "-af", "aresample=async=1:first_pts=0", "-c:a", "aac", "-b:a", "192k",
                        str(dst)], capture_output=True, text=True)
    if r.returncode != 0 or not dst.exists():
        raise RuntimeError(f"cutting the episode failed: {r.stderr[-300:]}")
    return dst
