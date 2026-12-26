"""Study branch only: public numbers of every Short we posted, next to its Twitch numbers. Read only, posts nothing."""
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys, state as st
keys.load_env()
from clipper.twitch import Twitch
from clipper.upload import youtube_client
yt, tw = youtube_client(), Twitch()
vids = {v["id"]: dict(v) for v in st.load()["videos"] if not v["id"].startswith("dry_")}
ids = list(vids)
for i in range(0, len(ids), 50):
    for x in yt.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids[i:i + 50])).execute()["items"]:
        s = x["statistics"]
        m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)/clip/([A-Za-z0-9_-]+)", x["snippet"]["description"])
        vids[x["id"]] |= {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                          "comments": int(s.get("commentCount", 0)), "dur": x["contentDetails"]["duration"],
                          "privacy": x["status"]["privacyStatus"], "tw": m[2] if m else None}
tws = {v["tw"]: v for v in vids.values() if v.get("tw")}
for i in range(0, len(tws), 100):
    for c in tw._get("/clips", {"id": list(tws)[i:i + 100]})["data"]:
        tws[c["id"]] |= {"tw_views": c["view_count"], "tw_title": c["title"], "tw_dur": c["duration"], "tw_made": c["created_at"]}
out = Path("previews"); out.mkdir(exist_ok=True)
json.dump({"now": time.time(), "videos": list(vids.values())}, open(out / "study.json", "w", encoding="utf-8"), ensure_ascii=False)
print(len(vids), "videos", sum("views" in v for v in vids.values()), "with numbers")
