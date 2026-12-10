"""Tests for `user_data.db`: history, favorites, caching, and dataset version tracking."""

from __future__ import annotations

from didicktionary.models import DatasetMeta, Sense, SimpleExplanation, WordEntry
from didicktionary.storage.user_db import UserDatabase


def test_history_upsert_and_lookup_count(user_db: UserDatabase) -> None:
    user_db.record_lookup(
        "ephemeral", "Lasting a very short time", pos="adjective", ipa="ɪˈfɛm.ə.ɹəl"
    )
    user_db.record_lookup("bank", "A financial institution", pos="noun", ipa="bæŋk")
    user_db.record_lookup(
        "ephemeral", "Lasting a very short time", pos="adjective", ipa="ɪˈfɛm.ə.ɹəl"
    )

    history = user_db.get_history(limit=10)
    assert len(history) == 2
    ephem = user_db.get_history_entry("EPHEMERAL")
    assert ephem is not None
    assert ephem.lookup_count == 2
    assert ephem.simple_meaning == "Lasting a very short time"


def test_favorites_crud_and_history_join(user_db: UserDatabase) -> None:
    user_db.record_lookup("ephemeral", "Lasting a very short time", pos="adjective")
    fav = user_db.add_favorite(
        "ephemeral", simple_meaning="Lasting a very short time", note="GRE vocab"
    )
    assert fav.word == "ephemeral"
    assert fav.note == "GRE vocab"

    hist_entry = user_db.get_history_entry("ephemeral")
    assert hist_entry is not None
    assert hist_entry.is_favorite is True

    favs = user_db.list_favorites()
    assert len(favs) == 1
    assert user_db.remove_favorite("ephemeral") is True
    assert user_db.remove_favorite("ephemeral") is False
    assert user_db.list_favorites() == []


def test_dataset_version_tracking_invalidates_cache(user_db: UserDatabase) -> None:
    meta_v1 = DatasetMeta(
        name="oewn",
        version="2024",
        source_url="https://en-word.net/static/english-wordnet-2024.xml.gz",
        license_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        checksum_sha256="a" * 64,
        installed_at="2026-12-09T00:00:00Z",
        entry_count=120000,
        db_path="/tmp/wn.db",
        size_bytes=30_000_000,
    )
    user_db.upsert_dataset_meta(meta_v1)
    fp1 = user_db.dataset_fingerprint()

    entry = WordEntry(
        query="test",
        headword="test",
        lemma="test",
        senses=[
            Sense(
                sense_id="s1",
                pos="noun",
                original_definition="a procedure for critical evaluation",
                source="Open English WordNet",
                license_name="CC BY 4.0",
            )
        ],
        simple_explanation=SimpleExplanation(
            text="A procedure for critical evaluation", pos="noun"
        ),
    )
    user_db.set_cached_entry("test|*", fp1, entry)
    cached = user_db.get_cached_entry("test|*", fp1)
    assert cached is not None
    assert cached.headword == "test"

    # Upgrading dataset to 2025+ must change fingerprint and clear stale cache.
    meta_v2 = DatasetMeta(**{**meta_v1.__dict__, "version": "2025+", "checksum_sha256": "b" * 64})
    user_db.upsert_dataset_meta(meta_v2)
    fp2 = user_db.dataset_fingerprint()
    assert fp2 != fp1
    assert user_db.get_cached_entry("test|*", fp1) is None
    assert user_db.get_cached_entry("test|*", fp2) is None
