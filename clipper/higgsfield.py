"""Higgsfield API: real AI video clips for the story lanes (paid per generation).

Keys: HF_API_KEY_ID and HF_API_KEY_SECRET (GitHub secrets, or inside CLIPPER_KEYS).
Checked against docs.higgsfield.ai on 17 Nov 2026:
  auth      Authorization: Key {id}:{secret}            (docs/authentication)
  submit    POST https://api.higgsfield.ai/{endpoint}    returns request_id, status_url, cancel_url
  model     bytedance/seedance-2.5/text-to-video         fields: prompt, duration 4..30, resolution
            480p|720p|1080p, aspect_ratio incl. 9:16, generate_audio (bool)
  status    GET /requests/{id}/status: queued, in_progress, completed, failed, nsfw, canceled
            video at response["video"]["url"]; failed and nsfw are not charged
  polling   start at 2 s, back off to 10 s with jitter; retry 5xx, stop on 401/404 (docs/concepts/polling)
  errors    403 balance too low, 429 queue full (Retry-After), 423 model blocked, 503 not ready
  cancel    POST /requests/{id}/cancel (only while still queued)
If any scene fails, every other scene is cancelled and the whole video is dropped: never post junk.
"""
import os
import random
import time
import uuid
from pathlib import Path

import requests

BASE = "https://api.higgsfield.ai"
TERMINAL = {"completed", "failed", "nsfw", "canceled"}


class HiggsfieldError(RuntimeError):
    pass


def available() -> bool:
    return bool(os.environ.get("HF_API_KEY_ID") and os.environ.get("HF_API_KEY_SECRET"))


def _auth() -> dict:
    return {"Authorization": f"Key {os.environ['HF_API_KEY_ID']}:{os.environ['HF_API_KEY_SECRET']}",
            "Content-Type": "application/json"}


def _short(r: requests.Response) -> str:
    cid = r.headers.get("X-Correlation-ID", "")
    return f"{r.status_code} {r.text[:200]}" + (f" (correlation id {cid})" if cid else "")


def body_for(model: str, prompt: str, duration: int, resolution: str, aspect: str) -> dict:
    """Request body. Field names differ per model family, so map them here."""
    if "kling" in model:
        return {"prompt": prompt, "duration": max(3, min(duration, 15)), "aspect_ratio": aspect, "sound": "off"}
    # Seedance 2.x text-to-video
    return {"prompt": prompt, "duration": max(4, min(duration, 30)), "resolution": resolution,
            "aspect_ratio": aspect, "generate_audio": False}


def submit(prompt: str, model: str, duration: int = 5, resolution: str = "720p", aspect: str = "9:16") -> dict:
    body = body_for(model, prompt, duration, resolution, aspect)
    key = str(uuid.uuid4())  # same key on retries, so a retry can never double charge
    for attempt in range(5):
        try:
            r = requests.post(f"{BASE}/{model.strip('/')}", headers={**_auth(), "Idempotency-Key": key},
                              json=body, timeout=60)
        except requests.RequestException as e:
            if attempt == 4:
                raise HiggsfieldError(f"submit network error: {e}")
            time.sleep(2 ** attempt + random.random())
            continue
        if r.status_code < 300:
            return r.json()
        if r.status_code == 403:
            raise HiggsfieldError(f"Higgsfield balance too low: {_short(r)}")
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 4:
            wait = float(r.headers.get("Retry-After") or 2 ** (attempt + 1))
            time.sleep(min(wait, 60) + random.random())
            continue
        raise HiggsfieldError(f"submit failed: {_short(r)}")
    raise HiggsfieldError("submit failed after retries")


def status(job: dict) -> dict:
    url = job.get("status_url") or f"{BASE}/requests/{job['request_id']}/status"
    r = requests.get(url, headers=_auth(), timeout=30)
    if r.status_code in (401, 404):
        raise HiggsfieldError(f"status check refused: {_short(r)}")
    r.raise_for_status()  # 5xx -> caller retries
    return r.json()


def cancel(job: dict) -> None:
    url = job.get("cancel_url") or f"{BASE}/requests/{job['request_id']}/cancel"
    try:
        requests.post(url, headers=_auth(), timeout=30)
    except requests.RequestException:
        pass


def wait_all(jobs: list[dict], timeout_s: int = 1200) -> list[str]:
    """Poll every job until all are done. Any failure cancels the rest and raises."""
    urls: list[str | None] = [None] * len(jobs)
    end = time.time() + timeout_s
    delay = 2.0
    while time.time() < end:
        for i, job in enumerate(jobs):
            if urls[i]:
                continue
            try:
                res = status(job)
            except HiggsfieldError:
                raise
            except requests.RequestException:
                continue  # network or 5xx: try again next round
            st = res.get("status")
            if st == "completed":
                vid = (res.get("video") or {}).get("url")
                if not vid:
                    raise HiggsfieldError(f"scene {i + 1} finished without a video url")
                urls[i] = vid
            elif st in TERMINAL:
                raise HiggsfieldError(f"scene {i + 1} {st}: {res.get('error') or ''}")
        if all(urls):
            return urls  # type: ignore[return-value]
        time.sleep(delay + random.random())
        delay = min(delay * 1.5, 10.0)
    raise HiggsfieldError("generation took too long")


def generate_clips(prompts: list[str], model: str, out_dir: Path, duration: int = 5) -> list[Path]:
    """Submit all scenes at once (they run in parallel), wait, download in order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[dict] = []
    try:
        for p in prompts:
            jobs.append(submit(p, model, duration))
        urls = wait_all(jobs)
    except Exception:
        for j in jobs:
            cancel(j)  # refunds anything still queued
        raise
    paths = []
    for i, url in enumerate(urls):
        p = out_dir / f"hf{i}.mp4"
        with requests.get(url, stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(p, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if p.stat().st_size < 50_000:
            raise HiggsfieldError(f"scene {i + 1} video is too small to be real")
        paths.append(p)
    return paths
