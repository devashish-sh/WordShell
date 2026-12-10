"""Offline Tatoeba English example provider backed by isolated `tatoeba_en.db` FTS5."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from didicktionary.core.attribution import tatoeba_attribution
from didicktionary.models import Attribution, Example

TATOEBA_SOURCE_NAME = "Tatoeba"
TATOEBA_LICENSE_NAME = "CC BY 2.0 FR"


def _quote_fts5_term(term: str) -> str:
    """Safely quote a term for SQLite FTS5 phrase matching."""
    cleaned = term.strip().replace('"', " ")
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return ""
    return f'"{cleaned}"'


class TatoebaProvider:
    """Offline `ExampleProvider` querying Tatoeba English sentences via SQLite FTS5."""

    def __init__(self, db_path: Path, *, version_hint: str = "") -> None:
        self.db_path = Path(db_path)
        self._version_hint = version_hint

    @property
    def name(self) -> str:
        return "tatoeba"

    def is_available(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    def attribution(self) -> Attribution:
        return tatoeba_attribution(version=self._version_hint)

    def fetch_examples(
        self,
        word: str,
        *,
        lemma: str | None = None,
        pos: str | None = None,
        limit: int = 25,
    ) -> list[Example]:
        if not self.is_available():
            return []

        terms: list[str] = []
        for candidate in (word, lemma or ""):
            quoted = _quote_fts5_term(candidate)
            if quoted and quoted not in terms:
                terms.append(quoted)
        if not terms:
            return []

        fts_query = " OR ".join(terms)
        bounded_limit = max(1, min(limit, 100))

        try:
            with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
                conn.row_factory = sqlite3.Row
                # Prefer natural conversational sentence lengths (5–24 words).
                rows = conn.execute(
                    """
                    SELECT s.text, s.author
                    FROM sentences_fts f
                    JOIN sentences s ON s.id = f.rowid
                    WHERE sentences_fts MATCH ?
                      AND s.word_count BETWEEN 5 AND 24
                    LIMIT ?
                    """,
                    (fts_query, bounded_limit),
                ).fetchall()

                # Fallback without length restriction if rare term had no medium-length hits.
                if not rows:
                    rows = conn.execute(
                        """
                        SELECT s.text, s.author
                        FROM sentences_fts f
                        JOIN sentences s ON s.id = f.rowid
                        WHERE sentences_fts MATCH ?
                        LIMIT ?
                        """,
                        (fts_query, bounded_limit),
                    ).fetchall()
        except sqlite3.Error:
            return []

        return [
            Example(
                text=str(row["text"]).strip(),
                source=TATOEBA_SOURCE_NAME,
                license_name=TATOEBA_LICENSE_NAME,
                author=str(row["author"]) if row["author"] else None,
                pos=None,
                sense_id=None,
            )
            for row in rows
            if row["text"]
        ]
