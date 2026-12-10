"""Tests for DiDicktionary v0.2.1 single-panel document-style terminal UI."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table

from didicktionary.config import resolve_app_paths
from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    WordEntry,
)
from didicktionary.providers.oewn_provider import OEWNProvider
from didicktionary.storage.user_db import UserDatabase
from didicktionary.ui.word_view import build_word_panel, render_word_entry
from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider


def _installed_wn_dir() -> Path | None:
    paths = resolve_app_paths()
    if paths.wn_db_path.exists() and paths.wn_db_path.stat().st_size > 0:
        return paths.wn_dir
    env_dir = os.environ.get("DIDICKTIONARY_TEST_WN_DIR")
    if env_dir and (Path(env_dir) / "wn.db").exists():
        return Path(env_dir)
    return None


def _assert_single_outer_panel_only(panel: Panel, rendered: str, max_width: int) -> None:
    """Assert structurally and visually that there is exactly ONE box (the outer Panel)."""
    assert isinstance(panel, Panel)
    assert isinstance(panel.renderable, Group)
    for child in panel.renderable.renderables:
        assert not isinstance(child, Panel), "Nested Rich Panel objects are forbidden in v0.2.1"

    # Visual verification: exactly one top-left/top-right/bottom-left/bottom-right rounded corner.
    assert rendered.count("╭") == 1
    assert rendered.count("╮") == 1
    assert rendered.count("╰") == 1
    assert rendered.count("╯") == 1

    # Every rendered line respects the configured terminal width.
    for line in rendered.splitlines():
        assert len(line) <= max_width


def test_single_panel_structure_and_sense_specific_related_table(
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
    panel = build_word_panel(entry)

    # Confirm the related-words section uses a Rich Table inside the single outer Panel.
    assert isinstance(panel.renderable, Group)
    tables = [r for r in panel.renderable.renderables if isinstance(r, Table)]
    assert len(tables) == 1
    assert [c.header for c in tables[0].columns] == ["Meaning", "Related words"]

    console = Console(record=True, width=90)
    render_word_entry(entry, console)
    rendered = console.export_text()

    _assert_single_outer_panel_only(panel, rendered, max_width=90)

    # Verify editorial layout sections & strict sense separation.
    assert "Bank" in rendered
    assert "NOUN · VERB" in rendered
    assert "One syllable" in rendered
    assert "Other representations of the same word" in rendered
    assert "01." in rendered and "02." in rendered and "03." in rendered
    assert "Related words" in rendered
    assert "More examples" in rendered
    assert "- " in rendered  # ordinary bullet points for additional examples

    # Verify related words table rows stay strictly sense-specific (no cross-contamination).
    table_lines = [line for line in rendered.splitlines() if "riverbank" in line.lower()]
    assert table_lines
    assert all("credit union" not in line.lower() for line in table_lines)


def test_long_definitions_wrap_cleanly_across_terminal_widths() -> None:
    long_def = (
        "a deliberately verbose dictionary definition describing an extraordinarily complex "
        "administrative, geographical, and financial concept used to verify clean word wrapping "
        "inside a single Rich outer panel without breaking borders at narrow or wide widths"
    )
    entry = WordEntry(
        query="sesquipedalian",
        headword="sesquipedalian",
        lemma="sesquipedalian",
        senses=[
            Sense(
                sense_id="test-long-1",
                pos="adjective",
                original_definition=long_def,
                source="Open English WordNet",
                license_name="CC BY 4.0",
                lexfile="adj.all",
                meaning_label="Long-winded or polysyllabic",
                simple_explanation=long_def[0].upper() + long_def[1:] + ".",
                contextual_example=Example(
                    text="The professor's sesquipedalian lecture filled an entire whiteboard.",
                    source="Open English WordNet",
                    license_name="CC BY 4.0",
                ),
                relations=SenseRelations(
                    synonyms=["polysyllabic", "long-winded", "loquacious"],
                    antonyms=["concise", "brief"],
                ),
            )
        ],
        pronunciations=[Pronunciation(ipa="ˌsɛs.kwɪ.pɪˈdeɪ.li.ən", source="Open English WordNet")],
        attributions=[
            Attribution(
                source_name="Open English WordNet",
                license_name="CC BY 4.0",
                license_url="https://creativecommons.org/licenses/by/4.0/",
                source_url="https://github.com/globalwordnet/english-wordnet",
                version="2025+",
            )
        ],
    )

    for width in (60, 80, 100, 120):
        panel = build_word_panel(entry)
        console = Console(record=True, width=width)
        console.print(panel)
        rendered = console.export_text()
        _assert_single_outer_panel_only(panel, rendered, max_width=width)
        assert "Sesquipedalian" in rendered
        assert "polysyllabic" in rendered
        assert "extraordinarily" in rendered


@pytest.mark.skipif(_installed_wn_dir() is None, reason="OEWN dataset not yet installed locally")
def test_live_oewn_bank_ephemeral_running_single_panel_and_widths(tmp_path: Path) -> None:
    wn_dir = _installed_wn_dir()
    assert wn_dir is not None

    user_db = UserDatabase(tmp_path / "user_data.db")
    provider = OEWNProvider(wn_dir)
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)

    for word in ("bank", "ephemeral", "running"):
        entry = orch.lookup(word)
        assert entry.found is True

        for width in (70, 90, 120):
            panel = build_word_panel(entry)
            console = Console(record=True, width=width)
            console.print(panel)
            rendered = console.export_text()
            _assert_single_outer_panel_only(panel, rendered, max_width=width)

    # Extra domain verification on `ephemeral`: 4 syllables + unavailable example for noun sense.
    ephem = orch.lookup("ephemeral")
    c_ephem = Console(record=True, width=90)
    render_word_entry(ephem, c_ephem)
    ephem_out = c_ephem.export_text()
    assert "eh-FEH-muh-ruhl" in ephem_out
    assert "4 syllables" in ephem_out
    assert "No contextual example available for this meaning." in ephem_out
    assert "ephemeron" in ephem_out

    # Extra domain verification on `running`: multi-POS preserved cleanly inside 1 outer panel.
    running = orch.lookup("running")
    c_run = Console(record=True, width=90)
    render_word_entry(running, c_run)
    run_out = c_run.export_text()
    assert "Running" in run_out
    assert "01." in run_out
    assert "02." in run_out
