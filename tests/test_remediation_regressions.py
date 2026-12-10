"""Comprehensive regression tests for all P1 audit failures (Phases 2-5).

Covers all 15 audit words:
dog, run, jump, watch, went, gravity, fraction, empathy, children, better,
kind, light, water, bat, curious.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from rich.console import Console

from wordshell.cli import run_cli
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.core.pronunciation import format_ipa_pronunciation, normalize_ipa_display
from wordshell.core.safety import filter_senses_for_kid_mode, is_unsafe_example, is_unsafe_sense
from wordshell.core.simplifier import (
    DeterministicSimplifier,
    is_dangling_definition,
    is_genuinely_simplified,
)
from wordshell.models import (
    Example,
    Sense,
    SimpleExplanation,
    WordEntry,
)
from wordshell.providers.kaikki_provider import KaikkiProvider
from wordshell.providers.oewn_provider import OEWNProvider
from wordshell.providers.online.simple_wiktionary import SimpleWiktionaryOnlineProvider
from wordshell.providers.tatoeba_provider import TatoebaProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.word_view import render_word_entry

LIVE_DATA_DIR = Path("/home/devashish/Softwares By Me/Dictionary/data")
HAS_LIVE_STACK = (
    (LIVE_DATA_DIR / "datasets" / "wn" / "wn.db").exists()
    and (LIVE_DATA_DIR / "datasets" / "kaikki" / "kaikki_en.db").exists()
    and (LIVE_DATA_DIR / "datasets" / "tatoeba" / "tatoeba_en.db").exists()
)


def _live_orchestrator(tmp_path: Path) -> LookupOrchestrator:
    user_db = UserDatabase(tmp_path / "test_user_data.db")
    return LookupOrchestrator(
        dictionary_providers=[
            OEWNProvider(LIVE_DATA_DIR / "datasets" / "wn"),
            KaikkiProvider(LIVE_DATA_DIR / "datasets" / "kaikki" / "kaikki_en.db"),
        ],
        example_providers=[
            TatoebaProvider(LIVE_DATA_DIR / "datasets" / "tatoeba" / "tatoeba_en.db")
        ],
        user_db=user_db,
    )


# ------------------------------------------------------------------
# Phase 3: Pronunciation unit tests (tie-bars, brackets, no inheritance)
# ------------------------------------------------------------------
def test_ipa_tie_bars_and_nested_brackets_handled_accurately() -> None:
    jump_fmt = format_ipa_pronunciation("/d͡ʒʌmp/")
    assert jump_fmt.respelling == "juhmp"
    assert jump_fmt.syllable_count == 1
    assert jump_fmt.ipa == "/d͡ʒʌmp/"

    watch_fmt = format_ipa_pronunciation("/ˈwɒt͡ʃ/")
    assert watch_fmt.respelling == "woch"
    assert watch_fmt.syllable_count == 1

    children_fmt = format_ipa_pronunciation("/ˈt͡ʃɪldɹən/")
    assert children_fmt.respelling == "CHIHL-druhn"

    assert normalize_ipa_display("/[ˈðæ̝ɪ̯]/") == "[ˈðæ̝ɪ̯]"
    assert normalize_ipa_display("/[ˈbeɾ.ə]/") == "[ˈbeɾ.ə]"
    assert normalize_ipa_display("//bæŋk//") == "/bæŋk/"
    assert "/[" not in normalize_ipa_display("[ˈðæ̝ɪ̯]")


# ------------------------------------------------------------------
# Phase 4: Example-to-sense matching unit tests (no false positives)
# ------------------------------------------------------------------
def test_example_matching_rejects_short_stem_and_generic_word_false_positives(
    user_db: UserDatabase,
) -> None:
    """`consider` must not match `considerate`; `little` and `time` must not misroute examples."""
    orch = LookupOrchestrator(dictionary_providers=[], user_db=user_db)

    kind_adj = Sense(
        sense_id="kind-adj-1",
        pos="adjective",
        original_definition="having or showing a tender and considerate and helpful nature",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    kind_noun = Sense(
        sense_id="kind-noun-1",
        pos="noun",
        original_definition="a category of things distinguished by some common characteristic",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    bad_kind_ex = Example(
        text="You must consider what kind of work suits you best.",
        source="Tatoeba",
        license_name="CC BY 2.0 FR",
        author="CK",
    )
    orch._attach_external_examples_by_context([bad_kind_ex], [kind_adj, kind_noun], "kind", "kind")
    assert kind_adj.examples == []

    # `little` must not match `light` (adjective: lightweight) with a light-beam sentence.
    light_adj = Sense(
        sense_id="light-adj-1",
        pos="adjective",
        original_definition="of comparatively little physical weight or density",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    light_noun = Sense(
        sense_id="light-noun-1",
        pos="noun",
        original_definition="electromagnetic radiation visible to the human eye",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    glow_ex = Example(
        text="We saw a little light shining in the distance.",
        source="Tatoeba",
        license_name="CC BY 2.0 FR",
        author="CK",
    )
    orch._attach_external_examples_by_context([glow_ex], [light_adj, light_noun], "light", "light")
    assert light_adj.examples == []

    # Infinitive `to watch TV` must not attach to a nautical noun sense via generic `time`.
    watch_nautical = Sense(
        sense_id="watch-n-2",
        pos="noun",
        original_definition="a period of time during which a ship crew is on duty",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    watch_verb = Sense(
        sense_id="watch-v-1",
        pos="verb",
        original_definition="look attentively at television or a moving scene",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    tv_ex = Example(
        text="I have no time to watch TV tonight.",
        source="Tatoeba",
        license_name="CC BY 2.0 FR",
        author="CK",
    )
    orch._attach_external_examples_by_context(
        [tv_ex], [watch_nautical, watch_verb], "watch", "watch"
    )
    assert watch_nautical.examples == []


# ------------------------------------------------------------------
# Phase 5: Kid mode & honest simple definitions unit tests
# ------------------------------------------------------------------
def test_kid_mode_filters_unsafe_content_while_preserving_educational_senses() -> None:
    safe_dog = Sense(
        sense_id="dog-1",
        pos="noun",
        original_definition="a domesticated carnivorous mammal kept as a pet",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    derogatory_dog = Sense(
        sense_id="dog-2",
        pos="noun",
        original_definition="a dull unattractive unpleasant girl or woman",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    drug_empathy = Sense(
        sense_id="emp-drug",
        pos="noun",
        original_definition="MDMA.",
        source="Kaikki.org / Wiktionary",
        license_name="CC BY-SA 4.0 & GFDL",
        tags=["slang"],
    )
    bio_sense = Sense(
        sense_id="bio-1",
        pos="noun",
        original_definition="synthesis of compounds by plants with the aid of sunlight",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )

    assert is_unsafe_sense(safe_dog) is False
    assert is_unsafe_sense(bio_sense) is False
    assert is_unsafe_sense(derogatory_dog) is True
    assert is_unsafe_sense(drug_empathy) is True

    filtered = filter_senses_for_kid_mode([safe_dog, derogatory_dog, drug_empathy, bio_sense])
    assert [s.sense_id for s in filtered] == ["dog-1", "bio-1"]

    assert is_unsafe_example(
        Example(text="He threatened to jump off the bridge.", source="Tatoeba", license_name="CC")
    )
    assert is_unsafe_example(
        Example(text="He attacked him with a baseball bat.", source="Tatoeba", license_name="CC")
    )
    assert not is_unsafe_example(
        Example(text="Can you jump over the wooden fence?", source="Tatoeba", license_name="CC")
    )


def test_honest_simplification_and_simple_wiktionary_preference() -> None:
    # Verbatim identical definitions must NEVER be falsely labeled as simplified!
    assert is_genuinely_simplified("A small timepiece.", "a small timepiece", pos="noun") is False
    assert is_dangling_definition("Such implied comparison.") is True
    assert is_dangling_definition("The aforementioned liquid.") is True

    # Simple English Wiktionary gloss is preferred when available.
    oewn_sense = Sense(
        sense_id="oewn-grav-1",
        pos="noun",
        original_definition=(
            "(physics) the force of attraction between all masses in the universe; "
            "especially the attraction of the earth's mass for bodies near its surface"
        ),
        source="Open English WordNet",
        license_name="CC BY 4.0",
        frequency_rank=1,
    )
    simple_wik_provider = SimpleWiktionaryOnlineProvider(
        fetcher=lambda _u, _t: {
            "en": [
                {
                    "partOfSpeech": "Noun",
                    "definitions": [
                        {"definition": "The force that pulls things down toward the Earth."}
                    ],
                }
            ]
        }
    )
    sw_res = simple_wik_provider.lookup("gravity")
    assert len(sw_res.senses) == 1
    assert sw_res.senses[0].source == "Simple English Wiktionary"

    se = DeterministicSimplifier().simplify("gravity", [oewn_sense, sw_res.senses[0]])
    assert se is not None
    assert se.provider == "simple_wiktionary"
    assert se.is_simplified is True
    assert "pulls things down" in se.text

    # When no simpler phrasing exists, UI shows `Definition` instead of fake `Simple meaning`.
    concise_sense = Sense(
        sense_id="concise-1",
        pos="noun",
        original_definition="a young person of either sex",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    entry = WordEntry(
        query="child",
        headword="child",
        lemma="child",
        senses=[concise_sense],
        simple_explanation=SimpleExplanation(
            text="A young person of either sex",
            pos="noun",
            sense_id="concise-1",
            is_simplified=False,
        ),
    )
    console = Console(record=True, width=80)
    render_word_entry(entry, console)
    rendered = console.export_text()
    assert "child — Noun" in rendered
    assert "Definition" in rendered
    assert "Simple meaning" not in rendered


# ------------------------------------------------------------------
# Live End-to-End Regressions for ALL 15 Audit Words
# ------------------------------------------------------------------
@pytest.mark.skipif(not HAS_LIVE_STACK, reason="Full local datasets (OEWN+Kaikki+Tatoeba) required")
def test_all_15_audit_words_primary_meaning_pos_grammar_ipa_and_safety(tmp_path: Path) -> None:
    orch = _live_orchestrator(tmp_path)

    # 1. dog -> animal (NOT misogynistic insult), Noun, dog · dogs
    dog = orch.lookup("dog", mode="offline", record_history=False)
    assert dog.primary_pos == "noun"
    assert "canis" in dog.senses[0].original_definition.lower()
    assert "unattractive" not in dog.senses[0].original_definition.lower()
    assert dog.grammar is not None and dog.grammar.word_forms == ["dog", "dogs"]

    # 2. run -> move fast on foot (NOT baseball score), Verb, run · runs · ran · running
    run = orch.lookup("run", mode="offline", record_history=False)
    assert run.primary_pos == "verb"
    assert "feet" in run.senses[0].original_definition.lower()
    assert run.grammar is not None
    assert run.grammar.inflection_note == ""
    assert run.grammar.word_forms == ["run", "runs", "ran", "running"]

    # 3. jump -> leap off the ground (NOT sudden increase), Verb, tie-bar IPA -> juhmp
    jump = orch.lookup("jump", mode="offline", kid_mode=True, record_history=False)
    assert jump.primary_pos == "verb"
    assert "leap" in jump.senses[0].original_definition.lower()
    assert jump.pronunciations[0].respelling == "juhmp"
    for s in jump.senses:
        if s.contextual_example:
            assert "bridge" not in s.contextual_example.text.lower()

    # 4. watch -> timepiece or look at (NOT nautical 4-hour ship watch), tie-bar IPA -> woch
    watch = orch.lookup("watch", mode="offline", record_history=False)
    assert watch.primary_pos in ("noun", "verb")
    assert "ship" not in watch.senses[0].original_definition.lower()
    assert watch.pronunciations[0].respelling == "woch"

    # 5. went -> preserves headword, Past tense of go, own /wɛnt/ IPA (NEVER go's /ɡoʊ/!)
    went = orch.lookup("went", mode="offline", record_history=False)
    assert went.headword.lower() == "went"
    assert went.grammar is not None
    assert "past tense of go" in went.grammar.inflection_note.lower()
    assert went.grammar.word_forms == ["go", "goes", "went", "gone", "going"]
    assert all("ɡoʊ" not in p.ipa and "ɡəʊ" not in p.ipa for p in went.pronunciations)
    assert any("wɛnt" in p.ipa for p in went.pronunciations)

    # 6. gravity -> physics gravitational force (NOT solemn manner)
    gravity = orch.lookup("gravity", mode="offline", record_history=False)
    assert gravity.primary_pos == "noun"
    assert "force of attraction" in gravity.senses[0].original_definition.lower()

    # 7. fraction -> part of a whole (NOT chemistry fractional distillation)
    fraction = orch.lookup("fraction", mode="offline", record_history=False)
    assert fraction.primary_pos == "noun"
    assert "part of a whole" in fraction.senses[0].original_definition.lower()

    # 8. empathy -> understanding feelings; kid mode excludes MDMA drug slang
    empathy_kid = orch.lookup("empathy", mode="offline", kid_mode=True, record_history=False)
    assert empathy_kid.primary_pos == "noun"
    assert "feelings" in empathy_kid.senses[0].original_definition.lower()
    assert all("mdma" not in s.original_definition.lower() for s in empathy_kid.senses)

    # 9. children -> Plural of child, child · children, clean IPA CHIHL-druhn
    children = orch.lookup("children", mode="offline", kid_mode=True, record_history=False)
    assert children.headword.lower() == "children"
    assert children.grammar is not None
    assert "plural of child" in children.grammar.inflection_note.lower()
    assert children.grammar.word_forms == ["child", "children"]
    assert children.pronunciations[0].respelling == "CHIHL-druhn"

    # 10. better -> Comparative form of good, good · better · best, clean bracket IPA
    better = orch.lookup("better", mode="offline", record_history=False)
    assert better.primary_pos == "adjective"
    assert "superior" in better.senses[0].original_definition.lower()
    assert better.grammar is not None
    assert "comparative form of good" in better.grammar.inflection_note.lower()
    assert better.grammar.word_forms == ["good", "better", "best"]
    assert all("/[" not in p.ipa for p in better.pronunciations)

    # 11. kind -> no `consider` false-positive example
    kind = orch.lookup("kind", mode="offline", record_history=False)
    if kind.senses[0].contextual_example:
        assert "consider" not in kind.senses[0].contextual_example.text.lower()

    # 12. light -> physics light (noun), no `little` weight mismatch
    light = orch.lookup("light", mode="offline", record_history=False)
    assert light.primary_pos == "noun"
    assert "radiation" in light.senses[0].original_definition.lower()

    # 13. water -> everyday liquid water (H2O), not surface-of-earth secondary sense
    water = orch.lookup("water", mode="offline", record_history=False)
    assert water.primary_pos == "noun"
    assert "liquid" in water.senses[0].original_definition.lower()

    # 14. bat -> flying mammal (NOT baseball turn), kid mode removes violent/derogatory items
    bat = orch.lookup("bat", mode="offline", kid_mode=True, record_history=False)
    assert bat.primary_pos == "noun"
    assert "mammal" in bat.senses[0].original_definition.lower()
    assert all("old woman" not in s.original_definition.lower() for s in bat.senses)
    if bat.senses[0].contextual_example:
        assert "attacked" not in bat.senses[0].contextual_example.text.lower()

    # 15. curious -> eager to ask questions / investigate (NOT "beyond usual")
    curious = orch.lookup("curious", mode="offline", record_history=False)
    assert curious.primary_pos == "adjective"
    assert "investigate" in curious.senses[0].original_definition.lower()


@pytest.mark.skipif(not HAS_LIVE_STACK, reason="Full local datasets (OEWN+Kaikki+Tatoeba) required")
def test_cli_kid_mode_flag_and_pos_rendering() -> None:
    console = Console(record=True, width=80)
    rc = run_cli(
        [
            "--data-dir",
            str(LIVE_DATA_DIR),
            "search",
            "dog",
            "--offline",
            "--kid-mode",
            "--no-history",
        ],
        console=console,
    )
    assert rc == 0
    out = console.export_text()
    assert "DOG" in out
    assert "dog — Noun" in out
    assert "unattractive" not in out.lower()
    assert "GRAMMAR" in out
    assert "dog · dogs" in out
