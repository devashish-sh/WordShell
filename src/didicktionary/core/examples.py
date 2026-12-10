"""Word-boundary and sense/POS-aware contextual example ranking with fallbacks."""

from __future__ import annotations

import re

from didicktionary.models import Example, Sense, normalize_word

# Source preference weights: Tatoeba (Phase 3) > Kaikki/Wiktionary (Phase 2) > OEWN (Phase 1).
_SOURCE_WEIGHTS: dict[str, float] = {
    "tatoeba": 28.0,
    "wiktionary": 14.0,
    "kaikki": 14.0,
    "open english wordnet": 8.0,
}

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "he",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "she",
        "that",
        "the",
        "their",
        "they",
        "this",
        "to",
        "was",
        "were",
        "with",
        "you",
        "your",
    }
)


def _content_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for tok in re.findall(r"[a-zA-Z]{3,}", text.lower()):
        if tok in _STOP_WORDS:
            continue
        tokens.add(tok)
        if len(tok) >= 5:
            tokens.add(tok[:5])
    return tokens


def _build_word_patterns(
    word: str,
    lemma: str | None = None,
    extra_forms: list[str] | None = None,
) -> tuple[re.Pattern[str], re.Pattern[str]]:
    """Build strict exact word-boundary and inflected word-boundary regexes."""
    terms = {word.strip()}
    if lemma and lemma.strip():
        terms.add(lemma.strip())
    if extra_forms:
        for form in extra_forms:
            if form and form.strip():
                terms.add(form.strip())
    escaped = sorted((re.escape(t) for t in terms if t), key=len, reverse=True)
    exact_re = re.compile(rf"\b(?:{'|'.join(escaped)})\b", re.IGNORECASE)

    # Inflected boundary forms (e.g., run -> runs/running, bank -> banked/banks).
    stems: set[str] = set()
    for term in terms:
        clean = term.strip().lower()
        if not clean or " " in clean:
            continue
        stems.add(re.escape(clean))
        if len(clean) >= 4 and clean.endswith("e"):
            stems.add(re.escape(clean[:-1]))
        elif len(clean) >= 4 and clean.endswith("y"):
            stems.add(re.escape(clean[:-1] + "i"))
    inflected_re = re.compile(
        rf"\b(?:{'|'.join(sorted(stems, key=len, reverse=True))})(?:s|es|ed|d|ing|er|est|ly)?\b",
        re.IGNORECASE,
    )
    return exact_re, inflected_re


def _source_weight(source: str) -> float:
    lowered = source.lower()
    for key, weight in _SOURCE_WEIGHTS.items():
        if key in lowered:
            return weight
    return 5.0


class ContextualExampleRanker:
    """Selects one realistic spotlight contextual sentence and diverse additional examples.

    Scoring factors:
    - Exact word-boundary match (prevents substring false positives like `art` in `start`).
    - Sense & part-of-speech alignment plus lexical context overlap with sense gloss/synonyms.
    - Natural sentence structure (6–20 words, capitalization, terminal punctuation).
    - Source priority (Tatoeba -> Wiktionary/Kaikki -> OEWN) with contributor attribution preserved.
    """

    def rank(
        self,
        *,
        word: str,
        lemma: str,
        candidates: list[Example],
        senses: list[Sense],
        primary_pos: str | None = None,
        primary_sense_id: str | None = None,
        max_additional: int = 5,
    ) -> tuple[Example | None, list[Example]]:
        if not candidates:
            return None, []

        exact_re, inflected_re = _build_word_patterns(word, lemma)
        sense_map = {s.sense_id: s for s in senses}
        primary_sense = (
            sense_map.get(primary_sense_id) if primary_sense_id else (senses[0] if senses else None)
        )

        primary_context_tokens: set[str] = set()
        if primary_sense:
            primary_context_tokens |= _content_tokens(primary_sense.original_definition)
            for syn in primary_sense.relations.synonyms:
                primary_context_tokens |= _content_tokens(syn)

        deduped: list[Example] = []
        seen_texts: set[str] = set()
        for ex in candidates:
            norm_text = normalize_word(ex.text)
            if not norm_text or norm_text in seen_texts:
                continue
            seen_texts.add(norm_text)
            deduped.append(ex)

        scored: list[Example] = []
        for ex in deduped:
            text = ex.text.strip()
            score = _source_weight(ex.source)

            # 1. Word-boundary matching (critical for relevance).
            if exact_re.search(text):
                score += 35.0
            elif inflected_re.search(text):
                score += 24.0
            else:
                # Keep fallback examples from OEWN/Kaikki even if phrased with a variant,
                # but heavily penalize non-matching sentences.
                score -= 25.0

            # 2. Natural sentence length (6–20 words is realistic & concise).
            words = re.findall(r"[A-Za-z0-9'-]+", text)
            wc = len(words)
            if 6 <= wc <= 18:
                score += 22.0
            elif 4 <= wc <= 24:
                score += 12.0
            elif wc < 4:
                score -= 12.0
            else:
                score -= 10.0

            # 3. Complete sentence shape.
            if text and text[0].isupper():
                score += 6.0
            if text and text[-1] in ".!?":
                score += 8.0
            if "http://" in text or "https://" in text:
                score -= 40.0

            # 4. Part-of-speech & sense alignment.
            if primary_sense_id and ex.sense_id == primary_sense_id:
                score += 10.0
            if primary_pos and ex.pos and ex.pos == primary_pos:
                score += 6.0

            # 5. Contextual overlap with primary sense gloss/synonyms (helps disambiguate
            # untagged Tatoeba sentences for polysemous words).
            if primary_context_tokens:
                ex_tokens = _content_tokens(text) - {
                    word.lower(),
                    lemma.lower(),
                    word.lower()[:5],
                    lemma.lower()[:5],
                }
                overlap = len(ex_tokens & primary_context_tokens)
                score += min(overlap * 5.0, 15.0)

            scored.append(
                Example(
                    text=text,
                    source=ex.source,
                    license_name=ex.license_name,
                    author=ex.author,
                    pos=ex.pos,
                    sense_id=ex.sense_id,
                    score=round(score, 2),
                )
            )

        scored.sort(key=lambda e: (-e.score, len(e.text)))
        spotlight = scored[0]

        # Select additional examples while encouraging sense/POS diversity.
        remaining = scored[1:]
        additional: list[Example] = []
        used_senses: set[str] = {spotlight.sense_id} if spotlight.sense_id else set()

        # First pass: prefer examples illustrating distinct senses/POS.
        for ex in remaining:
            if len(additional) >= max_additional:
                break
            if ex.sense_id and ex.sense_id not in used_senses:
                additional.append(ex)
                used_senses.add(ex.sense_id)

        # Second pass: fill remaining slots by highest score.
        chosen_texts = {spotlight.text} | {e.text for e in additional}
        for ex in remaining:
            if len(additional) >= max_additional:
                break
            if ex.text not in chosen_texts:
                additional.append(ex)
                chosen_texts.add(ex.text)

        return spotlight, additional

    def rank_sense_examples(
        self,
        *,
        word: str,
        lemma: str,
        sense: Sense,
        word_forms: list[str] | None = None,
        max_more: int = 3,
    ) -> tuple[Example | None, list[Example]]:
        """Rank examples belonging strictly to ONE sense without borrowing from other senses.

        Only examples that match the target word, lemma, or its known inflected
        forms on a word boundary are accepted — filtering out synonym-only
        synset examples (e.g., 'love is transitory' under 'ephemeral').
        """
        if not sense.examples:
            return None, []

        exact_re, inflected_re = _build_word_patterns(word, lemma, extra_forms=word_forms)
        context_tokens = _content_tokens(sense.original_definition)
        for syn in sense.relations.synonyms:
            context_tokens |= _content_tokens(syn)

        deduped: list[Example] = []
        seen_texts: set[str] = set()
        for ex in sense.examples:
            norm_text = normalize_word(ex.text)
            if not norm_text or norm_text in seen_texts:
                continue
            seen_texts.add(norm_text)
            deduped.append(ex)

        scored: list[Example] = []
        for ex in deduped:
            text = ex.text.strip()
            exact_hit = bool(exact_re.search(text))
            inflected_hit = bool(inflected_re.search(text))
            if not exact_hit and not inflected_hit:
                # Reject synonym-only examples that do not actually demonstrate this word.
                continue

            score = _source_weight(ex.source)
            score += 35.0 if exact_hit else 26.0

            words = re.findall(r"[A-Za-z0-9'-]+", text)
            wc = len(words)
            if 6 <= wc <= 18:
                score += 22.0
            elif 4 <= wc <= 24:
                score += 12.0
            elif wc < 4:
                score -= 8.0
            else:
                score -= 10.0

            if text and text[0].isupper():
                score += 6.0
            if text and text[-1] in ".!?":
                score += 8.0

            if context_tokens:
                ex_tokens = _content_tokens(text) - {
                    word.lower(),
                    lemma.lower(),
                    word.lower()[:5],
                    lemma.lower()[:5],
                }
                score += min(len(ex_tokens & context_tokens) * 5.0, 15.0)

            scored.append(
                Example(
                    text=text,
                    source=ex.source,
                    license_name=ex.license_name,
                    author=ex.author,
                    pos=ex.pos or sense.pos,
                    sense_id=ex.sense_id or sense.sense_id,
                    score=round(score, 2),
                )
            )

        if not scored:
            return None, []

        scored.sort(key=lambda e: (-e.score, len(e.text)))
        return scored[0], scored[1 : 1 + max_more]
