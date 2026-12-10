"""Tests for Tatoeba English TSV(.bz2) FTS5 indexing, attribution, and 3-DB composition."""

from __future__ import annotations

import bz2
import gzip
import json
from pathlib import Path

from rich.console import Console

from wordshell.cli import run_cli
from wordshell.config import AppPaths
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.ingestion.kaikki_setup import setup_kaikki
from wordshell.ingestion.tatoeba_setup import setup_tatoeba
from wordshell.providers.kaikki_provider import KaikkiProvider
from wordshell.providers.tatoeba_provider import TatoebaProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.word_view import build_word_renderable


def _write_sample_tatoeba_bz2(path: Path) -> Path:
    rows = [
        "101\tfra\tJe suis allé à la banque.\tfrench_user\t2020-01-01\t2020-01-01",
        "102\teng\tI deposited my salary into the bank yesterday.\tCK\t2020-01-01\t2020-01-01",
        (
            "103\teng\tWe sat quietly on the grassy bank of the river."
            "\ttom_user\t2020-01-01\t2020-01-01"
        ),
        (
            "104\teng\tBeauty and fame are often ephemeral in modern life."
            "\t\\N\t2020-01-01\t2020-01-01"
        ),
        "105\teng\tHi!\tshort_user\t2020-01-01\t2020-01-01",
    ]
    with bz2.open(path, "wt", encoding="utf-8") as fh:
        fh.write("\n".join(rows) + "\n")
    return path


def test_tatoeba_setup_fts5_search_and_author_attribution(
    app_paths: AppPaths,
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    sample_bz2 = _write_sample_tatoeba_bz2(tmp_path / "eng_sentences_detailed.tsv.bz2")
    console = Console(record=True, width=90)

    meta = setup_tatoeba(app_paths, user_db, local_file=sample_bz2, console=console)
    assert meta.name == "tatoeba"
    assert meta.entry_count == 3  # skips French row and 1-word fragment
    assert meta.license_name == "CC BY 2.0 FR"
    assert app_paths.tatoeba_db_path.exists()

    provider = TatoebaProvider(app_paths.tatoeba_db_path, version_hint=meta.version)
    assert provider.is_available() is True

    bank_examples = provider.fetch_examples("bank", lemma="bank")
    assert len(bank_examples) == 2
    authors = {ex.author for ex in bank_examples}
    assert authors == {"CK", "tom_user"}
    assert all(ex.source == "Tatoeba" and ex.license_name == "CC BY 2.0 FR" for ex in bank_examples)

    # \N author normalized cleanly to None
    ephem_examples = provider.fetch_examples("ephemeral")
    assert len(ephem_examples) == 1
    assert ephem_examples[0].author is None

    # Punctuation / quotes in query must not trigger FTS5 syntax errors.
    assert provider.fetch_examples('O"Connor-test') == []


def test_separate_datasets_compose_at_runtime_with_full_attribution(
    app_paths: AppPaths,
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    # Build separate Kaikki and Tatoeba SQLite files (license isolation).
    kaikki_gz = tmp_path / "k.jsonl.gz"
    with gzip.open(kaikki_gz, "wt", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "word": "bank",
                    "lang_code": "en",
                    "pos": "noun",
                    "sounds": [{"ipa": "/bæŋk/", "tags": ["US"]}],
                    "senses": [
                        {
                            "glosses": ["A financial institution where people deposit money."],
                            "synonyms": [{"word": "depository"}],
                        },
                        {
                            "glosses": ["The sloping land along a river."],
                            "synonyms": [{"word": "riverbank"}],
                        },
                    ],
                }
            )
            + "\n"
        )
    tatoeba_bz2 = _write_sample_tatoeba_bz2(tmp_path / "t.tsv.bz2")

    c = Console(record=True, width=90)
    setup_kaikki(app_paths, user_db, local_file=kaikki_gz, console=c)
    setup_tatoeba(app_paths, user_db, local_file=tatoeba_bz2, console=c)

    # Verify separate SQLite databases on disk (never merged into one derivative DB).
    assert app_paths.kaikki_db_path.exists()
    assert app_paths.tatoeba_db_path.exists()
    assert app_paths.user_db_path.exists()
    assert app_paths.kaikki_db_path != app_paths.tatoeba_db_path

    kaikki = KaikkiProvider(app_paths.kaikki_db_path)
    tatoeba = TatoebaProvider(app_paths.tatoeba_db_path)
    orch = LookupOrchestrator(
        dictionary_providers=[kaikki],
        example_providers=[tatoeba],
        user_db=user_db,
    )

    entry = orch.lookup("bank")
    assert entry.found is True
    assert len(entry.senses) == 2

    # Contextual routing attaches @CK deposit example to financial sense & @tom_user to river sense.
    fin_sense, river_sense = entry.senses[0], entry.senses[1]
    assert fin_sense.contextual_example is not None
    assert fin_sense.contextual_example.author == "CK"
    assert river_sense.contextual_example is not None
    assert river_sense.contextual_example.author == "tom_user"

    # Minimal dashed layout renders both licenses and contributor usernames cleanly.
    renderable = build_word_renderable(entry, width=70)
    out_console = Console(record=True, width=100)
    out_console.print(renderable)
    rendered = out_console.export_text()
    flat = " ".join(rendered.split())
    assert "-" * 70 in rendered
    assert "╭" not in rendered
    assert "@CK" in flat
    assert "@tom_user" in flat
    assert "CC BY-SA 4.0 & GFDL" in flat
    assert "CC BY 2.0 FR" in flat


def test_cli_setup_tatoeba_local_file(tmp_path: Path) -> None:
    data_dir = tmp_path / "cli_tatoeba"
    sample_bz2 = _write_sample_tatoeba_bz2(tmp_path / "t_cli.tsv.bz2")

    console = Console(record=True, width=90)
    rc = run_cli(
        ["--data-dir", str(data_dir), "setup", "--tatoeba-file", str(sample_bz2)],
        console=console,
    )
    assert rc == 0
    assert "Installed Tatoeba English" in console.export_text()
