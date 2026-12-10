"""Morphological inflection analysis and clean common word-form extraction.

Relies exclusively on structured dictionary morphological metadata (Wiktionary /
Kaikki `form-of` tags and Open English WordNet `wn.morphy` forms) — never
guessing unrelated words as inflections or exposing archaic/dialectal noise.
"""

from __future__ import annotations

import re

from wordshell.models import GrammarInfo, Sense, normalize_word

_REJECT_FORM_OF_TAGS = frozenset(
    {
        "archaic",
        "obsolete",
        "nonstandard",
        "rare",
        "dialectal",
        "dated",
        "misspelling",
        "eye-dialect",
        "historical",
        "scotland",
        "regional",
        "proscribed",
    }
)

_OF_LEMMA_RE = re.compile(
    r"\bof\s+['‘’\"]?([A-Za-z][A-Za-z'-]{0,30})['‘’\"]?",
    re.IGNORECASE,
)

_OEWN_COMPARATIVE_RE = re.compile(
    r"^\(\s*(comparative|superlative)(?:\s+and\s+\w+)?\s+of\s+['‘’\"]([A-Za-z-]+)['‘’\"]\s*\)",
    re.IGNORECASE,
)

_ARCHAIC_SUFFIX_RE = re.compile(r"(?:est|st|eth|th)$", re.IGNORECASE)


def _format_inflection_note(raw_gloss: str, tags: list[str]) -> tuple[str, str]:
    """Normalize a Wiktionary `form-of` gloss into a clear grammar note + base lemma."""
    cleaned = " ".join(raw_gloss.strip().split()).rstrip(".")
    if ":" in cleaned:
        cleaned = cleaned.split(":", 1)[0].strip()

    match = _OF_LEMMA_RE.search(cleaned)
    base_lemma = match.group(1).lower() if match else ""
    if not base_lemma:
        return "", ""

    lower_tags = {t.lower() for t in tags}
    lower_gloss = cleaned.lower()

    if "gerund" in lower_tags or ("present participle" in lower_gloss and "gerund" in lower_gloss):
        return f"Present participle / gerund of {base_lemma}", base_lemma
    if "present" in lower_tags and "participle" in lower_tags:
        return f"Present participle of {base_lemma}", base_lemma
    if "simple past" in lower_gloss or ("past" in lower_tags and "participle" not in lower_tags):
        return f"Past tense of {base_lemma}", base_lemma
    if "past" in lower_tags and "participle" in lower_tags:
        return f"Past participle of {base_lemma}", base_lemma
    if "plural" in lower_tags or lower_gloss.startswith("plural of "):
        return f"Plural of {base_lemma}", base_lemma
    if "comparative" in lower_tags or "comparative" in lower_gloss:
        return f"Comparative form of {base_lemma}", base_lemma
    if "superlative" in lower_tags or "superlative" in lower_gloss:
        return f"Superlative form of {base_lemma}", base_lemma
    if "third-person" in lower_tags and "singular" in lower_tags:
        return f"Third-person singular of {base_lemma}", base_lemma

    # Generic clean capitalization of the Wiktionary morphological gloss.
    note = cleaned[0].upper() + cleaned[1:] if cleaned else ""
    return note, base_lemma


def _is_standard_regular_inflection(base: str, form: str, pos: str) -> bool:
    """Return True if `form` is a clean modern regular inflection of `base`."""
    b = base.lower()
    f = form.lower()
    if not b or not f or f == b or " " in f or "-" in f or "'" in f:
        return False
    if not f.isalpha():
        return False

    stem = b[:-1] if len(b) >= 3 and b[-1] in "ey" else b
    prefix = stem[: max(1, len(stem) - 1)]

    if pos == "verb":
        # Reject archaic 2nd/3rd person forms like runnest, runneth, watchest, goeth.
        if (
            _ARCHAIC_SUFFIX_RE.search(f)
            and not f.endswith(("best", "rest", "test", "west"))
            and f.endswith(("est", "eth", "st"))
        ):
            return False
        if f in {f"{b}s", f"{b}es", f"{stem}ies", f"{b}ed", f"{stem}ied", f"{b}d"}:
            return True
        # Doubled final consonant: run -> running, bat -> batted/batting, stop -> stopped
        return len(b) >= 2 and f in {
            f"{b}{b[-1]}ed",
            f"{b}{b[-1]}ing",
            f"{b}ing",
            f"{stem}ing",
        }

    if pos == "noun":
        if f in {f"{b}s", f"{b}es", f"{stem}ies"}:
            return True
        if b.endswith("f") and f == f"{b[:-1]}ves":
            return True
        return b.endswith("fe") and f == f"{b[:-2]}ves"

    if pos == "adjective":
        # Regular -er/-est comparatives in modern English apply to short
        # (1-syllable) or -y adjectives — not 3+ syllable Latinate words like "curiouser".
        if len(b) > 6 and not b.endswith("y"):
            return False
        if f in {
            f"{b}er",
            f"{b}est",
            f"{stem}er",
            f"{stem}est",
            f"{stem}ier",
            f"{stem}iest",
        }:
            return True
        if len(b) >= 2 and f in {f"{b}{b[-1]}er", f"{b}{b[-1]}est"}:
            return True
        if not f.startswith(prefix):
            return False
        return False

    return False


def _order_clean_word_forms(
    *,
    base: str,
    primary_pos: str,
    kaikki_forms: list[str],
    oewn_forms: list[str],
) -> list[str]:
    """Select concise, modern standard inflected forms for the word's primary POS."""
    if primary_pos not in ("verb", "noun", "adjective"):
        return []

    base_lower = normalize_word(base)
    if not base_lower or " " in base_lower or not base_lower.isalpha():
        return []

    # OEWN stores only genuine irregular inflections alongside the lemma (e.g.,
    # go/went/gone, run/ran/running, child/children, good/better/best).
    oewn_attested = {
        f.strip().lower()
        for f in oewn_forms
        if f.strip().isalpha() and f.strip().lower() != base_lower
    }

    candidates: list[str] = []
    seen: set[str] = {base_lower}

    for raw in kaikki_forms + oewn_forms:
        clean = raw.strip().lower()
        if not clean or clean in seen or not clean.isalpha():
            continue
        if clean in oewn_attested or _is_standard_regular_inflection(
            base_lower, clean, primary_pos
        ):
            seen.add(clean)
            candidates.append(clean)

    if not candidates:
        return []

    if primary_pos == "verb":
        # Conventional learner order: base · 3rd-person(-s) · past · past-participle · -ing
        # Prefer OEWN-attested irregular past/participle forms (e.g. went, gone) over
        # non-standard regularizations (e.g. goed).
        s_forms = [c for c in candidates if c.endswith("s") and not c.endswith("ss")]
        ing_forms = [c for c in candidates if c.endswith("ing")]
        other_all = [c for c in candidates if c not in s_forms and c not in ing_forms]
        oewn_other = [c for c in other_all if c in oewn_attested]
        reg_other = [c for c in other_all if c not in oewn_attested]
        other_forms = oewn_other if oewn_other else reg_other
        ordered = [base_lower] + s_forms[:1] + other_forms[:2] + ing_forms[:1]
        return ordered[:5]

    if primary_pos == "adjective":
        er_forms = [c for c in candidates if c.endswith("er") or c in ("better", "worse")]
        est_forms = [c for c in candidates if c.endswith("est") or c in ("best", "worst")]
        ordered = [base_lower] + er_forms[:1] + est_forms[:1]
        return ordered[:3] if len(ordered) >= 2 else []

    # Noun: prefer OEWN-attested irregular plural (e.g. child -> children) over
    # non-standard regularizations (e.g. childs).
    oewn_candidates = [c for c in candidates if c in oewn_attested]
    if oewn_candidates:
        return [base_lower, oewn_candidates[0]]
    return [base_lower, candidates[0]]


def build_grammar_info(
    *,
    query: str,
    headword: str,
    oewn_lemma: str,
    primary_pos: str,
    senses: list[Sense],
    grammar_notes: list[tuple[str, str, list[str]]],
    kaikki_forms_by_pos: dict[str, list[str]],
    oewn_forms_by_pos: dict[str, list[str]],
    base_kaikki_forms_by_pos: dict[str, list[str]] | None = None,
) -> GrammarInfo | None:
    """Build reliable grammatical/inflection metadata without false positives."""
    norm_query = normalize_word(query)
    if not norm_query or " " in norm_query:
        return None

    # Count non-form-of senses per POS belonging specifically to the queried spelling.
    non_form_by_pos: dict[str, int] = {}
    for sense in senses:
        lower_tags = {t.lower() for t in sense.tags}
        if "form-of" in lower_tags or lower_tags & _REJECT_FORM_OF_TAGS:
            continue
        if sense.source == "Kaikki.org / Wiktionary":
            non_form_by_pos[sense.pos] = non_form_by_pos.get(sense.pos, 0) + 1

    inflection_note = ""
    base_lemma = ""
    inflection_pos = primary_pos

    # 1. Authoritative Wiktionary/Kaikki `form-of` morphological entries.
    for pos, gloss, tags in grammar_notes:
        lower_tags = {t.lower() for t in tags}
        if lower_tags & _REJECT_FORM_OF_TAGS:
            continue
        note, candidate_base = _format_inflection_note(gloss, tags)
        if not note or not candidate_base or candidate_base == norm_query:
            continue
        is_degree = bool(lower_tags & {"comparative", "superlative"})
        # Guard against base words with obscure homograph form-of entries
        # (e.g., `run` having an archaic "past participle of rin" entry).
        if non_form_by_pos.get(pos, 0) > 0 and not is_degree:
            continue
        inflection_note = note
        base_lemma = candidate_base
        inflection_pos = pos
        break

    # 2. Fallback to OEWN comparative/superlative annotations (e.g. `(comparative of ‘good’)`).
    if not inflection_note:
        for sense in senses:
            if sense.pos != primary_pos:
                continue
            m = _OEWN_COMPARATIVE_RE.match(sense.original_definition.strip())
            if m:
                degree = m.group(1).capitalize()
                candidate_base = m.group(2).lower()
                if candidate_base != norm_query:
                    inflection_note = f"{degree} form of {candidate_base}"
                    base_lemma = candidate_base
                    inflection_pos = sense.pos
                    break

    # 3. Fallback when Kaikki isn't installed: OEWN `wn.morphy` lemmatized query -> base lemma.
    norm_oewn_lemma = normalize_word(oewn_lemma)
    if (
        not inflection_note
        and norm_oewn_lemma
        and norm_oewn_lemma != norm_query
        and non_form_by_pos.get(primary_pos, 0) == 0
    ):
        base_lemma = norm_oewn_lemma
        if norm_query.endswith("ing") and primary_pos in ("verb", "adjective"):
            inflection_note = f"Present participle / gerund of {base_lemma}"
        elif norm_query.endswith("ed") and primary_pos == "verb":
            inflection_note = f"Past tense / past participle of {base_lemma}"
        elif norm_query.endswith("er") and primary_pos == "adjective":
            inflection_note = f"Comparative form of {base_lemma}"
        elif norm_query.endswith("est") and primary_pos == "adjective":
            inflection_note = f"Superlative form of {base_lemma}"
        elif norm_query.endswith("s") and primary_pos == "noun":
            inflection_note = f"Plural of {base_lemma}"
        else:
            inflection_note = f"Inflected form of {base_lemma}"

    # 4. Build clean standard word forms for the base lemma (or searched headword).
    forms_base = base_lemma or headword
    forms_pos = inflection_pos if base_lemma else primary_pos

    # Skip plural form lists for strictly uncountable nouns (e.g. gravity, water).
    primary_tags = {t.lower() for t in senses[0].tags} if senses else set()
    is_strictly_uncountable = (
        forms_pos == "noun"
        and "uncountable" in primary_tags
        and "countable" not in primary_tags
        and not base_lemma
    )

    combined_kaikki_forms: list[str] = []
    if base_lemma:
        # Never mix the inflected word's own variant list (e.g. children's "childs")
        # into the base lemma's forms; use the base lemma's forms instead.
        if base_kaikki_forms_by_pos:
            combined_kaikki_forms.extend(base_kaikki_forms_by_pos.get(forms_pos, []))
    else:
        combined_kaikki_forms.extend(kaikki_forms_by_pos.get(forms_pos, []))

    oewn_pos_forms = list(oewn_forms_by_pos.get(forms_pos, []))
    word_forms = (
        []
        if is_strictly_uncountable
        else _order_clean_word_forms(
            base=forms_base,
            primary_pos=forms_pos,
            kaikki_forms=combined_kaikki_forms,
            oewn_forms=oewn_pos_forms,
        )
    )

    info = GrammarInfo(
        inflection_note=inflection_note,
        base_lemma=base_lemma,
        word_forms=word_forms,
    )
    return info if info.has_content else None
