"""Higgsfield API: real AI video clips for the story lanes (paid per second of video).

Keys: HF_API_KEY_ID and HF_API_KEY_SECRET (GitHub secrets, or inside CLIPPER_KEYS).
Docs: https://docs.higgsfield.ai  (submit -> status_url -> poll -> result["video"]["url"])
"""
import os
import time
import uuid
from pathlib import Path

import requests

BASE = "https://api.higgsfield.ai"
TERMINAL = {"completed", "failed", "nsfw", "canceled"}


def available() -> bool:
    return bool(os.environ.get("HF_API_KEY_ID") and os.environ.get("HF_API_KEY_SECRET"))


def _auth() -> dict:
    return {"Authorization": f"Key {os.environ['HF_API_KEY_ID']}:{os.environ['HF_API_KEY_SECRET']}",
            "Content-Type": "application/json"}


def submit(prompt: str, model: str, duration: int = 5, resolution: str = "720p", aspect: str = "9:16") -> dict:
    r = requests.post(
        f"{BASE}/{model.strip('/')}",
        headers={**_auth(), "Idempotency-Key": str(uuid.uuid4())},
        json={"prompt": prompt, "resolution": resolution, "duration": duration,
              "aspect_ratio": aspect, "generate_audio": False},
        timeout=60,
    )
    if r.status_code >= 300:
        raise RuntimeError(f"Higgsfield submit failed ({r.status_code}): {r.text[:300]}")
    return r.json()


def wait(job: dict, timeout_s: int = 900) -> str:
    url = job.get("status_url") or f"{BASE}/requests/{job['request_id']}/status"
    end = time.time() + timeout_s
    while time.time() < end:
        res = requests.get(url, headers=_auth(), timeout=30).json()
        st = res.get("status")
        if st in TERMINAL:
            if st != "completed":
                raise RuntimeError(f"Higgsfield job {st}: {res.get('error', '')}")
            vid = (res.get("video") or {}).get("url")
            if not vid:
                raise RuntimeError(f"Higgsfield finished without a video url: {list(res)}")
            return vid
        time.sleep(6)
    raise TimeoutError("Higgsfield job took too long")


def generate_clips(prompts: list[str], model: str, out_dir: Path, duration: int = 5) -> list[Path]:
    """Submit all scenes at once (runs in parallel on their side), then download in order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = [submit(p, model, duration) for p in prompts]
    paths = []
    for i, job in enumerate(jobs):
        url = wait(job)
        p = out_dir / f"hf{i}.mp4"
        with requests.get(url, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(p, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        paths.append(p)
    return paths
