"""Test branch only: redo the framing of our recent split Shorts and draw it. Posts nothing."""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys, reframe, state as st
from clipper.download import CLIP_FORMAT, _ydl
from clipper.upload import CLIP_RE, youtube_client

keys.load_env()
OUT = Path("previews/layout"); OUT.mkdir(parents=True, exist_ok=True)
yt = youtube_client()
pl = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
clip, tok = {}, None
for _ in range(3):
    r = yt.playlistItems().list(part="snippet", playlistId=pl, maxResults=50, pageToken=tok).execute()
    for it in r["items"]:
        m = re.search(r"https://\S*twitch\.tv/[A-Za-z0-9_]+/clip/[A-Za-z0-9_-]+", it["snippet"].get("description", ""))
        if m:
            clip[it["snippet"]["resourceId"]["videoId"]] = m.group(0)
    tok = r.get("nextPageToken")
    if not tok:
        break
vids = [v for v in st.load()["videos"] if str(v.get("layout", "")).startswith(("stack", "face")) and v["id"] in clip][-50:]
N = int(sys.argv[1])
NEW = ["AliveExcitedWasabiStoneLightning-M7M4Jn88mIk6gfg7", "AmazonianHonestTruffleDansGame-CJVlHHgkUZJ4QW3x", "AverageComfortableSkirretHeyGirl-YP6Dge7zCvqFSIZo", "CrepuscularDaintyMetalSuperVinlin--CqYKdgMt9KFYX4m", "DeterminedFurtiveEggplantNerfRedBlaster-X_lm5pyXD_cImjIt", "DignifiedInterestingDinosaurCharlieBitMe-9S4c8tRbMIg-L1ol", "HyperNiceCrabCoolStoryBro-hNhqQ-nAFlYxme-r", "MuddyRelievedEndiveOneHand-O5bB5WNffb58xlIr", "NastyKawaiiPorpoiseYee-WrJYlDudzrcwyzPZ", "RepleteMushySandpiperDoggo-VmyG7OVOhMamd6LI", "SincereRelievedBorkMau5-PdvqGGy6SOe2joAk", "SlipperyTangentialBisonBrokeBack-jmqmB-ADz-gglz4X", "SmoothRoughToothSaltBae--qjB6saDma_UHB2n", "SwissWrongMangoMingLee-qzg_74UZ5BpdklK3"]
vids = ([{"id": n, "layout": "new", "game": "Chess" if n.startswith(("Determined", "Amazonian")) else ""} for n in NEW] + vids)[N::16]
clip.update({n: "https://clips.twitch.tv/" + n for n in NEW})
VOCAB = """twitch followers follow following subscribe subscribed subscribers about share clip clips search browse views viewers
comments save download live chat schedule videos home shorts watch theater prime netflix ago gift sub subs bits get verified
raid settings playlist autoplay reply replies join kick youtube""".split()


def screen_words(fr):
    """Which player or website words are on screen, in how many of 4 frames."""
    import pytesseract
    c = {}
    for f in fr[2::4]:
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        found = set()
        for im in (g, cv2.bitwise_not(g)):
            im = cv2.resize(im, None, fx=1.5, fy=1.5)
            found |= {w.lower().strip(".,:;|()") for w in pytesseract.image_to_string(im, config="--psm 11").split()}
        for w in found & set(VOCAB):
            c[w] = c.get(w, 0) + 1
    return c



def one(v):
    try:
        src = _ydl({"format": CLIP_FORMAT, "outtmpl": f"/tmp/{v['id']}.%(ext)s"}, clip[v["id"]])
        a = reframe.analyze(src, v.get("game") or "")
        fr = reframe._sample_frames(src, 16)
        f = fr[len(fr) // 2].copy()
        H, W = f.shape[:2]
        info = {"id": v["id"], "who": v.get("streamer"), "game": v.get("game"), "was": v["layout"], "mode": a["mode"],
                "box": bool(a.get("cam_box")), "fw": round(a.get("face_w", 0) / W, 3), "gs": a.get("game_static"),
                "change": a.get("change"), "why": a.get("one_camera")}
        from clipper import analyze as an, burned, captions
        info["screen"] = screen_words(fr)
        if v["id"] in NEW:
            words, _ = captions.transcribe(an.decode_audio(src), "")
            info["burned"] = burned.detect(src, words)
        panel = np.zeros((480, 270, 3), np.uint8)
        if a["mode"] == "stack":
            top, (cw, ch, cx, cy), (gw, gh, gx, gy) = reframe.stack_rects(a, 1080, 1920)
            det = reframe._Faces(); hit = 0
            for g in fr:
                hit += any(b[2] >= 0.5 * a["face_w"] and b[0] < gx + gw and b[0] + b[2] > gx for b in det.detect(g))
            info["face_in_game"] = round(hit / len(fr), 2)
            th = top // 4
            panel[:th] = cv2.resize(f[cy:cy + ch, cx:cx + cw], (270, th))
            panel[th:] = cv2.resize(f[gy:gy + gh, gx:gx + gw], (270, 480 - th))
            cv2.rectangle(f, (gx, 4), (gx + gw, H - 4), (0, 0, 255), 6)
            cv2.rectangle(f, (cx, cy), (cx + cw, cy + ch), (0, 255, 0), 6)
        else:
            sp = a.get("span")
            if sp:  # same numbers as build()
                pad = W * 0.03; pw = min(W, max(sp[1] - sp[0] + 2 * pad, H * 0.9))
                x0 = int(min(max((sp[0] + sp[1]) / 2 - pw / 2, 0), W - pw)); ph = int(270 * H / pw)
                info["span"] = [round(q / W, 2) for q in sp]
            cw = int(H * 9 / 16); x = int(min(max(a.get("face_x", W / 2) - cw / 2, 0), W - cw))
            panel = cv2.resize(f[:, x:x + cw], (270, 480))
            if sp:
                panel = cv2.GaussianBlur(panel, (0, 0), 12); y = (480 - ph) // 2
                panel[y:y + ph] = cv2.resize(f[:, x0:x0 + int(pw)], (270, ph))
        tile = np.zeros((520, 900, 3), np.uint8)
        tile[:480, :270] = panel
        tile[60:60 + 349, 275:895] = cv2.resize(f, (620, 349))
        cv2.putText(tile, f"{v['id']} {v.get('streamer')} {a['mode']} box{int(info['box'])} fw{info['fw']} gs{info['gs']} f{info.get('face_in_game')}",
                    (5, 508), 0, 0.6, (255, 255, 255), 1)
        return info, tile
    except Exception as e:
        return {"id": v["id"], "error": str(e)[:150]}, None


with ThreadPoolExecutor(2) as ex:
    res = list(ex.map(one, vids))
json.dump([r[0] for r in res], open(OUT / f"info{N}.json", "w"), indent=0, default=float)
tiles = [t for _, t in res if t is not None]
for i in range(0, len(tiles), 6):
    part = tiles[i:i + 6] + [np.zeros((520, 900, 3), np.uint8)] * (6 - len(tiles[i:i + 6]))
    cv2.imwrite(str(OUT / f"s{N}.jpg"), cv2.resize(np.vstack([np.hstack(part[k:k + 2]) for k in (0, 2, 4)]), None, fx=.75, fy=.75), [1, 82])
