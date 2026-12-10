"""Tests for v0.2 per-sense grouping, zero synonym cross-contamination, and sense examples."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.console import Console

from didicktionary.config import resolve_app_paths
from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.models import Example, Pronunciation, Sense, SenseRelations, WordEntry
from didicktionary.providers.oewn_provider import OEWNProvider
from didicktionary.storage.user_db import UserDatabase
from didicktionary.ui.word_view import render_word_entry
from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider


def _installed_wn_dir() -> Path | None:
    paths = resolve_app_paths()
    if paths.wn_db_path.exists() and paths.wn_db_path.stat().st_size > 0:
        return paths.wn_dir
    env_dir = os.environ.get("DIDICKTIONARY_TEST_WN_DIR")
    if env_dir and (Path(env_dir) / "wn.db").exists():
        return Path(env_dir)
    return None


def test_bank_separates_geographical_financial_and_verb_without_cross_contamination(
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

    # Verify each sense maintains its own independent label, simple explanation, example, relations.
    fin_sense = next(s for s in entry.senses if s.sense_id == "oewn-bank-n-1")
    geo_sense = next(s for s in entry.senses if s.sense_id == "oewn-bank-n-2")
    verb_sense = next(s for s in entry.senses if s.sense_id == "oewn-bank-v-1")

    assert fin_sense.meaning_label != geo_sense.meaning_label
    assert fin_sense.simple_explanation != ""
    assert geo_sense.simple_explanation != ""
    assert verb_sense.simple_explanation.startswith("To ")

    # Zero cross-contamination of related words across unrelated senses!
    assert "credit union" in fin_sense.relations.hyponyms
    assert "credit union" not in geo_sense.relations.hyponyms
    assert "riverbank" in geo_sense.relations.synonyms
    assert "riverbank" not in fin_sense.relations.synonyms
    assert "tilt" in verb_sense.relations.synonyms
    assert "tilt" not in fin_sense.relations.synonyms
    assert "tilt" not in geo_sense.relations.synonyms

    # Sense-specific contextual examples routed cleanly without mixing meanings.
    assert fin_sense.contextual_example is not None
    assert "deposit" in fin_sense.contextual_example.text.lower()
    assert geo_sense.contextual_example is not None
    assert "river" in geo_sense.contextual_example.text.lower()
    assert verb_sense.contextual_example is not None
    assert "pilot" in verb_sense.contextual_example.text.lower()

    # Render and verify each sense stays isolated inside the single outer panel.
    console = Console(record=True, width=100)
    render_word_entry(entry, console)
    out = console.export_text()
    assert "Bank" in out
    assert "One syllable" in out  # bank has 1-syllable IPA /bæŋk/
    assert "Original:" in out
    assert "Example:" in out
    assert "Related words" in out


def test_sense_without_matching_examples_explicitly_reports_unavailable(
    user_db: UserDatabase,
) -> None:
    """Ensure a sense with no word-matching examples never borrows from another sense."""
    sense_with_ex = Sense(
        sense_id="ephem-a-1",
        pos="adjective",
        original_definition="lasting a very short time",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        examples=[
            Example(
                text="The ephemeral joys of childhood pass quickly.",
                source="Open English WordNet",
                license_name="CC BY 4.0",
                pos="adjective",
                sense_id="ephem-a-1",
            ),
            # Synonym-only example (does NOT contain 'ephemeral') -> must be rejected!
            Example(
                text="Love is transitory but it is eternal.",
                source="Open English WordNet",
                license_name="CC BY 4.0",
                pos="adjective",
                sense_id="ephem-a-1",
            ),
        ],
        relations=SenseRelations(synonyms=["short-lived", "transient"]),
    )
    sense_without_ex = Sense(
        sense_id="ephem-n-1",
        pos="noun",
        original_definition="anything short-lived, as an insect living only a day",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        examples=[],
        relations=SenseRelations(synonyms=["ephemeron"], hypernyms=["insect"]),
    )

    class _TwoSenseProvider:
        name = "two_sense"

        def is_available(self) -> bool:
            return True

        def attribution(self):
            return FakeDictionaryProvider().attribution()

        def lookup(self, word: str, *, pos: str | None = None):
            from didicktionary.providers.base import ProviderResult

            return ProviderResult(
                headword="ephemeral",
                lemma="ephemeral",
                senses=[sense_with_ex, sense_without_ex],
                pronunciations=[Pronunciation(ipa="ɛˈfɛ.mə.ɹəl", source="Open English WordNet")],
                examples=list(sense_with_ex.examples),
                attribution=self.attribution(),
            )

        def suggest(self, word: str, *, limit: int = 5) -> list[str]:
            return []

    orch = LookupOrchestrator(dictionary_providers=[_TwoSenseProvider()], user_db=user_db)
    entry = orch.lookup("ephemeral")

    adj = next(s for s in entry.senses if s.pos == "adjective")
    noun = next(s for s in entry.senses if s.pos == "noun")

    # Adjective keeps only the example that actually contains 'ephemeral' (rejects 'transitory').
    assert adj.contextual_example is not None
    assert "ephemeral" in adj.contextual_example.text.lower()
    assert all("transitory" not in ex.text.lower() for ex in adj.more_examples)

    # Noun has no examples and MUST NOT borrow the adjective's example!
    assert noun.contextual_example is None
    assert noun.more_examples == []

    # Rendered UI explicitly states example unavailability for the noun sense.
    console = Console(record=True, width=100)
    render_word_entry(entry, console)
    rendered = console.export_text()
    assert "No contextual example available for this meaning." in rendered
    assert "eh-FEH-muh-ruhl" in rendered
    assert "4 syllables" in rendered


@pytest.mark.skipif(_installed_wn_dir() is None, reason="OEWN dataset not yet installed locally")
def test_live_oewn_bank_and_run_multi_pos_isolation(tmp_path: Path) -> None:
    wn_dir = _installed_wn_dir()
    assert wn_dir is not None

    user_db = UserDatabase(tmp_path / "user_data.db")
    provider = OEWNProvider(wn_dir)
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)

    # 1. `bank`: geographical, financial, and verb meanings stay strictly separate
    bank = orch.lookup("bank")
    assert bank.found is True
    geo = [s for s in bank.senses if "sloping land" in s.original_definition.lower()]
    fin = [s for s in bank.senses if "financial institution" in s.original_definition.lower()]
    verbs = [s for s in bank.senses if s.pos == "verb"]
    assert geo and fin and verbs

    assert "credit union" not in [h.lower() for h in geo[0].relations.hyponyms]
    assert "riverbank" not in [h.lower() for h in fin[0].relations.hyponyms]

    # 2. `run`: distinct noun and verb senses + 1-syllable pronunciation NOT split!
    run_entry = orch.lookup("run")
    assert run_entry.found is True
    grouped = run_entry.senses_by_pos()
    assert "noun" in grouped and "verb" in grouped
    assert len(grouped["noun"]) >= 3
    assert len(grouped["verb"]) >= 3
    assert run_entry.pronunciations
    assert run_entry.pronunciations[0].syllable_count == 1
    assert "-" not in run_entry.pronunciations[0].respelling

    # Verify irregular form `ran` matches inside run's verb sense examples!
    motion_verb = next(
        (s for s in grouped["verb"] if "move fast" in s.original_definition.lower()),
        None,
    )
    assert motion_verb is not None
    assert motion_verb.contextual_example is not None
    all_motion_ex = [motion_verb.contextual_example.text] + [
        e.text for e in motion_verb.more_examples
    ]
    assert any("run" in t.lower() or "ran" in t.lower() for t in all_motion_ex)

    # Confirm rendering works cleanly for a real polysemous word.
    console = Console(record=True, width=100)
    render_word_entry(run_entry, console)
    out = console.export_text()
    assert "Run" in out
    assert "One syllable" in out
    assert isinstance(run_entry, WordEntry)
