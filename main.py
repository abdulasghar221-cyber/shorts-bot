"""Multi lane Shorts bot. Runs clip lanes and AI story lanes, tracks which wins."""
import argparse
import json
import shutil
import re
import sys
import time
import tempfile
from pathlib import Path

import yaml

from clipper import keys, lanes as lanes_mod, state as st
from clipper.analyze import SkipClip
from clipper.edit import render_short
from clipper.metadata import NAMES, make_metadata, make_story_metadata, pretty_name

ROOT = Path(__file__).resolve().parent
MAX_FAILS = 3
# the monthly trend check picks the length bucket that holds attention best (clipper/trends.py)
LENGTH_TARGET = {"15 to 25s": 22.0, "25 to 35s": 30.0, "35s+": 40.0}
NAME_HINT = ", ".join(sorted(set(NAMES.values()))) + ", chat, stream"


def load_config(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def edit_only(args, cfg) -> int:
    v = cfg["video"]
    out = Path(args.out_dir) / (Path(args.edit_only).stem + "_short.mp4")
    res = render_short(Path(args.edit_only), out, v["width"], v["height"], cfg["upload"]["max_seconds"],
                       v.get("min_seconds", 12), v["loudness_normalize"], hint=NAME_HINT)
    print(f"Wrote {out}: {res['duration']}s, layout {res['layout']}")
    return 0


def _moment_seen(clip: dict, state: dict) -> bool:
    from clipper.twitch import moment_keys

    return any(k in state["seen"] for k in moment_keys(clip))


def _streamer_full(clip: dict, cfg: dict, state: dict, ctx: dict) -> bool:
    """Has this run already made its share of Shorts from this streamer?"""
    cap = cfg["upload"].get("max_per_streamer")
    name = pretty_name(clip).lower()
    return bool(cap) and sum(1 for v in state["videos"] if v["ts"] >= ctx["started"]
                             and v.get("streamer", "").lower() == name) >= cap


# one produce function per lane type. Each returns (short_path, meta, synthetic, clip or None, info) or None.
def produce_clip(lane_name, lane_cfg, cfg, state, ctx):
    from clipper.download import download_clip
    from clipper.watch import NoAI

    cap = lane_cfg.get("daily_cap")
    if cap and not ctx["dry_run"] and sum(
            1 for v in state["videos"] if v["lane"] == lane_name and time.time() - v["ts"] < 86400) >= cap:
        print(f"[{lane_name}] daily cap {cap} reached")
        return None
    if "clips" not in ctx:
        ctx["clips"] = {}
    if lane_name not in ctx["clips"]:
        source = lane_cfg.get("source", "twitch")
        try:
            if source == "kick":
                from clipper import kick
                found = kick.find_clips(lane_cfg, cfg.get("blocklist", []))
            elif source == "drive":
                from clipper import drive
                found = drive.find_moments(lane_cfg, state, ctx["work"], cfg.get("blocklist", []))
            elif source == "youtube":
                from clipper import podcasts
                found = podcasts.find_moments(lane_cfg, cfg.get("blocklist", []))
            else:
                found = ctx["twitch"]().find_clips(lane_cfg, cfg.get("blocklist", []))
        except Exception as e:
            print(f"[{lane_name}] {source} failed, skipping lane this run: {e}", file=sys.stderr)
            ctx["clips"][lane_name] = []
            return None
        fresh = [
            c for c in found
            if c["id"] not in state["seen"] and not _moment_seen(c, state)
            and state["fails"].get(c["id"], 0) < MAX_FAILS
        ]
        # variety: streamers we posted in the last 24 h go to the back of the line
        recent = st.recent_streamers(state)
        boost = st.load_streamer_weights()  # from the daily report: streamers whose Shorts get views
        games = st.load_trend_weights().get("game", {})  # from the monthly trend check
        favorites = {f.lower() for f in lane_cfg.get("favorites") or []}
        push = lane_cfg.get("favorite_boost", 1)
        fresh.sort(key=lambda c: (pretty_name(c) in recent, -c.get("score", c["views"]) * boost.get(pretty_name(c), 1.0)
                                  * games.get(c.get("game_name") or "", 1.0)
                                  * (push if pretty_name(c).lower() in favorites else 1)))
        ctx["clips"][lane_name] = fresh
        print(f"[{lane_name}] {len(found)} candidate clips, {len(fresh)} new")
    queue = ctx["clips"][lane_name]
    v = cfg["video"]
    while queue:
        clip = queue.pop(0)
        if _streamer_full(clip, cfg, state, ctx):
            continue  # not marked as seen: the next run may still use it
        print(f"[{lane_name}] trying {clip['id']} {pretty_name(clip)} {clip['views']} views "
              f"{clip['duration']:.0f}s: {clip['title']!r}")
        try:
            podcast = clip.get("platform") in ("youtube", "drive")
            if clip.get("platform") == "drive":
                from clipper import drive
                src = drive.download_section(clip, ctx["work"])
            elif podcast:
                from clipper import podcasts
                src = podcasts.download_section(clip, ctx["work"])
            else:
                src = download_clip(clip["url"], ctx["work"], clip["id"], clip)
            info = render_short(
                src, ctx["out"] / f"{lane_name}_{clip['id']}.mp4", v["width"], v["height"],
                cfg["upload"]["max_seconds"], v.get("min_seconds", 12), v["loudness_normalize"],
                hint=f"{pretty_name(clip)}, {NAME_HINT}",
                # "Episode 289" is how podcasts name uploads, not a sign of watching someone's show
                extra_text=re.sub(r"\bepisodes?\b", "", clip["title"], flags=re.I) if podcast else clip["title"],
                target_seconds=LENGTH_TARGET.get(st.load_trend_weights().get("length", ""), 34.0),
                layout="podcast" if podcast else "",
                label=(clip.get("program") or {}).get("label") or pretty_name(clip) if podcast else "",
                pick=clip.get("pick"), exact=clip.get("exact"),
                game=clip.get("game_name") or "",
                clip=None if podcast else {**clip, "name": pretty_name(clip), "min_score": lane_cfg.get("min_score")},
            )
            meta = make_metadata(clip, cfg["tags"], info["transcript"], info["peak_line"],
                                 titles=info.get("titles"))
            return info["path"], meta, False, clip, info
        except NoAI as e:
            # never a Short with a guessed title: every clip stays for the next run
            print(f"[{lane_name}] stopping this lane for now, {e}")
            queue.clear()
            return None
        except SkipClip as e:
            print(f"[{lane_name}] skipped {clip['id']} for good: {e}")
            st.mark_seen(state, clip["id"])  # never look at it again
        except Exception as e:
            print(f"[{lane_name}] failed on {clip['id']}: {e}", file=sys.stderr)
            state["fails"][clip["id"]] = state["fails"].get(clip["id"], 0) + 1
    return None


def produce_story(lane_name, lane_cfg, cfg, state, ctx):
    from clipper import higgsfield, render_story, story

    from clipper import llm

    if not render_story.source_for(lane_cfg):
        print(f"[{lane_name}] no video source (PIXABAY_API_KEY or Higgsfield keys), skipping")
        return None
    if not llm.available():
        print(f"[{lane_name}] no AI writer key (GROQ_API_KEY or GEMINI_API_KEY), skipping")
        return None
    cap = lane_cfg.get("daily_cap", 1)
    used = st.ai_runs_last_24h(state, lane_name)
    free_preview = ctx["dry_run"] and render_story.source_for(lane_cfg) != "higgsfield"
    if used >= cap and not free_preview:  # free previews cost nothing, real posts stay capped
        print(f"[{lane_name}] daily cap reached ({used}/{cap} paid generations in 24h, previews count too)")
        return None
    try:
        s = story.generate(lane_cfg, st.recent_titles(state, lane_name),
                           stock=render_story.source_for(lane_cfg) == "stock")
        print(f"[{lane_name}] story: {s['title']} ({s['format']}, {s['words']} words)")
        # count the spend before calling the paid API, so a crash can never skip the cap
        st.record_ai_run(state, lane_name)
        ctx["ai_spent"] = render_story.source_for(lane_cfg) == "higgsfield"
        # a different voice than the last story, so the channel does not sound like one robot
        import random
        pool = lane_cfg.get("voices") or ["am_michael"]
        last = state.setdefault("last_voice", {}).get(lane_name)
        voice = random.choice([v for v in pool if v != last] or pool)
        short = render_story.render(
            s, {**lane_cfg, "voice": voice}, ctx["out"] / f"{lane_name}_{abs(hash(s['title'])) % 10**8}.mp4",
            cfg["upload"]["max_seconds"],
        )
        meta = make_story_metadata(s, cfg["tags"], lane_name)
        state["last_voice"][lane_name] = voice
        return short, meta, True, None, {"layout": "ai", "voice": voice,
                                                      "duration": render_story.media.duration(short)}
    except Exception as e:
        print(f"[{lane_name}] story failed, nothing posted: {e}", file=sys.stderr)
        return None


def produce_ranking(lane_name, lane_cfg, cfg, state, ctx):
    """Weekly countdown of one streamer's top moments, built from our own Twitch clips."""
    import time as _t

    from clipper import ranking
    from clipper.download import download_clip
    from clipper.metadata import HASHTAG

    cap = lane_cfg.get("daily_cap", 1)
    if sum(1 for v in state["videos"] if v["lane"] == lane_name and _t.time() - v["ts"] < 86400) >= cap:
        print(f"[{lane_name}] daily cap {cap} reached")
        return None
    if ctx.get("ranking_failed"):  # 30 Dec 2026: one run downloaded the same 5 bad clips 24 times
        return None
    source = {**cfg["lanes"][lane_cfg.get("streamers_from", "streamers")], **lane_cfg.get("twitch", {})}
    try:
        found = ctx["twitch"]().find_clips(source, cfg.get("blocklist", []))
    except Exception as e:
        print(f"[{lane_name}] Twitch failed: {e}", file=sys.stderr)
        return None
    fresh = [c for c in found if c["id"] not in state["seen"] and not _moment_seen(c, state)]
    name, clips = ranking.pick_streamer(fresh, state, st.load_streamer_weights(), pretty_name)
    if not name:
        print(f"[{lane_name}] no streamer with 4+ fresh moments this week")
        return None
    print(f"[{lane_name}] ranking {name} from {len(clips)} clips")
    try:
        info = ranking.build(name, clips, ctx["work"], ctx["out"] / f"{lane_name}_{name.replace(' ', '')}.mp4", cfg,
                             download_clip, render_short, hint=f"{name}, {NAME_HINT}")
    except SkipClip as e:
        print(f"[{lane_name}] {e}, no ranking in this run")
        ctx["ranking_failed"] = True
        for clip_id in getattr(e, "rejected", []):
            st.mark_seen(state, clip_id)
        return None
    meta = ranking.metadata(name, info["clips"], cfg["tags"], HASHTAG.get(name, "#Twitch"))
    return info["path"], meta, False, info["clips"][-1], info


def produce_choice(lane_name, lane_cfg, cfg, state, ctx):
    """'You Decide' series: the next part of a series whose votes are in, else a new Part 1."""
    import random

    from clipper import choice, llm, render_choice, stock
    from clipper.metadata import make_choice_metadata

    if not stock.available() or not llm.available():
        print(f"[{lane_name}] needs PIXABAY_API_KEY and a writer key, skipping")
        return None
    cap = lane_cfg.get("daily_cap", 2)
    if st.ai_runs_last_24h(state, lane_name) >= cap and not ctx["dry_run"]:
        print(f"[{lane_name}] daily cap reached ({cap})")
        return None
    last = int(lane_cfg.get("parts", 3))
    try:
        series = choice.due(state, lane_cfg.get("vote_hours", 20))
        if series:
            prev = series["parts"][-1]
            if str(prev["video"]).startswith("dry_"):
                votes = {"A": 41, "B": 97}  # preview only: made up votes, never posted
            else:
                votes = choice.count_votes(ctx["yt"], prev["video"], prev["options"])
            pick = choice.winner(votes)
            print(f"[{lane_name}] votes on part {prev['part']} of {series['title']!r}: {votes}, going with {pick}")
            s = choice.next_part(series, pick, votes)
        else:
            if len(choice.open_series(state)) >= lane_cfg.get("max_open", 2):
                print(f"[{lane_name}] {lane_cfg.get('max_open', 2)} series waiting on votes, no new one yet")
                return None
            s = choice.first_part(st.recent_titles(state, lane_name), last)
        print(f"[{lane_name}] part {s['part']}/{s['last']}: {s['title']} ({s['words']} words)")
        st.record_ai_run(state, lane_name)
        pool = lane_cfg.get("voices") or ["am_michael"]
        voice = series.get("voice") if series and series.get("voice") else random.choice(pool)
        short = render_choice.render(s, {**lane_cfg, "voice": voice},
                                     ctx["out"] / f"{lane_name}_{abs(hash(s['title'] + str(s['part']))) % 10**8}.mp4",
                                     cfg["upload"]["max_seconds"])
        meta = make_choice_metadata(s, cfg["tags"], lane_name, series)
        return short, meta, True, None, {"layout": "ai", "voice": voice, "duration": s["duration"],
                                         "choice": {"series": series["id"] if series else None, "story": s,
                                                    "voice": voice}}
    except Exception as e:
        print(f"[{lane_name}] choice video failed, nothing posted: {e}", file=sys.stderr)
        return None


def _record_choice(state: dict, video_id: str, info: dict, dry_run: bool) -> None:
    from clipper import choice

    c = (info or {}).get("choice")
    if not c:
        return
    if c["series"]:
        ser = next((x for x in state.get("series", []) if x["id"] == c["series"]), None)
        if not ser:
            return
        choice.add_part(ser, video_id, c["story"])
    else:
        choice.start(state, video_id, c["story"])
        ser = state["series"][-1]
        ser["voice"] = c["voice"]  # every part keeps the same narrator
    if dry_run:  # preview: let the next render continue this series right away
        ser["parts"][-1]["ts"] -= 30 * 3600


def produce_toon(lane_name, lane_cfg, cfg, state, ctx):
    """AI animated story with people: fixed cast, narrator plus character voices, moving shots."""
    import random

    from clipper import imagegen, llm, render_toon, toon

    if not imagegen.available() or not llm.available():
        print(f"[{lane_name}] needs CF_ACCOUNT_ID + CF_API_TOKEN (free Cloudflare) and a writer key, skipping")
        return None
    cap = lane_cfg.get("daily_cap", 2)
    if st.ai_runs_last_24h(state, lane_name) >= cap and not ctx["dry_run"]:
        print(f"[{lane_name}] daily cap reached ({cap})")
        return None
    try:
        s = toon.generate(st.recent_titles(state, lane_name))
        print(f"[{lane_name}] story: {s['title']} ({len(s['shots'])} shots, {s['words']} words, "
              f"cast {', '.join(c['name'] for c in s['cast'])})")
        st.record_ai_run(state, lane_name)
        pool = lane_cfg.get("voices") or ["bm_george"]
        last = state.setdefault("last_voice", {}).get(lane_name)
        voice = random.choice([v for v in pool if v != last] or pool)
        short = render_toon.render(s, {**lane_cfg, "voice": voice},
                                   ctx["out"] / f"{lane_name}_{abs(hash(s['title'])) % 10**8}.mp4",
                                   cfg["upload"]["max_seconds"])
        meta = make_story_metadata(s, cfg["tags"], lane_name)
        state["last_voice"][lane_name] = voice
        return short, meta, True, None, {"layout": "ai", "voice": voice, "duration": s["duration"]}
    except Exception as e:
        print(f"[{lane_name}] animated story failed, nothing posted: {e}", file=sys.stderr)
        return None


PRODUCERS = {"clips": produce_clip, "story": produce_story, "ranking": produce_ranking, "choice": produce_choice,
             "toon": produce_toon}


def run(args, cfg) -> int:
    state = st.load()
    weights = st.load_weights()
    up = cfg["upload"]
    budget = min(up["max_per_run"], up["max_per_day"] - st.uploads_last_24h(state))
    # the workflow checks in every hour (GitHub drops many scheduled runs); post only when the
    # last upload is old enough, so 6 a day still land spread across the day
    gap_h = up.get("min_gap_hours", 3.5)
    last = max(state["uploads"], default=0)
    if not args.dry_run and time.time() - last < gap_h * 3600:
        print(f"Last upload {(time.time() - last) / 3600:.1f}h ago, waiting for {gap_h}h. Nothing to do.")
        return 0
    if args.dry_run:
        budget = args.count or up["max_per_run"]
    if budget <= 0:
        print("Daily upload cap reached. Nothing to do.")
        return 0

    ctx = {"out": Path(args.out_dir), "work": Path(tempfile.mkdtemp(prefix="shorts_")), "dry_run": args.dry_run,
           "started": time.time()}
    _tw = {}

    def twitch():
        if "t" not in _tw:
            from clipper.twitch import Twitch
            _tw["t"] = Twitch()
        return _tw["t"]

    ctx["twitch"] = twitch

    yt = None
    if not args.dry_run:
        from clipper.upload import posted_clip_ids, upload_video, youtube_client
        yt = youtube_client()
        try:
            posted = posted_clip_ids(yt)
            new = [c for c in posted if c not in state["seen"]]
            for c in posted:
                st.mark_seen(state, c)
            print(f"{len(posted)} clips already on the channel" + (f", {len(new)} were missing from state" if new else ""))
        except Exception as e:  # the check is a safety net, state still guards most repeats
            print(f"Could not read our own uploads: {e}")
    ctx["yt"] = yt
    upload_fails = 0

    done = 0
    report = []
    stop_at = time.time() + up.get("max_run_hours", 4) * 3600
    try:
        for _ in range(budget):
            if time.time() > stop_at:
                print("Time limit for this run reached, the next run carries on.")
                break
            produced = None
            order = lanes_mod.pick_order(cfg, state, weights)
            if args.lane:
                order = [l for l in order if l == args.lane]
            print(f"Lane order: {order}")
            for lane_name in order:
                lane_cfg = cfg["lanes"][lane_name]
                produced = PRODUCERS[lane_cfg["type"]](lane_name, lane_cfg, cfg, state, ctx)
                if produced:
                    # last gate for every lane: no nudity on screen, ever (18+ labels hurt the channel)
                    from clipper import nsfw
                    try:
                        nsfw.check(Path(produced[0]))
                    except SkipClip as e:
                        print(f"[{lane_name}] dropped finished video: {e}")
                        for c in (produced[4] or {}).get("clips") or ([produced[3]] if produced[3] else []):
                            st.mark_seen(state, c["id"])
                        produced = None
                        continue
                    break
                print(f"[{lane_name}] nothing to post, trying next lane")
            if not produced:
                print("No lane produced a video this round.")
                break
            short, meta, synthetic, clip, info = produced
            streamer = pretty_name(clip) if clip else ""
            from clipper import trends
            features = trends.features(lane_name, clip, info, meta)
            if args.dry_run:
                print(f"[dry run] [{lane_name}] {meta['title']} -> {short}")
                report.append({
                    "lane": lane_name, "file": Path(short).name, "title": meta["title"],
                    "title_source": meta.get("title_source", ""), "description": meta["description"],
                    "clip": clip["url"] if clip else None, "clip_title": clip["title"] if clip else None,
                    "views": clip["views"] if clip else None,
                    **{k: info.get(k) for k in ("duration", "layout", "captioned", "burned_captions",
                                                "punch_ins", "segments", "transcript", "hook", "what", "ai_score")},
                })
                # count it so the next pick rotates lanes in the dry run too
                st.record_upload(state, f"dry_{done}", lane_name, meta["short_title"], streamer, features)
                _record_choice(state, f"dry_{done}", info, True)
            else:
                category = meta.get("category") or ("24" if synthetic else "20")
                try:
                    res = upload_video(yt, short, meta, up["privacy"], synthetic=synthetic, category=category)
                except Exception as e:
                    if "uploadLimitExceeded" in str(e) or "quotaExceeded" in str(e):
                        # YouTube's own daily limit: keep the clip for later, more tries only waste clips
                        print(f"[{lane_name}] YouTube says the daily upload limit is reached, stopping: {e}")
                        break
                    # a failed upload must not kill the run: the videos already posted still get saved
                    print(f"[{lane_name}] upload failed, skipping this video: {e}")
                    for c in info.get("clips") or ([clip] if clip else []):
                        st.mark_seen(state, c["id"])
                    st.save(state)
                    upload_fails += 1
                    if upload_fails >= 2:
                        print("Two uploads failed, stopping this run.")
                        break
                    continue
                print(f"[{lane_name}] uploaded {res['url']} ({res['privacy']})")
                st.record_upload(state, res["id"], lane_name, meta["short_title"], streamer, features)
                _record_choice(state, res["id"], info, False)
                from clipper.twitch import moment_keys
                for c in info.get("clips") or ([clip] if clip else []):
                    st.mark_seen(state, c["id"])  # every clip used, so none is ever posted again
                    for k in moment_keys(c):
                        st.mark_seen(state, k)
                st.save(state)  # save after every upload so a crash never double posts
            done += 1
    finally:
        shutil.rmtree(ctx["work"], ignore_errors=True)
        if args.dry_run:
            Path(args.out_dir).mkdir(parents=True, exist_ok=True)
            (Path(args.out_dir) / "preview.json").write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                                              encoding="utf-8")
            if ctx.get("ai_spent"):
                # previews spend real AI money: keep that in the cap, nothing else from a dry run
                fresh = st.load()
                fresh["ai_runs"] = state["ai_runs"]
                st.save(fresh)
        else:
            st.save(state)
    from clipper import llm
    print("\n".join([*llm.usage_lines(), f"Done. {done} processed."]))
    return 0


def main() -> int:
    keys.load_env()
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--dry-run", action="store_true", help="render but do not upload")
    p.add_argument("--count", type=int, default=0, help="dry run only: how many Shorts to render")
    p.add_argument("--lane", default="", help="only use this lane")
    p.add_argument("--out-dir", default=str(ROOT / "out"))
    p.add_argument("--edit-only", help="path to a local video, just render a Short")
    args = p.parse_args()
    cfg = load_config(Path(args.config))
    if args.edit_only:
        return edit_only(args, cfg)
    return run(args, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
