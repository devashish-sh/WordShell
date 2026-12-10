"""Central lookup orchestrator composing offline providers, simplifier, ranker, and SQLite state."""

from __future__ import annotations

from wordshell.core.attribution import deduplicate_attributions
from wordshell.core.examples import ContextualExampleRanker
from wordshell.core.pronunciation import format_ipa_pronunciation
from wordshell.core.simplifier import (
    DeterministicSimplifier,
    SimplificationProvider,
    generate_meaning_label,
    simplify_sense_definition,
)
from wordshell.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    WordEntry,
    normalize_pos,
    normalize_word,
)
from wordshell.providers.base import DictionaryProvider, ExampleProvider
from wordshell.storage.user_db import UserDatabase


class LookupOrchestrator:
    """Coordinates offline providers, simplification, example ranking, caching, and history.

    Unrelated word senses across parts of speech and distinct sense IDs are
    strictly preserved (never collapsed or merged together).
    """

    def __init__(
        self,
        *,
        dictionary_providers: list[DictionaryProvider],
        user_db: UserDatabase,
        example_providers: list[ExampleProvider] | None = None,
        simplifier: SimplificationProvider | None = None,
        example_ranker: ContextualExampleRanker | None = None,
    ) -> None:
        self.dictionary_providers = dictionary_providers
        self.example_providers = example_providers or []
        self.user_db = user_db
        self.simplifier = simplifier or DeterministicSimplifier()
        self.example_ranker = example_ranker or ContextualExampleRanker()

    def lookup(
        self,
        word: str,
        *,
        pos: str | None = None,
        record_history: bool = True,
        use_cache: bool = True,
    ) -> WordEntry:
        cleaned = " ".join(word.strip().split())
        norm_query = normalize_word(cleaned)
        norm_pos = normalize_pos(pos) if pos else None
        cache_key = f"v2|{norm_query}|{norm_pos or '*'}"
        fingerprint = self.user_db.dataset_fingerprint()

        if use_cache:
            cached = self.user_db.get_cached_entry(cache_key, fingerprint)
            if cached is not None:
                self._attach_favorite_state(cached)
                if record_history and cached.found:
                    self._log_history(cached)
                return cached

        senses: list[Sense] = []
        pronunciations: list[Pronunciation] = []
        candidate_examples: list[Example] = []
        word_forms: list[str] = []
        attributions: list[Attribution] = []

        seen_sense_ids: set[tuple[str, str]] = set()
        seen_pron: set[tuple[str, str | None]] = set()
        seen_forms: set[str] = set()
        headword = cleaned
        lemma = norm_query

        for provider in self.dictionary_providers:
            if not provider.is_available():
                continue
            result = provider.lookup(cleaned, pos=norm_pos)
            if result.senses:
                if headword == cleaned and result.headword:
                    headword = result.headword
                if lemma == norm_query and result.lemma:
                    lemma = result.lemma

                for form in result.forms:
                    fkey = form.strip().lower()
                    if fkey and fkey not in seen_forms:
                        seen_forms.add(fkey)
                        word_forms.append(form.strip())

                for sense in result.senses:
                    key = (sense.source, sense.sense_id)
                    if key in seen_sense_ids:
                        continue
                    seen_sense_ids.add(key)
                    senses.append(sense)

                for pron in result.pronunciations:
                    norm_ipa = pron.ipa.strip().strip("/[]")
                    pkey = (norm_ipa, pron.variety)
                    if norm_ipa and pkey not in seen_pron:
                        seen_pron.add(pkey)
                        if not pron.respelling and pron.ipa:
                            fmt = format_ipa_pronunciation(pron.ipa)
                            pron = Pronunciation(
                                ipa=pron.ipa,
                                variety=pron.variety,
                                notation=pron.notation,
                                source=pron.source,
                                respelling=fmt.respelling,
                                syllables=fmt.syllables,
                                syllable_count=fmt.syllable_count,
                            )
                        pronunciations.append(pron)

                candidate_examples.extend(result.examples)
                if result.attribution is not None:
                    attributions.append(result.attribution)

        # Query dedicated example providers (e.g., Tatoeba) when available.
        external_examples: list[Example] = []
        if senses:
            for ex_provider in self.example_providers:
                if not ex_provider.is_available():
                    continue
                fetched = ex_provider.fetch_examples(
                    headword,
                    lemma=lemma,
                    pos=norm_pos,
                    limit=30,
                )
                if fetched:
                    candidate_examples.extend(fetched)
                    external_examples.extend(fetched)
                    attributions.append(ex_provider.attribution())

        if external_examples and senses:
            self._attach_external_examples_by_context(external_examples, senses, headword, lemma)

        if not senses:
            suggestions: list[str] = []
            seen_sugg: set[str] = set()
            for provider in self.dictionary_providers:
                if not provider.is_available():
                    continue
                for sugg in provider.suggest(cleaned, limit=5):
                    skey = normalize_word(sugg)
                    if skey not in seen_sugg:
                        seen_sugg.add(skey)
                        suggestions.append(sugg)
            entry = WordEntry(
                query=cleaned,
                headword=cleaned,
                lemma=norm_query,
                suggestions=suggestions[:5],
            )
            self._attach_favorite_state(entry)
            return entry

        # Enrich each distinct sense independently (never cross-contaminate meanings).
        for sense in senses:
            if not sense.meaning_label:
                sense.meaning_label = generate_meaning_label(sense)
            if not sense.simple_explanation:
                sense.simple_explanation = simplify_sense_definition(sense)
            ctx_ex, more_ex = self.example_ranker.rank_sense_examples(
                word=headword,
                lemma=lemma,
                sense=sense,
                word_forms=word_forms,
                max_more=3,
            )
            sense.contextual_example = ctx_ex
            sense.more_examples = more_ex

        # Generate deterministic (or optional AI with fallback) simple explanation
        # without altering any original definitions.
        simple_explanation = self.simplifier.simplify(headword, senses)

        # Rank realistic contextual spotlight sentence + diverse additional examples.
        spotlight, additional_examples = self.example_ranker.rank(
            word=headword,
            lemma=lemma,
            candidates=candidate_examples,
            senses=senses,
            primary_pos=simple_explanation.pos if simple_explanation else senses[0].pos,
            primary_sense_id=simple_explanation.sense_id
            if simple_explanation
            else senses[0].sense_id,
            max_additional=5,
        )

        entry = WordEntry(
            query=cleaned,
            headword=headword,
            lemma=lemma,
            senses=senses,
            pronunciations=pronunciations,
            simple_explanation=simple_explanation,
            spotlight_example=spotlight,
            examples=additional_examples,
            attributions=deduplicate_attributions(attributions),
        )

        self._attach_favorite_state(entry)
        if use_cache:
            self.user_db.set_cached_entry(cache_key, fingerprint, entry)
        if record_history:
            self._log_history(entry)
        return entry

    def _attach_external_examples_by_context(
        self,
        external_examples: list[Example],
        senses: list[Sense],
        headword: str,
        lemma: str,
    ) -> None:
        """Route external examples strictly to the sense whose gloss/synonyms they match."""
        from wordshell.core.examples import _content_tokens

        exclude = {headword.lower(), lemma.lower(), headword.lower()[:5], lemma.lower()[:5]}
        sense_contexts: list[tuple[Sense, set[str]]] = []
        for sense in senses:
            ctx = _content_tokens(sense.original_definition)
            for syn in sense.relations.synonyms:
                ctx |= _content_tokens(syn)
            for hyp in sense.relations.hypernyms:
                ctx |= _content_tokens(hyp)
            sense_contexts.append((sense, ctx - exclude))

        for ex in external_examples:
            if ex.sense_id:
                target = next((s for s in senses if s.sense_id == ex.sense_id), None)
                if target is not None:
                    target.examples.append(ex)
                continue
            ex_tokens = _content_tokens(ex.text) - exclude
            best_sense: Sense | None = None
            best_overlap = 0
            for sense, ctx in sense_contexts:
                if ex.pos and sense.pos != ex.pos:
                    continue
                overlap = len(ex_tokens & ctx)
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_sense = sense
            if best_sense is not None and best_overlap >= 1:
                best_sense.examples.append(
                    Example(
                        text=ex.text,
                        source=ex.source,
                        license_name=ex.license_name,
                        author=ex.author,
                        pos=best_sense.pos,
                        sense_id=best_sense.sense_id,
                        score=ex.score,
                    )
                )
            elif len(senses) == 1:
                only_sense = senses[0]
                only_sense.examples.append(
                    Example(
                        text=ex.text,
                        source=ex.source,
                        license_name=ex.license_name,
                        author=ex.author,
                        pos=only_sense.pos,
                        sense_id=only_sense.sense_id,
                        score=ex.score,
                    )
                )

    def _attach_favorite_state(self, entry: WordEntry) -> None:
        fav = self.user_db.get_favorite(entry.headword) or self.user_db.get_favorite(entry.query)
        if fav is not None:
            entry.is_favorite = True
            entry.favorite_note = fav.note
        else:
            entry.is_favorite = False
            entry.favorite_note = None

    def _log_history(self, entry: WordEntry) -> None:
        simple_text = (
            entry.simple_explanation.text
            if entry.simple_explanation
            else (entry.senses[0].original_definition if entry.senses else "")
        )
        self.user_db.record_lookup(
            word=entry.headword,
            simple_meaning=simple_text,
            pos=entry.primary_pos,
            ipa=entry.primary_ipa,
        )
