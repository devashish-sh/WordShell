"""Central hybrid lookup orchestrator supporting auto, online, and offline modes."""

from __future__ import annotations

import inspect
import queue
import re
import threading
import time
from dataclasses import dataclass
from typing import Literal

from wordshell.config import ONLINE_DEADLINE_SECONDS, SNAPSHOT_CACHE_TTL_SECONDS
from wordshell.core.attribution import deduplicate_attributions
from wordshell.core.examples import ContextualExampleRanker
from wordshell.core.grammar import build_grammar_info
from wordshell.core.pronunciation import format_ipa_pronunciation
from wordshell.core.safety import filter_senses_for_kid_mode, is_unsafe_text
from wordshell.core.simplifier import (
    DeterministicSimplifier,
    SimplificationProvider,
    generate_meaning_label,
    is_genuinely_simplified,
    rank_senses,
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
from wordshell.providers.base import DictionaryProvider, ExampleProvider, ProviderResult
from wordshell.storage.online_cache import OnlineCacheDatabase
from wordshell.storage.user_db import UserDatabase

SearchMode = Literal["auto", "online", "offline"]
_DEF_PUNCT_RE = re.compile(r"[^a-z0-9\s]+")
_LEADING_ARTICLE_RE = re.compile(r"^(?:a|an|the)\s+")


@dataclass(frozen=True)
class LocalCompleteness:
    """Evaluates whether local dictionary + example results already satisfy Auto mode."""

    has_definitions: bool
    has_pronunciation: bool
    has_example: bool
    has_synonyms: bool
    covered_by_local_wiktionary: bool = False

    @property
    def needs_online_dictionary(self) -> bool:
        if not self.has_definitions or not self.has_pronunciation:
            return True
        return not self.has_synonyms and not self.covered_by_local_wiktionary

    @property
    def needs_online_examples(self) -> bool:
        return not self.has_example

    @property
    def is_complete(self) -> bool:
        return not self.needs_online_dictionary and not self.needs_online_examples


def evaluate_local_completeness(
    local_results: list[ProviderResult],
    local_examples: list[Example] | None = None,
) -> LocalCompleteness:
    """Assess local lexical coverage across definitions, IPA, examples, and synonyms."""
    has_definitions = False
    has_pronunciation = False
    has_example = bool(local_examples)
    has_synonyms = False
    covered_by_local_wiktionary = False

    for res in local_results:
        if res.senses:
            has_definitions = True
            if res.attribution and "wiktionary" in res.attribution.source_name.lower():
                covered_by_local_wiktionary = True
        if any(p.ipa.strip() for p in res.pronunciations):
            has_pronunciation = True
        if res.examples:
            has_example = True
        for sense in res.senses:
            if sense.examples:
                has_example = True
            if sense.relations.synonyms:
                has_synonyms = True

    return LocalCompleteness(
        has_definitions=has_definitions,
        has_pronunciation=has_pronunciation,
        has_example=has_example,
        has_synonyms=has_synonyms,
        covered_by_local_wiktionary=covered_by_local_wiktionary,
    )


def _call_provider_lookup(
    provider: DictionaryProvider,
    word: str,
    *,
    pos: str | None,
    detailed: bool,
) -> ProviderResult:
    """Call `provider.lookup`, passing `include_full_relations` when supported."""
    if detailed:
        try:
            sig = inspect.signature(provider.lookup)
            if "include_full_relations" in sig.parameters:
                return provider.lookup(word, pos=pos, include_full_relations=True)  # type: ignore[call-arg]
        except (TypeError, ValueError):
            pass
    return provider.lookup(word, pos=pos)


def _definition_dedup_key(pos: str, definition: str) -> tuple[str, str]:
    cleaned = _DEF_PUNCT_RE.sub(" ", definition.lower())
    normalized = " ".join(cleaned.split())
    normalized = _LEADING_ARTICLE_RE.sub("", normalized)
    return (normalize_pos(pos), normalized)


def _merge_unique_str(target: list[str], additions: list[str], *, limit: int = 12) -> None:
    seen = {item.lower() for item in target}
    for item in additions:
        clean = item.strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        target.append(clean)
        if len(target) >= limit:
            break


class LookupOrchestrator:
    """Coordinates local + online providers, TTL caching, ranking, and history.

    Modes:
    - `auto` (default): Searches local databases first, enriches with online
      providers (via persistent TTL cache or live fetch), deduplicates, and
      continues seamlessly offline if network requests fail.
    - `online`: Prioritizes online providers (using fresh cache unless
      `use_cache=False`) and falls back to local databases when needed.
    - `offline`: Never performs network requests; uses local databases and any
      previously cached online entries.
    """

    def __init__(
        self,
        *,
        dictionary_providers: list[DictionaryProvider],
        user_db: UserDatabase,
        example_providers: list[ExampleProvider] | None = None,
        online_dictionary_providers: list[DictionaryProvider] | None = None,
        online_example_providers: list[ExampleProvider] | None = None,
        online_cache: OnlineCacheDatabase | None = None,
        simplifier: SimplificationProvider | None = None,
        example_ranker: ContextualExampleRanker | None = None,
        online_deadline_seconds: float = ONLINE_DEADLINE_SECONDS,
        snapshot_cache_ttl_seconds: int = SNAPSHOT_CACHE_TTL_SECONDS,
    ) -> None:
        self.dictionary_providers = dictionary_providers
        self.example_providers = example_providers or []
        self.online_dictionary_providers = online_dictionary_providers or []
        self.online_example_providers = online_example_providers or []
        self.online_cache = online_cache
        self.user_db = user_db
        self.simplifier = simplifier or DeterministicSimplifier()
        self.example_ranker = example_ranker or ContextualExampleRanker()
        self.online_deadline_seconds = max(0.05, float(online_deadline_seconds))
        self.snapshot_cache_ttl_seconds = max(1, int(snapshot_cache_ttl_seconds))

    def _effective_snapshot_ttl(self, mode: SearchMode) -> int | None:
        """Compute snapshot TTL; offline snapshots persist until datasets change."""
        if mode == "offline":
            return None
        ttl = self.snapshot_cache_ttl_seconds
        if self.online_cache is not None:
            ttl = min(ttl, self.online_cache.default_ttl_seconds)
        return ttl

    def has_any_provider(self, mode: SearchMode = "auto") -> bool:
        local_ok = any(p.is_available() for p in self.dictionary_providers)
        if mode == "offline":
            return local_ok or self.online_cache is not None
        online_ok = any(p.is_available() for p in self.online_dictionary_providers)
        return local_ok or online_ok

    def lookup(
        self,
        word: str,
        *,
        pos: str | None = None,
        mode: SearchMode = "auto",
        record_history: bool = True,
        use_cache: bool = True,
        now_epoch: float | None = None,
        detailed: bool = False,
        kid_mode: bool = False,
    ) -> WordEntry:
        cleaned = " ".join(word.strip().split())
        norm_query = normalize_word(cleaned)
        norm_pos = normalize_pos(pos) if pos else None
        fingerprint = self.user_db.dataset_fingerprint()

        # Serve composed lookup snapshots from `user_data.db` with mode/option keys,
        # dataset fingerprinting, and configurable TTL handling.
        cache_key = f"v4|{mode}|{int(detailed)}|{int(kid_mode)}|{norm_query}|{norm_pos or '*'}"
        if use_cache:
            cached = self.user_db.get_cached_entry(
                cache_key,
                fingerprint,
                allow_expired=(mode == "offline"),
                now_epoch=now_epoch,
            )
            if cached is not None:
                self._attach_favorite_state(cached)
                if record_history and cached.found:
                    self._log_history(cached)
                return cached

        # Gather results from local and online layers according to `mode`.
        local_results: list[ProviderResult] = []
        online_results: list[ProviderResult] = []
        prefetched_local_ex: tuple[list[Example], list[Attribution]] | None = None
        shared_deadline: float | None = None

        if mode == "offline":
            local_results = self._query_local_dictionary_providers(
                cleaned, norm_pos, detailed=detailed
            )
            online_results = self._query_cached_online_dictionary_only(
                cleaned, norm_pos, now_epoch=now_epoch
            )
            ordered_results = local_results + online_results
        elif mode == "online":
            shared_deadline = time.monotonic() + self.online_deadline_seconds
            online_results = self._query_online_dictionary_providers(
                cleaned,
                norm_pos,
                use_cache=use_cache,
                now_epoch=now_epoch,
                deadline_monotonic=shared_deadline,
            )
            local_results = self._query_local_dictionary_providers(
                cleaned, norm_pos, detailed=detailed
            )
            ordered_results = online_results + local_results
        else:  # "auto" (true offline-first: skip online providers when local is complete)
            local_results = self._query_local_dictionary_providers(
                cleaned, norm_pos, detailed=detailed
            )
            local_headword = cleaned
            local_lemma = norm_query
            for res in local_results:
                if res.senses:
                    if local_headword == cleaned and res.headword:
                        local_headword = res.headword
                    if local_lemma == norm_query and res.lemma:
                        local_lemma = res.lemma
                    break

            if local_results:
                prefetched_local_ex = self._query_local_example_providers(
                    local_headword, local_lemma, norm_pos
                )

            completeness = evaluate_local_completeness(
                local_results,
                prefetched_local_ex[0] if prefetched_local_ex else None,
            )
            need_online_dict = completeness.needs_online_dictionary or (
                completeness.needs_online_examples and not self.online_example_providers
            )
            if need_online_dict and self.online_dictionary_providers:
                shared_deadline = time.monotonic() + self.online_deadline_seconds
                online_results = self._query_online_dictionary_providers(
                    cleaned,
                    norm_pos,
                    use_cache=use_cache,
                    now_epoch=now_epoch,
                    deadline_monotonic=shared_deadline,
                )
            ordered_results = local_results + online_results

        senses: list[Sense] = []
        pronunciations: list[Pronunciation] = []
        candidate_examples: list[Example] = []
        word_forms: list[str] = []
        attributions: list[Attribution] = []
        grammar_notes: list[tuple[str, str, list[str]]] = []
        kaikki_forms_by_pos: dict[str, list[str]] = {}
        oewn_forms_by_pos: dict[str, list[str]] = {}
        preferred_primary_pos: str | None = None
        oewn_lemma = ""

        seen_sense_ids: set[tuple[str, str]] = set()
        seen_def_keys: dict[tuple[str, str], Sense] = {}
        seen_pron: set[tuple[str, str | None]] = set()
        seen_forms: set[str] = set()
        headword = cleaned
        lemma = norm_query

        for result in ordered_results:
            if result.grammar_notes:
                grammar_notes.extend(result.grammar_notes)
            if preferred_primary_pos is None and result.primary_pos_in_source:
                preferred_primary_pos = result.primary_pos_in_source

            source_name = result.attribution.source_name if result.attribution else ""
            if "wordnet" in source_name.lower():
                if not oewn_lemma and result.lemma:
                    oewn_lemma = result.lemma
                for fpos, flist in result.forms_by_pos.items():
                    _merge_unique_str(oewn_forms_by_pos.setdefault(fpos, []), flist, limit=20)
            elif "wiktionary" in source_name.lower() or "kaikki" in source_name.lower():
                for fpos, flist in result.forms_by_pos.items():
                    _merge_unique_str(kaikki_forms_by_pos.setdefault(fpos, []), flist, limit=20)

            if not result.senses and not result.pronunciations:
                continue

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

            contributed = False
            for sense in result.senses:
                id_key = (sense.source, sense.sense_id)
                if id_key in seen_sense_ids:
                    continue
                seen_sense_ids.add(id_key)

                def_key = _definition_dedup_key(sense.pos, sense.original_definition)
                existing_sense = seen_def_keys.get(def_key)
                if existing_sense is not None:
                    # Deduplicate identical definitions while preserving genuine synonyms/examples
                    # that belong to that exact same meaning.
                    _merge_unique_str(
                        existing_sense.relations.synonyms,
                        sense.relations.synonyms,
                        limit=10,
                    )
                    _merge_unique_str(
                        existing_sense.relations.antonyms,
                        sense.relations.antonyms,
                        limit=8,
                    )
                    if sense.examples:
                        existing_sense.examples.extend(sense.examples)
                        contributed = True
                    continue

                seen_def_keys[def_key] = sense
                senses.append(sense)
                contributed = True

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
                    contributed = True

            if result.examples:
                candidate_examples.extend(result.examples)
            if contributed and result.attribution is not None:
                attributions.append(result.attribution)

        # Gather dedicated example providers (local Tatoeba + online Tatoeba API).
        external_examples: list[Example] = []
        if senses:
            if prefetched_local_ex is not None:
                local_ex, local_ex_attrs = prefetched_local_ex
            else:
                local_ex, local_ex_attrs = self._query_local_example_providers(
                    headword, lemma, norm_pos
                )
            if mode == "offline":
                cached_ex, cached_ex_attrs = self._query_cached_online_examples_only(
                    headword, now_epoch=now_epoch
                )
                external_examples.extend(local_ex)
                external_examples.extend(cached_ex)
                attributions.extend(local_ex_attrs)
                attributions.extend(cached_ex_attrs)
            elif mode == "online":
                online_ex, online_ex_attrs = self._query_online_example_providers(
                    headword,
                    lemma,
                    norm_pos,
                    use_cache=use_cache,
                    now_epoch=now_epoch,
                    deadline_monotonic=shared_deadline,
                )
                external_examples.extend(online_ex)
                external_examples.extend(local_ex)
                attributions.extend(online_ex_attrs)
                attributions.extend(local_ex_attrs)
            else:  # auto: use local examples first; only query online examples if none locally
                external_examples.extend(local_ex)
                attributions.extend(local_ex_attrs)
                has_local_sense_examples = any(
                    s.examples for res in local_results for s in res.senses
                )
                if not local_ex and not has_local_sense_examples:
                    if shared_deadline is None:
                        shared_deadline = time.monotonic() + self.online_deadline_seconds
                    online_ex, online_ex_attrs = self._query_online_example_providers(
                        headword,
                        lemma,
                        norm_pos,
                        use_cache=use_cache,
                        now_epoch=now_epoch,
                        deadline_monotonic=shared_deadline,
                    )
                    external_examples.extend(online_ex)
                    attributions.extend(online_ex_attrs)

            if external_examples:
                tagged_external = self._attach_external_examples_by_context(
                    external_examples, senses, headword, lemma
                )
                candidate_examples.extend(tagged_external)
            else:
                candidate_examples.extend(external_examples)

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

        # Apply Kid Mode filtering before ranking/enrichment without mutating source DBs.
        if kid_mode:
            senses = filter_senses_for_kid_mode(senses)
            for sense in senses:
                sense.relations.synonyms = [
                    syn for syn in sense.relations.synonyms if not is_unsafe_text(syn)
                ]

        # Order senses by weighted everyday relevance (keeping every distinct sense intact).
        senses = rank_senses(
            headword,
            senses,
            preferred_primary_pos=preferred_primary_pos,
        )

        # Enrich each distinct sense independently (never cross-contaminate meanings).
        for sense in senses:
            if not sense.meaning_label:
                sense.meaning_label = generate_meaning_label(sense)
            if not sense.simple_explanation:
                sense.simple_explanation = simplify_sense_definition(sense)
                sense.is_simplified = is_genuinely_simplified(
                    sense.simple_explanation,
                    sense.original_definition,
                    pos=sense.pos,
                )
            ctx_ex, more_ex = self.example_ranker.rank_sense_examples(
                word=headword,
                lemma=lemma,
                sense=sense,
                word_forms=word_forms,
                max_more=3,
                kid_mode=kid_mode,
            )
            sense.contextual_example = ctx_ex
            sense.more_examples = more_ex

        if isinstance(self.simplifier, DeterministicSimplifier):
            simple_explanation = self.simplifier.simplify(
                headword,
                senses,
                preferred_primary_pos=preferred_primary_pos,
            )
        else:
            simple_explanation = self.simplifier.simplify(headword, senses)

        primary_pos = simple_explanation.pos if simple_explanation else senses[0].pos

        # Build grammar & inflection metadata (with optional fast base-lemma form lookup).
        grammar_info = build_grammar_info(
            query=cleaned,
            headword=headword,
            oewn_lemma=oewn_lemma or lemma,
            primary_pos=primary_pos,
            senses=senses,
            grammar_notes=grammar_notes,
            kaikki_forms_by_pos=kaikki_forms_by_pos,
            oewn_forms_by_pos=oewn_forms_by_pos,
        )
        if grammar_info and grammar_info.base_lemma:
            base_forms_by_pos: dict[str, list[str]] = {}
            for provider in self.dictionary_providers:
                if provider.is_available() and hasattr(provider, "lookup_forms_by_pos"):
                    try:
                        fetched_forms = provider.lookup_forms_by_pos(grammar_info.base_lemma)  # type: ignore[attr-defined]
                        for fpos, flist in fetched_forms.items():
                            _merge_unique_str(
                                base_forms_by_pos.setdefault(fpos, []), flist, limit=20
                            )
                    except Exception:
                        pass
            if base_forms_by_pos:
                grammar_info = build_grammar_info(
                    query=cleaned,
                    headword=headword,
                    oewn_lemma=oewn_lemma or lemma,
                    primary_pos=primary_pos,
                    senses=senses,
                    grammar_notes=grammar_notes,
                    kaikki_forms_by_pos=kaikki_forms_by_pos,
                    oewn_forms_by_pos=oewn_forms_by_pos,
                    base_kaikki_forms_by_pos=base_forms_by_pos,
                )

        spotlight, additional_examples = self.example_ranker.rank(
            word=headword,
            lemma=lemma,
            candidates=candidate_examples,
            senses=senses,
            primary_pos=primary_pos,
            primary_sense_id=simple_explanation.sense_id
            if simple_explanation
            else senses[0].sense_id,
            max_additional=5,
            kid_mode=kid_mode,
        )

        entry = WordEntry(
            query=cleaned,
            headword=headword,
            lemma=lemma,
            senses=senses,
            pronunciations=pronunciations,
            grammar=grammar_info,
            simple_explanation=simple_explanation,
            spotlight_example=spotlight,
            examples=additional_examples,
            attributions=deduplicate_attributions(attributions),
        )

        self._attach_favorite_state(entry)
        if use_cache:
            self.user_db.set_cached_entry(
                cache_key,
                fingerprint,
                entry,
                ttl_seconds=self._effective_snapshot_ttl(mode),
                now_epoch=now_epoch,
            )
        if record_history:
            self._log_history(entry)
        return entry

    # ------------------------------------------------------------------
    # Provider query helpers (local & parallel online with wall-clock deadline)
    # ------------------------------------------------------------------
    def _query_local_dictionary_providers(
        self,
        word: str,
        norm_pos: str | None,
        *,
        detailed: bool = False,
    ) -> list[ProviderResult]:
        results: list[ProviderResult] = []
        for provider in self.dictionary_providers:
            if not provider.is_available():
                continue
            try:
                res = _call_provider_lookup(provider, word, pos=norm_pos, detailed=detailed)
            except Exception:
                continue
            if res.senses or res.pronunciations:
                results.append(res)
        return results

    def _query_online_dictionary_providers(
        self,
        word: str,
        norm_pos: str | None,
        *,
        use_cache: bool,
        now_epoch: float | None,
        deadline_monotonic: float | None = None,
    ) -> list[ProviderResult]:
        available = [p for p in self.online_dictionary_providers if p.is_available()]
        if not available:
            return []

        resolved: dict[int, ProviderResult] = {}
        pending: list[tuple[int, DictionaryProvider]] = []

        # 1. Check fresh persistent cache synchronously before spawning threads.
        for idx, provider in enumerate(available):
            if use_cache and self.online_cache is not None:
                cached = self.online_cache.get_provider_result(
                    provider.name,
                    word,
                    norm_pos,
                    allow_expired=False,
                    now_epoch=now_epoch,
                )
                if cached is not None:
                    if cached.result.senses or cached.result.pronunciations:
                        resolved[idx] = cached.result
                    continue
            pending.append((idx, provider))

        # 2. Query cache-miss providers concurrently with a shared wall-clock deadline.
        #    Use daemon threads so slow/hung network sockets never block CLI exit.
        live_results: dict[int, ProviderResult | None] = {}
        if pending:
            deadline = (
                deadline_monotonic
                if deadline_monotonic is not None
                else time.monotonic() + self.online_deadline_seconds
            )
            result_queue: queue.Queue[tuple[int, ProviderResult | None]] = queue.Queue()

            def _worker(p_idx: int, prov: DictionaryProvider) -> None:
                try:
                    candidate = prov.lookup(word, pos=norm_pos)
                    if candidate.senses or candidate.pronunciations:
                        result_queue.put((p_idx, candidate))
                    else:
                        result_queue.put((p_idx, None))
                except Exception:
                    result_queue.put((p_idx, None))

            for p_idx, prov in pending:
                thread = threading.Thread(
                    target=_worker,
                    args=(p_idx, prov),
                    name=f"wordshell-online-{prov.name}",
                    daemon=True,
                )
                thread.start()

            completed = 0
            total = len(pending)
            while completed < total:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    p_idx, payload = result_queue.get(timeout=remaining)
                    live_results[p_idx] = payload
                    completed += 1
                except queue.Empty:
                    break

        # 3. Persist completed results on the main thread; fall back to stale cache on failure.
        for idx, provider in pending:
            live = live_results.get(idx)
            if live is not None:
                if self.online_cache is not None:
                    self.online_cache.set_provider_result(
                        provider.name,
                        word,
                        live,
                        pos=norm_pos,
                        now_epoch=now_epoch,
                    )
                resolved[idx] = live
                continue

            if self.online_cache is not None:
                stale = self.online_cache.get_provider_result(
                    provider.name,
                    word,
                    norm_pos,
                    allow_expired=True,
                    now_epoch=now_epoch,
                )
                if stale is not None and (stale.result.senses or stale.result.pronunciations):
                    resolved[idx] = stale.result

        return [resolved[idx] for idx in sorted(resolved)]

    def _query_cached_online_dictionary_only(
        self,
        word: str,
        norm_pos: str | None,
        *,
        now_epoch: float | None,
    ) -> list[ProviderResult]:
        if self.online_cache is None:
            return []
        results: list[ProviderResult] = []
        for provider in self.online_dictionary_providers:
            cached = self.online_cache.get_provider_result(
                provider.name,
                word,
                norm_pos,
                allow_expired=True,
                now_epoch=now_epoch,
            )
            if cached is not None and (cached.result.senses or cached.result.pronunciations):
                results.append(cached.result)
        return results

    def _query_local_example_providers(
        self,
        headword: str,
        lemma: str,
        norm_pos: str | None,
    ) -> tuple[list[Example], list[Attribution]]:
        examples: list[Example] = []
        attrs: list[Attribution] = []
        for ex_provider in self.example_providers:
            if not ex_provider.is_available():
                continue
            try:
                fetched = ex_provider.fetch_examples(
                    headword,
                    lemma=lemma,
                    pos=norm_pos,
                    limit=30,
                )
            except Exception:
                continue
            if fetched:
                examples.extend(fetched)
                attrs.append(ex_provider.attribution())
        return examples, attrs

    def _query_online_example_providers(
        self,
        headword: str,
        lemma: str,
        norm_pos: str | None,
        *,
        use_cache: bool,
        now_epoch: float | None,
        deadline_monotonic: float | None = None,
    ) -> tuple[list[Example], list[Attribution]]:
        available = [p for p in self.online_example_providers if p.is_available()]
        if not available:
            return [], []

        resolved: dict[int, tuple[list[Example], Attribution | None]] = {}
        pending: list[tuple[int, ExampleProvider]] = []

        for idx, ex_provider in enumerate(available):
            if use_cache and self.online_cache is not None:
                cached = self.online_cache.get_examples(
                    ex_provider.name,
                    headword,
                    allow_expired=False,
                    now_epoch=now_epoch,
                )
                if cached is not None:
                    if cached.examples:
                        resolved[idx] = (cached.examples, cached.attribution)
                    continue
            pending.append((idx, ex_provider))

        live_map: dict[int, list[Example]] = {}
        if pending:
            deadline = (
                deadline_monotonic
                if deadline_monotonic is not None
                else time.monotonic() + self.online_deadline_seconds
            )
            remaining_before_start = deadline - time.monotonic()
            if remaining_before_start > 0:
                result_queue: queue.Queue[tuple[int, list[Example]]] = queue.Queue()

                def _ex_worker(p_idx: int, prov: ExampleProvider) -> None:
                    try:
                        fetched = prov.fetch_examples(
                            headword,
                            lemma=lemma,
                            pos=norm_pos,
                            limit=15,
                        )
                        result_queue.put((p_idx, fetched))
                    except Exception:
                        result_queue.put((p_idx, []))

                for p_idx, prov in pending:
                    thread = threading.Thread(
                        target=_ex_worker,
                        args=(p_idx, prov),
                        name=f"wordshell-online-ex-{prov.name}",
                        daemon=True,
                    )
                    thread.start()

                completed = 0
                total = len(pending)
                while completed < total:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        p_idx, fetched = result_queue.get(timeout=remaining)
                        live_map[p_idx] = fetched
                        completed += 1
                    except queue.Empty:
                        break

        for idx, ex_provider in pending:
            live_examples = live_map.get(idx, [])
            if live_examples:
                attr = ex_provider.attribution()
                if self.online_cache is not None:
                    self.online_cache.set_examples(
                        ex_provider.name,
                        headword,
                        live_examples,
                        attribution=attr,
                        now_epoch=now_epoch,
                    )
                resolved[idx] = (live_examples, attr)
                continue

            if self.online_cache is not None:
                stale = self.online_cache.get_examples(
                    ex_provider.name,
                    headword,
                    allow_expired=True,
                    now_epoch=now_epoch,
                )
                if stale is not None and stale.examples:
                    resolved[idx] = (stale.examples, stale.attribution)

        examples: list[Example] = []
        attrs: list[Attribution] = []
        for idx in sorted(resolved):
            ex_list, attr = resolved[idx]
            examples.extend(ex_list)
            if attr is not None:
                attrs.append(attr)
        return examples, attrs

    def _query_cached_online_examples_only(
        self,
        headword: str,
        *,
        now_epoch: float | None,
    ) -> tuple[list[Example], list[Attribution]]:
        if self.online_cache is None:
            return [], []
        examples: list[Example] = []
        attrs: list[Attribution] = []
        for ex_provider in self.online_example_providers:
            cached = self.online_cache.get_examples(
                ex_provider.name,
                headword,
                allow_expired=True,
                now_epoch=now_epoch,
            )
            if cached is not None and cached.examples:
                examples.extend(cached.examples)
                if cached.attribution is not None:
                    attrs.append(cached.attribution)
        return examples, attrs

    def _attach_external_examples_by_context(
        self,
        external_examples: list[Example],
        senses: list[Sense],
        headword: str,
        lemma: str,
    ) -> list[Example]:
        """Route external examples strictly to senses with confident lexical/POS match.

        Preferences:
        1. Explicit `sense_id` match.
        2. Exact non-generic content-token match (no 5-char stem-prefix guessing),
           respecting POS cues and rejecting low-confidence / ambiguous matches.
        """
        from wordshell.core.examples import _content_tokens

        attached: list[Example] = []

        exclude = {headword.lower(), lemma.lower()}
        word_escaped = re.escape(headword.strip())
        infinitive_verb_re = re.compile(rf"\bto\s+{word_escaped}\b", re.IGNORECASE)
        article_noun_re = re.compile(
            rf"\b(?:a|an|the|my|your|his|her|our|their|this|that)\s+{word_escaped}\b(?!\s+[a-z])",
            re.IGNORECASE,
        )
        available_pos = {s.pos for s in senses}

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
                    attached.append(ex)
                continue

            if len(senses) == 1:
                only_sense = senses[0]
                if not ex.pos or only_sense.pos == ex.pos:
                    tagged_ex = Example(
                        text=ex.text,
                        source=ex.source,
                        license_name=ex.license_name,
                        author=ex.author,
                        pos=only_sense.pos,
                        sense_id=only_sense.sense_id,
                        score=ex.score,
                    )
                    only_sense.examples.append(tagged_ex)
                    attached.append(tagged_ex)
                continue

            # Simple high-precision syntactic POS cue to prevent verb usages like
            # "to watch TV" from matching noun senses ("nautical watch").
            inferred_pos: str | None = ex.pos
            if inferred_pos is None and "verb" in available_pos and "noun" in available_pos:
                if infinitive_verb_re.search(ex.text):
                    inferred_pos = "verb"
                elif article_noun_re.search(ex.text):
                    inferred_pos = "noun"

            ex_tokens = _content_tokens(ex.text) - exclude
            if not ex_tokens:
                continue

            scored_matches: list[tuple[int, int, Sense]] = []
            for sense, ctx in sense_contexts:
                if inferred_pos and sense.pos != inferred_pos:
                    continue
                shared = ex_tokens & ctx
                if not shared:
                    continue
                distinctive = sum(1 for tok in shared if len(tok) >= 5)
                scored_matches.append((len(shared), distinctive, sense))

            if not scored_matches:
                continue

            scored_matches.sort(key=lambda item: (-item[0], -item[1]))
            best_overlap, best_distinctive, best_sense = scored_matches[0]
            second_overlap = scored_matches[1][0] if len(scored_matches) > 1 else 0

            # Confident association required:
            # - 2+ distinctive content tokens, OR
            # - 1 distinctive (>=5-char) content token that unambiguously beats all other senses.
            confident = best_overlap >= 2 or (
                best_overlap == 1 and best_distinctive >= 1 and best_overlap > second_overlap
            )
            if confident:
                tagged_ex = Example(
                    text=ex.text,
                    source=ex.source,
                    license_name=ex.license_name,
                    author=ex.author,
                    pos=best_sense.pos,
                    sense_id=best_sense.sense_id,
                    score=ex.score,
                )
                best_sense.examples.append(tagged_ex)
                attached.append(tagged_ex)

        return attached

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
