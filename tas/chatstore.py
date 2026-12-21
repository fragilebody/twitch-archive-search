"""Local copy of a channel's chat: one zstd-compressed plain text file per day.

Layout: <data>/channels/<channel>/chat/<year>/<YYYY-MM-DD>.txt.zst
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import zstandard

from . import ivr
from .jobs import Job

ZSTD_LEVEL = 19


def chat_dir(channel_dir: Path) -> Path:
    return channel_dir / "chat"


def day_path(channel_dir: Path, day: date) -> Path:
    return chat_dir(channel_dir) / f"{day.year:04d}" / f"{day.isoformat()}.txt.zst"


def stored_days(channel_dir: Path) -> list[date]:
    out = []
    base = chat_dir(channel_dir)
    if not base.exists():
        return out
    for p in base.glob("*/*.txt.zst"):
        try:
            out.append(date.fromisoformat(p.name[:10]))
        except ValueError:
            pass
    return sorted(out)


def read_day(channel_dir: Path, day: date) -> bytes:
    p = day_path(channel_dir, day)
    with open(p, "rb") as f:
        return zstandard.ZstdDecompressor().decompress(f.read(), max_output_size=2 ** 31)


def write_day(channel_dir: Path, day: date, text: bytes) -> int:
    p = day_path(channel_dir, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = zstandard.ZstdCompressor(level=ZSTD_LEVEL).compress(text)
    tmp = p.with_name(p.name + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, p)
    return len(data)


def is_complete(path: Path, day: date) -> bool:
    """A day saved before it ended (plus 2 hours for late lines) is downloaded again."""
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except FileNotFoundError:
        return False
    day_end = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1, hours=2)
    return mtime >= day_end


def folder_size(path: Path) -> int:
    total = 0
    if path.exists():
        for p in path.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
    return total


def summary(channel_dir: Path) -> dict:
    days = stored_days(channel_dir)
    return {
        "days": len(days),
        "first": days[0].isoformat() if days else None,
        "last": days[-1].isoformat() if days else None,
        "bytes": folder_size(chat_dir(channel_dir)),
    }


def sync(job: Job, channel: str, channel_dir: Path, start_date: str = "", workers: int = 3) -> None:
    """Download every day logs.ivr.fi has that isn't saved yet. Safe to stop and run again."""
    job.progress(message="Asking logs.ivr.fi which days it has")
    days = ivr.available_days(channel)
    today = datetime.now(timezone.utc).date()
    days = [d for d in days if d < today]  # today isn't finished yet
    if start_date:
        first = date.fromisoformat(start_date)
        days = [d for d in days if d >= first]
    todo = [d for d in days if not is_complete(day_path(channel_dir, d), d)]
    # Newest first, so recent chat is searchable soonest
    todo.sort(reverse=True)
    already = len(days) - len(todo)
    job.progress(done=already, total=len(days),
                 message=f"Downloading {len(todo):,} days of chat" if todo else "All chat is already downloaded")
    if not todo:
        return

    lock = threading.Lock()
    done = already
    failed: list[date] = []

    def one(day: date):
        job.checkpoint()
        text = ivr.fetch_day(channel, day)
        job.checkpoint()
        write_day(channel_dir, day, text)
        return day

    it = iter(todo)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        running = set()

        def submit_next():
            try:
                d = next(it)
            except StopIteration:
                return False
            fut = pool.submit(one, d)
            fut.day = d
            running.add(fut)
            return True

        for _ in range(max(1, workers)):
            submit_next()
        while running:
            finished, _ = wait(running, return_when=FIRST_COMPLETED, timeout=1)
            for fut in finished:
                running.discard(fut)
                try:
                    fut.result()
                    with lock:
                        done += 1
                    job.progress(done=done, message=f"Saved {fut.day.isoformat()}")
                except Exception as e:
                    if job.stopping:
                        continue
                    failed.append(fut.day)
                    job.add_error(f"{fut.day.isoformat()}: {e}")
                if not job.stopping:
                    submit_next()
            if job.stopping:
                for f in running:
                    f.cancel()
            job.checkpoint()
    if failed:
        job.progress(message=f"Finished, but {len(failed)} day(s) didn't download. "
                             "Press Download again later to retry them.")
    else:
        job.progress(message="All chat is downloaded")
