"""Clips and VODs of a channel, kept in SQLite with full-text search on clip titles.

Twitch's clip list has no title search and stops after about 1,000 clips per query, so the
download walks the channel's history in time windows, splitting a window whenever it is full.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .jobs import Job
from .twitch import Helix, parse_time

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips (
    id TEXT PRIMARY KEY,
    url TEXT, title TEXT, creator_name TEXT, view_count INTEGER,
    created_at TEXT, duration REAL, game_id TEXT, video_id TEXT, vod_offset INTEGER,
    thumbnail_url TEXT, language TEXT
);
CREATE INDEX IF NOT EXISTS clips_created ON clips(created_at);
CREATE VIRTUAL TABLE IF NOT EXISTS clips_fts USING fts5(title, creator_name, content='clips', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS clips_ai AFTER INSERT ON clips BEGIN
    INSERT INTO clips_fts(rowid, title, creator_name) VALUES (new.rowid, new.title, new.creator_name);
END;
CREATE TRIGGER IF NOT EXISTS clips_ad AFTER DELETE ON clips BEGIN
    INSERT INTO clips_fts(clips_fts, rowid, title, creator_name) VALUES ('delete', old.rowid, old.title, old.creator_name);
END;
CREATE TRIGGER IF NOT EXISTS clips_au AFTER UPDATE ON clips BEGIN
    INSERT INTO clips_fts(clips_fts, rowid, title, creator_name) VALUES ('delete', old.rowid, old.title, old.creator_name);
    INSERT INTO clips_fts(rowid, title, creator_name) VALUES (new.rowid, new.title, new.creator_name);
END;
CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY, title TEXT, url TEXT, created_at TEXT, duration_seconds INTEGER, type TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

PAGE_LIMIT = 10  # Twitch stops giving pages after about 1,000 clips (10 pages of 100)
FULL_AT = 900     # a window with this many clips may have been cut short, so it is split
MIN_WINDOW = timedelta(minutes=30)
TWITCH_CLIPS_START = datetime(2016, 5, 1, tzinfo=timezone.utc)
RECHECK_DAYS = 14  # new clips of the last two weeks, and view counts, are refreshed each time


class ClipStore:
    def __init__(self, channel_dir: Path):
        self.path = channel_dir / "clips.sqlite"
        self._local = threading.local()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            self._local.conn = c
        return c

    # meta
    def get_meta(self, key: str) -> str | None:
        r = self._conn().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_meta(self, key: str, value: str):
        with self._conn() as c:
            c.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (key, value))

    def upsert_clips(self, clips: list[dict]):
        rows = [(c["id"], c.get("url"), c.get("title") or "", c.get("creator_name") or "", c.get("view_count") or 0,
                 c.get("created_at"), c.get("duration"), c.get("game_id"), c.get("video_id") or None,
                 c.get("vod_offset"), c.get("thumbnail_url"), c.get("language")) for c in clips]
        with self._conn() as c:
            c.executemany("""INSERT INTO clips(id, url, title, creator_name, view_count, created_at, duration, game_id,
                video_id, vod_offset, thumbnail_url, language) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title, view_count=excluded.view_count,
                video_id=excluded.video_id, vod_offset=excluded.vod_offset, thumbnail_url=excluded.thumbnail_url""", rows)

    def upsert_games(self, games: dict[str, str]):
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO games(id, name) VALUES(?, ?)", list(games.items()))

    def unknown_game_ids(self) -> list[str]:
        return [r[0] for r in self._conn().execute(
            "SELECT DISTINCT game_id FROM clips WHERE game_id IS NOT NULL AND game_id != '' "
            "AND game_id NOT IN (SELECT id FROM games)")]

    def upsert_videos(self, videos: list[dict]):
        rows = [(v["id"], v.get("title"), v.get("url"), v.get("created_at"), parse_duration(v.get("duration", "")),
                 v.get("type")) for v in videos]
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO videos(id, title, url, created_at, duration_seconds, type) "
                          "VALUES(?,?,?,?,?,?)", rows)

    def count(self) -> int:
        return self._conn().execute("SELECT COUNT(*) FROM clips").fetchone()[0]

    def summary(self) -> dict:
        c = self._conn()
        first, last = c.execute("SELECT MIN(created_at), MAX(created_at) FROM clips").fetchone()
        return {"clips": self.count(), "first": first, "last": last,
                "videos": c.execute("SELECT COUNT(*) FROM videos").fetchone()[0],
                "synced_until": self.get_meta("synced_until")}

    def search(self, text: str = "", creator: str = "", date_from: str = "", date_to: str = "",
               sort: str = "views", limit: int = 200, offset: int = 0) -> dict:
        where, args = [], []
        join = ""
        if text.strip():
            join = "JOIN clips_fts f ON f.rowid = c.rowid"
            where.append("clips_fts MATCH ?")
            args.append(fts_query(text, column="title"))
        if creator.strip():
            where.append("LOWER(c.creator_name) = LOWER(?)")
            args.append(creator.strip().lstrip("@"))
        if date_from:
            where.append("c.created_at >= ?")
            args.append(date_from)
        if date_to:
            where.append("c.created_at < ?")
            args.append((datetime.fromisoformat(date_to) + timedelta(days=1)).date().isoformat())
        order = {"views": "c.view_count DESC", "newest": "c.created_at DESC", "oldest": "c.created_at ASC",
                 "best": "rank" if join else "c.view_count DESC"}.get(sort, "c.view_count DESC")
        if order == "rank":
            order = "bm25(clips_fts), c.view_count DESC"
        sql_where = ("WHERE " + " AND ".join(where)) if where else ""
        c = self._conn()
        total = c.execute(f"SELECT COUNT(*) FROM clips c {join} {sql_where}", args).fetchone()[0]
        rows = c.execute(f"""SELECT c.*, g.name AS game FROM clips c {join} LEFT JOIN games g ON g.id = c.game_id
            {sql_where} ORDER BY {order} LIMIT ? OFFSET ?""", args + [limit, offset]).fetchall()
        return {"total": total, "clips": [dict(r) for r in rows]}

    def vod_at(self, when: datetime) -> dict | None:
        """The saved VOD (if any) that was live at this time, with the offset into it."""
        c = self._conn()
        for r in c.execute("SELECT * FROM videos WHERE created_at <= ? ORDER BY created_at DESC LIMIT 3",
                           (when.strftime("%Y-%m-%dT%H:%M:%SZ"),)):
            start = parse_time(r["created_at"])
            off = (when - start).total_seconds()
            if 0 <= off <= (r["duration_seconds"] or 0):
                return {"id": r["id"], "title": r["title"], "offset": int(off),
                        "url": f"https://www.twitch.tv/videos/{r['id']}?t={hms(int(off))}"}
        return None


def hms(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m}m{s}s"


def parse_duration(s: str) -> int:
    total = 0
    for num, unit in re.findall(r"(\d+)([hms])", s or ""):
        total += int(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    return total


def fts_query(text: str, column: str | None = None) -> str:
    """Turn what the user typed into a safe FTS5 query: every word must appear, as a prefix.
    Text in double quotes is kept as an exact phrase."""
    parts = re.findall(r'"([^"]+)"|(\S+)', text)
    terms = []
    for phrase, word in parts:
        if phrase:
            terms.append('"' + phrase.replace('"', "") + '"')
        else:
            w = re.sub(r"[^\w]", " ", word, flags=re.UNICODE).split()
            terms.extend('"' + x + '"*' for x in w)
    q = " ".join(terms) or '""'
    return f"{column}: ({q})" if column else q


def sync(job: Job, store: ClipStore, helix: Helix, channel: str) -> None:
    job.progress(message="Looking up the channel on Twitch")
    user = helix.user(channel)
    store.set_meta("broadcaster_id", user["id"])
    store.set_meta("display_name", user.get("display_name") or channel)

    # VODs first: there are few, and they let chat results link to the moment in a VOD
    job.progress(message="Saving the channel's VOD list")
    vids = list(helix.videos(user["id"]))
    store.upsert_videos(vids)
    job.checkpoint()

    now = datetime.now(timezone.utc)
    created = parse_time(user["created_at"]) if user.get("created_at") else TWITCH_CLIPS_START
    start = max(created, TWITCH_CLIPS_START)
    synced_until = store.get_meta("synced_until")
    resume_from = start
    if synced_until:
        resume_from = max(start, parse_time(synced_until) - timedelta(days=RECHECK_DAYS))
    total_span = (now - start).total_seconds()
    before = store.count()

    def report(t: datetime):
        done = int((t - start).total_seconds())
        job.progress(done=done, total=int(total_span),
                     message=f"Clips up to {t.date().isoformat()}: {store.count():,} saved")

    window = timedelta(days=7)
    t = resume_from
    report(t)
    while t < now:
        job.checkpoint()
        end = min(t + window, now)
        clips, full = _fetch_window(helix, user["id"], t, end)
        if full and end - t > MIN_WINDOW:
            window = max(MIN_WINDOW, (end - t) / 4)
            continue  # too many clips in this window: try again with a smaller one
        if full:
            job.add_error(f"More than 1,000 clips between {t:%Y-%m-%d %H:%M} and {end:%H:%M} UTC; "
                          "Twitch only lists the first 1,000.")
        store.upsert_clips(clips)
        store.set_meta("synced_until", end.strftime("%Y-%m-%dT%H:%M:%SZ"))
        t = end
        report(t)
        # Grow the window again when it was quiet
        if len(clips) < 250:
            window = min(timedelta(days=60), window * 2)

    job.progress(message="Looking up game names")
    ids = store.unknown_game_ids()
    if ids:
        store.upsert_games(helix.games(ids))
    added = store.count() - before
    job.progress(done=int(total_span), message=f"Clips are up to date: {store.count():,} saved ({added:,} new)")


def _fetch_window(helix: Helix, broadcaster_id: str, start: datetime, end: datetime) -> tuple[list[dict], bool]:
    """All clips created in [start, end). full=True means Twitch may have left some out."""
    clips: dict[str, dict] = {}
    after = None
    for _ in range(PAGE_LIMIT):
        page = helix.clips_page(broadcaster_id, start, end, after)
        for c in page.get("data") or []:
            clips[c["id"]] = c
        after = (page.get("pagination") or {}).get("cursor")
        if not after or not page.get("data"):
            break
    return list(clips.values()), len(clips) >= FULL_AT
