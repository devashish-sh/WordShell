"""Tests for Kaikki English JSONL(.gz) indexing, offline provider, and CLI integration."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from rich.console import Console

from wordshell.cli import run_cli
from wordshell.config import AppPaths
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.ingestion.kaikki_setup import setup_kaikki
from wordshell.providers.kaikki_provider import KaikkiProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.word_view import build_word_renderable


def _write_sample_kaikki_gz(path: Path) -> Path:
    entries = [
        # Non-English entry should be skipped strictly.
        {
            "word": "banque",
            "lang_code": "fr",
            "pos": "noun",
            "senses": [{"glosses": ["bank (French)"]}],
        },
        {
            "word": "bank",
            "lang_code": "en",
            "pos": "noun",
            "sounds": [
                {"ipa": "/bæŋk/", "tags": ["General American"]},
                {"ipa": "/bæŋk/", "tags": ["Received Pronunciation"]},
            ],
            "forms": [{"form": "banks", "tags": ["plural"]}],
            "senses": [
                {
                    "glosses": ["An institution where one can place and borrow money."],
                    "examples": [{"text": "She opened a savings account at the bank."}],
                    "synonyms": [{"word": "depository"}],
                },
                {
                    "glosses": ["The edge of a river, lake, or other watercourse."],
                    "examples": [{"text": "They rested on the grassy bank."}],
                    "synonyms": [{"word": "riverbank"}, {"word": "shore"}],
                },
            ],
        },
        {
            "word": "podcast",
            "lang_code": "en",
            "pos": "noun",
            "sounds": [{"ipa": "/ˈpɒd.kɑːst/", "tags": ["UK"]}],
            "forms": [{"form": "podcasts", "tags": ["plural"]}],
            "senses": [
                {
                    "glosses": ["An audio program made available in digital format for download."],
                    "examples": [{"text": "I listen to a history podcast during my commute."}],
                    "synonyms": [{"word": "netcast"}],
                }
            ],
        },
    ]
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for obj in entries:
            fh.write(json.dumps(obj) + "\n")
    return path


def test_kaikki_setup_lookup_inflections_and_suggestions(
    app_paths: AppPaths,
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    sample_gz = _write_sample_kaikki_gz(tmp_path / "sample_kaikki.jsonl.gz")
    console = Console(record=True, width=90)

    meta = setup_kaikki(app_paths, user_db, local_file=sample_gz, console=console)
    assert meta.name == "kaikki"
    assert meta.entry_count == 2  # skipped French entry
    assert meta.license_name == "CC BY-SA 4.0 & GFDL"
    assert app_paths.kaikki_db_path.exists()

    provider = KaikkiProvider(app_paths.kaikki_db_path, version_hint=meta.version)
    assert provider.is_available() is True

    # 1. Exact lookup with US/UK IPA & separate senses
    res = provider.lookup("bank")
    assert len(res.senses) == 2
    assert any(p.variety == "US" and p.syllable_count == 1 for p in res.pronunciations)
    assert any(p.variety == "UK" for p in res.pronunciations)
    assert res.senses[0].relations.synonyms == ["depository"]
    assert "riverbank" in res.senses[1].relations.synonyms

    # 2. Inflected form lookup via `forms` table ("podcasts" -> "podcast")
    inflected = provider.lookup("podcasts")
    assert len(inflected.senses) == 1
    assert inflected.lemma == "podcast"
    assert "audio program" in inflected.senses[0].original_definition

    # 3. Offline spelling suggestion
    assert "podcast" in provider.suggest("podcst")

    # 4. Full orchestrator + single-panel rendering with Kaikki attribution
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)
    entry = orch.lookup("podcast")
    assert entry.found is True
    assert any(a.license_name == "CC BY-SA 4.0 & GFDL" for a in entry.attributions)
    renderable = build_word_renderable(entry, width=70)
    c_out = Console(record=True, width=90)
    c_out.print(renderable)
    rendered = c_out.export_text()
    assert "-" * 70 in rendered
    assert "╭" not in rendered
    assert "Kaikki.org / Wiktionary" in rendered
    assert "CC BY-SA 4.0" in rendered


def test_cli_setup_and_lookup_kaikki_offline(tmp_path: Path) -> None:
    data_dir = tmp_path / "cli_kaikki"
    sample_gz = _write_sample_kaikki_gz(tmp_path / "kaikki_cli.jsonl.gz")

    c_setup = Console(record=True, width=90)
    rc = run_cli(
        ["--data-dir", str(data_dir), "setup", "--kaikki-file", str(sample_gz)],
        console=c_setup,
    )
    assert rc == 0
    assert "Installed Kaikki English" in c_setup.export_text()

    c_lookup = Console(record=True, width=90)
    rc_l = run_cli(
        ["--data-dir", str(data_dir), "lookup", "podcast", "--offline"], console=c_lookup
    )
    assert rc_l == 0
    out = c_lookup.export_text()
    assert "PODCAST" in out
    assert "audio program" in out
    assert "Kaikki.org / Wiktionary" in out


def test_kaikki_adj_pos_normalization_and_ipa_slash_dedup(
    app_paths: AppPaths,
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    from wordshell.models import Pronunciation, Sense
    from wordshell.providers.base import ProviderResult

    kaikki_gz = tmp_path / "adj.jsonl.gz"
    with gzip.open(kaikki_gz, "wt", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "word": "ephemeral",
                    "lang_code": "en",
                    "pos": "adj",
                    "sounds": [{"ipa": "/ɛˈfɛ.mə.ɹəl/"}, {"ipa": "/əˈfɛ.mə.ɹəl/"}],
                    "senses": [{"glosses": ["Lasting for a short period of time."]}],
                }
            )
            + "\n"
        )

    setup_kaikki(app_paths, user_db, local_file=kaikki_gz, console=Console(record=True))
    kaikki = KaikkiProvider(app_paths.kaikki_db_path)

    class _UnslashedIPAProvider:
        name = "oewn_mock"

        def is_available(self) -> bool:
            return True

        def attribution(self):
            return kaikki.attribution()

        def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
            return ProviderResult(
                headword="ephemeral",
                lemma="ephemeral",
                senses=[
                    Sense(
                        sense_id="oewn-e-1",
                        pos="adjective",
                        original_definition="lasting a very short time",
                        source="Open English WordNet",
                        license_name="CC BY 4.0",
                    )
                ],
                pronunciations=[Pronunciation(ipa="ɛˈfɛ.mə.ɹəl", source="Open English WordNet")],
                attribution=self.attribution(),
            )

        def suggest(self, word: str, *, limit: int = 5) -> list[str]:
            return []

    orch = LookupOrchestrator(
        dictionary_providers=[_UnslashedIPAProvider(), kaikki],
        user_db=user_db,
    )
    entry = orch.lookup("ephemeral")

    # Kaikki "adj" must merge under the "adjective" POS group (never a separate "adj" group).
    assert list(entry.senses_by_pos().keys()) == ["adjective"]
    # Identical IPA with/without slashes must be deduplicated cleanly.
    assert len(entry.pronunciations) == 2
