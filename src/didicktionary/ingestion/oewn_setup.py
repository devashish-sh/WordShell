"""Open English WordNet (OEWN) dataset setup using `wn` and `DatasetManager`."""

from __future__ import annotations

import shutil
import sqlite3
import uuid
from datetime import datetime, timezone

import wn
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

from didicktionary.config import (
    DEFAULT_OEWN_VERSION,
    FALLBACK_OEWN_VERSION,
    MIN_OEWN_DISK_BYTES,
    AppPaths,
)
from didicktionary.ingestion.dataset_manager import (
    DatabaseValidationError,
    DatasetError,
    download_resumable,
    safe_replace_database,
    validate_disk_space,
)
from didicktionary.models import DatasetMeta
from didicktionary.storage.user_db import UserDatabase

DATASET_NAME = "oewn"
OEWN_LICENSE_NAME = "CC BY 4.0"
OEWN_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"


def resolve_oewn_urls(version: str = DEFAULT_OEWN_VERSION) -> tuple[str, list[str]]:
    """Look up official OEWN resource URLs from `wn`'s built-in resource index."""
    project = wn.config.index.get("oewn")
    if not project:
        raise DatasetError("`wn` resource index does not contain 'oewn'.")
    versions = project.get("versions", {})
    for candidate in (version, FALLBACK_OEWN_VERSION):
        info = versions.get(candidate)
        if info and info.get("resource_urls"):
            return candidate, list(info["resource_urls"])
    raise DatasetError(
        f"OEWN version '{version}' not found in `wn` index. "
        f"Available versions: {', '.join(sorted(versions.keys()))}"
    )


def _validate_wn_db(conn: sqlite3.Connection) -> None:
    """Confirm staged `wn.db` contains populated OEWN lexicons and synsets."""
    lexicons = conn.execute("SELECT COUNT(*) FROM lexicons").fetchone()[0]
    synsets = conn.execute("SELECT COUNT(*) FROM synsets").fetchone()[0]
    if lexicons < 1 or synsets < 1000:
        raise DatabaseValidationError(
            f"Staged wn.db looks incomplete (lexicons={lexicons}, synsets={synsets})."
        )


def setup_oewn(
    paths: AppPaths,
    user_db: UserDatabase,
    *,
    version: str = DEFAULT_OEWN_VERSION,
    expected_sha256: str | None = None,
    force: bool = False,
    console: Console | None = None,
) -> DatasetMeta:
    """Download, verify, stage, validate, and atomically install OEWN into `wn.db`."""
    paths.ensure_directories()
    console = console or Console()

    resolved_version, urls = resolve_oewn_urls(version)
    existing = user_db.get_dataset_meta(DATASET_NAME)
    if (
        not force
        and existing is not None
        and existing.version == resolved_version
        and paths.wn_db_path.exists()
    ):
        console.print(
            f"[green]Open English WordNet ({resolved_version}) is already installed "
            f"({existing.entry_count:,} synsets). Use --force to reinstall.[/green]"
        )
        return existing

    # 1. Disk space validation before touching network or disk.
    validate_disk_space(paths.data_dir, MIN_OEWN_DISK_BYTES)

    # 2. Resumable download with Rich progress reporting.
    archive_name = f"english-wordnet-{resolved_version.replace('+', '-plus')}.xml.gz"
    archive_path = paths.downloads_dir / archive_name

    download_result = None
    last_error: Exception | None = None
    source_url = urls[0]

    for url in urls:
        source_url = url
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
                task_id = progress.add_task(f"Downloading OEWN {resolved_version}", total=None)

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
                    required_bytes=MIN_OEWN_DISK_BYTES,
                    progress_callback=_on_progress,
                )
            break
        except DatasetError as exc:
            last_error = exc
            continue

    if download_result is None:
        raise DatasetError(
            f"Failed to download OEWN {resolved_version} from all mirrors: {last_error}"
        )

    # 3. Build wn.db in an isolated staging directory so live wn.db is untouched.
    build_dir = paths.staging_dir / f"oewn_{uuid.uuid4().hex[:8]}"
    build_dir.mkdir(parents=True, exist_ok=True)
    prev_wn_dir = wn.config.data_directory
    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task(
                f"Indexing Open English WordNet {resolved_version} into staged SQLite...",
                total=None,
            )
            wn.config.data_directory = build_dir
            wn.add(archive_path, progress_handler=None)

        staged_db = build_dir / "wn.db"

        # 4. Integrity check & atomic database swap.
        safe_replace_database(staged_db, paths.wn_db_path, validator=_validate_wn_db)

        # Count synsets in verified final DB for version tracking.
        with sqlite3.connect(f"file:{paths.wn_db_path}?mode=ro", uri=True) as conn:
            synset_count = int(conn.execute("SELECT COUNT(*) FROM synsets").fetchone()[0])

        meta = DatasetMeta(
            name=DATASET_NAME,
            version=resolved_version,
            source_url=source_url,
            license_name=OEWN_LICENSE_NAME,
            license_url=OEWN_LICENSE_URL,
            checksum_sha256=download_result.sha256,
            installed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            entry_count=synset_count,
            db_path=str(paths.wn_db_path),
            size_bytes=paths.wn_db_path.stat().st_size,
        )
        user_db.upsert_dataset_meta(meta)
        return meta
    finally:
        wn.config.data_directory = prev_wn_dir
        shutil.rmtree(build_dir, ignore_errors=True)
