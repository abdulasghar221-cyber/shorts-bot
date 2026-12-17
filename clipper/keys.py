"""Load all secrets from ONE GitHub secret named CLIPPER_KEYS (a JSON object).

Individual env vars still work and take priority, so local runs are easy.
"""
import json
import os


def load_env() -> None:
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
        if len(v) >= 8 and os.environ.get("GITHUB_ACTIONS"):
            print(f"::add-mask::{v}")  # GitHub hides this value in the public run logs
        if v and not os.environ.get(k):
            os.environ[k] = v
    for k in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        v = os.environ.get(k, "")
        bad = (not v) or ("PASTE" in v.upper()) or (" " in v)
        print(f"key check {k}: {'MISSING OR BAD' if bad else 'ok'} (length {len(v)})")
