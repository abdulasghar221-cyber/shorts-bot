"""Counts fresh Twitch clips for different settings. Posts nothing. Prints GitHub notices."""
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys, state as st
from clipper.twitch import Twitch, _length_ok, _since, dedupe_moments, moment_keys, score

keys.load_env()
tw, seen = Twitch(), st.load()["seen"]


def pages(params, n=10):
    out, cur = [], None
    for _ in range(n):
        d = tw._get("/clips", {**params, "first": 100, **({"after": cur} if cur else {})})
        out += d.get("data", [])
        cur = (d.get("pagination") or {}).get("cursor")
        if not cur:
            break
    return out


def count(raw):
    ok = [tw._norm(c, False) for c in raw if c.get("language", "").startswith("en")
          and _length_ok(c, {"min_clip_seconds": 15, "max_clip_seconds": 60})]
    for c in ok:
        c["score"] = score(c)
    ok = [c for c in dedupe_moments(ok) if c["id"] not in seen and not any(k in seen for k in moment_keys(c))]
    return "/".join(str(sum(c["views"] >= v for c in ok)) for v in (50, 100, 200, 300, 500, 1000))


lines = []
GAMES = ["Grand Theft Auto VI", "Just Chatting", "Grand Theft Auto V", "Fortnite", "VALORANT", "Minecraft",
         "League of Legends", "Counter-Strike", "Marvel Rivals", "Roblox", "ROBLOX", "Call of Duty: Warzone",
         "Apex Legends", "Overwatch 2", "IRL", "Tom Clancy's Rainbow Six Siege X", "ARC Raiders", "Dead by Daylight",
         "World of Warcraft", "Elden Ring", "Rust", "Chess", "Special Events", "Games + Demos"]
for g in GAMES:
    for gid in tw.game_ids([g]):
        raw = pages({"game_id": gid, "started_at": _since(24)})
        lines.append(f"{g}: raw {len(raw)}, new {count(raw)}")
mid = len(lines)
print("::notice title=games24h 50/100/200/300/500/1000::" + " | ".join(lines))
NAMES = """ishowspeed kaicenat jynxzi caseoh_ zackrawrr xqc hasanabi stableronaldo lacy sketch plaqueboymax duke
agent00 jasontheween yourragegaming fanum loltyler1 summit1g shroud tarik moistcr1tikal ludwig valkyrae pokimane
timthetatman nickmercs cohhcarnage lirik sodapoppin mizkif emiru extraemily nmplol fuslie lilypichu quarterjade
disguisedtoast sypherpk clix ninja typicalgamer ohnepixel tenz sykkuno northernlion squeex jerma985
marlon silky rayasianboy yugi2x theburntpeanut_ joe_bartolozzi""".split()
rows = []
for login, u in tw.user_ids(NAMES).items():
    raw = pages({"broadcaster_id": u["id"], "started_at": _since(24)}, 3)
    rows.append(f"{login} {count(raw)}")
print("::notice title=streamers24h::" + " | ".join(rows))
