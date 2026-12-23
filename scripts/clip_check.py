"""Test branch only: render a few named clips and check them. Posts nothing."""
import json, sys, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys, nsfw
from clipper.download import download_clip
from clipper.edit import render_short
from clipper.safety import thirsty_title
keys.load_env()
T = "https://www.twitch.tv/"
CLIPS = [
    ("jynxzi", T + "jynxzi/clip/DeterminedFurtiveEggplantNerfRedBlaster-X_lm5pyXD_cImjIt", "Chess"),
    ("cleavage", T + "yololaryy/clip/SleepyVivaciousLobsterNotATK-nu0OtRLXqIRQ5Skb", "Just Chatting"),
    ("cleavage2", T + "yololaryy/clip/HorriblePluckySmoothieSeemsGood-uXq3ta6fdJAdaPc-", "Just Chatting"),
]
out = Path("out"); out.mkdir(exist_ok=True); rep = []
for name, url, game in CLIPS:
    try:
        cid = url.split("/")[-1]
        clip = {"id": cid, "url": url, "title": "", "platform": "twitch"}
        src = download_clip(url, Path("/tmp"), cid, clip)
        info = render_short(src, out / f"check_{name}.mp4", 1440, 2560, 58, 12, True, game=game)
        hits, chest = nsfw.scan(Path(info["path"]))
        rep.append({"name": name, "layout": info.get("layout"), "burned": info.get("burned_captions"),
                    "nudity_hits": len(hits), "worst": max(hits, key=lambda h: h["score"], default=None),
                    "chest": round(chest, 2)})
    except Exception as e:
        rep.append({"name": name, "error": repr(e)[:300]}); traceback.print_exc()
    print(rep[-1], flush=True)
(out / "preview.json").write_text(json.dumps(rep, indent=1, default=str))
