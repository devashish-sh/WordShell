"""Tests for word-boundary, POS/sense-aware contextual example ranking and attribution."""

from __future__ import annotations

from didicktionary.core.examples import ContextualExampleRanker
from didicktionary.models import Example, Sense, SenseRelations


def test_word_boundary_prevents_substring_false_positive() -> None:
    senses = [
        Sense(
            sense_id="art-n-1",
            pos="noun",
            original_definition="the creation of beautiful or significant things",
            source="Open English WordNet",
            license_name="CC BY 4.0",
            relations=SenseRelations(synonyms=["fine art", "painting"]),
        )
    ]
    candidates = [
        # Contains "start" and "party", NOT the word "art"
        Example(
            text="We should start preparing for the birthday party tonight.",
            source="Tatoeba",
            license_name="CC BY 2.0 FR",
            author="wrong_match",
        ),
        # True word-boundary match for "art"
        Example(
            text="She spent the whole afternoon admiring modern art at the museum.",
            source="Tatoeba",
            license_name="CC BY 2.0 FR",
            author="real_author",
        ),
    ]

    spotlight, additional = ContextualExampleRanker().rank(
        word="art",
        lemma="art",
        candidates=candidates,
        senses=senses,
        primary_pos="noun",
        primary_sense_id="art-n-1",
    )

    assert spotlight is not None
    assert "modern art" in spotlight.text
    assert spotlight.author == "real_author"
    assert spotlight.license_name == "CC BY 2.0 FR"
    assert len(additional) == 1


def test_tatoeba_priority_attribution_and_oewn_fallback() -> None:
    senses = [
        Sense(
            sense_id="bank-n-1",
            pos="noun",
            original_definition="a financial institution that accepts deposits and lends money",
            source="Open English WordNet",
            license_name="CC BY 4.0",
            relations=SenseRelations(synonyms=["depository"]),
        ),
        Sense(
            sense_id="bank-n-2",
            pos="noun",
            original_definition="sloping land beside a river",
            source="Open English WordNet",
            license_name="CC BY 4.0",
        ),
    ]

    # Case 1: Tatoeba + OEWN present -> prefers relevant Tatoeba & keeps author
    mixed_candidates = [
        Example(
            text="She visited the bank.",
            source="Open English WordNet",
            license_name="CC BY 4.0",
            pos="noun",
            sense_id="bank-n-1",
        ),
        Example(
            text="He went to the bank to deposit money into his savings account.",
            source="Tatoeba",
            license_name="CC BY 2.0 FR",
            author="CK",
        ),
        Example(
            text="Children played near the muddy river bank all afternoon.",
            source="Open English WordNet",
            license_name="CC BY 4.0",
            pos="noun",
            sense_id="bank-n-2",
        ),
    ]

    spotlight, additional = ContextualExampleRanker().rank(
        word="bank",
        lemma="bank",
        candidates=mixed_candidates,
        senses=senses,
        primary_pos="noun",
        primary_sense_id="bank-n-1",
    )
    assert spotlight is not None
    assert spotlight.source == "Tatoeba"
    assert spotlight.author == "CK"
    assert "deposit money" in spotlight.text
    assert len(additional) == 2

    # Case 2: Fallback when Tatoeba is not installed -> selects best OEWN example cleanly
    oewn_only = [ex for ex in mixed_candidates if ex.source == "Open English WordNet"]
    fallback_spot, _ = ContextualExampleRanker().rank(
        word="bank",
        lemma="bank",
        candidates=oewn_only,
        senses=senses,
        primary_pos="noun",
        primary_sense_id="bank-n-1",
    )
    assert fallback_spot is not None
    assert fallback_spot.source == "Open English WordNet"
    assert fallback_spot.license_name == "CC BY 4.0"
