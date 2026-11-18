"""Find fresh clips with the Twitch Helix API.

Two modes (set per lane in config.yaml):
  allowlist: clips from the streamers listed in the lane (any game, or only chosen games)
  game:      top clips in a game category, any streamer except the blocklist
"""
import datetime as dt
import os

import requests

API = "https://api.twitch.tv/helix"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"


def _since(hours: int) -> str:
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Twitch:
    def __init__(self, client_id: str | None = None, client_secret: str | None = None):
        self.client_id = client_id or os.environ["TWITCH_CLIENT_ID"]
        self.client_secret = client_secret or os.environ["TWITCH_CLIENT_SECRET"]
        self.session = requests.Session()
        self._game_cache: dict[str, str] = {}
        self._auth()

    def _auth(self) -> None:
        r = self.session.post(
            TOKEN_URL,
            params={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
            },
            timeout=30,
        )
        if r.status_code != 200:
            raise RuntimeError(f"Twitch login failed ({r.status_code}): {r.text[:200]}. Check TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET in CLIPPER_KEYS.")
        token = r.json()["access_token"]
        self.session.headers.update(
            {"Client-Id": self.client_id, "Authorization": f"Bearer {token}"}
        )

    def _get(self, path: str, params) -> dict:
        r = self.session.get(f"{API}{path}", params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    # lookups -----------------------------------------------------------
    def user_ids(self, logins: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(logins), 100):
            chunk = logins[i : i + 100]
            data = self._get("/users", [("login", x) for x in chunk])
            for u in data.get("data", []):
                out[u["login"].lower()] = {"id": u["id"], "display_name": u["display_name"]}
        return out

    def game_ids(self, names: list[str]) -> set[str]:
        ids: set[str] = set()
        for name in names:
            for g in self._get("/games", {"name": name}).get("data", []):
                ids.add(g["id"])
                self._game_cache[g["id"]] = g["name"]
        return ids

    def _fill_game_names(self, ids: set[str]) -> None:
        missing = [i for i in ids if i and i not in self._game_cache]
        for k in range(0, len(missing), 100):
            chunk = missing[k : k + 100]
            for g in self._get("/games", [("id", x) for x in chunk]).get("data", []):
                self._game_cache[g["id"]] = g["name"]

    def top_games(self, n: int) -> list[dict]:
        data = self._get("/games/top", {"first": min(n, 100)}).get("data", [])
        for g in data:
            self._game_cache[g["id"]] = g["name"]
        return data

    # clip normalizing --------------------------------------------------
    def _norm(self, c: dict, permitted: bool, login: str | None = None) -> dict:
        return {
            "id": c["id"],
            "url": c["url"],
            "title": c["title"],
            "views": c["view_count"],
            "duration": c["duration"],
            "streamer": c["broadcaster_name"],
            "streamer_login": (login or c.get("broadcaster_name", "")).lower(),
            "game_id": c.get("game_id", ""),
            "game_name": "",
            "creator": c.get("creator_name", ""),
            "created_at": c["created_at"],
            "permitted": permitted,
            "language": c.get("language", ""),
        }

    def _finish(self, clips: list[dict]) -> list[dict]:
        self._fill_game_names({c["game_id"] for c in clips})
        for c in clips:
            c["game_name"] = self._game_cache.get(c["game_id"], "")
        clips.sort(key=lambda c: c["views"], reverse=True)
        return clips

    # modes -------------------------------------------------------------
    def allowlist_clips(self, cfg: dict, blocklist: set) -> list[dict]:
        users = self.user_ids([x.lower() for x in cfg["streamers"] if x.lower() not in blocklist])
        games = self.game_ids(cfg.get("game_names", []))
        any_game = cfg.get("any_game", False)
        if not any_game and not games:
            print(f"No Twitch category found for {cfg.get('game_names')}.")
            return []
        start = _since(cfg["lookback_hours"])
        clips = []
        for login, info in users.items():
            data = self._get(
                "/clips",
                {"broadcaster_id": info["id"], "started_at": start, "first": 50},
            )
            for c in data.get("data", []):
                if not any_game and c["game_id"] not in games:
                    continue
                if c["view_count"] < cfg["min_views"]:
                    continue
                clips.append(self._norm(c, permitted=True, login=login))
        return self._finish(clips)

    def game_clips(self, cfg: dict, blocklist: set) -> list[dict]:
        """Top clips in a category (for example Grand Theft Auto VI), any streamer."""
        games = self.game_ids(cfg.get("game_names", []))
        if not games:
            print(f"No Twitch category found for {cfg.get('game_names')} (game may not be listed yet).")
            return []
        start = _since(cfg["lookback_hours"])
        clips = []
        for gid in games:
            data = self._get("/clips", {"game_id": gid, "started_at": start, "first": 50})
            for c in data.get("data", []):
                if c["view_count"] < cfg["min_views"]:
                    continue
                if c["broadcaster_name"].lower() in blocklist:
                    continue
                clips.append(self._norm(c, permitted=False, login=c.get("broadcaster_name")))
        return self._finish(clips)

    def find_clips(self, cfg: dict, blocklist=None) -> list[dict]:
        block = {b.lower() for b in (blocklist or [])}
        if cfg.get("mode", "allowlist") == "game":
            clips = self.game_clips(cfg, block)
        else:
            clips = self.allowlist_clips(cfg, block)
        lang = cfg.get("language")
        if lang:
            clips = [c for c in clips if c.get("language", "").lower().startswith(lang)]
        return clips
