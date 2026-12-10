"""Word-boundary and sense/POS-aware contextual example ranking with fallbacks."""

from __future__ import annotations

import re

from wordshell.core.safety import is_unsafe_example
from wordshell.models import Example, Sense, normalize_word

# Balanced source weights: Tatoeba preferred when contextually matched to a sense,
# while strict attachment prevents wrong-sense Tatoeba sentences from overriding native ones.
_SOURCE_WEIGHTS: dict[str, float] = {
    "tatoeba": 22.0,
    "wiktionary": 14.0,
    "kaikki": 14.0,
    "open english wordnet": 10.0,
}

_STOP_WORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "act",
        "after",
        "all",
        "also",
        "an",
        "and",
        "another",
        "any",
        "anyone",
        "anything",
        "are",
        "around",
        "as",
        "ask",
        "at",
        "back",
        "be",
        "become",
        "been",
        "before",
        "begin",
        "being",
        "believe",
        "between",
        "big",
        "both",
        "but",
        "by",
        "call",
        "can",
        "case",
        "come",
        "could",
        "day",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "each",
        "especially",
        "even",
        "every",
        "everything",
        "feel",
        "find",
        "first",
        "for",
        "form",
        "from",
        "get",
        "give",
        "going",
        "good",
        "great",
        "group",
        "had",
        "has",
        "have",
        "having",
        "he",
        "hear",
        "help",
        "her",
        "here",
        "high",
        "him",
        "his",
        "how",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "keep",
        "kind",
        "know",
        "large",
        "last",
        "leave",
        "let",
        "like",
        "little",
        "live",
        "long",
        "look",
        "made",
        "make",
        "making",
        "man",
        "many",
        "may",
        "mean",
        "might",
        "more",
        "most",
        "move",
        "much",
        "must",
        "new",
        "no",
        "not",
        "nothing",
        "now",
        "number",
        "of",
        "off",
        "often",
        "old",
        "on",
        "one",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "part",
        "people",
        "period",
        "person",
        "place",
        "play",
        "point",
        "put",
        "quality",
        "really",
        "same",
        "say",
        "see",
        "seem",
        "she",
        "should",
        "show",
        "small",
        "so",
        "some",
        "someone",
        "something",
        "state",
        "still",
        "such",
        "take",
        "taking",
        "tell",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "things",
        "think",
        "this",
        "those",
        "three",
        "through",
        "time",
        "to",
        "too",
        "try",
        "two",
        "type",
        "under",
        "up",
        "use",
        "used",
        "usually",
        "very",
        "want",
        "was",
        "way",
        "we",
        "well",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "will",
        "with",
        "within",
        "without",
        "work",
        "would",
        "year",
        "you",
        "your",
    }
)

_BROKEN_QUOTE_RE = re.compile(r"^(?:\.{2,}|…|\[…\]|\[...\])|\b(?:1[5-9]\d{2}|20[0-2]\d)\s*,")


def _normalize_content_token(tok: str) -> str:
    """Safely normalize regular plural/past/gerund suffixes without truncating distinct roots."""
    if len(tok) >= 5 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) >= 5 and tok.endswith("es") and tok[-3] in "sxz":
        return tok[:-2]
    if len(tok) >= 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    if len(tok) >= 6 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) >= 5 and tok.endswith("ed"):
        return tok[:-2]
    return tok


def _content_tokens(text: str) -> set[str]:
    """Extract distinctive lexical content tokens (no destructive 5-char prefix truncation)."""
    tokens: set[str] = set()
    for tok in re.findall(r"[a-zA-Z]{3,}", text.lower()):
        if tok in _STOP_WORDS:
            continue
        tokens.add(tok)
        norm = _normalize_content_token(tok)
        if len(norm) >= 3 and norm not in _STOP_WORDS:
            tokens.add(norm)
    return tokens


def _sentence_quality_adjustment(text: str, wc: int) -> float:
    """Reward crisp, natural sentences and penalize essay-length or broken quotations."""
    adj = 0.0
    if 6 <= wc <= 18:
        adj += 22.0
    elif 4 <= wc <= 24:
        adj += 12.0
    elif wc < 4:
        adj -= 14.0
    elif wc <= 32:
        adj -= 12.0
    else:
        # Strongly penalize sprawling literary quotations (33+ words).
        adj -= 36.0 + min(24.0, (wc - 32) * 1.2)

    if text and text[0].isupper():
        adj += 6.0
    else:
        adj -= 10.0

    if text and text[-1] in ".!?":
        adj += 8.0
    else:
        adj -= 8.0

    if "http://" in text or "https://" in text:
        adj -= 40.0

    # Penalize multi-sentence paragraphs / essays in favor of single crisp sentences.
    sentence_breaks = len(re.findall(r"[.!?]\s+[A-Z]", text))
    if sentence_breaks >= 2:
        adj -= 24.0
    elif sentence_breaks == 1 and wc > 20:
        adj -= 10.0

    # Penalize broken quotations, ellipses fragments, or unbalanced quotation marks.
    if _BROKEN_QUOTE_RE.search(text) or text.endswith(("...", "…")):
        adj -= 24.0
    if text.count('"') % 2 == 1:
        adj -= 12.0
    if "[" in text and "]" in text:
        adj -= 10.0

    return adj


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
        kid_mode: bool = False,
    ) -> tuple[Example | None, list[Example]]:
        if not candidates:
            return None, []

        exact_query_re = re.compile(rf"\b{re.escape(word.strip())}\b", re.IGNORECASE)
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
            if kid_mode and is_unsafe_example(ex):
                continue
            seen_texts.add(norm_text)
            deduped.append(ex)

        if not deduped:
            return None, []

        scored: list[Example] = []
        for ex in deduped:
            text = ex.text.strip()
            score = _source_weight(ex.source)

            # 1. Word-boundary matching (prefer exact searched grammatical form).
            if exact_query_re.search(text):
                score += 40.0
            elif exact_re.search(text):
                score += 32.0
            elif inflected_re.search(text):
                score += 22.0
            else:
                score -= 25.0

            # 2. Natural sentence length & quotation integrity.
            words = re.findall(r"[A-Za-z0-9'-]+", text)
            score += _sentence_quality_adjustment(text, len(words))

            # Demote unsafe/violent/profane examples even in normal mode.
            if is_unsafe_example(ex):
                score -= 50.0

            # 3. Part-of-speech & sense alignment.
            if primary_sense_id and ex.sense_id == primary_sense_id:
                score += 12.0
            if primary_pos and ex.pos and ex.pos == primary_pos:
                score += 6.0

            # 4. Contextual overlap with primary sense gloss/synonyms.
            if primary_context_tokens:
                ex_tokens = _content_tokens(text) - {
                    word.lower(),
                    lemma.lower(),
                }
                overlap = len(ex_tokens & primary_context_tokens)
                score += min(overlap * 6.0, 18.0)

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
        kid_mode: bool = False,
    ) -> tuple[Example | None, list[Example]]:
        """Rank examples belonging strictly to ONE sense without borrowing from other senses.

        Only examples that match the target word, lemma, or its known inflected
        forms on a word boundary are accepted — filtering out synonym-only
        synset examples (e.g., 'love is transitory' under 'ephemeral').
        """
        if not sense.examples:
            return None, []

        exact_query_re = re.compile(rf"\b{re.escape(word.strip())}\b", re.IGNORECASE)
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
            if kid_mode and is_unsafe_example(ex):
                continue
            seen_texts.add(norm_text)
            deduped.append(ex)

        scored: list[Example] = []
        for ex in deduped:
            text = ex.text.strip()
            exact_query_hit = bool(exact_query_re.search(text))
            exact_hit = exact_query_hit or bool(exact_re.search(text))
            inflected_hit = bool(inflected_re.search(text))
            if not exact_hit and not inflected_hit:
                # Reject synonym-only examples that do not actually demonstrate this word.
                continue

            score = _source_weight(ex.source)
            if exact_query_hit:
                score += 40.0
            elif exact_hit:
                score += 32.0
            else:
                score += 22.0

            words = re.findall(r"[A-Za-z0-9'-]+", text)
            score += _sentence_quality_adjustment(text, len(words))

            if is_unsafe_example(ex):
                score -= 50.0

            if context_tokens:
                ex_tokens = _content_tokens(text) - {
                    word.lower(),
                    lemma.lower(),
                }
                score += min(len(ex_tokens & context_tokens) * 6.0, 18.0)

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
