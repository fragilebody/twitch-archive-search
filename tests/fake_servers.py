"""Fake logs.ivr.fi and Twitch Helix servers for tests."""
from __future__ import annotations

import json
import threading
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DAYS = [date(2021, 8, 20) + timedelta(days=i) for i in range(5)]
CHANNEL = "forsen"


def day_text(d: date) -> bytes:
    lines = []
    for i in range(300):
        t = datetime(d.year, d.month, d.day) + timedelta(seconds=i * 60)
        user = ["alice", "bob", "forsen", "supibot"][i % 4]
        msg = f"message {i} on {d.isoformat()}"
        if i == 123:
            msg = "check this out Library of Ruina https://youtu.be/abc forsenE"
        if i == 200:
            msg = "forsen is here"
        lines.append(f"[{t:%Y-%m-%d %H:%M:%S}] #{CHANNEL} {user}: {msg}")
    return ("\r\n".join(lines) + "\r\n").encode()


# Clips: 40 per day over a year, plus 2,500 in one busy day to force window splitting
CLIP_START = datetime(2021, 1, 1, tzinfo=timezone.utc)


def make_clips():
    clips = []
    for i in range(365 * 4):
        t = CLIP_START + timedelta(hours=6 * i)
        clips.append({"id": f"c{i}", "title": f"clip number {i}" + (" library of ruina reaction" if i == 777 else ""),
                      "created_at": t})
    busy = datetime(2021, 9, 1, tzinfo=timezone.utc)
    for i in range(2500):
        clips.append({"id": f"b{i}", "title": f"busy clip {i}", "created_at": busy + timedelta(seconds=10 * i)})
    for c in clips:
        c.update({"url": f"https://clips.twitch.tv/{c['id']}", "creator_name": "clipper" + c["id"][-1],
                  "view_count": int(c["id"][1:]) % 997, "duration": 30.0, "game_id": "509658",
                  "video_id": "", "vod_offset": None, "thumbnail_url": "https://example.com/t.jpg", "language": "en"})
    return clips


CLIPS = make_clips()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        if self.path.startswith("/oauth2/token"):
            n = int(self.headers.get("Content-Length") or 0)
            body = urllib.parse.parse_qs(self.rfile.read(n).decode())
            if body.get("client_secret") == ["bad"]:
                return self._json({"status": 403, "message": "invalid client secret"}, 403)
            return self._json({"access_token": "tok", "expires_in": 3600})
        self._json({}, 404)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(u.query)
        p = u.path
        if p == "/list":
            if q.get("channel") != [CHANNEL]:
                return self._json({"error": "channel not logged"}, 404)
            return self._json({"availableLogs": [{"year": str(d.year), "month": str(d.month), "day": str(d.day)} for d in DAYS]})
        if p.startswith("/channel/") and p.count("/") == 5 and not p.endswith("/search"):
            _, _, ch, y, m, d = p.split("/")
            b = day_text(date(int(y), int(m), int(d)))
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b)
            return
        if p.endswith("/search"):
            user = p.split("/")[4]
            text = q["q"][0].lower()
            out = []
            for d in DAYS:
                for ln in day_text(d).decode().splitlines():
                    if f" {user}: " in ln and text in ln.split(": ", 1)[1].lower():
                        out.append(ln)
            if not out:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Not found")
                return
            b = "\n".join(out).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b)
            return
        if p.startswith("/helix/"):
            if self.headers.get("Authorization") != "Bearer tok":
                return self._json({"error": "Unauthorized"}, 401)
            what = p[len("/helix/"):]
            if what == "users":
                if q.get("login") != [CHANNEL]:
                    return self._json({"data": []})
                return self._json({"data": [{"id": "22484632", "login": CHANNEL, "display_name": "forsen",
                                             "created_at": "2020-12-25T00:00:00Z"}]})
            if what == "videos":
                return self._json({"data": [{"id": "999", "title": "old stream", "url": "https://www.twitch.tv/videos/999",
                                             "created_at": "2021-08-21T00:00:00Z", "duration": "10h0m0s", "type": "archive"}],
                                   "pagination": {}})
            if what == "games":
                return self._json({"data": [{"id": "509658", "name": "Just Chatting"}]})
            if what == "clips":
                start = datetime.fromisoformat(q["started_at"][0].replace("Z", "+00:00"))
                end = datetime.fromisoformat(q["ended_at"][0].replace("Z", "+00:00"))
                sel = sorted((c for c in CLIPS if start <= c["created_at"] < end), key=lambda c: -c["view_count"])
                sel = sel[:1000]  # Twitch's cap
                off = int(q.get("after", ["0"])[0])
                page = sel[off:off + 100]
                cursor = str(off + 100) if off + 100 < len(sel) else None
                data = [{**c, "created_at": c["created_at"].strftime("%Y-%m-%dT%H:%M:%SZ")} for c in page]
                return self._json({"data": data, "pagination": {"cursor": cursor} if cursor else {}})
        self._json({}, 404)


def start() -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
