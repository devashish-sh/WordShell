"""Tests for deterministic simple explanations and optional AI provider fallback."""

from __future__ import annotations

from didicktionary.core.simplifier import AISimplificationProvider, DeterministicSimplifier
from didicktionary.models import Sense


class WorkingAISimplifier(AISimplificationProvider):
    @property
    def name(self) -> str:
        return "mock-ai"

    def is_available(self) -> bool:
        return True

    def _generate_simple_text(
        self, word: str, primary_sense: Sense, all_senses: list[Sense]
    ) -> str:
        return f"Short-lived; lasting only briefly ({word})."


class OfflineAISimplifier(AISimplificationProvider):
    @property
    def name(self) -> str:
        return "offline-ai"

    def is_available(self) -> bool:
        return False

    def _generate_simple_text(
        self, word: str, primary_sense: Sense, all_senses: list[Sense]
    ) -> str:
        raise AssertionError("Should not be called when unavailable")


class FailingAISimplifier(AISimplificationProvider):
    @property
    def name(self) -> str:
        return "failing-ai"

    def is_available(self) -> bool:
        return True

    def _generate_simple_text(
        self, word: str, primary_sense: Sense, all_senses: list[Sense]
    ) -> str:
        raise RuntimeError("Simulated API outage")


def test_deterministic_preserves_original_definitions_and_skips_archaic() -> None:
    archaic_def = "an obsolete medieval coin of silver"
    modern_def = "(finance) a financial institution that accepts deposits and makes loans"
    verb_def = "tilt an aircraft laterally while turning"

    senses = [
        Sense(
            sense_id="s1",
            pos="noun",
            original_definition=archaic_def,
            source="test",
            license_name="CC BY 4.0",
            tags=["archaic"],
        ),
        Sense(
            sense_id="s2",
            pos="noun",
            original_definition=modern_def,
            source="test",
            license_name="CC BY 4.0",
        ),
        Sense(
            sense_id="s3",
            pos="verb",
            original_definition=verb_def,
            source="test",
            license_name="CC BY 4.0",
        ),
    ]

    simplifier = DeterministicSimplifier()
    result = simplifier.simplify("bank", senses)

    assert result is not None
    assert result.is_ai_generated is False
    assert result.sense_id == "s2"
    assert result.pos == "noun"
    # Stripped leading parenthetical domain tag in summary only.
    assert result.text.startswith("A financial institution")
    # Alternate POS captured separately without merging unrelated senses.
    assert "verb" in result.alternate_pos_meanings
    assert "aircraft" in result.alternate_pos_meanings["verb"]
    # Original definitions strictly preserved untouched!
    assert senses[0].original_definition == archaic_def
    assert senses[1].original_definition == modern_def
    assert senses[2].original_definition == verb_def


def test_optional_ai_simplifier_succeeds_and_falls_back_gracefully() -> None:
    senses = [
        Sense(
            sense_id="e1",
            pos="adjective",
            original_definition="lasting a very short time",
            source="test",
            license_name="CC BY 4.0",
        )
    ]

    # When AI is enabled and healthy
    ai_res = WorkingAISimplifier().simplify("ephemeral", senses)
    assert ai_res is not None
    assert ai_res.is_ai_generated is True
    assert ai_res.provider == "mock-ai"
    assert "Short-lived" in ai_res.text

    # When AI is offline/disabled -> falls back deterministically
    off_res = OfflineAISimplifier().simplify("ephemeral", senses)
    assert off_res is not None
    assert off_res.is_ai_generated is False
    assert off_res.provider == "deterministic"
    assert off_res.text == "Lasting a very short time"

    # When AI raises an error -> falls back deterministically
    err_res = FailingAISimplifier().simplify("ephemeral", senses)
    assert err_res is not None
    assert err_res.is_ai_generated is False
    assert err_res.text == "Lasting a very short time"
