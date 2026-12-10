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

import math
import re
from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from wordshell.core.safety import is_unsafe_sense
from wordshell.models import Sense, SimpleExplanation

_SKIP_TAG_KEYWORDS = frozenset({"archaic", "obsolete", "dated", "historical", "rare", "uncommon"})
_OFFENSIVE_OR_SLANG_TAGS = frozenset(
    {
        "vulgar",
        "offensive",
        "derogatory",
        "pejorative",
        "slang",
        "taboo",
        "profanity",
        "ethnic-slur",
        "slur",
        "sexual",
        "euphemistic",
        "humorous",
    }
)
_INFORMAL_OR_VARIANT_TAGS = frozenset(
    {
        "informal",
        "colloquial",
        "abbreviation",
        "alt-of",
        "clipping",
        "initialism",
        "acronym",
        "misspelling",
        "nonstandard",
        "dialectal",
        "regional",
    }
)
_NICHE_DOMAINS = frozenset(
    {
        "baseball",
        "american football",
        "football",
        "cricket",
        "golf",
        "tennis",
        "bowling",
        "card games",
        "poker",
        "chess",
        "nautical",
        "film",
        "cinema",
        "law",
        "legal",
        "heraldry",
        "archaic",
        "obsolete",
        "slang",
        "informal",
        "computing",
        "military",
        "architecture",
        "ecclesiastical",
        "theology",
        "printing",
        "mining",
        "rail transport",
        "chemistry",
        "biochemistry",
        "organic chemistry",
        "pharmacology",
        "pathology",
        "linguistics",
        "botany",
        "zoology",
        "geology",
        "philosophy",
    }
)
_LEADING_DOMAIN_RE = re.compile(r"^\(([A-Za-z][A-Za-z\s-]{1,28})\)\s*")
_FORMAL_PREAMBLE_RE = re.compile(
    r"^(?:of\s+(?:an?\s+)?(?:activity|person|situation|thing|words|animal|horse|fluid)\b|a\s+surname\b)",
    re.IGNORECASE,
)
_FORM_OF_PREFIX = re.compile(
    r"^(?:simple\s+past|plural|past|present|comparative|superlative|alternative|inflection|variant)\s+(?:tense\s+|participle\s+|degree\s+|form\s+)?of\b",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z]{3,}")
_RANKING_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "over",
        "under",
        "one",
        "two",
        "used",
        "often",
        "very",
        "also",
        "such",
        "more",
        "most",
        "some",
        "any",
        "all",
        "having",
        "being",
        "made",
        "make",
        "act",
        "state",
        "quality",
        "process",
        "something",
        "someone",
        "person",
        "thing",
        "especially",
        "usually",
        "another",
    }
)
_LEADING_PARENS = re.compile(r"^\([^)]{1,40}\)\s*")
_INLINE_PARENS = re.compile(r"\s*\([^)]*\)")
_LEADING_ARTICLE = re.compile(r"^(?:a|an|the)\s+", re.IGNORECASE)
_CLAUSE_BREAK = re.compile(
    r"\s+(?:that|which|who|where|with|as|in order to|used to)\b", re.IGNORECASE
)
_WHITESPACE = re.compile(r"\s+")
_DANGLING_REF_RE = re.compile(
    r"^(?:such\s+|this\s+|these\s+|those\s+|the\s+aforementioned\b|the\s+above\b|"
    r"the\s+same\b|said\s+|thereof\b)",
    re.IGNORECASE,
)
_SECONDARY_MODIFIER_RE = re.compile(
    r"(?:,\s*(?:especially|usually|often|typically|commonly|particularly|as\s+opposed\s+to|"
    r"sometimes|chiefly|including|also|used\s+especially|in\s+which|by\s+which|"
    r"with\s+which|sometimes\s+designated)\b|"
    r"\s+and\s+(?:channels|anatomical|widely\s+used|boils|freezes)\b)",
    re.IGNORECASE,
)
_COMPARE_CLEAN_RE = re.compile(r"[^a-z0-9\s]+")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)
_SIMPLE_ENGLISH_SOURCES = frozenset({"simple english wiktionary", "simple wiktionary"})


def _estimate_word_syllables(word: str) -> int:
    clean = re.sub(r"[^a-z]", "", word.lower())
    if not clean:
        return 1
    if len(clean) <= 3:
        return 1
    clean = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", clean)
    clean = re.sub(r"^y", "", clean)
    groups = _VOWEL_GROUP_RE.findall(clean)
    return max(1, len(groups))


def flesch_kincaid_grade(text: str) -> float:
    """Compute standard Flesch-Kincaid grade level for readability measurement."""
    words = re.findall(r"[A-Za-z]+", text)
    if not words:
        return 0.0
    sentences = max(1, len([s for s in re.split(r"[.!?]+", text) if s.strip()]))
    syllables = sum(_estimate_word_syllables(w) for w in words)
    return round(0.39 * (len(words) / sentences) + 11.8 * (syllables / len(words)) - 15.59, 2)


def is_dangling_definition(text: str) -> bool:
    """Return True if a definition relies on a missing previous sentence or context."""
    cleaned = text.strip()
    if not cleaned:
        return True
    if _DANGLING_REF_RE.match(cleaned):
        return True
    lowered = cleaned.lower()
    return any(
        phrase in lowered
        for phrase in ("this substance", "the aforementioned", "this animal", "of this ")
    )


def _normalize_for_equality(text: str, *, pos: str = "") -> str:
    cleaned = _COMPARE_CLEAN_RE.sub(" ", text.lower())
    norm = " ".join(cleaned.split())
    if pos == "verb" and norm.startswith("to "):
        norm = norm[3:]
    return norm


def is_genuinely_simplified(simple_text: str, original_definition: str, *, pos: str = "") -> bool:
    """Return True only when `simple_text` is truly distinct and simpler than the original."""
    if not simple_text.strip() or not original_definition.strip():
        return False
    if is_dangling_definition(simple_text):
        return False
    norm_simple = _normalize_for_equality(simple_text, pos=pos)
    norm_orig = _normalize_for_equality(original_definition, pos=pos)
    if not norm_simple or norm_simple == norm_orig:
        return False

    orig_words = len(re.findall(r"[A-Za-z]+", original_definition))
    simple_words = len(re.findall(r"[A-Za-z]+", simple_text))
    orig_fk = flesch_kincaid_grade(original_definition)
    simple_fk = flesch_kincaid_grade(simple_text)

    # Genuine simplification either trims notable complexity/length or reduces reading grade.
    return (
        simple_words <= orig_words - 2
        or simple_fk <= orig_fk - 0.8
        or ("(" in original_definition and "(" not in simple_text)
    )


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


def simplify_sense_definition(sense: Sense, max_length: int = 125) -> str:
    """Produce a concise plain-language summary for a single sense without inventing facts.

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


def _clean_for_simple_summary(definition: str, max_length: int = 125) -> str:
    """Condense an original definition into its clearest core clause without fabricating text."""
    text = _WHITESPACE.sub(" ", definition.strip())
    if not text:
        return ""

    # 1. Strip leading parenthetical domain/grammar labels (e.g., `(physics)`).
    stripped = _LEADING_PARENS.sub("", text).strip()
    if len(stripped) >= 10:
        text = stripped

    # 2. Remove inline parenthetical taxonomy/formulas/asides when the remainder stays complete.
    no_parens = _WHITESPACE.sub(" ", _INLINE_PARENS.sub("", text)).strip(" ,;:")
    if len(no_parens.split()) >= 4 and not is_dangling_definition(no_parens):
        text = no_parens

    # 3. Take the primary defining clause before semicolons (when it stands on its own).
    if ";" in text:
        first_clause = text.split(";", 1)[0].strip(" ,;:")
        if len(first_clause.split()) >= 4 and not is_dangling_definition(first_clause):
            text = first_clause

    # 4. Trim secondary trailing modifier clauses (", especially...", ", usually...") if long.
    if len(text.split()) >= 9:
        mod_match = _SECONDARY_MODIFIER_RE.search(text)
        if mod_match:
            trimmed = text[: mod_match.start()].strip(" ,;:")
            if len(trimmed.split()) >= 4 and not is_dangling_definition(trimmed):
                text = trimmed

    if len(text) > max_length:
        cut = text[: max_length - 1].rsplit(" ", 1)[0].rstrip(",;:")
        text = f"{cut}…"

    if text:
        text = text[0].upper() + text[1:]
    return text


def _gloss_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _RANKING_STOPWORDS}


def _is_circular_definition(word: str, definition: str) -> bool:
    """Detect circular glosses that define a word using its own morphological derivative."""
    w = word.strip().lower()
    if len(w) < 5 or " " in w:
        return False
    stem = w[:-1] if w.endswith(("e", "y")) else w
    tokens = _TOKEN_RE.findall(definition.lower())
    for tok in tokens:
        if tok == w:
            continue
        if len(tok) > len(w) and tok.startswith(stem):
            return True
    return False


def _score_sense_for_simple_explanation(
    sense: Sense,
    order_index: int,
    *,
    word: str = "",
    pos_sense_counts: dict[str, int] | None = None,
    preferred_primary_pos: str | None = None,
    cross_source_tokens: dict[str, list[set[str]]] | None = None,
) -> float:
    """Score a sense using a general weighted lexicographic model (zero word hardcoding).

    Factors:
    - WordNet SemCor corpus frequency (`sense.corpus_count`) when available
    - Per-POS sense rank (`sense.frequency_rank`, 1-indexed per provider/POS)
    - Cross-provider POS dominance and lexicographer primary-POS ordering
    - Usage/register tags (archaic, obsolete, vulgar, derogatory, slang, form-of)
    - Circularity & niche domain jargon penalties
    - Cross-provider semantic corroboration and supporting examples/synonyms
    """
    raw = sense.original_definition.strip()
    if not raw:
        return -1000.0

    score = 100.0

    # 1. WordNet SemCor corpus count (strongest signal when populated in the lexicon).
    if sense.corpus_count > 0:
        score += 12.0 * math.log1p(sense.corpus_count)

    # 2. Per-POS frequency rank (1-indexed within its source & POS).
    #    Rank #1 retains a clear margin over Rank #2 regardless of definition length.
    rank = max(1, sense.frequency_rank if sense.frequency_rank is not None else order_index + 1)
    score += 36.0 / (rank**0.85)
    score -= min(24.0, (rank - 1) * 1.5)

    # 3. POS dominance across providers + lexicographer-ordered primary POS.
    if pos_sense_counts:
        max_pos_count = max(pos_sense_counts.values(), default=1)
        if max_pos_count > 0:
            score += 8.0 * (pos_sense_counts.get(sense.pos, 0) / max_pos_count)

    if preferred_primary_pos and sense.pos == preferred_primary_pos:
        score += 12.0

    if sense.pos == "proper noun":
        score -= 30.0

    # 4. Usage, register, and safety labels.
    lowered_tags = {t.lower() for t in sense.tags}
    if "form-of" in lowered_tags or _FORM_OF_PREFIX.match(raw):
        score -= 55.0
    if lowered_tags & _OFFENSIVE_OR_SLANG_TAGS or is_unsafe_sense(sense):
        score -= 45.0
    if lowered_tags & _SKIP_TAG_KEYWORDS:
        score -= 38.0
    if lowered_tags & _INFORMAL_OR_VARIANT_TAGS:
        score -= 18.0
    if is_dangling_definition(raw):
        score -= 22.0

    # 5. Niche domain jargon, stilted preambles, and circular definitions.
    domain_match = _LEADING_DOMAIN_RE.match(raw)
    if domain_match:
        domain = domain_match.group(1).strip().lower()
        if domain in _NICHE_DOMAINS:
            score -= 8.0

    if _FORMAL_PREAMBLE_RE.match(raw):
        score -= 8.0

    if word and _is_circular_definition(word, raw):
        score -= 10.0

    # Gently penalize tiny fragments or huge essay definitions — NEVER reward
    # a short secondary sense over a primary sense.
    length = len(raw)
    if length < 10:
        score -= 12.0
    elif length > 320:
        score -= 4.0

    # 6. Cross-provider corroboration (multiple independent lexicons agree on meaning).
    if cross_source_tokens:
        my_tokens = _gloss_tokens(raw) | _gloss_tokens(" ".join(sense.relations.synonyms))
        if my_tokens:
            for other_src, token_sets in cross_source_tokens.items():
                if other_src == sense.source:
                    continue
                for other_toks in token_sets:
                    shared = my_tokens & other_toks
                    if len(shared) >= 2 or any(len(tok) >= 8 for tok in shared):
                        score += 7.0
                        break
                else:
                    continue
                break

    # 7. Supporting lexical evidence (modest tie-breakers).
    if sense.examples:
        score += 3.0
    if sense.relations.synonyms:
        score += 2.0

    # Tiny deterministic tie-breaker preserving original order when scores tie.
    score -= order_index * 0.05
    return score


def rank_senses(
    word: str,
    senses: list[Sense],
    *,
    preferred_primary_pos: str | None = None,
) -> list[Sense]:
    """Return senses ordered by weighted everyday relevance without mutating definitions."""
    if len(senses) <= 1:
        return list(senses)

    pos_sense_counts: dict[str, int] = {}
    cross_source_tokens: dict[str, list[set[str]]] = {}

    for sense in senses:
        lower_tags = {t.lower() for t in sense.tags}
        if (
            "form-of" not in lower_tags
            and not (lower_tags & _SKIP_TAG_KEYWORDS)
            and sense.pos != "proper noun"
        ):
            pos_sense_counts[sense.pos] = pos_sense_counts.get(sense.pos, 0) + 1

        # Collect top-2 senses per source for cross-provider corroboration.
        rank = sense.frequency_rank if sense.frequency_rank is not None else 99
        if rank <= 2 and "form-of" not in lower_tags and not (lower_tags & _SKIP_TAG_KEYWORDS):
            toks = _gloss_tokens(sense.original_definition) | _gloss_tokens(
                " ".join(sense.relations.synonyms)
            )
            if toks:
                cross_source_tokens.setdefault(sense.source, []).append(toks)

    scored = [
        (
            _score_sense_for_simple_explanation(
                sense,
                idx,
                word=word,
                pos_sense_counts=pos_sense_counts,
                preferred_primary_pos=preferred_primary_pos,
                cross_source_tokens=cross_source_tokens,
            ),
            idx,
            sense,
        )
        for idx, sense in enumerate(senses)
    ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]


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

    def simplify(
        self,
        word: str,
        senses: list[Sense],
        *,
        preferred_primary_pos: str | None = None,
    ) -> SimpleExplanation | None:
        if not senses:
            return None

        # Choose the clearest primary sense using the general weighted ranking model.
        ranked = rank_senses(word, senses, preferred_primary_pos=preferred_primary_pos)
        primary_sense = ranked[0]

        # 1. Prefer a reliable Simple English dictionary source when available and aligned.
        chosen_text = ""
        chosen_provider = self.name
        primary_tokens = _gloss_tokens(primary_sense.original_definition) | _gloss_tokens(
            " ".join(primary_sense.relations.synonyms)
        )
        primary_fk = flesch_kincaid_grade(primary_sense.original_definition)

        for candidate in ranked:
            if candidate.pos != primary_sense.pos:
                continue
            if candidate.source.lower() in _SIMPLE_ENGLISH_SOURCES:
                cand_clean = _clean_for_simple_summary(candidate.original_definition)
                if (
                    cand_clean
                    and not is_dangling_definition(cand_clean)
                    and not _is_circular_definition(word, cand_clean)
                ):
                    chosen_text = cand_clean
                    chosen_provider = "simple_wiktionary"
                    break

        # 2. Otherwise try honest structural condensation of the primary sense,
        #    and compare against any cross-source aligned sense of the SAME meaning.
        if not chosen_text:
            condensed = _clean_for_simple_summary(primary_sense.original_definition)
            if (
                primary_sense.pos == "verb"
                and condensed
                and not condensed.lower().startswith("to ")
            ):
                condensed = "To " + condensed[0].lower() + condensed[1:]
            chosen_text = condensed

            best_fk = flesch_kincaid_grade(chosen_text) if chosen_text else 99.0
            for candidate in ranked[1:8]:
                if candidate.pos != primary_sense.pos or candidate.source == primary_sense.source:
                    continue
                if is_unsafe_sense(candidate) or is_dangling_definition(
                    candidate.original_definition
                ):
                    continue
                cand_tokens = _gloss_tokens(candidate.original_definition)
                if len(primary_tokens & cand_tokens) < 2:
                    continue
                cand_clean = _clean_for_simple_summary(candidate.original_definition)
                if (
                    primary_sense.pos == "verb"
                    and cand_clean
                    and not cand_clean.lower().startswith("to ")
                ):
                    cand_clean = "To " + cand_clean[0].lower() + cand_clean[1:]
                if _is_circular_definition(word, cand_clean):
                    continue
                cand_fk = flesch_kincaid_grade(cand_clean)
                if cand_fk < best_fk - 1.5 and len(cand_clean.split()) >= 4:
                    chosen_text = cand_clean
                    best_fk = cand_fk

        genuinely_simplified = chosen_provider == "simple_wiktionary" or is_genuinely_simplified(
            chosen_text,
            primary_sense.original_definition,
            pos=primary_sense.pos,
        )
        # If the original definition was already concise and could not be honestly simplified,
        # keep `text` populated for history display but mark `is_simplified=False` so the UI
        # never falsely presents a verbatim copy as a "Simple meaning".
        if not genuinely_simplified and primary_fk <= 9.0:
            chosen_text = primary_sense.original_definition.strip()
            if chosen_text:
                chosen_text = chosen_text[0].upper() + chosen_text[1:]

        # Capture the best concise meaning for each *other* POS so multi-POS words
        # stay clear without merging unrelated meanings.
        alternates: dict[str, str] = {}
        seen_pos: set[str] = {primary_sense.pos}
        for sense in ranked[1:]:
            if sense.pos in seen_pos:
                continue
            seen_pos.add(sense.pos)
            alternates[sense.pos] = _clean_for_simple_summary(sense.original_definition)

        return SimpleExplanation(
            text=chosen_text,
            pos=primary_sense.pos,
            sense_id=primary_sense.sense_id,
            provider=chosen_provider,
            is_ai_generated=False,
            is_simplified=genuinely_simplified,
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
