"""Reusable dataset management primitives for offline dictionary ingestion.

Provides:
- Disk-space validation before downloading or indexing.
- Resumable HTTP downloads using `.part` staging files and HTTP `Range`.
- SHA-256 checksum computation and verification.
- Progress reporting callbacks (integrated with Rich progress bars in CLI).
- Safe, atomic SQLite database replacement with `PRAGMA integrity_check` and
  automatic rollback on failure.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

CHUNK_SIZE = 64 * 1024  # 64 KiB


class DatasetError(RuntimeError):
    """Base error for dataset download, verification, or installation failures."""


class InsufficientDiskSpaceError(DatasetError):
    """Raised when available disk space is below the required safety threshold."""


class ChecksumMismatchError(DatasetError):
    """Raised when a downloaded file does not match its expected SHA-256 digest."""


class DatabaseValidationError(DatasetError):
    """Raised when a staged SQLite database fails integrity or content checks."""


ProgressCallback = Callable[[int, int | None], None]
"""Callback accepting `(bytes_downloaded, total_bytes_or_none)`."""


@dataclass(frozen=True)
class DownloadResult:
    """Metadata returned after a verified download completes."""

    path: Path
    size_bytes: int
    sha256: str
    resumed_from_bytes: int


def validate_disk_space(target_dir: Path, required_bytes: int) -> int:
    """Ensure `target_dir` has at least `required_bytes` free; return free bytes."""
    check_path = target_dir
    while not check_path.exists() and check_path.parent != check_path:
        check_path = check_path.parent
    usage = shutil.disk_usage(check_path)
    if usage.free < required_bytes:
        free_mb = usage.free / (1024 * 1024)
        req_mb = required_bytes / (1024 * 1024)
        raise InsufficientDiskSpaceError(
            f"Insufficient disk space in '{check_path}': "
            f"{free_mb:.1f} MiB free, but {req_mb:.1f} MiB required."
        )
    return usage.free


def compute_sha256(file_path: Path) -> str:
    """Stream-compute the lowercase hex SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_sha256(file_path: Path, expected_sha256: str) -> str:
    """Verify a file matches `expected_sha256`; raise `ChecksumMismatchError` on mismatch."""
    actual = compute_sha256(file_path)
    expected_clean = expected_sha256.strip().lower()
    if actual != expected_clean:
        raise ChecksumMismatchError(
            f"SHA-256 mismatch for '{file_path.name}': expected {expected_clean}, got {actual}."
        )
    return actual


def download_resumable(
    url: str,
    dest_path: Path,
    *,
    expected_sha256: str | None = None,
    required_bytes: int | None = None,
    progress_callback: ProgressCallback | None = None,
    timeout: float = 60.0,
    user_agent: str = "DiDicktionary/1.0.0 (+https://github.com/didicktionary/didicktionary)",
) -> DownloadResult:
    """Download `url` to `dest_path` with HTTP Range resume and SHA-256 verification.

    Downloads write into `<dest_path>.part` and are atomically renamed into
    `dest_path` only after full transfer and checksum validation succeed.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if required_bytes is not None:
        validate_disk_space(dest_path.parent, required_bytes)

    # If the final file already exists and passes checksum (when provided), reuse it.
    if dest_path.exists() and expected_sha256:
        actual = compute_sha256(dest_path)
        if actual == expected_sha256.strip().lower():
            size = dest_path.stat().st_size
            if progress_callback:
                progress_callback(size, size)
            return DownloadResult(
                path=dest_path,
                size_bytes=size,
                sha256=actual,
                resumed_from_bytes=size,
            )

    part_path = dest_path.with_name(f"{dest_path.name}.part")
    existing_bytes = part_path.stat().st_size if part_path.exists() else 0

    def _open_request(offset: int):
        headers = {"User-Agent": user_agent}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
        req = urllib.request.Request(url, headers=headers)
        return urllib.request.urlopen(req, timeout=timeout)

    resumed_from = 0
    mode = "wb"
    try:
        response = _open_request(existing_bytes)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and existing_bytes > 0:
            # Either already complete or stale partial file: restart cleanly if no match.
            if expected_sha256 and compute_sha256(part_path) == expected_sha256.strip().lower():
                os.replace(part_path, dest_path)
                size = dest_path.stat().st_size
                if progress_callback:
                    progress_callback(size, size)
                return DownloadResult(
                    path=dest_path,
                    size_bytes=size,
                    sha256=expected_sha256.strip().lower(),
                    resumed_from_bytes=existing_bytes,
                )
            existing_bytes = 0
            part_path.unlink(missing_ok=True)
            response = _open_request(0)
        else:
            raise DatasetError(f"HTTP error {exc.code} downloading '{url}': {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise DatasetError(f"Network error downloading '{url}': {exc.reason}") from exc

    with response:
        status = getattr(response, "status", 200)
        content_length_hdr = response.headers.get("Content-Length")
        content_length = (
            int(content_length_hdr) if content_length_hdr and content_length_hdr.isdigit() else None
        )

        if status == 206 and existing_bytes > 0:
            mode = "ab"
            resumed_from = existing_bytes
            total_bytes = existing_bytes + content_length if content_length is not None else None
            downloaded = existing_bytes
        else:
            # Server returned 200 OK (no Range support or fresh download): overwrite .part
            mode = "wb"
            resumed_from = 0
            total_bytes = content_length
            downloaded = 0

        if progress_callback:
            progress_callback(downloaded, total_bytes)

        with part_path.open(mode) as fh:
            while chunk := response.read(CHUNK_SIZE):
                fh.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(downloaded, total_bytes)

    if expected_sha256:
        try:
            digest = verify_sha256(part_path, expected_sha256)
        except ChecksumMismatchError:
            part_path.unlink(missing_ok=True)
            raise
    else:
        digest = compute_sha256(part_path)

    os.replace(part_path, dest_path)
    return DownloadResult(
        path=dest_path,
        size_bytes=dest_path.stat().st_size,
        sha256=digest,
        resumed_from_bytes=resumed_from,
    )


def verify_sqlite_db(
    db_path: Path,
    validator: Callable[[sqlite3.Connection], None] | None = None,
) -> None:
    """Run SQLite `PRAGMA integrity_check` and optional domain validation."""
    if not db_path.exists() or db_path.stat().st_size == 0:
        raise DatabaseValidationError(f"Staged database '{db_path}' does not exist or is empty.")

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise DatabaseValidationError(f"Cannot open staged SQLite DB '{db_path}': {exc}") from exc

    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if row is None or str(row[0]).lower() != "ok":
            raise DatabaseValidationError(f"SQLite integrity check failed for '{db_path}': {row}")
        if validator is not None:
            validator(conn)
    except DatabaseValidationError:
        raise
    except sqlite3.Error as exc:
        raise DatabaseValidationError(f"SQLite validation query failed: {exc}") from exc
    finally:
        conn.close()


def safe_replace_database(
    staged_db_path: Path,
    target_db_path: Path,
    *,
    validator: Callable[[sqlite3.Connection], None] | None = None,
) -> Path:
    """Verify a staged SQLite database and atomically swap it into `target_db_path`.

    If an existing database is present, a temporary backup is created during the
    swap and restored automatically if replacement fails.
    """
    verify_sqlite_db(staged_db_path, validator=validator)
    target_db_path.parent.mkdir(parents=True, exist_ok=True)

    # Ensure staged DB lives on the same filesystem as target for atomic os.replace.
    temp_same_fs = target_db_path.with_name(f".{target_db_path.name}.new")
    backup_path = target_db_path.with_name(f".{target_db_path.name}.bak")

    shutil.copy2(staged_db_path, temp_same_fs)
    try:
        verify_sqlite_db(temp_same_fs, validator=validator)
    except Exception:
        temp_same_fs.unlink(missing_ok=True)
        raise

    had_existing = target_db_path.exists()
    if had_existing:
        shutil.copy2(target_db_path, backup_path)

    try:
        os.replace(temp_same_fs, target_db_path)
        # Clean any stale WAL/SHM sidecar files from the replaced database.
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{target_db_path}{suffix}")
            sidecar.unlink(missing_ok=True)
    except Exception as exc:
        temp_same_fs.unlink(missing_ok=True)
        if had_existing and backup_path.exists():
            os.replace(backup_path, target_db_path)
        raise DatasetError(f"Failed to replace database '{target_db_path}': {exc}") from exc
    finally:
        backup_path.unlink(missing_ok=True)

    return target_db_path
