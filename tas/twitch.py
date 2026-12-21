"""Twitch Helix API client, using an app access token from the user's own Twitch app keys."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone

from .http import FriendlyError, qs, request

API = os.environ.get("TAS_HELIX_BASE", "https://api.twitch.tv/helix")
AUTH = os.environ.get("TAS_AUTH_BASE", "https://id.twitch.tv/oauth2")
SITE = "Twitch"


def rfc3339(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class Helix:
    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self._token: str | None = None
        self._token_expires = 0.0
        self._lock = threading.Lock()

    def _get_token(self) -> str:
        with self._lock:
            if self._token and time.time() < self._token_expires - 300:
                return self._token
            body = qs({"client_id": self.client_id, "client_secret": self.client_secret,
                       "grant_type": "client_credentials"}).encode()
            try:
                raw = request(f"{AUTH}/token", method="POST", data=body, site=SITE, timeout=60,
                              headers={"Content-Type": "application/x-www-form-urlencoded"})
            except FriendlyError as e:
                raise FriendlyError("Twitch didn't accept your Client ID and Client Secret. "
                                    "Open Settings and check that both were copied in full. "
                                    f"(Twitch said: {e})") from None
            data = json.loads(raw)
            self._token = data["access_token"]
            self._token_expires = time.time() + float(data.get("expires_in", 3600))
            return self._token

    def get(self, path: str, params: dict) -> dict:
        for attempt in range(2):
            token = self._get_token()
            try:
                raw = request(f"{API}/{path}?{qs(params)}", site=SITE, timeout=60,
                              headers={"Client-Id": self.client_id, "Authorization": f"Bearer {token}"})
                return json.loads(raw)
            except FriendlyError as e:
                if "(401)" in str(e) and attempt == 0:
                    self._token = None  # token expired: get a new one once
                    continue
                raise

    def user(self, login: str) -> dict:
        data = self.get("users", {"login": login}).get("data") or []
        if not data:
            raise FriendlyError(f'Twitch has no channel called "{login}". Check the spelling in Settings.')
        return data[0]

    def clips_page(self, broadcaster_id: str, start: datetime, end: datetime, after: str | None = None) -> dict:
        return self.get("clips", {"broadcaster_id": broadcaster_id, "started_at": rfc3339(start),
                                  "ended_at": rfc3339(end), "first": 100, "after": after})

    def videos(self, user_id: str):
        after = None
        while True:
            page = self.get("videos", {"user_id": user_id, "first": 100, "after": after})
            yield from page.get("data") or []
            after = (page.get("pagination") or {}).get("cursor")
            if not after or not page.get("data"):
                return

    def games(self, ids: list[str]) -> dict[str, str]:
        out = {}
        ids = [i for i in dict.fromkeys(ids) if i]
        for i in range(0, len(ids), 100):
            for g in self.get("games", {"id": ids[i:i + 100]}).get("data") or []:
                out[g["id"]] = g["name"]
        return out
