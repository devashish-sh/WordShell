"""Open English WordNet provider backed directly by `goodmami/wn`."""

from __future__ import annotations

import difflib
import sqlite3
from pathlib import Path

import wn
from wn import morphy

from didicktionary.core.attribution import oewn_attribution
from didicktionary.core.pronunciation import format_ipa_pronunciation
from didicktionary.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    normalize_pos,
    normalize_word,
)
from didicktionary.providers.base import ProviderResult

OEWN_SOURCE_NAME = "Open English WordNet"
OEWN_LICENSE_NAME = "CC BY 4.0"

# Map user-friendly POS names back to WordNet POS codes for filtering.
_POS_TO_WN_CODES: dict[str, tuple[str, ...]] = {
    "noun": ("n",),
    "n": ("n",),
    "verb": ("v",),
    "v": ("v",),
    "adjective": ("a", "s"),
    "adj": ("a", "s"),
    "a": ("a", "s"),
    "s": ("s",),
    "adverb": ("r",),
    "adv": ("r",),
    "r": ("r",),
}


def _dedupe_preserve(
    items: list[str], *, exclude: set[str] | None = None, limit: int = 12
) -> list[str]:
    seen = set(exclude or ())
    out: list[str] = []
    for item in items:
        clean = item.strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        out.append(clean)
        if len(out) >= limit:
            break
    return out


class OEWNProvider:
    """Offline dictionary provider wrapping Open English WordNet via `wn`."""

    def __init__(self, wn_dir: Path, *, version_hint: str = "2025+") -> None:
        self.wn_dir = Path(wn_dir)
        self._version_hint = version_hint
        self._wordnet: wn.Wordnet | None = None
        self._resolved_version: str | None = None

    @property
    def name(self) -> str:
        return "oewn"

    @property
    def db_path(self) -> Path:
        return self.wn_dir / "wn.db"

    def is_available(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    def _get_wordnet(self) -> wn.Wordnet:
        if not self.is_available():
            raise FileNotFoundError(
                f"Open English WordNet database not found at '{self.db_path}'. "
                "Run `didicktionary setup --lite` first."
            )
        wn.config.data_directory = self.wn_dir
        if self._wordnet is None:
            wordnet = wn.Wordnet(lemmatizer=morphy.morphy)
            lexicons = wordnet.lexicons()
            if lexicons:
                self._resolved_version = lexicons[0].version
            self._wordnet = wordnet
        return self._wordnet

    def attribution(self) -> Attribution:
        ver = self._resolved_version or self._version_hint
        return oewn_attribution(version=ver)

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        """Look up a word in OEWN, preserving distinct senses by POS and synset."""
        cleaned_query = " ".join(word.strip().split())
        if not cleaned_query or not self.is_available():
            return ProviderResult(
                headword=cleaned_query,
                lemma=normalize_word(cleaned_query),
                attribution=self.attribution(),
            )

        wordnet = self._get_wordnet()
        wn_pos_codes = _POS_TO_WN_CODES.get(pos.strip().lower()) if pos else None

        matched_words: list[wn.Word] = []
        if wn_pos_codes:
            for code in wn_pos_codes:
                matched_words.extend(wordnet.words(cleaned_query, pos=code))
        else:
            matched_words = list(wordnet.words(cleaned_query))

        # Fallback: try lowercase form if capitalized query missed.
        if not matched_words and cleaned_query != cleaned_query.lower():
            lowered = cleaned_query.lower()
            if wn_pos_codes:
                for code in wn_pos_codes:
                    matched_words.extend(wordnet.words(lowered, pos=code))
            else:
                matched_words = list(wordnet.words(lowered))

        if not matched_words:
            return ProviderResult(
                headword=cleaned_query,
                lemma=normalize_word(cleaned_query),
                attribution=self.attribution(),
            )

        # Prioritize exact-case matches (e.g., lowercase "cat" before acronym "CAT")
        # while preserving all distinct senses without discarding acronyms.
        matched_words.sort(
            key=lambda w: (
                0
                if w.lemma() == cleaned_query
                else (1 if w.lemma().lower() == cleaned_query.lower() else 2),
                0 if not w.lemma().isupper() else 1,
            )
        )

        # Preserve canonical lemma from primary matched word.
        primary_lemma = matched_words[0].lemma()
        headword = (
            primary_lemma
            if normalize_word(primary_lemma) == normalize_word(cleaned_query)
            else cleaned_query
        )

        # Collect pronunciations & known inflected word forms (e.g., run -> ran, running).
        pronunciations: list[Pronunciation] = []
        word_forms: list[str] = []
        seen_forms: set[str] = set()
        seen_pron: set[tuple[str, str | None]] = set()
        for w_obj in matched_words:
            for form in w_obj.forms(data=True):
                form_val = (form.value or "").strip()
                if form_val and form_val.lower() not in seen_forms:
                    seen_forms.add(form_val.lower())
                    word_forms.append(form_val)
                for pron in form.pronunciations():
                    val = (pron.value or "").strip()
                    if not val:
                        continue
                    variety = (pron.variety or "").strip() or None
                    key = (val, variety)
                    if key not in seen_pron:
                        seen_pron.add(key)
                        formatted = format_ipa_pronunciation(val)
                        pronunciations.append(
                            Pronunciation(
                                ipa=val,
                                variety=variety,
                                notation=pron.notation or "IPA",
                                source=OEWN_SOURCE_NAME,
                                respelling=formatted.respelling,
                                syllables=formatted.syllables,
                                syllable_count=formatted.syllable_count,
                            )
                        )

        # Build distinct senses without merging unrelated meanings.
        senses: list[Sense] = []
        all_examples: list[Example] = []
        seen_sense_keys: set[tuple[str, str]] = set()
        query_lemmas = {normalize_word(cleaned_query), normalize_word(primary_lemma)}

        for w_obj in matched_words:
            word_lemma = w_obj.lemma()
            query_lemmas.add(normalize_word(word_lemma))
            for idx, wn_sense in enumerate(w_obj.senses(), start=1):
                synset = wn_sense.synset()
                raw_def = (synset.definition() or "").strip()
                if not raw_def:
                    continue

                norm_pos = normalize_pos(synset.pos)
                sense_key = (norm_pos, synset.id)
                if sense_key in seen_sense_keys:
                    continue
                seen_sense_keys.add(sense_key)

                # Extract sense-specific examples (synset + sense level).
                sense_examples: list[Example] = []
                seen_ex_text: set[str] = set()
                for raw_ex in list(wn_sense.examples()) + list(synset.examples()):
                    text = " ".join(str(raw_ex).strip().split())
                    if not text or text.lower() in seen_ex_text:
                        continue
                    seen_ex_text.add(text.lower())
                    ex = Example(
                        text=text,
                        source=OEWN_SOURCE_NAME,
                        license_name=OEWN_LICENSE_NAME,
                        author=None,
                        pos=norm_pos,
                        sense_id=synset.id,
                    )
                    sense_examples.append(ex)
                    all_examples.append(ex)

                # Extract sense-specific semantic relationships.
                synonyms = _dedupe_preserve(
                    list(synset.lemmas()),
                    exclude=query_lemmas,
                    limit=10,
                )
                antonyms = _dedupe_preserve(
                    [rel.word().lemma() for rel in wn_sense.get_related("antonym")],
                    exclude=query_lemmas,
                    limit=8,
                )
                hypernyms = _dedupe_preserve(
                    [lemma for parent in synset.hypernyms() for lemma in parent.lemmas()[:2]],
                    exclude=query_lemmas,
                    limit=8,
                )
                hyponyms = _dedupe_preserve(
                    [lemma for child in synset.hyponyms()[:6] for lemma in child.lemmas()[:2]],
                    exclude=query_lemmas,
                    limit=8,
                )
                similar = _dedupe_preserve(
                    [
                        lemma
                        for sim in synset.get_related("similar")[:6]
                        for lemma in sim.lemmas()[:2]
                    ],
                    exclude=query_lemmas,
                    limit=8,
                )
                derivations = _dedupe_preserve(
                    [rel.word().lemma() for rel in wn_sense.get_related("derivation")],
                    exclude=query_lemmas,
                    limit=8,
                )

                lexfile = synset.lexfile()
                senses.append(
                    Sense(
                        sense_id=synset.id,
                        pos=norm_pos,
                        original_definition=raw_def,
                        source=OEWN_SOURCE_NAME,
                        license_name=OEWN_LICENSE_NAME,
                        lexfile=lexfile,
                        tags=[lexfile] if lexfile else [],
                        examples=sense_examples,
                        relations=SenseRelations(
                            synonyms=synonyms,
                            antonyms=antonyms,
                            hypernyms=hypernyms,
                            hyponyms=hyponyms,
                            similar=similar,
                            derivations=derivations,
                        ),
                        frequency_rank=idx,
                    )
                )

        return ProviderResult(
            headword=headword,
            lemma=primary_lemma,
            senses=senses,
            pronunciations=pronunciations,
            examples=all_examples,
            forms=word_forms,
            attribution=self.attribution(),
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        """Return offline spelling/prefix suggestions from `wn.db` when a word isn't found."""
        norm = normalize_word(word)
        if not norm or not self.is_available():
            return []

        candidates: list[str] = []
        seen: set[str] = set()
        # Try progressively shorter prefixes so close typos rank accurately without
        # saturating a fixed LIMIT on single-letter matches.
        prefix_lengths = sorted({min(len(norm), n) for n in (4, 3, 2)}, reverse=True)
        try:
            with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
                for plen in prefix_lengths:
                    prefix = norm[:plen]
                    rows = conn.execute(
                        """
                        SELECT DISTINCT form FROM forms
                        WHERE form LIKE ? COLLATE NOCASE
                        LIMIT 400
                        """,
                        (f"{prefix}%",),
                    ).fetchall()
                    for row in rows:
                        val = str(row[0]).strip()
                        key = val.lower()
                        if val and key not in seen:
                            seen.add(key)
                            candidates.append(val)
                    if len(candidates) >= 80:
                        break
        except sqlite3.Error:
            return []

        if not candidates:
            return []
        return difflib.get_close_matches(norm, candidates, n=limit, cutoff=0.6)
