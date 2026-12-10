"""Application configuration and XDG-compliant directory layout."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "wordshell"
DEFAULT_OEWN_VERSION = "2025+"
FALLBACK_OEWN_VERSION = "2024"
MIN_OEWN_DISK_BYTES = 150 * 1024 * 1024  # 150 MiB safety margin for download + SQLite build
MIN_KAIKKI_DISK_BYTES = 1500 * 1024 * 1024  # 1.5 GiB safety margin for .jsonl.gz + SQLite build
MIN_TATOEBA_DISK_BYTES = 450 * 1024 * 1024  # 450 MiB safety margin for .tsv.bz2 + FTS5 build

KAIKKI_EN_URLS: tuple[str, ...] = (
    "https://kaikki.org/dictionary/English/kaikki.org-dictionary-English.jsonl.gz",
    "https://kaikki.org/dictionary/English/kaikki.org-dictionary-English.jsonl",
)
TATOEBA_EN_URLS: tuple[str, ...] = (
    "https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences_detailed.tsv.bz2",
)
ONLINE_REQUEST_TIMEOUT_SECONDS = 2.5
ONLINE_DEADLINE_SECONDS = 2.5
ONLINE_CACHE_TTL_SECONDS = 7 * 24 * 3600  # 7 days
SNAPSHOT_CACHE_TTL_SECONDS = 24 * 3600  # 24 hours for composed auto/online snapshots
USER_AGENT = "WordShell/1.0.0 (+https://github.com/devashish-sh/WordShell)"


@dataclass(frozen=True)
class AppPaths:
    """Resolved filesystem paths for WordShell.

    Each upstream dataset is isolated in its own directory and SQLite file so
    individual dataset licenses remain cleanly separated from user data.
    """

    data_dir: Path
    config_dir: Path

    @property
    def datasets_dir(self) -> Path:
        return self.data_dir / "datasets"

    @property
    def downloads_dir(self) -> Path:
        return self.data_dir / "downloads"

    @property
    def staging_dir(self) -> Path:
        return self.data_dir / "staging"

    @property
    def wn_dir(self) -> Path:
        return self.datasets_dir / "wn"

    @property
    def wn_db_path(self) -> Path:
        return self.wn_dir / "wn.db"

    @property
    def kaikki_dir(self) -> Path:
        return self.datasets_dir / "kaikki"

    @property
    def kaikki_db_path(self) -> Path:
        return self.kaikki_dir / "kaikki_en.db"

    @property
    def tatoeba_dir(self) -> Path:
        return self.datasets_dir / "tatoeba"

    @property
    def tatoeba_db_path(self) -> Path:
        return self.tatoeba_dir / "tatoeba_en.db"

    @property
    def user_db_path(self) -> Path:
        return self.data_dir / "user_data.db"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def online_cache_db_path(self) -> Path:
        return self.cache_dir / "online_cache.db"

    def ensure_directories(self) -> None:
        for directory in (
            self.data_dir,
            self.config_dir,
            self.datasets_dir,
            self.downloads_dir,
            self.staging_dir,
            self.cache_dir,
            self.wn_dir,
            self.kaikki_dir,
            self.tatoeba_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def resolve_app_paths(data_dir: Path | None = None, config_dir: Path | None = None) -> AppPaths:
    """Resolve data and config paths respecting env overrides and XDG defaults."""
    explicit_data_dir = data_dir is not None
    if data_dir is None:
        env_data = os.environ.get("WORDSHELL_DATA_DIR")
        if env_data:
            data_dir = Path(env_data).expanduser()
            explicit_data_dir = True
        else:
            xdg_data = os.environ.get("XDG_DATA_HOME")
            base = Path(xdg_data).expanduser() if xdg_data else Path.home() / ".local" / "share"
            data_dir = base / APP_NAME

    if config_dir is None:
        env_config = os.environ.get("WORDSHELL_CONFIG_DIR")
        if env_config:
            config_dir = Path(env_config).expanduser()
        elif explicit_data_dir:
            config_dir = data_dir / "config"
        else:
            xdg_config = os.environ.get("XDG_CONFIG_HOME")
            base = Path(xdg_config).expanduser() if xdg_config else Path.home() / ".config"
            config_dir = base / APP_NAME

    return AppPaths(data_dir=data_dir, config_dir=config_dir)
