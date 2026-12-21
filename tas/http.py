"""Small HTTP helper on top of urllib, with gzip, retries and friendly errors."""
from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

from . import USER_AGENT


class FriendlyError(Exception):
    """An error whose message can be shown to the user as is."""


class NotFound(FriendlyError):
    pass


def _decode_body(resp, data: bytes) -> bytes:
    enc = (resp.headers.get("Content-Encoding") or "").lower()
    if enc == "gzip":
        return gzip.decompress(data)
    if enc == "deflate":
        return zlib.decompress(data)
    return data


def request(url: str, *, method: str = "GET", headers: dict | None = None, data: bytes | None = None,
            timeout: float = 180, retries: int = 4, site: str = "the server") -> bytes:
    """Return the response body. Retries on network errors and 429/5xx. Raises FriendlyError."""
    hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    hdrs.update(headers or {})
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _decode_body(resp, resp.read())
        except urllib.error.HTTPError as e:
            body = b""
            try:
                body = _decode_body(e, e.read())
            except Exception:
                pass
            if e.code == 404:
                raise NotFound(body.decode("utf-8", "replace").strip() or "Not found") from None
            if e.code in (401, 403):
                raise FriendlyError(f"{site} refused the request ({e.code}). {body.decode('utf-8', 'replace')[:200]}") from None
            if e.code == 429 or e.code >= 500:
                last_err = e
                wait = float(e.headers.get("Retry-After") or 0) or min(60, 5 * 2 ** attempt)
                time.sleep(wait)
                continue
            raise FriendlyError(f"{site} answered with an error ({e.code}): {body.decode('utf-8', 'replace')[:200]}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last_err = e
            time.sleep(min(60, 5 * 2 ** attempt))
    raise FriendlyError(f"Couldn't reach {site}. Check your internet connection and try again. ({last_err})")


def get_json(url: str, **kw):
    return json.loads(request(url, **kw))


def qs(params: dict) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
