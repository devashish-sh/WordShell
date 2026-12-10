"""Tests for dataset management: disk checks, resumable download, checksums, and atomic DB swap."""

from __future__ import annotations

import hashlib
import io
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from didicktionary.ingestion.dataset_manager import (
    ChecksumMismatchError,
    DatabaseValidationError,
    InsufficientDiskSpaceError,
    compute_sha256,
    download_resumable,
    safe_replace_database,
    validate_disk_space,
    verify_sha256,
)


class _MockRangeResponse:
    """In-memory HTTP response simulating Range (`206`) and full (`200`) transfers."""

    def __init__(self, data: bytes, status: int, headers: dict[str, str]) -> None:
        self._buf = io.BytesIO(data)
        self.status = status
        self.headers = headers

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> _MockRangeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self._buf.close()


def _make_range_opener(payload: bytes):
    def _fake_urlopen(req: urllib.request.Request, timeout: float = 60.0) -> _MockRangeResponse:
        range_hdr = req.headers.get("Range") or req.headers.get("range")
        if range_hdr and range_hdr.startswith("bytes="):
            start = int(range_hdr.replace("bytes=", "").split("-", 1)[0])
            if start >= len(payload):
                raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)
            part = payload[start:]
            return _MockRangeResponse(
                part,
                status=206,
                headers={
                    "Content-Length": str(len(part)),
                    "Content-Range": f"bytes {start}-{len(payload) - 1}/{len(payload)}",
                },
            )
        return _MockRangeResponse(
            payload,
            status=200,
            headers={"Content-Length": str(len(payload))},
        )

    return _fake_urlopen


def test_disk_space_validation(tmp_path: Path) -> None:
    free = validate_disk_space(tmp_path, 1024)
    assert free >= 1024

    with pytest.raises(InsufficientDiskSpaceError):
        validate_disk_space(tmp_path, 10**18)  # 1 exabyte


def test_resumable_download_and_checksum_verification(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"DiDicktionary-test-payload-" * 5000  # ~135 KiB
    expected_sha = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(urllib.request, "urlopen", _make_range_opener(payload))

    url = "https://example.test/dataset.xml.gz"
    dest = tmp_path / "archive.xml.gz"
    part = tmp_path / "archive.xml.gz.part"
    # Seed partial download (first 20 KiB) to verify HTTP Range resume!
    part.write_bytes(payload[:20_480])

    progress_updates: list[tuple[int, int | None]] = []
    result = download_resumable(
        url,
        dest,
        expected_sha256=expected_sha,
        required_bytes=len(payload),
        progress_callback=lambda done, total: progress_updates.append((done, total)),
    )

    assert result.path == dest
    assert result.resumed_from_bytes == 20_480
    assert result.size_bytes == len(payload)
    assert result.sha256 == expected_sha
    assert dest.read_bytes() == payload
    assert not part.exists()
    assert progress_updates[-1] == (len(payload), len(payload))

    # Checksum mismatch should raise and clean up corrupted .part file.
    bad_dest = tmp_path / "bad.xml.gz"
    with pytest.raises(ChecksumMismatchError):
        download_resumable(url, bad_dest, expected_sha256="0" * 64)
    assert not bad_dest.exists()
    assert not bad_dest.with_name("bad.xml.gz.part").exists()


def test_verify_sha256(tmp_path: Path) -> None:
    p = tmp_path / "sample.txt"
    p.write_text("hello world", encoding="utf-8")
    digest = compute_sha256(p)
    assert verify_sha256(p, digest) == digest
    with pytest.raises(ChecksumMismatchError):
        verify_sha256(p, "f" * 64)


def test_safe_replace_database_and_reject_corrupt(tmp_path: Path) -> None:
    target_db = tmp_path / "live" / "wn.db"
    staged_v1 = tmp_path / "stage1.db"
    staged_v2 = tmp_path / "stage2.db"
    corrupt_db = tmp_path / "corrupt.db"

    with sqlite3.connect(staged_v1) as conn:
        conn.execute("CREATE TABLE items (name TEXT)")
        conn.execute("INSERT INTO items VALUES ('v1')")

    with sqlite3.connect(staged_v2) as conn:
        conn.execute("CREATE TABLE items (name TEXT)")
        conn.execute("INSERT INTO items VALUES ('v2')")

    corrupt_db.write_bytes(b"not a valid sqlite database file at all")

    # Install v1 safely.
    safe_replace_database(staged_v1, target_db)
    with sqlite3.connect(target_db) as conn:
        assert conn.execute("SELECT name FROM items").fetchone()[0] == "v1"

    # Attempt to replace with corrupt file -> must reject and preserve live v1!
    with pytest.raises(DatabaseValidationError):
        safe_replace_database(corrupt_db, target_db)
    with sqlite3.connect(target_db) as conn:
        assert conn.execute("SELECT name FROM items").fetchone()[0] == "v1"

    # Replace cleanly with v2.
    safe_replace_database(staged_v2, target_db)
    with sqlite3.connect(target_db) as conn:
        assert conn.execute("SELECT name FROM items").fetchone()[0] == "v2"
