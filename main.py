"""Multi lane Shorts bot. Runs clip lanes and AI story lanes, tracks which wins."""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

from clipper import keys, lanes as lanes_mod, state as st
from clipper.edit import render_short
from clipper.metadata import make_metadata, make_story_metadata

ROOT = Path(__file__).resolve().parent
MAX_FAILS = 3


def load_config(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def edit_only(args, cfg) -> int:
    v = cfg["video"]
    out = Path(args.out_dir) / (Path(args.edit_only).stem + "_short.mp4")
    render_short(
        Path(args.edit_only), out, args.title, f"Clip by {args.streamer}",
        v["width"], v["height"], v["layout"], cfg["upload"]["max_seconds"], v["loudness_normalize"],
    )
    print(f"Wrote {out}")
    return 0


# one produce function per lane type. Each returns (short_path, meta, synthetic, key) or None.
def produce_clip(lane_name, lane_cfg, cfg, state, ctx):
    from clipper.download import download_clip

    if "clips" not in ctx:
        ctx["clips"] = {}
    if lane_name not in ctx["clips"]:
        try:
            found = ctx["twitch"]().find_clips(lane_cfg, cfg.get("blocklist", []))
        except Exception as e:
            print(f"[{lane_name}] Twitch failed, skipping lane this run: {e}", file=sys.stderr)
            ctx["clips"][lane_name] = []
            return None
        ctx["clips"][lane_name] = [
            c for c in found
            if c["id"] not in state["seen"] and state["fails"].get(c["id"], 0) < MAX_FAILS
        ]
        print(f"[{lane_name}] {len(found)} candidate clips, {len(ctx['clips'][lane_name])} new")
    queue = ctx["clips"][lane_name]
    while queue:
        clip = queue.pop(0)
        try:
            v = cfg["video"]
            from clipper import captions

            src = download_clip(clip["url"], ctx["work"], clip["id"])
            short = render_short(
                src, ctx["out"] / f"{lane_name}_{clip['id']}.mp4", "", "",
                v["width"], v["height"], v["layout"],
                cfg["upload"]["max_seconds"], v["loudness_normalize"],
            )
            meta = make_metadata(clip, cfg["tags"], captions.LAST_TEXT)
            return short, meta, False, clip["id"]
        except Exception as e:
            print(f"[{lane_name}] failed on {clip['id']}: {e}", file=sys.stderr)
            state["fails"][clip["id"]] = state["fails"].get(clip["id"], 0) + 1
    return None


def produce_story(lane_name, lane_cfg, cfg, state, ctx):
    from clipper import higgsfield, render_story, story

    if not higgsfield.available():
        print(f"[{lane_name}] no Higgsfield key, skipping")
        return None
    cap = lane_cfg.get("daily_cap", 1)
    import time as _t
    recent = [v for v in state["videos"] if v["lane"] == lane_name and _t.time() - v["ts"] < 86400]
    if len(recent) >= cap and not ctx.get("dry_run"):
        print(f"[{lane_name}] daily cap {cap} reached (keeps Higgsfield spend down)")
        return None
    try:
        s = story.generate(lane_cfg, st.recent_titles(state, lane_name))
        print(f"[{lane_name}] story: {s['title']} ({s['format']}, {s['words']} words)")
        short = render_story.render(
            s, lane_cfg, ctx["out"] / f"{lane_name}_{abs(hash(s['title'])) % 10**8}.mp4",
            cfg["upload"]["max_seconds"],
        )
        meta = make_story_metadata(s, cfg["tags"], lane_name)
        return short, meta, True, None
    except Exception as e:
        print(f"[{lane_name}] story failed: {e}", file=sys.stderr)
        return None


PRODUCERS = {"clips": produce_clip, "story": produce_story}


def run(args, cfg) -> int:
    state = st.load()
    weights = st.load_weights()
    up = cfg["upload"]
    budget = min(up["max_per_run"], up["max_per_day"] - st.uploads_last_24h(state))
    if args.dry_run:
        budget = up["max_per_run"]
    if budget <= 0:
        print("Daily upload cap reached. Nothing to do.")
        return 0

    ctx = {"out": Path(args.out_dir), "work": Path(tempfile.mkdtemp(prefix="shorts_")), "dry_run": args.dry_run}
    _tw = {}

    def twitch():
        if "t" not in _tw:
            from clipper.twitch import Twitch
            _tw["t"] = Twitch()
        return _tw["t"]

    ctx["twitch"] = twitch

    yt = None
    if not args.dry_run:
        from clipper.upload import upload_video, youtube_client
        yt = youtube_client()

    done = 0
    try:
        for _ in range(budget):
            produced = None
            order = lanes_mod.pick_order(cfg, state, weights)
            print(f"Lane order: {order}")
            for lane_name in order:
                lane_cfg = cfg["lanes"][lane_name]
                produced = PRODUCERS[lane_cfg["type"]](lane_name, lane_cfg, cfg, state, ctx)
                if produced:
                    break
                print(f"[{lane_name}] nothing to post, trying next lane")
            if not produced:
                print("No lane produced a video this round.")
                break
            short, meta, synthetic, key = produced
            if args.dry_run:
                print(f"[dry run] [{lane_name}] {meta['title']} -> {short}")
                # count it so the next pick rotates lanes in the dry run too
                st.record_upload(state, f"dry_{done}", lane_name, meta["short_title"])
            else:
                category = "24" if synthetic else "20"
                res = upload_video(yt, short, meta, up["privacy"], synthetic=synthetic, category=category)
                print(f"[{lane_name}] uploaded {res['url']} ({res['privacy']})")
                st.record_upload(state, res["id"], lane_name, meta["short_title"])
                if key:
                    st.mark_seen(state, key)
                st.save(state)  # save after every upload so a crash never double posts
            done += 1
    finally:
        shutil.rmtree(ctx["work"], ignore_errors=True)
        if not args.dry_run:
            st.save(state)
    print(f"Done. {done} processed.")
    return 0


def main() -> int:
    keys.load_env()
    p = argparse.ArgumentParser()
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--dry-run", action="store_true", help="render but do not upload")
    p.add_argument("--out-dir", default=str(ROOT / "out"))
    p.add_argument("--edit-only", help="path to a local video, just render a Short")
    p.add_argument("--title", default="Insane gaming moment")
    p.add_argument("--streamer", default="Streamer")
    args = p.parse_args()
    cfg = load_config(Path(args.config))
    if args.edit_only:
        return edit_only(args, cfg)
    return run(args, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
