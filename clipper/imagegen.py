"""Pictures for the animated story lane.

Cloudflare Workers AI (CF_ACCOUNT_ID + CF_API_TOKEN, free account, 10,000 free units a day, no card):
  @cf/black-forest-labs/flux-2-klein-9b   multipart form (prompt, width, height, seed, input_image_0..),
                                          takes reference pictures, so a character keeps the same face
  @cf/black-forest-labs/flux-1-schnell    JSON {prompt, steps} (no seed), square only (fallback)
One animated story (2 portraits + about 12 shots on flux-2-klein) uses nearly all 10,000 free
units, so the free plan makes 1 story a day; the units reset at 00:00 UTC.
  Both answer {"result": {"image": "<base64>"}}.
POLLINATIONS_API_KEY (enter.pollinations.ai) is the second choice. The keyless Pollinations tier now
returns small, watermarked photos, so it is never used here: no key, no animated story.
"""
import base64
import os
import time
import urllib.parse
from pathlib import Path

import requests

CF = "https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/black-forest-labs/{model}"


def available() -> bool:
    return bool((os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"))
                or os.environ.get("POLLINATIONS_API_KEY"))


def _cf_headers() -> dict:
    return {"Authorization": f"Bearer {os.environ['CF_API_TOKEN']}"}


def _cf_url(model: str) -> str:
    return CF.format(acct=os.environ["CF_ACCOUNT_ID"], model=model)


def _decode(r: requests.Response) -> bytes:
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} {r.text[:200]}")
    if r.headers.get("content-type", "").startswith("image"):
        return r.content
    img = (r.json().get("result") or {}).get("image")
    if not img:
        raise RuntimeError(f"no image in reply {r.text[:200]}")
    return base64.b64decode(img)


def _cf_flux2(prompt: str, w: int, h: int, seed: int, refs: list) -> bytes:
    data = {"prompt": prompt[:2000], "width": str(w), "height": str(h), "seed": str(seed)}
    files = {f"input_image_{i}": (f"ref{i}.jpg", Path(p).read_bytes(), "image/jpeg") for i, p in enumerate(refs[:3])}
    r = requests.post(_cf_url("flux-2-klein-9b"), headers=_cf_headers(), data=data, files=files or None,
                      timeout=180)
    if not files and r.status_code == 400:  # some accounts want a multipart body even with no pictures
        r = requests.post(_cf_url("flux-2-klein-9b"), headers=_cf_headers(),
                          files={k: (None, v) for k, v in data.items()}, timeout=180)
    return _decode(r)


def _cf_schnell(prompt: str, seed: int) -> bytes:
    r = requests.post(_cf_url("flux-1-schnell"), headers=_cf_headers(), timeout=180,
                      json={"prompt": prompt[:2000], "steps": 8})  # this model rejects a seed
    return _decode(r)


def _pollinations(prompt: str, w: int, h: int, seed: int) -> bytes:
    q = urllib.parse.quote(prompt[:1800])
    r = requests.get(f"https://gen.pollinations.ai/image/{q}?width={w}&height={h}&seed={seed}&model=flux"
                     "&nologo=true", headers={"Authorization": f"Bearer {os.environ['POLLINATIONS_API_KEY']}"},
                     timeout=180)
    return _decode(r)


_flux2_ok = {"v": True}


def make(prompt: str, out: Path, seed: int, refs: list | None = None, w: int = 864, h: int = 1536) -> Path:
    """One picture. Tries every configured provider, raises if none works (the story is then skipped)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    tries = []
    if os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        if _flux2_ok["v"]:
            if refs:
                tries.append(("flux2+refs", lambda: _cf_flux2(prompt, w, h, seed, refs)))
            tries.append(("flux2", lambda: _cf_flux2(prompt, w, h, seed, [])))
        tries.append(("schnell", lambda: _cf_schnell(prompt, seed)))
    if os.environ.get("POLLINATIONS_API_KEY"):
        tries.append(("pollinations", lambda: _pollinations(prompt, w, h, seed)))
    for name, fn in tries:
        for attempt in range(2):
            try:
                data = fn()
                if len(data) < 10_000:
                    raise RuntimeError("tiny image")
                out.write_bytes(data)
                print(f"image {out.name}: {name}")
                return out
            except Exception as e:
                errors.append(f"{name}: {e}")
                if "daily free allocation" in str(e):  # nothing left today on any Cloudflare model
                    raise RuntimeError("Cloudflare free units used up for today (reset 00:00 UTC)")
                if "429" in str(e):
                    time.sleep(10 * (attempt + 1))
                    continue
                break
        if name == "flux2" and any(e.startswith("flux2:") for e in errors):
            _flux2_ok["v"] = False  # model or form not accepted on this account: stop trying it
    raise RuntimeError("no picture: " + " | ".join(errors)[-600:])
