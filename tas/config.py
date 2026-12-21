"""Settings, stored as JSON in the data folder."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

CHANNEL_RE = re.compile(r"^[a-z0-9_]{1,25}$")


def default_data_dir() -> Path:
    override = os.environ.get("TAS_DATA_DIR")
    if override:
        return Path(override)
    home = Path.home()
    docs = home / "Documents"
    base = docs if docs.is_dir() else home
    return base / "Twitch Archive Search"


def normalize_channel(name: str) -> str:
    name = (name or "").strip().lower()
    # Accept a pasted link like https://www.twitch.tv/forsen
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", name)
    if m:
        name = m.group(1).lower()
    return name.lstrip("#@").strip("/")


@dataclass
class Settings:
    channels: list[str] = field(default_factory=lambda: ["forsen"])
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    # Only download chat from this day on (YYYY-MM-DD). Empty means from the first day logged.
    chat_start_date: str = ""
    download_workers: int = 3

    def validate(self) -> list[str]:
        problems = []
        for c in self.channels:
            if not CHANNEL_RE.match(c):
                problems.append(f'"{c}" doesn\'t look like a Twitch channel name. Use only letters, numbers and _.')
        if self.chat_start_date and not re.match(r"^\d{4}-\d{2}-\d{2}$", self.chat_start_date):
            problems.append("The start date should look like 2021-08-23.")
        if not 1 <= int(self.download_workers) <= 6:
            problems.append("Downloads at once should be between 1 and 6.")
        return problems

    @property
    def has_twitch_keys(self) -> bool:
        return bool(self.twitch_client_id.strip() and self.twitch_client_secret.strip())


class Config:
    """Holds the data folder and the settings, safe to use from several threads."""

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir or default_data_dir())
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._path = self.data_dir / "settings.json"
        self.settings = self._load()

    def _load(self) -> Settings:
        if not self._path.exists():
            return Settings()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Settings()
        s = Settings()
        for k, v in raw.items():
            if hasattr(s, k):
                setattr(s, k, v)
        s.channels = [normalize_channel(c) for c in s.channels if normalize_channel(c)]
        return s

    def save(self, settings: Settings) -> None:
        with self._lock:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
            os.replace(tmp, self._path)
            if sys.platform != "win32":
                os.chmod(self._path, 0o600)
            self.settings = settings

    def channel_dir(self, channel: str) -> Path:
        d = self.data_dir / "channels" / channel
        d.mkdir(parents=True, exist_ok=True)
        return d
