"""Client for logs.ivr.fi (rustlog). Plain text day logs look like:
[2025-06-15 00:00:03] #forsen supibot: message text
"""
from __future__ import annotations

import os
import urllib.parse
from datetime import date

from .http import FriendlyError, NotFound, get_json, qs, request

BASE = os.environ.get("TAS_IVR_BASE", "https://logs.ivr.fi")
SITE = "logs.ivr.fi"


def available_days(channel: str) -> list[date]:
    """Every day logs.ivr.fi has for the channel, oldest first."""
    try:
        data = get_json(f"{BASE}/list?{qs({'channel': channel})}", site=SITE, timeout=60)
    except NotFound:
        raise FriendlyError(f'logs.ivr.fi doesn\'t keep chat logs for "{channel}". '
                            "Check the spelling, or try another channel.") from None
    days = {date(int(d["year"]), int(d["month"]), int(d["day"])) for d in data.get("availableLogs", [])}
    return sorted(days)


def fetch_day(channel: str, day: date) -> bytes:
    """The plain text log of one day. Empty bytes if the day has no log."""
    url = f"{BASE}/channel/{urllib.parse.quote(channel)}/{day.year}/{day.month}/{day.day}"
    try:
        return request(url, site=SITE, timeout=300)
    except NotFound:
        return b""


def user_search(channel: str, user: str, text: str, limit: int = 500) -> list[str]:
    """Search one user's messages in a channel across all years, on logs.ivr.fi's side."""
    url = (f"{BASE}/channel/{urllib.parse.quote(channel)}/user/{urllib.parse.quote(user)}/search?"
           + qs({"q": text, "limit": limit}))
    try:
        body = request(url, site=SITE, timeout=180)
    except NotFound:
        return []
    return [ln for ln in body.decode("utf-8", "replace").splitlines() if ln.strip()]
