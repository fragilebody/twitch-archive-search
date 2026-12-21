"""Local web server: serves the search page and a small JSON API. Listens on 127.0.0.1 only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import urllib.parse
from dataclasses import asdict
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, __version__, chatsearch, chatstore, clipstore, ivr
from .config import Config, Settings, normalize_channel
from .http import FriendlyError
from .jobs import JobManager
from .twitch import Helix

WEB_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "tas" / "web"
if not WEB_DIR.exists():
    WEB_DIR = Path(__file__).resolve().parent / "web"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}


class App:
    def __init__(self, config: Config):
        self.config = config
        self.jobs = JobManager()
        self._stores: dict[str, clipstore.ClipStore] = {}
        self._lock = threading.Lock()
        self.quit_event = threading.Event()

    def clip_store(self, channel: str) -> clipstore.ClipStore:
        with self._lock:
            if channel not in self._stores:
                self._stores[channel] = clipstore.ClipStore(self.config.channel_dir(channel))
            return self._stores[channel]

    def channel(self, value) -> str:
        ch = normalize_channel(str(value or ""))
        if ch not in self.config.settings.channels:
            raise FriendlyError(f'"{ch}" isn\'t in your channel list. Add it in Settings first.')
        return ch

    # ---- API handlers. Each returns a JSON-able value or raises FriendlyError.
    def state(self, _q):
        s = self.config.settings
        channels = []
        for ch in s.channels:
            cdir = self.config.channel_dir(ch)
            channels.append({
                "name": ch,
                "chat": chatstore.summary(cdir),
                "clips": self.clip_store(ch).summary(),
                "jobs": {k: (j.to_dict() if (j := self.jobs.get(k, ch)) else None)
                         for k in ("chat-sync", "clip-sync")},
            })
        return {
            "app": APP_NAME, "version": __version__, "data_dir": str(self.config.data_dir),
            "settings": {
                "channels": s.channels, "twitch_client_id": s.twitch_client_id,
                "has_secret": bool(s.twitch_client_secret), "chat_start_date": s.chat_start_date,
                "download_workers": s.download_workers,
            },
            "channels": channels,
        }

    def save_settings(self, body):
        cur = self.config.settings
        chans = []
        for c in body.get("channels", cur.channels):
            c = normalize_channel(c)
            if c and c not in chans:
                chans.append(c)
        if not chans:
            raise FriendlyError("Add at least one channel.")
        secret = body.get("twitch_client_secret")
        new = Settings(
            channels=chans,
            twitch_client_id=str(body.get("twitch_client_id", cur.twitch_client_id)).strip(),
            twitch_client_secret=str(secret).strip() if secret else cur.twitch_client_secret,
            chat_start_date=str(body.get("chat_start_date", cur.chat_start_date) or "").strip(),
            download_workers=int(body.get("download_workers", cur.download_workers) or 3),
        )
        if body.get("clear_secret"):
            new.twitch_client_secret = ""
        problems = new.validate()
        if problems:
            raise FriendlyError(" ".join(problems))
        self.config.save(new)
        return self.state(None)

    def _job_action(self, kind, body, starter):
        ch = self.channel(body.get("channel"))
        action = body.get("action", "start")
        job = self.jobs.get(kind, ch)
        if action == "start":
            job = self.jobs.start(kind, ch, starter(ch))
        elif job is None:
            return None
        elif action == "pause":
            job.pause()
        elif action == "resume":
            job.resume()
        elif action == "stop":
            job.stop()
        return job.to_dict()

    def chat_sync(self, body):
        s = self.config.settings

        def starter(ch):
            return lambda job: chatstore.sync(job, ch, self.config.channel_dir(ch), s.chat_start_date,
                                              int(s.download_workers))
        return self._job_action("chat-sync", body, starter)

    def clip_sync(self, body):
        s = self.config.settings
        if body.get("action", "start") == "start" and not s.has_twitch_keys:
            raise FriendlyError("Clips need your Twitch app keys. Open Settings and follow the steps there.")

        def starter(ch):
            helix = Helix(s.twitch_client_id, s.twitch_client_secret)
            return lambda job: clipstore.sync(job, self.clip_store(ch), helix, ch)
        return self._job_action("clip-sync", body, starter)

    def chat_search_start(self, body):
        ch = self.channel(body.get("channel"))
        q = chatsearch.Query(
            text=str(body.get("text") or ""), user=str(body.get("user") or "").strip(),
            whole_word=bool(body.get("whole_word")), regex=bool(body.get("regex")),
            date_from=str(body.get("date_from") or ""), date_to=str(body.get("date_to") or ""),
            newest_first=body.get("order", "newest") != "oldest",
        )
        problem = q.validate()
        if problem:
            raise FriendlyError(problem)
        old = self.jobs.get("chat-search", ch)
        if old and old.active:
            old.stop()
            old._thread.join(timeout=10)
        cdir = self.config.channel_dir(ch)
        job = self.jobs.start("chat-search", ch, lambda job: chatsearch.run(job, cdir, q))
        return job.to_dict()

    def chat_search_status(self, q):
        ch = self.channel(q.get("channel"))
        job = self.jobs.get("chat-search", ch)
        if job is None:
            return None
        offset = int(q.get("offset", 0))
        limit = min(500, int(q.get("limit", 200)))
        res = job.result or {"hits": [], "truncated": False, "days_searched": 0}
        hits = res["hits"][offset:offset + limit]
        store = self.clip_store(ch)
        for h in hits:
            h["vod"] = store.vod_at(datetime.fromisoformat(h["time"]).replace(tzinfo=timezone.utc))
        out = job.to_dict()
        out.update({"total_hits": len(res["hits"]), "hits": hits, "offset": offset,
                    "truncated": res["truncated"]})
        return out

    def chat_search_stop(self, body):
        ch = self.channel(body.get("channel"))
        job = self.jobs.get("chat-search", ch)
        if job:
            job.stop()
        return None

    def chat_context(self, q):
        ch = self.channel(q.get("channel"))
        try:
            d = date.fromisoformat(q.get("day", ""))
            line = int(q.get("line", 0))
        except ValueError:
            raise FriendlyError("That message couldn't be found.") from None
        return chatsearch.context(self.config.channel_dir(ch), d, line)

    def user_search(self, q):
        ch = self.channel(q.get("channel"))
        user = str(q.get("user") or "").strip().lstrip("@").lower()
        text = str(q.get("text") or "").strip()
        if not user or not text:
            raise FriendlyError("Searching on logs.ivr.fi needs both a username and some words.")
        lines = ivr.user_search(ch, user, text, limit=500)
        hits = []
        for ln in lines:
            p = chatsearch.parse_line(ln.encode("utf-8"))
            if p:
                p["day"] = p["time"][:10]
                hits.append(p)
        hits.reverse()  # newest first
        return {"hits": hits, "total_hits": len(hits)}

    def clip_search(self, q):
        ch = self.channel(q.get("channel"))
        return self.clip_store(ch).search(
            text=q.get("text", ""), creator=q.get("creator", ""), date_from=q.get("date_from", ""),
            date_to=q.get("date_to", ""), sort=q.get("sort", "best"), offset=int(q.get("offset", 0)))

    def open_folder(self, _body):
        path = str(self.config.data_dir)
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError as e:
            raise FriendlyError(f"Couldn't open the folder: {e}") from None
        return None

    def quit(self, _body):
        self.jobs.stop_all()
        self.quit_event.set()
        return None


GET_ROUTES = {"/api/state": "state", "/api/chat/search": "chat_search_status", "/api/chat/context": "chat_context",
              "/api/chat/usersearch": "user_search", "/api/clips/search": "clip_search"}
POST_ROUTES = {"/api/settings": "save_settings", "/api/chat/sync": "chat_sync", "/api/clips/sync": "clip_sync",
               "/api/chat/search": "chat_search_start", "/api/chat/search/stop": "chat_search_stop",
               "/api/open-folder": "open_folder", "/api/quit": "quit"}


def make_handler(app: App, port_ref: list):
    class Handler(BaseHTTPRequestHandler):
        server_version = "TwitchArchiveSearch"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _call(self, name, arg):
            try:
                self._json(200, {"ok": True, "data": getattr(app, name)(arg)})
            except FriendlyError as e:
                self._json(200, {"ok": False, "error": str(e)})
            except Exception as e:
                import traceback
                traceback.print_exc()
                self._json(500, {"ok": False, "error": f"Something went wrong: {e}"})

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"Forbidden", "text/plain")
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/api/ping":
                return self._json(200, {"app": APP_NAME})
            if url.path in GET_ROUTES:
                q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
                return self._call(GET_ROUTES[url.path], q)
            name = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
            f = (WEB_DIR / name).resolve()
            if WEB_DIR.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"Not found", "text/plain")
            self._send(200, f.read_bytes(), CONTENT_TYPES.get(f.suffix, "application/octet-stream"))

        def do_POST(self):
            # The custom header makes browsers block other websites from calling this API
            if not self._host_ok() or self.headers.get("X-TAS") != "1":
                return self._send(403, b"Forbidden", "text/plain")
            url = urllib.parse.urlsplit(self.path)
            if url.path not in POST_ROUTES:
                return self._send(404, b"Not found", "text/plain")
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                body = {}
            self._call(POST_ROUTES[url.path], body)

    return Handler


def serve(app: App, port: int) -> ThreadingHTTPServer:
    port_ref = [port]
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port_ref))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="http").start()
    return httpd
