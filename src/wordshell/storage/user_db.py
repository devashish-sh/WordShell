"""SQLite user database (`user_data.db`) isolated from upstream lexical datasets.

Keeping user state (history, favorites, ephemeral lookup cache, and dataset
version metadata) in its own SQLite database preserves license separation from
upstream datasets and ensures dataset upgrades never risk user data.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from wordshell.models import (
    DatasetMeta,
    FavoriteRecord,
    HistoryRecord,
    WordEntry,
    normalize_word,
)

SCHEMA_VERSION = 2


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class UserDatabase:
    """Manages WordShell's local `user_data.db` SQLite store."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            current_version = conn.execute("PRAGMA user_version").fetchone()[0]
            if current_version < 1:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS history (
                        normalized_word TEXT PRIMARY KEY,
                        word TEXT NOT NULL,
                        simple_meaning TEXT NOT NULL,
                        pos TEXT NOT NULL DEFAULT '',
                        ipa TEXT NOT NULL DEFAULT '',
                        lookup_count INTEGER NOT NULL DEFAULT 1,
                        first_looked_up_at TEXT NOT NULL,
                        last_looked_up_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_history_last_looked
                        ON history(last_looked_up_at DESC);

                    CREATE TABLE IF NOT EXISTS favorites (
                        normalized_word TEXT PRIMARY KEY,
                        word TEXT NOT NULL,
                        simple_meaning TEXT NOT NULL DEFAULT '',
                        note TEXT,
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_favorites_created
                        ON favorites(created_at DESC);

                    CREATE TABLE IF NOT EXISTS lookup_cache (
                        cache_key TEXT PRIMARY KEY,
                        dataset_fingerprint TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        cached_at TEXT NOT NULL,
                        expires_epoch REAL
                    );

                    CREATE TABLE IF NOT EXISTS dataset_meta (
                        name TEXT PRIMARY KEY,
                        version TEXT NOT NULL,
                        source_url TEXT NOT NULL,
                        license_name TEXT NOT NULL,
                        license_url TEXT NOT NULL,
                        checksum_sha256 TEXT NOT NULL DEFAULT '',
                        installed_at TEXT NOT NULL,
                        entry_count INTEGER NOT NULL DEFAULT 0,
                        db_path TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL DEFAULT 0
                    );

                    PRAGMA user_version = 2;
                    """
                )
            elif current_version < 2:
                cols = {
                    str(row["name"])
                    for row in conn.execute("PRAGMA table_info(lookup_cache)").fetchall()
                }
                if "expires_epoch" not in cols:
                    conn.execute("ALTER TABLE lookup_cache ADD COLUMN expires_epoch REAL")
                conn.execute("PRAGMA user_version = 2")

    # ------------------------------------------------------------------
    # Search history
    # ------------------------------------------------------------------
    def record_lookup(
        self,
        word: str,
        simple_meaning: str,
        pos: str = "",
        ipa: str = "",
    ) -> None:
        """Insert or update a word in search history."""
        norm = normalize_word(word)
        if not norm:
            return
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO history (
                    normalized_word, word, simple_meaning, pos, ipa,
                    lookup_count, first_looked_up_at, last_looked_up_at
                )
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(normalized_word) DO UPDATE SET
                    word = excluded.word,
                    simple_meaning = excluded.simple_meaning,
                    pos = excluded.pos,
                    ipa = excluded.ipa,
                    lookup_count = history.lookup_count + 1,
                    last_looked_up_at = excluded.last_looked_up_at
                """,
                (norm, word.strip(), simple_meaning.strip(), pos, ipa, now, now),
            )

    def get_history(self, limit: int = 25) -> list[HistoryRecord]:
        """Return recent lookup history ordered by most recent lookup first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    h.word,
                    h.normalized_word,
                    h.simple_meaning,
                    h.pos,
                    h.ipa,
                    h.lookup_count,
                    h.first_looked_up_at,
                    h.last_looked_up_at,
                    CASE WHEN f.normalized_word IS NOT NULL THEN 1 ELSE 0 END AS is_favorite
                FROM history h
                LEFT JOIN favorites f ON f.normalized_word = h.normalized_word
                ORDER BY h.last_looked_up_at DESC, h.rowid DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()

        return [
            HistoryRecord(
                word=row["word"],
                normalized_word=row["normalized_word"],
                simple_meaning=row["simple_meaning"],
                pos=row["pos"],
                ipa=row["ipa"],
                lookup_count=row["lookup_count"],
                first_looked_up_at=row["first_looked_up_at"],
                last_looked_up_at=row["last_looked_up_at"],
                is_favorite=bool(row["is_favorite"]),
            )
            for row in rows
        ]

    def get_history_entry(self, word: str) -> HistoryRecord | None:
        """Fetch a single history record by word if present."""
        norm = normalize_word(word)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    h.word,
                    h.normalized_word,
                    h.simple_meaning,
                    h.pos,
                    h.ipa,
                    h.lookup_count,
                    h.first_looked_up_at,
                    h.last_looked_up_at,
                    CASE WHEN f.normalized_word IS NOT NULL THEN 1 ELSE 0 END AS is_favorite
                FROM history h
                LEFT JOIN favorites f ON f.normalized_word = h.normalized_word
                WHERE h.normalized_word = ?
                """,
                (norm,),
            ).fetchone()
        if row is None:
            return None
        return HistoryRecord(
            word=row["word"],
            normalized_word=row["normalized_word"],
            simple_meaning=row["simple_meaning"],
            pos=row["pos"],
            ipa=row["ipa"],
            lookup_count=row["lookup_count"],
            first_looked_up_at=row["first_looked_up_at"],
            last_looked_up_at=row["last_looked_up_at"],
            is_favorite=bool(row["is_favorite"]),
        )

    def clear_history(self) -> int:
        """Delete all history rows and return count deleted."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM history")
            return cur.rowcount

    # ------------------------------------------------------------------
    # Favorites
    # ------------------------------------------------------------------
    def add_favorite(
        self,
        word: str,
        simple_meaning: str = "",
        note: str | None = None,
    ) -> FavoriteRecord:
        """Bookmark a word (or update its meaning/note if already bookmarked)."""
        norm = normalize_word(word)
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO favorites (normalized_word, word, simple_meaning, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(normalized_word) DO UPDATE SET
                    word = excluded.word,
                    simple_meaning = CASE
                        WHEN excluded.simple_meaning != '' THEN excluded.simple_meaning
                        ELSE favorites.simple_meaning
                    END,
                    note = COALESCE(excluded.note, favorites.note)
                """,
                (norm, word.strip(), simple_meaning.strip(), note, now),
            )
            row = conn.execute(
                "SELECT * FROM favorites WHERE normalized_word = ?",
                (norm,),
            ).fetchone()

        return FavoriteRecord(
            word=row["word"],
            normalized_word=row["normalized_word"],
            simple_meaning=row["simple_meaning"],
            note=row["note"],
            created_at=row["created_at"],
        )

    def remove_favorite(self, word: str) -> bool:
        """Remove a word from favorites; returns True if it existed."""
        norm = normalize_word(word)
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM favorites WHERE normalized_word = ?", (norm,))
            return cur.rowcount > 0

    def get_favorite(self, word: str) -> FavoriteRecord | None:
        """Retrieve a favorite record if the word is bookmarked."""
        norm = normalize_word(word)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM favorites WHERE normalized_word = ?",
                (norm,),
            ).fetchone()
        if row is None:
            return None
        return FavoriteRecord(
            word=row["word"],
            normalized_word=row["normalized_word"],
            simple_meaning=row["simple_meaning"],
            note=row["note"],
            created_at=row["created_at"],
        )

    def list_favorites(self) -> list[FavoriteRecord]:
        """List all favorites ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM favorites ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [
            FavoriteRecord(
                word=row["word"],
                normalized_word=row["normalized_word"],
                simple_meaning=row["simple_meaning"],
                note=row["note"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Ephemeral lookup cache (invalidated automatically when datasets change)
    # ------------------------------------------------------------------
    def get_cached_entry(
        self,
        cache_key: str,
        dataset_fingerprint: str,
        *,
        allow_expired: bool = False,
        now_epoch: float | None = None,
    ) -> WordEntry | None:
        """Return a cached WordEntry if its dataset fingerprint and TTL still match."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT payload_json, expires_epoch FROM lookup_cache
                WHERE cache_key = ? AND dataset_fingerprint = ?
                """,
                (cache_key, dataset_fingerprint),
            ).fetchone()
        if row is None:
            return None
        expires_epoch = row["expires_epoch"]
        if expires_epoch is not None and not allow_expired:
            now = time.time() if now_epoch is None else now_epoch
            if now >= float(expires_epoch):
                return None
        try:
            return WordEntry.from_dict(json.loads(row["payload_json"]))
        except (json.JSONDecodeError, KeyError, TypeError):
            return None

    def set_cached_entry(
        self,
        cache_key: str,
        dataset_fingerprint: str,
        entry: WordEntry,
        *,
        ttl_seconds: int | None = None,
        now_epoch: float | None = None,
    ) -> None:
        """Store a composed WordEntry snapshot in the local lookup cache."""
        payload = json.dumps(entry.to_dict(), ensure_ascii=False)
        expires_epoch: float | None = None
        if ttl_seconds is not None:
            now = time.time() if now_epoch is None else now_epoch
            expires_epoch = now + max(0, int(ttl_seconds))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lookup_cache (
                    cache_key, dataset_fingerprint, payload_json, cached_at, expires_epoch
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    dataset_fingerprint = excluded.dataset_fingerprint,
                    payload_json = excluded.payload_json,
                    cached_at = excluded.cached_at,
                    expires_epoch = excluded.expires_epoch
                """,
                (cache_key, dataset_fingerprint, payload, _utc_now(), expires_epoch),
            )

    def invalidate_cache(self) -> int:
        """Clear all cached lookup entries."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM lookup_cache")
            return cur.rowcount

    # ------------------------------------------------------------------
    # Dataset version & integrity tracking
    # ------------------------------------------------------------------
    def upsert_dataset_meta(self, meta: DatasetMeta) -> None:
        """Record or update installed dataset version, license, and checksum metadata."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO dataset_meta (
                    name, version, source_url, license_name, license_url,
                    checksum_sha256, installed_at, entry_count, db_path, size_bytes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    version = excluded.version,
                    source_url = excluded.source_url,
                    license_name = excluded.license_name,
                    license_url = excluded.license_url,
                    checksum_sha256 = excluded.checksum_sha256,
                    installed_at = excluded.installed_at,
                    entry_count = excluded.entry_count,
                    db_path = excluded.db_path,
                    size_bytes = excluded.size_bytes
                """,
                (
                    meta.name,
                    meta.version,
                    meta.source_url,
                    meta.license_name,
                    meta.license_url,
                    meta.checksum_sha256,
                    meta.installed_at,
                    meta.entry_count,
                    meta.db_path,
                    meta.size_bytes,
                ),
            )
            # Automatically invalidate cached lookups whenever dataset versions change.
            conn.execute("DELETE FROM lookup_cache")

    def get_dataset_meta(self, name: str) -> DatasetMeta | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM dataset_meta WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        return DatasetMeta(**dict(row))

    def list_datasets(self) -> list[DatasetMeta]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM dataset_meta ORDER BY name ASC").fetchall()
        return [DatasetMeta(**dict(row)) for row in rows]

    def dataset_fingerprint(self) -> str:
        """Compute a stable fingerprint of installed dataset versions & checksums."""
        datasets = self.list_datasets()
        if not datasets:
            return "no-datasets"
        joined = "|".join(f"{d.name}:{d.version}:{d.checksum_sha256[:12]}" for d in datasets)
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
