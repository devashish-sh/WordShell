"""Simple-explanation selection with an optional future AI simplification hook.

Design guarantees:
1. Original dictionary definitions (`Sense.original_definition`) are NEVER
   overwritten or altered.
2. Deterministic offline selection is always the default and works 100% offline.
3. Optional AI simplification providers can be plugged in via
   `AISimplificationProvider`, with automatic graceful fallback to deterministic
   selection if AI is unavailable, disabled, or encounters an error.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from didicktionary.models import Sense, SimpleExplanation

_SKIP_TAG_KEYWORDS = frozenset({"archaic", "obsolete", "dated", "historical", "rare"})
_FORM_OF_PREFIX = re.compile(
    r"^(?:plural|past|present|comparative|superlative|alternative|inflection|variant)\s+of\b",
    re.IGNORECASE,
)
_LEADING_PARENS = re.compile(r"^\([^)]{1,40}\)\s*")
_INLINE_PARENS = re.compile(r"\s*\([^)]*\)")
_LEADING_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(
    r"\s+(?:that|which|who|where|with|as|in order to|used to)\b", re.IGNORECASE
)
_WHITESPACE = re.compile(r"\s+")


def generate_meaning_label(sense: Sense, max_words: int = 6) -> str:
    """Derive a concise, honest meaning label strictly from a sense's own definition."""
    raw = _WHITESPACE.sub(" ", sense.original_definition.strip())
    if not raw:
        return sense.pos.title()

    # Keep only the core defining phrase before semicolons or parenthetical asides.
    text = _LEADING_PARENS.sub("", raw).strip()
    if ";" in text:
        text = text.split(";", 1)[0].strip()

    # Preserve useful clarifying phrase inside "(especially ...)" if the prefix is tiny.
    no_parens = _INLINE_PARENS.sub("", text).strip()
    if len(no_parens) >= 10:
        text = no_parens

    # Trim long relative clauses ("that accepts deposits...") for a crisp short heading.
    clause_match = _CLAUSE_BREAK.search(text)
    if clause_match and clause_match.start() >= 10:
        text = text[: clause_match.start()].strip()

    text = _LEADING_ARTICLE.sub("", text).strip(" ,;:-")
    words = text.split()
    if len(words) > max_words:
        text = " ".join(words[:max_words]).rstrip(",;:")

    if not text:
        return sense.pos.title()
    return text[0].upper() + text[1:]


def simplify_sense_definition(sense: Sense, max_length: int = 135) -> str:
    """Produce a beginner-friendly 1-line explanation for a single sense.

    Original definitions (`sense.original_definition`) are never modified.
    """
    summary = _clean_for_simple_summary(sense.original_definition, max_length=max_length)
    if not summary:
        return ""
    if sense.pos == "verb" and not summary.lower().startswith("to "):
        summary = "To " + summary[0].lower() + summary[1:]
    if summary[-1] not in ".!?…":
        summary = f"{summary}."
    return summary


def _clean_for_simple_summary(definition: str, max_length: int = 135) -> str:
    """Create a concise, plain 1-line summary from an original definition string."""
    text = _WHITESPACE.sub(" ", definition.strip())
    # Strip leading parenthetical domain tag (e.g., "(biology) ...") in the short summary only.
    stripped = _LEADING_PARENS.sub("", text).strip()
    if len(stripped) >= 12:
        text = stripped

    # If the gloss has multiple semicolon-separated elaborations and is long, keep the core clause.
    if len(text) > max_length and ";" in text:
        first_clause = text.split(";", 1)[0].strip()
        if len(first_clause) >= 18:
            text = first_clause

    if len(text) > max_length:
        cut = text[: max_length - 1].rsplit(" ", 1)[0].rstrip(",;:")
        text = f"{cut}…"

    if text:
        text = text[0].upper() + text[1:]
    return text


def _score_sense_for_simple_explanation(sense: Sense, order_index: int) -> float:
    """Score a sense deterministically for clarity and everyday relevance."""
    raw = sense.original_definition.strip()
    if not raw:
        return -1000.0

    score = 100.0
    # Slight preference for earlier senses (WordNet orders common senses first).
    score -= order_index * 3.5

    # Penalize archaic/obsolete/rare senses.
    lowered_tags = {t.lower() for t in sense.tags}
    if lowered_tags & _SKIP_TAG_KEYWORDS:
        score -= 40.0

    # Penalize mere morphological redirect glosses ("plural of ...").
    if _FORM_OF_PREFIX.match(raw):
        score -= 50.0

    # Favor clear, readable gloss lengths (20–115 chars).
    length = len(raw)
    if 20 <= length <= 115:
        score += 15.0
    elif length < 12:
        score -= 10.0
    elif length > 180:
        score -= 12.0

    # Reward senses that also have natural usage examples (often common senses).
    if sense.examples:
        score += 4.0

    return score


@runtime_checkable
class SimplificationProvider(Protocol):
    """Protocol for producing a `SimpleExplanation` without mutating original senses."""

    @property
    def name(self) -> str: ...

    def is_available(self) -> bool: ...

    def simplify(self, word: str, senses: list[Sense]) -> SimpleExplanation | None: ...


class DeterministicSimplifier:
    """100% offline, deterministic simple-meaning selector (default provider)."""

    @property
    def name(self) -> str:
        return "deterministic"

    def is_available(self) -> bool:
        return True

    def simplify(self, word: str, senses: list[Sense]) -> SimpleExplanation | None:
        if not senses:
            return None

        # Choose the clearest primary sense across all senses.
        scored = [
            (_score_sense_for_simple_explanation(sense, idx), idx, sense)
            for idx, sense in enumerate(senses)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        primary_sense = scored[0][2]

        # Capture the best concise meaning for each *other* POS so multi-POS words
        # stay clear without merging unrelated meanings.
        alternates: dict[str, str] = {}
        grouped: dict[str, list[tuple[int, Sense]]] = {}
        for idx, sense in enumerate(senses):
            grouped.setdefault(sense.pos, []).append((idx, sense))

        for pos, pos_senses in grouped.items():
            if pos == primary_sense.pos:
                continue
            best_for_pos = max(
                pos_senses,
                key=lambda item: (_score_sense_for_simple_explanation(item[1], item[0]), -item[0]),
            )[1]
            alternates[pos] = _clean_for_simple_summary(best_for_pos.original_definition)

        return SimpleExplanation(
            text=_clean_for_simple_summary(primary_sense.original_definition),
            pos=primary_sense.pos,
            sense_id=primary_sense.sense_id,
            provider=self.name,
            is_ai_generated=False,
            alternate_pos_meanings=alternates,
        )


class AISimplificationProvider(ABC):
    """Optional base class for future AI-backed explanation simplifiers.

    Subclasses implement `is_available()` and `_generate_simple_text(...)`.
    If the AI backend is disabled, offline, or raises any exception, `simplify()`
    automatically falls back to `DeterministicSimplifier` so basic offline
    dictionary functionality never breaks.
    """

    def __init__(self, fallback: SimplificationProvider | None = None) -> None:
        self._fallback = fallback or DeterministicSimplifier()

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def _generate_simple_text(
        self, word: str, primary_sense: Sense, all_senses: list[Sense]
    ) -> str: ...

    def simplify(self, word: str, senses: list[Sense]) -> SimpleExplanation | None:
        baseline = self._fallback.simplify(word, senses)
        if baseline is None or not self.is_available():
            return baseline

        primary_sense = next(
            (s for s in senses if s.sense_id == baseline.sense_id),
            senses[0],
        )
        try:
            ai_text = self._generate_simple_text(word, primary_sense, senses).strip()
        except Exception:
            return baseline

        if not ai_text:
            return baseline

        return SimpleExplanation(
            text=ai_text,
            pos=baseline.pos,
            sense_id=baseline.sense_id,
            provider=self.name,
            is_ai_generated=True,
            alternate_pos_meanings=dict(baseline.alternate_pos_meanings),
        )
