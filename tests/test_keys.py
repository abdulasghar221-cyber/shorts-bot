"""Loading the keys never prints one, and the hiding step covers all of them. No network."""
import contextlib
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clipper import keys

fake = {"YT_REFRESH_TOKEN": "fake-token-123456", "TWITCH_CLIENT_SECRET": "fake-secret-98765"}
os.environ.update(CLIPPER_KEYS=json.dumps(fake), GITHUB_ACTIONS="true")
for k in fake:
    os.environ.pop(k, None)


def said(f):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        f()
    return out.getvalue()


assert not any(v in said(keys.load_env) for v in fake.values())
assert os.environ["YT_REFRESH_TOKEN"] == fake["YT_REFRESH_TOKEN"]
assert all(f"::add-mask::{v}" in said(keys.mask) for v in fake.values())
os.environ["TWITCH_CLIENT_SECRET"] = "fake-secret-98765\n"  # pasted with a line break
said(keys.load_env)
assert os.environ["TWITCH_CLIENT_SECRET"] == "fake-secret-98765"
print("keys OK")
