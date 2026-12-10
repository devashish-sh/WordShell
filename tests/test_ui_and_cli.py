"""Tests for Rich UI rendering (especially 2-column history table) and argparse CLI."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console

from didicktionary.cli import run_cli
from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.storage.user_db import UserDatabase
from didicktionary.ui.history_view import (
    build_detailed_history_table,
    build_simple_history_table,
)
from didicktionary.ui.word_view import render_word_entry
from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider


def test_default_history_table_strictly_contains_only_word_and_simple_meaning(
    user_db: UserDatabase,
) -> None:
    user_db.record_lookup(
        "ephemeral", "Lasting a very short time", pos="adjective", ipa="ɪˈfɛm.ə.ɹəl"
    )
    user_db.record_lookup("bank", "A financial institution", pos="noun", ipa="bæŋk")
    records = user_db.get_history()

    simple_table = build_simple_history_table(records)
    headers = [col.header for col in simple_table.columns]
    # STRICT REQUIREMENT: ONLY Word and Simple Meaning!
    assert headers == ["Word", "Simple Meaning"]

    # Separate detailed history table has the advanced columns.
    detailed_table = build_detailed_history_table(records)
    detailed_headers = [col.header for col in detailed_table.columns]
    assert "Word" in detailed_headers
    assert "Simple Meaning" in detailed_headers
    assert "POS" in detailed_headers
    assert "Lookups" in detailed_headers
    assert "Last Looked Up" in detailed_headers


def test_word_card_renders_all_sections_and_attribution(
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

    console = Console(record=True, width=100)
    render_word_entry(entry, console)
    output = console.export_text()
    flat_output = " ".join(output.replace("│", " ").split())

    assert "DiDicktionary" in output
    assert "Bank" in output
    assert "NOUN · VERB" in output
    assert "Other representations of the same word" in output
    assert "Original:" in output
    assert "Example:" in output
    assert "Related words" in output
    assert "Tatoeba (@CK, CC BY 2.0 FR)" in flat_output
    assert "Open English WordNet" in flat_output
    assert "CC BY 4.0" in flat_output
    assert "sloping land" in flat_output
    assert "tip laterally" in flat_output


def test_cli_history_history_details_fav_and_credits(tmp_path: Path) -> None:
    data_dir = tmp_path / "cli_data"
    db = UserDatabase(data_dir / "user_data.db")
    db.record_lookup("ephemeral", "Lasting a very short time", pos="adjective", ipa="ɪˈfɛm.ə.ɹəl")

    # 1. Default `history` command -> ONLY Word and Simple Meaning
    c_hist = Console(record=True, width=100)
    rc = run_cli(["--data-dir", str(data_dir), "history"], console=c_hist)
    assert rc == 0
    hist_text = c_hist.export_text()
    assert "Word" in hist_text
    assert "Simple Meaning" in hist_text
    assert "ephemeral" in hist_text
    assert "Lookups" not in hist_text
    assert "Last Looked Up" not in hist_text

    # 2. Separate `history-details` command -> includes advanced columns
    c_det = Console(record=True, width=100)
    rc = run_cli(["--data-dir", str(data_dir), "history-details"], console=c_det)
    assert rc == 0
    det_text = c_det.export_text()
    assert "Lookups" in det_text
    assert "POS" in det_text
    assert "ephemeral" in det_text

    # 3. Favorites CLI
    c_fav = Console(record=True, width=100)
    assert (
        run_cli(
            ["--data-dir", str(data_dir), "fav", "add", "ephemeral", "--note", "keep"],
            console=c_fav,
        )
        == 0
    )
    assert run_cli(["--data-dir", str(data_dir), "fav", "list"], console=c_fav) == 0
    fav_text = c_fav.export_text()
    assert "ephemeral" in fav_text
    assert "keep" in fav_text
    assert run_cli(["--data-dir", str(data_dir), "fav", "remove", "ephemeral"], console=c_fav) == 0

    # 4. Credits & datasets commands
    c_cred = Console(record=True, width=100)
    assert run_cli(["--data-dir", str(data_dir), "credits"], console=c_cred) == 0
    cred_text = c_cred.export_text()
    assert "DiDicktionary" in cred_text
    assert "MIT" in cred_text
    assert "CC BY 4.0" in cred_text

    c_ds = Console(record=True, width=100)
    assert run_cli(["--data-dir", str(data_dir), "datasets"], console=c_ds) == 0
