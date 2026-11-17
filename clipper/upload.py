"""Upload to YouTube with a stored refresh token (no human needed after setup)."""
import os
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


def youtube_client():
    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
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
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)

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
    video_id = response["id"]
    got = response.get("status", {}).get("privacyStatus", "?")
    locked = privacy != "private" and got == "private"
    if locked:
        print(
            "WARNING: YouTube kept this video private. Your API project is probably "
            "unaudited. See README, section 'Private uploads'."
        )
    return {"id": video_id, "url": f"https://youtube.com/shorts/{video_id}", "privacy": got, "locked": locked}
