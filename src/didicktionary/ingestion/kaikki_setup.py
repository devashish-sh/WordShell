"""Kaikki.org / English Wiktionary offline dataset setup and streaming SQLite indexer.

Streams `.jsonl.gz` or `.jsonl` line-by-line into an isolated `kaikki_en.db`
without keeping raw multi-gigabyte dumps in memory or merging into other
datasets (preserving CC BY-SA 4.0 & GFDL license boundaries).
"""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import uuid
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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

from didicktionary.config import KAIKKI_EN_URLS, MIN_KAIKKI_DISK_BYTES, AppPaths
from didicktionary.ingestion.dataset_manager import (
    DatabaseValidationError,
    DatasetError,
    compute_sha256,
    download_resumable,
    safe_replace_database,
    validate_disk_space,
    verify_sha256,
)
from didicktionary.models import DatasetMeta, normalize_pos, normalize_word
from didicktionary.storage.user_db import UserDatabase

DATASET_NAME = "kaikki"
KAIKKI_LICENSE_NAME = "CC BY-SA 4.0 & GFDL"
KAIKKI_LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"

_COMMIT_BATCH = 10_000


def _extract_word_list(raw_items: Any, limit: int = 10) -> list[str]:
    if not isinstance(raw_items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        val = (
            item.get("word") if isinstance(item, dict) else (item if isinstance(item, str) else "")
        )
        clean = str(val).strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        out.append(clean)
        if len(out) >= limit:
            break
    return out


def _compact_entry(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]] | None:
    """Extract only needed lexical fields so `kaikki_en.db` remains compact and fast."""
    lang_code = str(raw.get("lang_code") or "en").lower()
    if lang_code != "en":
        return None

    word = str(raw.get("word") or "").strip()
    if not word:
        return None

    raw_senses = raw.get("senses")
    if not isinstance(raw_senses, list) or not raw_senses:
        return None

    compact_senses: list[dict[str, Any]] = []
    for sense in raw_senses:
        if not isinstance(sense, dict):
            continue
        glosses = sense.get("glosses") or sense.get("raw_glosses") or []
        if not isinstance(glosses, list):
            continue
        clean_glosses = [str(g).strip() for g in glosses if str(g).strip()]
        if not clean_glosses:
            continue

        tags = [str(t).strip() for t in sense.get("tags", []) if str(t).strip()]
        examples: list[str] = []
        for ex in sense.get("examples", [])[:6]:
            if isinstance(ex, dict):
                ex_text = str(ex.get("text") or "").strip()
            elif isinstance(ex, str):
                ex_text = ex.strip()
            else:
                ex_text = ""
            if ex_text:
                examples.append(" ".join(ex_text.split()))

        compact_senses.append(
            {
                "g": clean_glosses[-1],
                "t": tags[:8],
                "ex": examples,
                "syn": _extract_word_list(sense.get("synonyms")),
                "ant": _extract_word_list(sense.get("antonyms")),
                "hyp": _extract_word_list(sense.get("hypernyms")),
                "hyo": _extract_word_list(sense.get("hyponyms")),
            }
        )

    if not compact_senses:
        return None

    # Compact IPA sounds (preserve regional tags like US / UK / RP / GA).
    compact_sounds: list[dict[str, Any]] = []
    seen_ipa: set[tuple[str, str]] = set()
    for snd in raw.get("sounds", []) or []:
        if not isinstance(snd, dict):
            continue
        ipa = str(snd.get("ipa") or "").strip()
        if not ipa:
            continue
        stags = [str(t).strip() for t in snd.get("tags", []) if str(t).strip()]
        variety = ""
        lowered_tags = " ".join(stags).lower()
        if any(k in lowered_tags for k in ("us", "general american", "american")):
            variety = "US"
        elif any(k in lowered_tags for k in ("uk", "received pronunciation", "british", "rp")):
            variety = "UK"
        elif "australia" in lowered_tags:
            variety = "AU"
        key = (ipa, variety)
        if key not in seen_ipa:
            seen_ipa.add(key)
            compact_sounds.append({"ipa": ipa, "v": variety})
            if len(compact_sounds) >= 6:
                break

    # Collect inflected forms for offline inflection redirection & example boundary matching.
    word_lower = normalize_word(word)
    forms: list[str] = []
    seen_forms: set[str] = {word_lower}
    for frm in raw.get("forms", []) or []:
        if not isinstance(frm, dict):
            continue
        fval = str(frm.get("form") or "").strip()
        f_tags = {str(t).lower() for t in frm.get("tags", [])}
        if not fval or "table-tags" in f_tags or "inflection-template" in f_tags:
            continue
        if len(fval) > 60 or "\n" in fval:
            continue
        fkey = normalize_word(fval)
        if fkey and fkey not in seen_forms:
            seen_forms.add(fkey)
            forms.append(fval)
            if len(forms) >= 12:
                break

    # Entry-level relations as fallback when senses don't repeat them.
    payload: dict[str, Any] = {
        "s": compact_senses,
        "p": compact_sounds,
        "f": forms,
        "syn": _extract_word_list(raw.get("synonyms")),
        "ant": _extract_word_list(raw.get("antonyms")),
    }
    return payload, forms


def _open_jsonl(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open("rt", encoding="utf-8", errors="replace")


def index_kaikki_jsonl(
    source_path: Path,
    staged_db_path: Path,
    *,
    progress_callback: Callable[[int], None] | None = None,
) -> int:
    """Stream-index a Kaikki English JSONL(.gz) file into a staged SQLite database."""
    staged_db_path.parent.mkdir(parents=True, exist_ok=True)
    staged_db_path.unlink(missing_ok=True)

    conn = sqlite3.connect(staged_db_path)
    try:
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.executescript(
            """
            CREATE TABLE entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL,
                word_lower TEXT NOT NULL,
                pos TEXT NOT NULL,
                payload_zlib BLOB NOT NULL
            );

            CREATE TABLE forms (
                form_lower TEXT NOT NULL,
                base_word_lower TEXT NOT NULL
            );
            """
        )

        entry_batch: list[tuple[str, str, str, bytes]] = []
        form_batch: list[tuple[str, str]] = []
        indexed = 0

        with _open_jsonl(source_path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(raw, dict):
                    continue

                compacted = _compact_entry(raw)
                if compacted is None:
                    continue
                payload, forms = compacted

                word = str(raw["word"]).strip()
                word_lower = normalize_word(word)
                pos = normalize_pos(str(raw.get("pos") or "other"))
                blob = zlib.compress(
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                    level=6,
                )
                entry_batch.append((word, word_lower, pos, blob))

                for fval in forms:
                    form_batch.append((normalize_word(fval), word_lower))

                indexed += 1
                if len(entry_batch) >= _COMMIT_BATCH:
                    conn.executemany(
                        "INSERT INTO entries (word, word_lower, pos, payload_zlib) "
                        "VALUES (?, ?, ?, ?)",
                        entry_batch,
                    )
                    if form_batch:
                        conn.executemany(
                            "INSERT INTO forms (form_lower, base_word_lower) VALUES (?, ?)",
                            form_batch,
                        )
                    conn.commit()
                    entry_batch.clear()
                    form_batch.clear()
                    if progress_callback:
                        progress_callback(indexed)

        if entry_batch:
            conn.executemany(
                "INSERT INTO entries (word, word_lower, pos, payload_zlib) VALUES (?, ?, ?, ?)",
                entry_batch,
            )
        if form_batch:
            conn.executemany(
                "INSERT INTO forms (form_lower, base_word_lower) VALUES (?, ?)",
                form_batch,
            )
        conn.commit()

        # Build indexes after bulk inserts for maximum speed.
        conn.executescript(
            """
            CREATE INDEX idx_entries_word_lower ON entries(word_lower);
            CREATE INDEX idx_forms_form_lower ON forms(form_lower);
            """
        )
        conn.commit()
        if progress_callback:
            progress_callback(indexed)
        return indexed
    finally:
        conn.close()


def _validate_kaikki_db(conn: sqlite3.Connection) -> None:
    count = int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
    if count < 1:
        raise DatabaseValidationError("Staged kaikki_en.db contains zero entries.")


def setup_kaikki(
    paths: AppPaths,
    user_db: UserDatabase,
    *,
    local_file: Path | None = None,
    expected_sha256: str | None = None,
    force: bool = False,
    console: Console | None = None,
) -> DatasetMeta:
    """Download (or import), verify, index, validate, and atomically install `kaikki_en.db`."""
    paths.ensure_directories()
    console = console or Console()

    existing = user_db.get_dataset_meta(DATASET_NAME)
    if not force and existing is not None and paths.kaikki_db_path.exists():
        console.print(
            f"[green]Kaikki English dictionary ({existing.version}) is already installed "
            f"({existing.entry_count:,} entries). Use --force to rebuild.[/green]"
        )
        return existing

    validate_disk_space(paths.data_dir, MIN_KAIKKI_DISK_BYTES)

    if local_file is not None:
        source_path = Path(local_file).expanduser().resolve()
        if not source_path.exists():
            raise DatasetError(f"Local Kaikki file not found: '{source_path}'")
        sha = (
            verify_sha256(source_path, expected_sha256)
            if expected_sha256
            else compute_sha256(source_path)
        )
        source_url = f"file://{source_path}"
    else:
        download_result = None
        last_error: Exception | None = None
        source_url = KAIKKI_EN_URLS[0]

        for url in KAIKKI_EN_URLS:
            source_url = url
            archive_name = url.rsplit("/", 1)[-1]
            archive_path = paths.downloads_dir / archive_name
            try:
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
                    task_id = progress.add_task("Downloading Kaikki English JSONL", total=None)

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
                        required_bytes=MIN_KAIKKI_DISK_BYTES,
                        progress_callback=_on_progress,
                    )
                break
            except DatasetError as exc:
                last_error = exc
                continue

        if download_result is None:
            raise DatasetError(
                f"Failed to download Kaikki English dictionary from official mirrors: {last_error}"
            )
        source_path = download_result.path
        sha = download_result.sha256

    build_dir = paths.staging_dir / f"kaikki_{uuid.uuid4().hex[:8]}"
    build_dir.mkdir(parents=True, exist_ok=True)
    staged_db = build_dir / "kaikki_en.db"

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            console=console,
            transient=True,
        ) as progress:
            task_id = progress.add_task(
                "Indexing Kaikki English entries into SQLite...", total=None
            )

            def _on_index(count: int) -> None:
                progress.update(
                    task_id,
                    description=f"Indexing Kaikki English entries ({count:,} indexed)...",
                )

            entry_count = index_kaikki_jsonl(source_path, staged_db, progress_callback=_on_index)

        safe_replace_database(staged_db, paths.kaikki_db_path, validator=_validate_kaikki_db)

        installed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta = DatasetMeta(
            name=DATASET_NAME,
            version=installed_at[:10],
            source_url=source_url,
            license_name=KAIKKI_LICENSE_NAME,
            license_url=KAIKKI_LICENSE_URL,
            checksum_sha256=sha,
            installed_at=installed_at,
            entry_count=entry_count,
            db_path=str(paths.kaikki_db_path),
            size_bytes=paths.kaikki_db_path.stat().st_size,
        )
        user_db.upsert_dataset_meta(meta)
        return meta
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)
