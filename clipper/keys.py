"""Load all secrets from ONE GitHub secret named CLIPPER_KEYS (a JSON object).

Individual env vars still work and take priority, so local runs are easy.
"""
import json
import os


def load_env() -> None:
    # a secret pasted into GitHub can end in a line break, and Twitch then refuses the sign in
    for k in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        if k in os.environ:
            os.environ[k] = os.environ[k].strip()
    raw = os.environ.get("CLIPPER_KEYS", "").strip()
    if not raw:
        return
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print("CLIPPER_KEYS is not valid JSON. Check the secret.")
        return
    for k, v in data.items():
        k = str(k).strip()
        v = str(v).strip().strip('"').strip() if v is not None else ""
        if v and not os.environ.get(k):
            os.environ[k] = v
    for k in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        v = os.environ.get(k, "")
        bad = (not v) or ("PASTE" in v.upper()) or (" " in v)
        print(f"key check {k}: {'MISSING OR BAD' if bad else 'ok'} (length {len(v)})")


def mask() -> None:
    """Tell GitHub to hide every key in this job's logs. Only for its own workflow step: these lines
    hold the keys, and on 26 and 27 Dec 2026 a preview saved them to a file in the public repo.
    load_env never prints a key for that reason."""
    try:
        data = json.loads(os.environ.get("CLIPPER_KEYS", "") or "{}")
    except json.JSONDecodeError:
        return
    for v in data.values():
        v = str(v).strip().strip('"').strip() if v is not None else ""
        if len(v) >= 8:
            print(f"::add-mask::{v}")


if __name__ == "__main__":
    mask()
