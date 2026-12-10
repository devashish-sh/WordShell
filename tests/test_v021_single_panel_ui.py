"""Regression tests verifying dashed minimal layout across widths and live OEWN words."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.console import Console, Group
from rich.panel import Panel

from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider
from wordshell.config import resolve_app_paths
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    WordEntry,
)
from wordshell.providers.oewn_provider import OEWNProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.word_view import build_word_renderable, render_word_entry

_FORBIDDEN_BOX_CHARS = set("╭╮╰╯─│┌┐└┘├┤┬┴┼")


def _installed_wn_dir() -> Path | None:
    paths = resolve_app_paths()
    if paths.wn_db_path.exists() and paths.wn_db_path.stat().st_size > 0:
        return paths.wn_dir
    env_dir = os.environ.get("WORDSHELL_TEST_WN_DIR")
    if env_dir and (Path(env_dir) / "wn.db").exists():
        return Path(env_dir)
    return None


def _assert_clean_dashed_layout(renderable: Group, rendered: str, max_width: int) -> None:
    assert isinstance(renderable, Group)
    for child in renderable.renderables:
        assert not isinstance(child, Panel), "Panels must not be used in the dashed UI"
    for ch in _FORBIDDEN_BOX_CHARS:
        assert ch not in rendered
    assert "-" * min(max_width, 70) in rendered
    for line in rendered.splitlines():
        assert len(line) <= max_width


def test_dashed_layout_structure_and_sense_specific_synonyms(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
    fake_tatoeba: FakeTatoebaProvider,
) -> None:
    orch = LookupOrchestrator(
        dictionary_providers=[fake_provider],
        example_providers=[fake_tatoeba],
        user_db=user_db,
    )
    entry = orch.lookup("bank", mode="offline")
    renderable = build_word_renderable(entry, width=70)

    console = Console(record=True, width=90)
    render_word_entry(entry, console)
    rendered = console.export_text()

    _assert_clean_dashed_layout(renderable, rendered, max_width=90)

    assert "BANK" in rendered
    assert "PRONUNCIATION" in rendered
    assert "MEANING" in rendered
    assert "EXAMPLE" in rendered
    assert "SYNONYMS" in rendered
    assert "OTHER CONTEXTS" in rendered
    assert "01." in rendered and "02." in rendered

    # Primary financial sense synonyms must NOT include riverbank or aviation terms.
    syn_section = rendered[rendered.index("SYNONYMS") : rendered.index("OTHER CONTEXTS")]
    assert "depository financial institution" in syn_section
    assert "riverbank" not in syn_section
    assert "tilt" not in syn_section


def test_long_definitions_wrap_cleanly_across_terminal_widths() -> None:
    long_def = (
        "a deliberately verbose dictionary definition describing an extraordinarily complex "
        "administrative, geographical, and financial concept used to verify clean word wrapping "
        "inside the minimal dashed terminal layout at narrow and wide widths"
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
        renderable = build_word_renderable(entry, width=width)
        console = Console(record=True, width=width)
        console.print(renderable)
        rendered = console.export_text()
        _assert_clean_dashed_layout(renderable, rendered, max_width=width)
        assert "SESQUIPEDALIAN" in rendered
        assert "polysyllabic" in rendered
        assert "extraordinarily" in rendered


@pytest.mark.skipif(_installed_wn_dir() is None, reason="OEWN dataset not yet installed locally")
def test_live_oewn_bank_ephemeral_running_dashed_layout_and_widths(tmp_path: Path) -> None:
    wn_dir = _installed_wn_dir()
    assert wn_dir is not None

    user_db = UserDatabase(tmp_path / "user_data.db")
    provider = OEWNProvider(wn_dir)
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)

    for word in ("bank", "ephemeral", "running"):
        entry = orch.lookup(word, mode="offline")
        assert entry.found is True

        for width in (70, 90, 120):
            renderable = build_word_renderable(entry, width=width)
            console = Console(record=True, width=width)
            console.print(renderable)
            rendered = console.export_text()
            _assert_clean_dashed_layout(renderable, rendered, max_width=width)

    ephem = orch.lookup("ephemeral", mode="offline")
    c_ephem = Console(record=True, width=90)
    render_word_entry(ephem, c_ephem)
    ephem_out = c_ephem.export_text()
    assert "EPHEMERAL" in ephem_out
    assert "eh-FEH-muh-ruhl" in ephem_out
    assert "OTHER CONTEXTS" in ephem_out

    running = orch.lookup("running", mode="offline")
    c_run = Console(record=True, width=90)
    render_word_entry(running, c_run)
    run_out = c_run.export_text()
    assert "RUNNING" in run_out
    assert "01." in run_out
    assert "02." in run_out
