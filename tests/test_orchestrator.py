"""Tests for LookupOrchestrator vocabulary intelligence, caching, and multi-provider composition."""

from __future__ import annotations

from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.storage.user_db import UserDatabase
from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider


def test_polysemous_word_preserves_distinct_senses_and_pos(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
    fake_tatoeba: FakeTatoebaProvider,
) -> None:
    orch = LookupOrchestrator(
        dictionary_providers=[fake_provider],
        example_providers=[fake_tatoeba],
        user_db=user_db,
    )

    entry = orch.lookup("bank")
    assert entry.found is True
    assert entry.headword == "bank"

    # Must preserve all 3 distinct meanings across noun (2 unrelated senses) and verb (1 sense)!
    assert len(entry.senses) == 3
    grouped = entry.senses_by_pos()
    assert list(grouped.keys()) == ["noun", "verb"]
    assert len(grouped["noun"]) == 2
    assert len(grouped["verb"]) == 1

    # Unrelated noun senses must NOT be merged.
    noun_defs = [s.original_definition for s in grouped["noun"]]
    assert any("financial institution" in d for d in noun_defs)
    assert any("sloping land" in d for d in noun_defs)

    # Spotlight sentence should pick contextually relevant Tatoeba sentence with author attribution!
    assert entry.spotlight_example is not None
    assert entry.spotlight_example.source == "Tatoeba"
    assert entry.spotlight_example.author == "CK"

    # Both OEWN and Tatoeba must appear in attributions.
    source_names = {a.source_name for a in entry.attributions}
    assert "Open English WordNet" in source_names
    assert "Tatoeba" in source_names

    # Lookup recorded in history.
    history = user_db.get_history()
    assert len(history) == 1
    assert history[0].word == "bank"


def test_pos_filter_and_suggestions(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
) -> None:
    orch = LookupOrchestrator(dictionary_providers=[fake_provider], user_db=user_db)

    verb_only = orch.lookup("bank", pos="verb")
    assert verb_only.found is True
    assert all(s.pos == "verb" for s in verb_only.senses)
    assert len(verb_only.senses) == 1

    miss = orch.lookup("ephemral")
    assert miss.found is False
    assert "ephemeral" in miss.suggestions


def test_cached_lookup_reflects_live_favorite_changes(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
) -> None:
    orch = LookupOrchestrator(dictionary_providers=[fake_provider], user_db=user_db)

    first = orch.lookup("ephemeral")
    assert first.is_favorite is False

    user_db.add_favorite("ephemeral", simple_meaning="Lasting a very short time", note="favorite!")
    second = orch.lookup("ephemeral", use_cache=True)
    assert second.is_favorite is True
    assert second.favorite_note == "favorite!"
