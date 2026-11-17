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
        if v and not os.environ.get(k):
            os.environ[k] = str(v)
