"""Comprehensive tests for WordShell's minimal dashed terminal UI redesign."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.console import Console, Group
from rich.panel import Panel
from rich.text import Text

from wordshell.config import resolve_app_paths
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    SimpleExplanation,
    WordEntry,
)
from wordshell.providers.oewn_provider import OEWNProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.theme import STYLE_WORD_HEADING
from wordshell.ui.word_view import build_word_renderable, render_word_entry

_FORBIDDEN_BOX_CHARS = set("╭╮╰╯─│┌┐└┘├┤┬┴┼═║╔╗╚╝")


def _installed_wn_dir() -> Path | None:
    paths = resolve_app_paths()
    if paths.wn_db_path.exists() and paths.wn_db_path.stat().st_size > 0:
        return paths.wn_dir
    env_dir = os.environ.get("WORDSHELL_TEST_WN_DIR")
    if env_dir and (Path(env_dir) / "wn.db").exists():
        return Path(env_dir)
    return None


def _assert_no_box_or_panel(renderable: Group, rendered: str) -> None:
    assert isinstance(renderable, Group)
    for child in renderable.renderables:
        assert not isinstance(child, Panel), "Panels must not be used in the dashed UI"
    for ch in _FORBIDDEN_BOX_CHARS:
        assert ch not in rendered, f"Forbidden box-drawing character {ch!r} found in output"


def _make_full_entry() -> WordEntry:
    primary = Sense(
        sense_id="oewn-empathy-n-1",
        pos="noun",
        original_definition="understanding and entering into another's feelings",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        lexfile="noun.feeling",
        meaning_label="Understanding another's feelings",
        simple_explanation="The ability to understand and share another person's feelings.",
        contextual_example=Example(
            text="She showed empathy towards her friend during a difficult time.",
            source="Tatoeba",
            license_name="CC BY 2.0 FR",
            author="kiryopi",
            pos="noun",
            sense_id="oewn-empathy-n-1",
        ),
        relations=SenseRelations(
            synonyms=["understanding", "compassion", "sensitivity"],
            hypernyms=["fellow feeling"],
            hyponyms=["sympathetic resonance"],
            derivations=["empathic", "empathetic"],
            antonyms=["apathy"],
        ),
    )
    secondary = Sense(
        sense_id="kaikki-empathy-n-2",
        pos="noun",
        original_definition="intellectual identification of the thoughts or feelings of another",
        source="Kaikki.org / Wiktionary",
        license_name="CC BY-SA 4.0 & GFDL",
        meaning_label="Psychology",
        simple_explanation="Understanding another person's emotional or mental state.",
    )
    return WordEntry(
        query="empathy",
        headword="empathy",
        lemma="empathy",
        senses=[primary, secondary],
        pronunciations=[
            Pronunciation(
                ipa="/ˈɛm.pə.θi/",
                source="Kaikki.org / Wiktionary",
                respelling="EM-puh-thee",
                syllables=["EM", "puh", "thee"],
                syllable_count=3,
            )
        ],
        simple_explanation=SimpleExplanation(
            text="The ability to understand and share another person's feelings.",
            pos="noun",
            sense_id="oewn-empathy-n-1",
        ),
        attributions=[
            Attribution(
                source_name="Open English WordNet",
                license_name="CC BY 4.0",
                license_url="https://creativecommons.org/licenses/by/4.0/",
                source_url="https://github.com/globalwordnet/english-wordnet",
                version="2025+",
            ),
            Attribution(
                source_name="Tatoeba",
                license_name="CC BY 2.0 FR",
                license_url="https://creativecommons.org/licenses/by/2.0/fr/",
                source_url="https://tatoeba.org/",
            ),
        ],
    )


def test_heading_blue_styling_dashed_separators_and_section_order() -> None:
    entry = _make_full_entry()
    renderable = build_word_renderable(entry, width=70)

    # Heading is centered uppercase with bold blue styling between dashed lines.
    top_dash = renderable.renderables[0]
    heading = renderable.renderables[1]
    bottom_dash = renderable.renderables[2]
    assert isinstance(top_dash, Text) and top_dash.plain == "-" * 70
    assert isinstance(bottom_dash, Text) and bottom_dash.plain == "-" * 70
    assert isinstance(heading, Text)
    assert heading.style == STYLE_WORD_HEADING
    assert "blue" in str(heading.style) and "bold" in str(heading.style)
    assert heading.plain.strip() == "EMPATHY"
    assert heading.plain == "EMPATHY".center(70)

    console = Console(record=True, width=80)
    render_word_entry(entry, console)
    rendered = console.export_text()

    _assert_no_box_or_panel(renderable, rendered)

    # Exact section ordering.
    idx_pron = rendered.index("PRONUNCIATION")
    idx_mean = rendered.index("MEANING")
    idx_ex = rendered.index("EXAMPLE")
    idx_syn = rendered.index("SYNONYMS")
    idx_other = rendered.index("OTHER CONTEXTS")
    assert idx_pron < idx_mean < idx_ex < idx_syn < idx_other

    assert "Simple meaning" in rendered
    assert "Original definition" in rendered
    assert "understanding · compassion · sensitivity" in rendered
    assert "01. Psychology (noun)" in rendered
    assert "Tatoeba (@kiryopi, CC BY 2.0 FR)" in rendered


def test_synonyms_never_include_hypernyms_hyponyms_derivations_or_antonyms() -> None:
    entry = _make_full_entry()
    console = Console(record=True, width=80)
    render_word_entry(entry, console)
    rendered = console.export_text()

    # Extract SYNONYMS section up to OTHER CONTEXTS.
    syn_block = rendered[rendered.index("SYNONYMS") : rendered.index("OTHER CONTEXTS")]
    assert "understanding" in syn_block
    assert "compassion" in syn_block
    assert "sensitivity" in syn_block
    # Broader/narrower/derived/opposite relations must NEVER be misclassified as synonyms!
    assert "fellow feeling" not in syn_block
    assert "sympathetic resonance" not in syn_block
    assert "empathic" not in syn_block
    assert "apathy" not in syn_block


def test_conditional_sections_omitted_when_data_missing() -> None:
    # Word with ONLY a single definition: no IPA, no examples, no synonyms, no other contexts.
    minimal_sense = Sense(
        sense_id="min-1",
        pos="noun",
        original_definition="a minimal lexical item with no extra metadata",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        relations=SenseRelations(hypernyms=["item"], derivations=["minimalism"]),
    )
    entry = WordEntry(
        query="minimalism",
        headword="minimalism",
        lemma="minimalism",
        senses=[minimal_sense],
        pronunciations=[],
        simple_explanation=SimpleExplanation(
            text="A minimal lexical item with no extra metadata.",
            pos="noun",
            sense_id="min-1",
        ),
    )

    console = Console(record=True, width=80)
    render_word_entry(entry, console)
    rendered = console.export_text()

    assert "MINIMALISM" in rendered
    assert "MEANING" in rendered
    # Strictly omitted sections — zero empty headings or placeholders!
    assert "PRONUNCIATION" not in rendered
    assert "EXAMPLE" not in rendered
    assert "SYNONYMS" not in rendered
    assert "OTHER CONTEXTS" not in rendered
    assert "No contextual example" not in rendered
    assert "not available" not in rendered.lower()


def test_terminal_width_handling() -> None:
    entry = _make_full_entry()
    for width in (45, 60, 80, 120):
        renderable = build_word_renderable(entry, width=width)
        console = Console(record=True, width=width)
        console.print(renderable)
        rendered = console.export_text()
        _assert_no_box_or_panel(renderable, rendered)
        expected_dashes = "-" * min(width, 70)
        assert expected_dashes in rendered
        for line in rendered.splitlines():
            assert len(line) <= width


@pytest.mark.skipif(_installed_wn_dir() is None, reason="OEWN dataset not yet installed locally")
def test_live_oewn_dashed_ui_for_bank_and_ephemeral(tmp_path: Path) -> None:
    wn_dir = _installed_wn_dir()
    assert wn_dir is not None

    user_db = UserDatabase(tmp_path / "user_data.db")
    provider = OEWNProvider(wn_dir)
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)

    for word in ("bank", "ephemeral"):
        entry = orch.lookup(word, mode="offline")
        assert entry.found is True
        renderable = build_word_renderable(entry, width=70)
        console = Console(record=True, width=80)
        console.print(renderable)
        rendered = console.export_text()
        _assert_no_box_or_panel(renderable, rendered)
        assert word.upper() in rendered
        assert "MEANING" in rendered
        assert "OTHER CONTEXTS" in rendered
