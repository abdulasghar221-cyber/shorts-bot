"""Test branch only: what would the new titles and openings be for Shorts we already posted? Posts nothing."""
import contextlib, io, json, os, re, sys, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys, state as st
keys.load_env()
from clipper.analyze import SkipClip
from clipper.download import download_clip
from clipper.edit import render_short
from clipper.metadata import pretty_name
from clipper.twitch import Twitch
from clipper.upload import youtube_client
from main import NAME_HINT
N, OF = int(sys.argv[1]), int(sys.argv[2])
yt, tw = youtube_client(), Twitch()
vids = [v for v in st.load()["videos"] if v["lane"] in ("trending", "gta6", "streamers")][-48:][N::OF]
out = Path("out"); out.mkdir(exist_ok=True); rep = []
desc = {i["id"]: i["snippet"]["description"] for i in
        yt.videos().list(part="snippet", id=",".join(v["id"] for v in vids)).execute()["items"]}
for v in vids:
    said = io.StringIO()
    row = {"yt": v["id"], "old": v["title"]}; log = []
    try:
        m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)/clip/([A-Za-z0-9_-]+)", desc.get(v["id"], ""))
        c = tw._norm(tw._get("/clips", {"id": m[2]})["data"][0], False, m[1]); tw._finish([c])
        row["twitch"] = c["title"]
        name = pretty_name(c)
        src = download_clip(c["url"], Path("/tmp"), c["id"], c)
        t0 = time.time()
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
          info = render_short(src, out / f"{v['id']}.mp4", 1440, 2560, 45, 15, True, hint=f"{name}, {NAME_HINT}",
                            extra_text=c["title"], game=c["game_name"], clip={**c, "name": name}, log=lambda *a: log.append(" ".join(map(str, a))))
        row |= {"new": (info["titles"] or ["OLD WAY"])[0], "hook": info["hook"], "score": info["ai_score"], "what": info["what"],
                "from": info["segments"][0][0], "len": info["duration"], "layout": info["layout"], "sec": round(time.time() - t0)}
    except SkipClip as e:
        row["skip"] = str(e)
    except Exception as e:
        row["error"] = repr(e)[:1200]; traceback.print_exc()
    log += ["bot: " + x for x in said.getvalue().splitlines() if re.search("LLM model|failed|second look|speech", x)]
    row["log"] = [x for x in log if "title" in x or "AI" in x or "speech" in x or "bot:" in x]
    print(json.dumps(row, ensure_ascii=False), flush=True)
    rep.append(row)
json.dump(rep, open(out / f"titles{N}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
