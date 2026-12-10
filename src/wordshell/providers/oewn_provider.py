"""Open English WordNet provider backed directly by `goodmami/wn`."""

from __future__ import annotations

import difflib
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import wn

from wordshell.core.attribution import oewn_attribution
from wordshell.core.pronunciation import format_ipa_pronunciation
from wordshell.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    normalize_pos,
    normalize_word,
)
from wordshell.providers.base import ProviderResult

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
                "Run `wordshell setup --lite` first."
            )
        wn_module = self._import_wn()
        wn_module.config.data_directory = self.wn_dir
        if self._wordnet is None:
            from wn import morphy

            wordnet = wn_module.Wordnet(lemmatizer=morphy.morphy)
            lexicons = wordnet.lexicons()
            if lexicons:
                self._resolved_version = lexicons[0].version
            self._wordnet = wordnet
        return self._wordnet

    @staticmethod
    def _import_wn() -> Any:
        import wn as wn_module

        return wn_module

    def attribution(self) -> Attribution:
        ver = self._resolved_version or self._version_hint
        return oewn_attribution(version=ver)

    def lookup(
        self,
        word: str,
        *,
        pos: str | None = None,
        include_full_relations: bool = False,
    ) -> ProviderResult:
        """Look up a word in OEWN, preserving distinct senses by POS and synset.

        When `include_full_relations=False` (default), definitions, synonyms,
        examples, lexfiles, and sense frequency counts are batch-fetched from
        `wn.db` in a constant number of SQLite queries instead of N+1 ORM calls.
        Pass `include_full_relations=True` for comprehensive hypernym, hyponym,
        antonym, similar, and derivation traversal.
        """
        cleaned_query = " ".join(word.strip().split())
        if not cleaned_query or not self.is_available():
            return ProviderResult(
                headword=cleaned_query,
                lemma=normalize_word(cleaned_query),
                attribution=self.attribution(),
            )

        wordnet = self._get_wordnet()
        wn_pos_codes = _POS_TO_WN_CODES.get(pos.strip().lower()) if pos else None

        matched_words: list[Any] = []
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
        # CRITICAL: Never inherit a base lemma's pronunciation for a differently spelled
        # inflected word (e.g. `went` must NEVER inherit `go`'s `/ɡoʊ/`).
        norm_query = normalize_word(cleaned_query)
        pronunciations: list[Pronunciation] = []
        word_forms: list[str] = []
        forms_by_pos: dict[str, list[str]] = {}
        seen_forms: set[str] = set()
        seen_pron: set[tuple[str, str | None]] = set()
        for w_obj in matched_words:
            w_pos = normalize_pos(getattr(w_obj, "pos", None))
            pos_bucket = forms_by_pos.setdefault(w_pos, [])
            pos_seen = {f.lower() for f in pos_bucket}
            for form in w_obj.forms(data=True):
                form_val = (form.value or "").strip()
                if form_val and form_val.lower() not in seen_forms:
                    seen_forms.add(form_val.lower())
                    word_forms.append(form_val)
                if form_val and form_val.lower() not in pos_seen:
                    pos_seen.add(form_val.lower())
                    pos_bucket.append(form_val)
                if normalize_word(form_val) != norm_query:
                    continue
                for pron in form.pronunciations():
                    val = (pron.value or "").strip()
                    if not val:
                        continue
                    variety = (pron.variety or "").strip() or None
                    formatted = format_ipa_pronunciation(val)
                    clean_ipa = formatted.ipa or val
                    key = (clean_ipa.strip("/[]"), variety)
                    if key not in seen_pron:
                        seen_pron.add(key)
                        pronunciations.append(
                            Pronunciation(
                                ipa=clean_ipa,
                                variety=variety,
                                notation=pron.notation or "IPA",
                                source=OEWN_SOURCE_NAME,
                                respelling=formatted.respelling,
                                syllables=formatted.syllables,
                                syllable_count=formatted.syllable_count,
                            )
                        )

        query_lemmas = {normalize_word(cleaned_query), normalize_word(primary_lemma)}
        for w_obj in matched_words:
            query_lemmas.add(normalize_word(w_obj.lemma()))

        if not include_full_relations:
            fast = self._batch_fetch_senses(matched_words, query_lemmas)
            if fast is not None:
                senses, all_examples = fast
                return ProviderResult(
                    headword=headword,
                    lemma=primary_lemma,
                    senses=senses,
                    pronunciations=pronunciations,
                    examples=all_examples,
                    forms=word_forms,
                    forms_by_pos=forms_by_pos,
                    attribution=self.attribution(),
                )

        # Comprehensive path (or fallback if wn.db schema differs): traverse via `wn` API.
        senses, all_examples = self._orm_fetch_senses(
            matched_words,
            query_lemmas,
            include_full_relations=include_full_relations,
        )
        return ProviderResult(
            headword=headword,
            lemma=primary_lemma,
            senses=senses,
            pronunciations=pronunciations,
            examples=all_examples,
            forms=word_forms,
            forms_by_pos=forms_by_pos,
            attribution=self.attribution(),
        )

    def _batch_fetch_senses(
        self,
        matched_words: list[Any],
        query_lemmas: set[str],
    ) -> tuple[list[Sense], list[Example]] | None:
        """Batch-fetch definitions, synonyms, examples, and counts in <=5 SQL queries."""
        entry_ids = [w_obj.id for w_obj in matched_words if getattr(w_obj, "id", None)]
        if not entry_ids:
            return None
        entry_order = {eid: idx for idx, eid in enumerate(entry_ids)}

        try:
            with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
                conn.row_factory = sqlite3.Row
                placeholders = ",".join("?" for _ in entry_ids)
                sense_rows = conn.execute(
                    f"""
                    SELECT
                        e.id AS entry_id,
                        s.rowid AS sense_rowid,
                        s.entry_rank AS entry_rank,
                        syn.rowid AS synset_rowid,
                        syn.id AS synset_id,
                        syn.pos AS synset_pos,
                        d.definition AS definition,
                        lf.name AS lexfile
                    FROM entries e
                    JOIN senses s ON s.entry_rowid = e.rowid
                    JOIN synsets syn ON syn.rowid = s.synset_rowid
                    LEFT JOIN definitions d ON d.synset_rowid = syn.rowid
                    LEFT JOIN lexfiles lf ON lf.rowid = syn.lexfile_rowid
                    WHERE e.id IN ({placeholders})
                    ORDER BY s.entry_rank ASC, s.rowid ASC
                    """,
                    entry_ids,
                ).fetchall()

                if not sense_rows:
                    return [], []

                # Preserve matched_words ordering first, then entry_rank within each word.
                ordered_rows = sorted(
                    sense_rows,
                    key=lambda r: (
                        entry_order.get(str(r["entry_id"]), 9999),
                        int(r["entry_rank"] or 0),
                        int(r["sense_rowid"]),
                    ),
                )

                synset_rowids = sorted({int(r["synset_rowid"]) for r in ordered_rows})
                sense_rowids = sorted({int(r["sense_rowid"]) for r in ordered_rows})

                syn_ph = ",".join("?" for _ in synset_rowids)
                sense_ph = ",".join("?" for _ in sense_rowids)

                # Batch 2: Synonyms (canonical lemmas per synset).
                lemmas_by_synset: dict[int, list[str]] = {}
                for row in conn.execute(
                    f"""
                    SELECT s.synset_rowid, f.form
                    FROM senses s
                    JOIN forms f ON f.entry_rowid = s.entry_rowid AND f.rank = 0
                    WHERE s.synset_rowid IN ({syn_ph})
                    ORDER BY s.synset_rank ASC, s.rowid ASC
                    """,
                    synset_rowids,
                ):
                    lemmas_by_synset.setdefault(int(row["synset_rowid"]), []).append(
                        str(row["form"])
                    )

                # Batch 3: Synset examples.
                synset_ex_by_id: dict[int, list[str]] = {}
                for row in conn.execute(
                    f"""
                    SELECT synset_rowid, example
                    FROM synset_examples
                    WHERE synset_rowid IN ({syn_ph})
                    """,
                    synset_rowids,
                ):
                    synset_ex_by_id.setdefault(int(row["synset_rowid"]), []).append(
                        str(row["example"])
                    )

                # Batch 4: Sense examples.
                sense_ex_by_id: dict[int, list[str]] = {}
                for row in conn.execute(
                    f"""
                    SELECT sense_rowid, example
                    FROM sense_examples
                    WHERE sense_rowid IN ({sense_ph})
                    """,
                    sense_rowids,
                ):
                    sense_ex_by_id.setdefault(int(row["sense_rowid"]), []).append(
                        str(row["example"])
                    )

                # Batch 5: SemCor / corpus frequency counts when populated in the lexicon.
                counts_by_sense: dict[int, int] = {}
                for row in conn.execute(
                    f"""
                    SELECT sense_rowid, SUM(count) AS total_count
                    FROM counts
                    WHERE sense_rowid IN ({sense_ph})
                    GROUP BY sense_rowid
                    """,
                    sense_rowids,
                ):
                    counts_by_sense[int(row["sense_rowid"])] = int(row["total_count"] or 0)
        except sqlite3.Error:
            return None

        senses: list[Sense] = []
        all_examples: list[Example] = []
        seen_sense_keys: set[tuple[str, str]] = set()
        rank_by_entry: dict[str, int] = {}

        for row in ordered_rows:
            raw_def = str(row["definition"] or "").strip()
            if not raw_def:
                continue

            entry_id = str(row["entry_id"])
            synset_id = str(row["synset_id"])
            synset_rowid = int(row["synset_rowid"])
            sense_rowid = int(row["sense_rowid"])
            norm_pos = normalize_pos(str(row["synset_pos"]))
            sense_key = (norm_pos, synset_id)
            if sense_key in seen_sense_keys:
                continue
            seen_sense_keys.add(sense_key)

            rank_by_entry[entry_id] = rank_by_entry.get(entry_id, 0) + 1
            freq_rank = int(row["entry_rank"] or 0) or rank_by_entry[entry_id]

            sense_examples: list[Example] = []
            seen_ex_text: set[str] = set()
            for raw_ex in sense_ex_by_id.get(sense_rowid, []) + synset_ex_by_id.get(
                synset_rowid, []
            ):
                text = " ".join(raw_ex.strip().split())
                if not text or text.lower() in seen_ex_text:
                    continue
                seen_ex_text.add(text.lower())
                ex = Example(
                    text=text,
                    source=OEWN_SOURCE_NAME,
                    license_name=OEWN_LICENSE_NAME,
                    author=None,
                    pos=norm_pos,
                    sense_id=synset_id,
                )
                sense_examples.append(ex)
                all_examples.append(ex)

            synonyms = _dedupe_preserve(
                lemmas_by_synset.get(synset_rowid, []),
                exclude=query_lemmas,
                limit=10,
            )
            lexfile = str(row["lexfile"]) if row["lexfile"] else None
            senses.append(
                Sense(
                    sense_id=synset_id,
                    pos=norm_pos,
                    original_definition=raw_def,
                    source=OEWN_SOURCE_NAME,
                    license_name=OEWN_LICENSE_NAME,
                    lexfile=lexfile,
                    tags=[lexfile] if lexfile else [],
                    examples=sense_examples,
                    relations=SenseRelations(synonyms=synonyms),
                    frequency_rank=freq_rank,
                    corpus_count=counts_by_sense.get(sense_rowid, 0),
                )
            )

        return senses, all_examples

    def _orm_fetch_senses(
        self,
        matched_words: list[Any],
        query_lemmas: set[str],
        *,
        include_full_relations: bool,
    ) -> tuple[list[Sense], list[Example]]:
        senses: list[Sense] = []
        all_examples: list[Example] = []
        seen_sense_keys: set[tuple[str, str]] = set()

        for w_obj in matched_words:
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

                synonyms = _dedupe_preserve(
                    list(synset.lemmas()),
                    exclude=query_lemmas,
                    limit=10,
                )

                antonyms: list[str] = []
                hypernyms: list[str] = []
                hyponyms: list[str] = []
                similar: list[str] = []
                derivations: list[str] = []

                if include_full_relations:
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

                corpus_count = 0
                raw_counts = wn_sense.counts()
                if raw_counts:
                    corpus_count = sum(
                        int(c.value if hasattr(c, "value") else c) for c in raw_counts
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
                        corpus_count=corpus_count,
                    )
                )

        return senses, all_examples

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
