"""Upload to YouTube with a stored refresh token (no human needed after setup)."""
import os
import re
import socket
import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
TOKEN_URI = "https://oauth2.googleapis.com/token"
GAMING_CATEGORY = "20"
ENTERTAINMENT_CATEGORY = "24"


def youtube_client(token_env: str = "YT_REFRESH_TOKEN"):
    """token_env: which channel's key to use. A missing key raises, it never falls back to another channel."""
    creds = Credentials(
        None,
        refresh_token=os.environ[token_env],
        token_uri=TOKEN_URI,
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload_video(yt, path: Path, meta: dict, privacy: str = "public", synthetic: bool = False, category: str = GAMING_CATEGORY) -> dict:
    body = {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "categoryId": category,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
    if synthetic:
        # YouTube altered or synthetic content disclosure
        body["status"]["containsSyntheticMedia"] = True
    part = "snippet,status"
    if meta.get("paid"):  # YouTube's "includes paid promotion" label, required for sponsored clips
        body["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
        part += ",paidProductPlacementDetails"
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part=part, body=body, media_body=media)

    response = None
    retries = 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and retries < 5:
                retries += 1
                time.sleep(2**retries)
                continue
            raise
        except (OSError, socket.timeout, ConnectionError) as e:
            # broken pipe / reset mid upload: the upload is resumable, so retry the chunk
            if retries < 5:
                retries += 1
                print(f"Upload network error ({e}), retry {retries}/5")
                time.sleep(2**retries)
                continue
            raise
    video_id = response["id"]
    got = response.get("status", {}).get("privacyStatus", "?")
    locked = privacy != "private" and got == "private"
    if locked:
        print(
            "WARNING: YouTube kept this video private. Your API project is probably "
            "unaudited. See README, section 'Private uploads'."
        )
    return {"id": video_id, "url": f"https://youtube.com/shorts/{video_id}", "privacy": got, "locked": locked}


CLIP_RE = re.compile(r"twitch\.tv/[A-Za-z0-9_]+/clip/([A-Za-z0-9_-]+)")


def posted_clip_ids(yt, pages: int = 2) -> set:
    """Twitch clip ids in the descriptions of our latest uploads (up to 100 videos, 2 to 3 quota units).
    YouTube is the source of truth: if a run crashed before saving state, we still never repost."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    playlist = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = set(), None
    for _ in range(pages):
        res = yt.playlistItems().list(part="snippet", playlistId=playlist, maxResults=50,
                                      pageToken=token).execute()
        for it in res.get("items", []):
            ids.update(CLIP_RE.findall(it["snippet"].get("description", "")))
        token = res.get("nextPageToken")
        if not token:
            break
    return ids
