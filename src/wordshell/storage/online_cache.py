"""Persistent SQLite cache for online provider responses (`online_cache.db`).

Logically separated from `user_data.db` so third-party online dictionary data
stays cleanly separated from personal user history and favorites while remaining
accessible in offline mode and refreshable after TTL expiration.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from wordshell.config import ONLINE_CACHE_TTL_SECONDS
from wordshell.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    normalize_pos,
    normalize_word,
)
from wordshell.providers.base import ProviderResult

SCHEMA_VERSION = 1


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class CachedProviderEntry:
    """Cached dictionary provider response with retrieval and expiry metadata."""

    result: ProviderResult
    retrieved_at: str
    is_expired: bool


@dataclass(frozen=True)
class CachedExamplesEntry:
    """Cached online example provider response with retrieval and expiry metadata."""

    examples: list[Example]
    attribution: Attribution | None
    retrieved_at: str
    is_expired: bool


def _serialize_provider_result(result: ProviderResult) -> dict[str, Any]:
    return {
        "headword": result.headword,
        "lemma": result.lemma,
        "senses": [s.to_dict() for s in result.senses],
        "pronunciations": [p.to_dict() for p in result.pronunciations],
        "examples": [e.to_dict() for e in result.examples],
        "forms": list(result.forms),
        "attribution": result.attribution.to_dict() if result.attribution else None,
    }


def _deserialize_provider_result(data: dict[str, Any]) -> ProviderResult:
    attr_raw = data.get("attribution")
    return ProviderResult(
        headword=data["headword"],
        lemma=data["lemma"],
        senses=[Sense.from_dict(s) for s in data.get("senses", [])],
        pronunciations=[Pronunciation.from_dict(p) for p in data.get("pronunciations", [])],
        examples=[Example.from_dict(e) for e in data.get("examples", [])],
        forms=list(data.get("forms", [])),
        attribution=Attribution.from_dict(attr_raw) if attr_raw else None,
    )


class OnlineCacheDatabase:
    """Persistent SQLite cache storing normalized online provider payloads with TTL."""

    def __init__(
        self,
        db_path: Path,
        *,
        default_ttl_seconds: int = ONLINE_CACHE_TTL_SECONDS,
    ) -> None:
        self.db_path = Path(db_path)
        self.default_ttl_seconds = max(1, int(default_ttl_seconds))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            ver = conn.execute("PRAGMA user_version").fetchone()[0]
            if ver < 1:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS provider_cache (
                        cache_key TEXT PRIMARY KEY,
                        provider_name TEXT NOT NULL,
                        word_lower TEXT NOT NULL,
                        pos_filter TEXT NOT NULL,
                        source_name TEXT NOT NULL DEFAULT '',
                        payload_json TEXT NOT NULL,
                        retrieved_at TEXT NOT NULL,
                        retrieved_epoch REAL NOT NULL,
                        expires_epoch REAL NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_provider_cache_word
                        ON provider_cache(word_lower);

                    CREATE TABLE IF NOT EXISTS example_cache (
                        cache_key TEXT PRIMARY KEY,
                        provider_name TEXT NOT NULL,
                        word_lower TEXT NOT NULL,
                        source_name TEXT NOT NULL DEFAULT '',
                        payload_json TEXT NOT NULL,
                        retrieved_at TEXT NOT NULL,
                        retrieved_epoch REAL NOT NULL,
                        expires_epoch REAL NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_example_cache_word
                        ON example_cache(word_lower);

                    PRAGMA user_version = 1;
                    """
                )

    @staticmethod
    def _provider_key(provider_name: str, word: str, pos: str | None) -> tuple[str, str, str]:
        w = normalize_word(word)
        p = normalize_pos(pos) if pos else "*"
        return f"{provider_name}|{w}|{p}", w, p

    @staticmethod
    def _example_key(provider_name: str, word: str) -> tuple[str, str]:
        w = normalize_word(word)
        return f"{provider_name}|{w}", w

    def get_provider_result(
        self,
        provider_name: str,
        word: str,
        pos: str | None = None,
        *,
        allow_expired: bool = False,
        now_epoch: float | None = None,
    ) -> CachedProviderEntry | None:
        key, _, _ = self._provider_key(provider_name, word, pos)
        now = time.time() if now_epoch is None else now_epoch

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT payload_json, retrieved_at, expires_epoch
                FROM provider_cache
                WHERE cache_key = ?
                """,
                (key,),
            ).fetchone()

        if row is None:
            return None

        expired = now >= float(row["expires_epoch"])
        if expired and not allow_expired:
            return None

        try:
            result = _deserialize_provider_result(json.loads(row["payload_json"]))
        except (json.JSONDecodeError, KeyError, TypeError):
            return None

        return CachedProviderEntry(
            result=result,
            retrieved_at=str(row["retrieved_at"]),
            is_expired=expired,
        )

    def set_provider_result(
        self,
        provider_name: str,
        word: str,
        result: ProviderResult,
        *,
        pos: str | None = None,
        ttl_seconds: int | None = None,
        now_epoch: float | None = None,
    ) -> None:
        key, norm_w, norm_p = self._provider_key(provider_name, word, pos)
        now = time.time() if now_epoch is None else now_epoch
        ttl = self.default_ttl_seconds if ttl_seconds is None else max(0, int(ttl_seconds))
        expires = now + ttl
        source_name = result.attribution.source_name if result.attribution else provider_name
        payload = json.dumps(_serialize_provider_result(result), ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO provider_cache (
                    cache_key, provider_name, word_lower, pos_filter, source_name,
                    payload_json, retrieved_at, retrieved_epoch, expires_epoch
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    source_name = excluded.source_name,
                    payload_json = excluded.payload_json,
                    retrieved_at = excluded.retrieved_at,
                    retrieved_epoch = excluded.retrieved_epoch,
                    expires_epoch = excluded.expires_epoch
                """,
                (
                    key,
                    provider_name,
                    norm_w,
                    norm_p,
                    source_name,
                    payload,
                    _utc_iso(now),
                    now,
                    expires,
                ),
            )

    def get_examples(
        self,
        provider_name: str,
        word: str,
        *,
        allow_expired: bool = False,
        now_epoch: float | None = None,
    ) -> CachedExamplesEntry | None:
        key, _ = self._example_key(provider_name, word)
        now = time.time() if now_epoch is None else now_epoch

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT payload_json, retrieved_at, expires_epoch
                FROM example_cache
                WHERE cache_key = ?
                """,
                (key,),
            ).fetchone()

        if row is None:
            return None

        expired = now >= float(row["expires_epoch"])
        if expired and not allow_expired:
            return None

        try:
            raw = json.loads(row["payload_json"])
            examples = [Example.from_dict(item) for item in raw.get("examples", [])]
            attr_raw = raw.get("attribution")
            attribution = Attribution.from_dict(attr_raw) if attr_raw else None
        except (json.JSONDecodeError, KeyError, TypeError):
            return None

        return CachedExamplesEntry(
            examples=examples,
            attribution=attribution,
            retrieved_at=str(row["retrieved_at"]),
            is_expired=expired,
        )

    def set_examples(
        self,
        provider_name: str,
        word: str,
        examples: list[Example],
        *,
        attribution: Attribution | None = None,
        ttl_seconds: int | None = None,
        now_epoch: float | None = None,
    ) -> None:
        key, norm_w = self._example_key(provider_name, word)
        now = time.time() if now_epoch is None else now_epoch
        ttl = self.default_ttl_seconds if ttl_seconds is None else max(0, int(ttl_seconds))
        expires = now + ttl
        source_name = attribution.source_name if attribution else provider_name
        payload = json.dumps(
            {
                "examples": [ex.to_dict() for ex in examples],
                "attribution": attribution.to_dict() if attribution else None,
            },
            ensure_ascii=False,
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO example_cache (
                    cache_key, provider_name, word_lower, source_name,
                    payload_json, retrieved_at, retrieved_epoch, expires_epoch
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    source_name = excluded.source_name,
                    payload_json = excluded.payload_json,
                    retrieved_at = excluded.retrieved_at,
                    retrieved_epoch = excluded.retrieved_epoch,
                    expires_epoch = excluded.expires_epoch
                """,
                (key, provider_name, norm_w, source_name, payload, _utc_iso(now), now, expires),
            )

    def clear(self) -> int:
        """Delete all cached online provider entries and return total deleted."""
        with self._connect() as conn:
            c1 = conn.execute("DELETE FROM provider_cache").rowcount
            c2 = conn.execute("DELETE FROM example_cache").rowcount
            return c1 + c2
