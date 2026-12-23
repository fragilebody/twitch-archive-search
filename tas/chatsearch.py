"""Search the local chat copy. Each day file is scanned in a separate process, so a search
over years of chat uses every CPU core."""
from __future__ import annotations

import multiprocessing
import os
import re
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import zstandard

from . import chatstore
from .jobs import Job

LINE_RE = re.compile(rb"^\[(?P<ts>[^\]]+)\] #(?P<chan>\S+) (?P<user>[^\s:]+): (?P<msg>.*)$")
MAX_HITS = 5000


@dataclass
class Query:
    text: str = ""
    user: str = ""
    whole_word: bool = False
    regex: bool = False
    date_from: str = ""
    date_to: str = ""
    newest_first: bool = True

    def validate(self) -> str | None:
        if not self.text.strip() and not self.user.strip():
            return "Type some words to look for, a username, or both."
        if self.regex:
            try:
                re.compile(self.text)
            except re.error as e:
                return f"That pattern has a mistake: {e}"
        for d in (self.date_from, self.date_to):
            if d:
                try:
                    date.fromisoformat(d)
                except ValueError:
                    return "Dates should look like 2021-08-23."
        return None


def parse_line(line: bytes) -> dict | None:
    m = LINE_RE.match(line)
    if not m:
        return None
    return {
        "time": m["ts"].decode(), "user": m["user"].decode("utf-8", "replace"),
        "message": m["msg"].decode("utf-8", "replace"),
    }


class _LiteralFinder:
    """Case-insensitive search for plain ASCII text. Much faster than a regex."""

    def __init__(self, buf: bytes, needle: bytes, whole_word: bool, channel: bytes = b""):
        self.needle = needle.lower()
        low = buf.lower()
        # Masking costs time, so only do it when the words could match the channel tag
        if channel and self.needle in b"] #" + channel + b" ":
            low = _mask_channel(low, channel)
        self.low = low
        self.whole_word = whole_word

    def search(self, _buf: bytes, pos: int):
        low, needle = self.low, self.needle
        while True:
            i = low.find(needle, pos)
            if i == -1:
                return None
            j = i + len(needle)
            if self.whole_word and ((i > 0 and _is_word(low[i - 1])) or (j < len(low) and _is_word(low[j]))):
                pos = i + 1
                continue
            return _Span(i, j)


class _Span:
    __slots__ = ("_s", "_e")

    def __init__(self, s, e):
        self._s, self._e = s, e

    def start(self):
        return self._s

    def end(self):
        return self._e


def _is_word(c: int) -> bool:
    return c == 95 or 48 <= c <= 57 or 97 <= c <= 122 or c >= 128


def _mask_channel(buf: bytes, channel: bytes) -> bytes:
    """Blank out the channel name that starts every line, keeping every offset the same,
    so a search for the channel's own name only finds it in messages."""
    if not channel:
        return buf
    tag = b"] #" + channel + b" "
    return buf.replace(tag, b"] #" + b"\x00" * len(channel) + b" ")


def _make_finder(buf: bytes, q_text: str, q_regex: bool, q_whole: bool, user: bytes, channel: bytes):
    """Return (finder, check). finder.search(scan, pos) finds candidate spots; check(message)
    confirms the text is in the message part of the line."""
    if q_text and not q_regex and q_text.isascii():
        f = _LiteralFinder(buf, q_text.encode(), q_whole, channel)
        return f, f.low, lambda msg: _literal_in(msg, q_text, q_whole)
    if q_text:
        pat = q_text if q_regex else _ci_literal(q_text)
        if q_whole:
            pat = rf"(?<![\w]){pat}(?![\w])"
        r = re.compile(pat.encode("utf-8"), re.IGNORECASE)
        return r, _mask_channel(buf, channel), lambda msg: r.search(msg) is not None
    f = _LiteralFinder(buf, b" " + user + b": ", False)
    return f, f.low, None


def _ci_literal(text: str) -> str:
    """A regex for text that also matches other letter cases of non-English letters, which
    a bytes regex can't fold by itself (ü also matches Ü)."""
    out = []
    for ch in text:
        lo, up = ch.lower(), ch.upper()
        if not ch.isascii() and lo != up and len(lo) == 1 and len(up) == 1:
            out.append(f"(?:{re.escape(lo)}|{re.escape(up)})")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def _literal_in(msg: bytes, text: str, whole: bool) -> bool:
    return _LiteralFinder(msg, text.encode(), whole).search(msg, 0) is not None


def _search_buffer(buf: bytes, q_text: str, q_regex: bool, q_whole: bool, user: bytes,
                   max_hits: int, channel: bytes = b"") -> list[tuple[int, bytes]]:
    """Return (line number, line) for lines that match. Line numbers start at 0."""
    hits: list[tuple[int, bytes]] = []
    user = user.lower()
    finder, scan, msg_ok = _make_finder(buf, q_text, q_regex, q_whole, user, channel)
    line_no = 0
    counted_to = 0
    last_start = -1
    pos = 0
    n = len(buf)
    while pos < n and len(hits) < max_hits:
        m = finder.search(scan, pos)
        if not m:
            break
        start = buf.rfind(b"\n", 0, m.start()) + 1
        end = buf.find(b"\n", m.end())
        if end == -1:
            end = n
        pos = end + 1
        if start == last_start:
            continue
        last_start = start
        line = buf[start:end].rstrip(b"\r")
        lm = LINE_RE.match(line)
        if not lm:
            continue
        if user and lm["user"].lower() != user:
            continue
        if msg_ok is not None and not msg_ok(lm["msg"]):
            continue  # matched the time or the username, not the message
        line_no += buf.count(b"\n", counted_to, start)
        counted_to = start
        hits.append((line_no, line))
    return hits


def search_day_file(path: str, q_text: str, q_regex: bool, q_whole: bool, user: str,
                    max_hits: int, channel: str = "") -> list[tuple[int, bytes]]:
    with open(path, "rb") as f:
        buf = zstandard.ZstdDecompressor().decompress(f.read(), max_output_size=2 ** 31)
    return _search_buffer(buf, q_text, q_regex, q_whole, user.lower().encode(), max_hits, channel.encode())


_POOL: ProcessPoolExecutor | None = None


def _pool() -> ProcessPoolExecutor:
    global _POOL
    if _POOL is None:
        # "spawn" on every system: forking a process that runs web server threads can hang
        _POOL = ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2)),
                                    mp_context=multiprocessing.get_context("spawn"))
    return _POOL


def shutdown():
    """Stop the worker processes without waiting long, so quitting never hangs."""
    global _POOL
    if _POOL is None:
        return
    procs = list(getattr(_POOL, "_processes", {}).values())
    _POOL.shutdown(wait=False, cancel_futures=True)
    for p in procs:
        p.join(timeout=3)
        if p.is_alive():
            p.terminate()
    _POOL = None


def run(job: Job, channel_dir: Path, q: Query) -> None:
    days = chatstore.stored_days(channel_dir)
    if q.date_from:
        days = [d for d in days if d >= date.fromisoformat(q.date_from)]
    if q.date_to:
        days = [d for d in days if d <= date.fromisoformat(q.date_to)]
    if not days:
        job.result = {"hits": [], "truncated": False, "days_searched": 0}
        job.progress(message="No downloaded chat in that date range yet.")
        return
    days.sort(reverse=q.newest_first)
    user = q.user.strip().lstrip("@").lower()
    results: dict[date, list] = {}
    job.result = {"hits": [], "truncated": False, "days_searched": 0}
    job.progress(done=0, total=len(days), message=f"Searching {len(days):,} days")
    total_hits = 0
    truncated = False
    pool = _pool()
    futures = {}
    # Submit in batches so that a stop or a full result list doesn't leave thousands queued
    idx = 0
    batch = max(8, (os.cpu_count() or 2) * 4)
    done = 0
    while idx < len(days) or futures:
        while idx < len(days) and len(futures) < batch and not truncated:
            d = days[idx]
            idx += 1
            futures[pool.submit(search_day_file, str(chatstore.day_path(channel_dir, d)), q.text.strip(),
                                  q.regex, q.whole_word, user, MAX_HITS, channel_dir.name)] = d
        if not futures:
            break
        fut = next(as_completed(futures))
        d = futures.pop(fut)
        done += 1
        try:
            hits = fut.result()
        except Exception as e:
            job.add_error(f"{d.isoformat()}: {e}")
            hits = []
        if hits:
            results[d] = hits
            total_hits += len(hits)
            if total_hits >= MAX_HITS:
                truncated = True
        job.progress(done=done, message=f"Searched {done:,} of {len(days):,} days, {total_hits:,} found")
        job.result = _collect(results, q.newest_first, truncated, done)
        if job.stopping:
            for f in futures:
                f.cancel()
            futures.clear()
            break
        job.checkpoint()
    job.result = _collect(results, q.newest_first, truncated, done)
    found = len(job.result["hits"])
    msg = f"Found {found:,} message{'s' if found != 1 else ''} in {done:,} days"
    if truncated:
        msg += f". It stopped at {MAX_HITS:,}, so narrow the dates or words to see the rest"
    job.progress(message=msg)


def _collect(results: dict[date, list], newest_first: bool, truncated: bool, days_searched: int) -> dict:
    hits = []
    for d in sorted(results, reverse=newest_first):
        day_hits = results[d]
        if newest_first:
            day_hits = list(reversed(day_hits))
        for line_no, line in day_hits:
            p = parse_line(line)
            if p:
                p["day"] = d.isoformat()
                p["line"] = line_no
                hits.append(p)
    if truncated:
        hits = hits[:MAX_HITS]
    return {"hits": hits, "truncated": truncated, "days_searched": days_searched}


def context(channel_dir: Path, day: date, line_no: int, before: int = 25, after: int = 25) -> list[dict]:
    lines = [ln.rstrip(b"\r") for ln in chatstore.read_day(channel_dir, day).split(b"\n")]
    lo = max(0, line_no - before)
    out = []
    for i in range(lo, min(len(lines), line_no + after + 1)):
        p = parse_line(lines[i])
        if p:
            p["line"] = i
            p["day"] = day.isoformat()
            p["match"] = i == line_no
            out.append(p)
    return out
