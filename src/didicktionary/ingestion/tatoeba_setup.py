"""Tatoeba English example corpus setup and SQLite FTS5 indexer.

Consumes `eng_sentences_detailed.tsv.bz2` (or plain `.tsv`) so contributor
usernames are stored alongside every sentence for CC BY 2.0 FR attribution.
Stored in an isolated `tatoeba_en.db` file separate from OEWN and Kaikki.
"""

from __future__ import annotations

import bz2
import csv
import re
import shutil
import sqlite3
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from didicktionary.config import MIN_TATOEBA_DISK_BYTES, TATOEBA_EN_URLS, AppPaths
from didicktionary.ingestion.dataset_manager import (
    DatabaseValidationError,
    DatasetError,
    compute_sha256,
    download_resumable,
    safe_replace_database,
    validate_disk_space,
    verify_sha256,
)
from didicktionary.models import DatasetMeta
from didicktionary.storage.user_db import UserDatabase

DATASET_NAME = "tatoeba"
TATOEBA_LICENSE_NAME = "CC BY 2.0 FR"
TATOEBA_LICENSE_URL = "https://creativecommons.org/licenses/by/2.0/fr/"

_COMMIT_BATCH = 25_000
_WORD_RE = re.compile(r"[A-Za-z0-9'-]+")


def _open_tsv(path: Path):
    if path.suffix == ".bz2":
        return bz2.open(path, "rt", encoding="utf-8", errors="replace", newline="")
    return path.open("rt", encoding="utf-8", errors="replace", newline="")


def index_tatoeba_tsv(
    source_path: Path,
    staged_db_path: Path,
    *,
    progress_callback: Callable[[int], None] | None = None,
) -> int:
    """Stream-index a Tatoeba detailed TSV(.bz2) file into a staged SQLite FTS5 database."""
    staged_db_path.parent.mkdir(parents=True, exist_ok=True)
    staged_db_path.unlink(missing_ok=True)

    conn = sqlite3.connect(staged_db_path)
    try:
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.executescript(
            """
            CREATE TABLE sentences (
                id INTEGER PRIMARY KEY,
                text TEXT NOT NULL,
                author TEXT,
                word_count INTEGER NOT NULL
            );

            CREATE VIRTUAL TABLE sentences_fts USING fts5(
                text,
                content='sentences',
                content_rowid='id',
                tokenize='unicode61'
            );
            """
        )

        batch: list[tuple[int, str, str | None, int]] = []
        indexed = 0

        with _open_tsv(source_path) as fh:
            reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
            for row in reader:
                if len(row) < 3:
                    continue
                lang = row[1].strip().lower()
                if lang != "eng":
                    continue
                try:
                    sent_id = int(row[0].strip())
                except ValueError:
                    continue

                text = " ".join(row[2].strip().split())
                if not text:
                    continue

                raw_author = row[3].strip() if len(row) >= 4 else ""
                author = None if (not raw_author or raw_author == r"\N") else raw_author
                wc = len(_WORD_RE.findall(text))
                if wc < 2:
                    continue

                batch.append((sent_id, text, author, wc))
                indexed += 1

                if len(batch) >= _COMMIT_BATCH:
                    conn.executemany(
                        "INSERT OR IGNORE INTO sentences (id, text, author, word_count) "
                        "VALUES (?, ?, ?, ?)",
                        batch,
                    )
                    conn.commit()
                    batch.clear()
                    if progress_callback:
                        progress_callback(indexed)

        if batch:
            conn.executemany(
                "INSERT OR IGNORE INTO sentences (id, text, author, word_count) "
                "VALUES (?, ?, ?, ?)",
                batch,
            )
            conn.commit()

        # Build the FTS5 index in a single optimized pass after all rows are loaded.
        conn.execute("CREATE INDEX idx_sentences_word_count ON sentences(word_count)")
        conn.execute("INSERT INTO sentences_fts(sentences_fts) VALUES('rebuild')")
        conn.commit()

        if progress_callback:
            progress_callback(indexed)
        return indexed
    finally:
        conn.close()


def _validate_tatoeba_db(conn: sqlite3.Connection) -> None:
    count = int(conn.execute("SELECT COUNT(*) FROM sentences").fetchone()[0])
    if count < 1:
        raise DatabaseValidationError("Staged tatoeba_en.db contains zero English sentences.")
    # Verify FTS5 virtual table is readable and indexed.
    conn.execute("SELECT rowid FROM sentences_fts LIMIT 1").fetchall()


def setup_tatoeba(
    paths: AppPaths,
    user_db: UserDatabase,
    *,
    local_file: Path | None = None,
    expected_sha256: str | None = None,
    force: bool = False,
    console: Console | None = None,
) -> DatasetMeta:
    """Download (or import), verify, index into FTS5, and atomically install `tatoeba_en.db`."""
    paths.ensure_directories()
    console = console or Console()

    existing = user_db.get_dataset_meta(DATASET_NAME)
    if not force and existing is not None and paths.tatoeba_db_path.exists():
        console.print(
            f"[green]Tatoeba English sentences ({existing.version}) is already installed "
            f"({existing.entry_count:,} sentences). Use --force to rebuild.[/green]"
        )
        return existing

    validate_disk_space(paths.data_dir, MIN_TATOEBA_DISK_BYTES)

    if local_file is not None:
        source_path = Path(local_file).expanduser().resolve()
        if not source_path.exists():
            raise DatasetError(f"Local Tatoeba file not found: '{source_path}'")
        sha = (
            verify_sha256(source_path, expected_sha256)
            if expected_sha256
            else compute_sha256(source_path)
        )
        source_url = f"file://{source_path}"
    else:
        url = TATOEBA_EN_URLS[0]
        source_url = url
        archive_path = paths.downloads_dir / "eng_sentences_detailed.tsv.bz2"

        with Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=console,
            transient=True,
        ) as progress:
            task_id = progress.add_task("Downloading Tatoeba English TSV", total=None)

            def _on_progress(
                downloaded: int,
                total: int | None,
                _task_id=task_id,
                _progress=progress,
            ) -> None:
                _progress.update(_task_id, completed=downloaded, total=total)

            download_result = download_resumable(
                url,
                archive_path,
                expected_sha256=expected_sha256,
                required_bytes=MIN_TATOEBA_DISK_BYTES,
                progress_callback=_on_progress,
            )

        source_path = download_result.path
        sha = download_result.sha256

    build_dir = paths.staging_dir / f"tatoeba_{uuid.uuid4().hex[:8]}"
    build_dir.mkdir(parents=True, exist_ok=True)
    staged_db = build_dir / "tatoeba_en.db"

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            console=console,
            transient=True,
        ) as progress:
            task_id = progress.add_task(
                "Indexing Tatoeba English sentences into SQLite FTS5...",
                total=None,
            )

            def _on_index(count: int) -> None:
                progress.update(
                    task_id,
                    description=f"Indexing Tatoeba sentences ({count:,} loaded)...",
                )

            sentence_count = index_tatoeba_tsv(
                source_path,
                staged_db,
                progress_callback=_on_index,
            )

        safe_replace_database(staged_db, paths.tatoeba_db_path, validator=_validate_tatoeba_db)

        installed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta = DatasetMeta(
            name=DATASET_NAME,
            version=installed_at[:10],
            source_url=source_url,
            license_name=TATOEBA_LICENSE_NAME,
            license_url=TATOEBA_LICENSE_URL,
            checksum_sha256=sha,
            installed_at=installed_at,
            entry_count=sentence_count,
            db_path=str(paths.tatoeba_db_path),
            size_bytes=paths.tatoeba_db_path.stat().st_size,
        )
        user_db.upsert_dataset_meta(meta)
        return meta
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)
