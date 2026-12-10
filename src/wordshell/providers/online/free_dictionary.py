"""Online provider for the public Free Dictionary API (Wiktionary-sourced).

Endpoint: https://api.dictionaryapi.dev/api/v2/entries/en/{word}
Provides: Verbatim definitions per POS, IPA phonetics, usage examples, and
explicit synonyms/antonyms (never fabricated or mixed with broader relations).
"""

from __future__ import annotations

import urllib.parse
from typing import Any

from wordshell.config import ONLINE_REQUEST_TIMEOUT_SECONDS
from wordshell.core.attribution import free_dictionary_attribution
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
from wordshell.providers.online import JsonFetcher, OnlineRequestError, default_fetch_json

FREE_DICT_BASE_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/"
FREE_DICT_SOURCE_NAME = "Free Dictionary API / Wiktionary"


class FreeDictionaryOnlineProvider:
    """Online `DictionaryProvider` querying api.dictionaryapi.dev."""

    def __init__(
        self,
        *,
        timeout: float = ONLINE_REQUEST_TIMEOUT_SECONDS,
        fetcher: JsonFetcher = default_fetch_json,
    ) -> None:
        self.timeout = timeout
        self._fetcher = fetcher

    @property
    def name(self) -> str:
        return "online_free_dictionary"

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return free_dictionary_attribution()

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        cleaned = " ".join(word.strip().split())
        norm = normalize_word(cleaned)
        if not norm:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        encoded = urllib.parse.quote(cleaned, safe="")
        url = f"{FREE_DICT_BASE_URL}{encoded}"
        try:
            payload = self._fetcher(url, self.timeout)
        except OnlineRequestError:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        if not isinstance(payload, list) or not payload:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        norm_pos = normalize_pos(pos) if pos else None
        senses: list[Sense] = []
        pronunciations: list[Pronunciation] = []
        all_examples: list[Example] = []

        seen_pron: set[str] = set()
        query_exclude = {norm}
        headword = cleaned
        license_name = "CC BY-SA 3.0"
        license_url = "https://creativecommons.org/licenses/by-sa/3.0/"
        source_url = "https://dictionaryapi.dev/"

        for entry_idx, entry_obj in enumerate(payload, start=1):
            if not isinstance(entry_obj, dict):
                continue

            entry_word = str(entry_obj.get("word") or "").strip()
            if entry_word and entry_idx == 1:
                headword = entry_word
                query_exclude.add(normalize_word(entry_word))

            lic = entry_obj.get("license")
            if isinstance(lic, dict):
                if lic.get("name"):
                    license_name = str(lic["name"]).strip()
                if lic.get("url"):
                    license_url = str(lic["url"]).strip()

            src_urls = entry_obj.get("sourceUrls")
            if isinstance(src_urls, list) and src_urls:
                first_src = str(src_urls[0]).strip()
                if first_src:
                    source_url = first_src

            # Extract IPA pronunciations strictly from API payload (never invented).
            raw_phonetics: list[str] = []
            top_phonetic = str(entry_obj.get("phonetic") or "").strip()
            if top_phonetic:
                raw_phonetics.append(top_phonetic)
            for ph in entry_obj.get("phonetics") or []:
                if isinstance(ph, dict):
                    txt = str(ph.get("text") or "").strip()
                    if txt:
                        raw_phonetics.append(txt)

            for ipa_raw in raw_phonetics:
                ipa_key = ipa_raw.strip("/[]")
                if not ipa_key or ipa_key in seen_pron:
                    continue
                seen_pron.add(ipa_key)
                fmt = format_ipa_pronunciation(ipa_raw)
                pronunciations.append(
                    Pronunciation(
                        ipa=ipa_raw,
                        variety=None,
                        notation="IPA",
                        source=FREE_DICT_SOURCE_NAME,
                        respelling=fmt.respelling,
                        syllables=fmt.syllables,
                        syllable_count=fmt.syllable_count,
                    )
                )

            # Extract senses, examples, and genuine synonyms/antonyms per meaning.
            for m_idx, meaning in enumerate(entry_obj.get("meanings") or [], start=1):
                if not isinstance(meaning, dict):
                    continue
                m_pos = normalize_pos(str(meaning.get("partOfSpeech") or "other"))
                if norm_pos and m_pos != norm_pos:
                    continue

                meaning_syns = _clean_terms(meaning.get("synonyms"), exclude=query_exclude)
                meaning_ants = _clean_terms(meaning.get("antonyms"), exclude=query_exclude)

                defs = meaning.get("definitions") or []
                for d_idx, def_obj in enumerate(defs, start=1):
                    if not isinstance(def_obj, dict):
                        continue
                    orig_def = str(def_obj.get("definition") or "").strip()
                    if not orig_def:
                        continue

                    sense_id = f"freedict-{entry_idx}-{m_idx}-{d_idx}"
                    sense_syns = _clean_terms(def_obj.get("synonyms"), exclude=query_exclude)
                    # Only fall back to POS-level synonyms when there is a single sense
                    # under this part of speech, avoiding cross-sense contamination
                    # (e.g., slang sense synonyms leaking onto the primary sense).
                    if not sense_syns and len(defs) == 1:
                        sense_syns = list(meaning_syns)
                    sense_ants = _clean_terms(def_obj.get("antonyms"), exclude=query_exclude)
                    if not sense_ants and len(defs) == 1:
                        sense_ants = list(meaning_ants)

                    sense_examples: list[Example] = []
                    ex_text = str(def_obj.get("example") or "").strip()
                    if ex_text:
                        ex = Example(
                            text=" ".join(ex_text.split()),
                            source=FREE_DICT_SOURCE_NAME,
                            license_name=license_name,
                            author=None,
                            pos=m_pos,
                            sense_id=sense_id,
                        )
                        sense_examples.append(ex)
                        all_examples.append(ex)

                    senses.append(
                        Sense(
                            sense_id=sense_id,
                            pos=m_pos,
                            original_definition=orig_def,
                            source=FREE_DICT_SOURCE_NAME,
                            license_name=license_name,
                            examples=sense_examples,
                            relations=SenseRelations(
                                synonyms=sense_syns[:10],
                                antonyms=sense_ants[:8],
                            ),
                            frequency_rank=d_idx,
                        )
                    )

        attr = free_dictionary_attribution(
            license_name=license_name,
            license_url=license_url,
            source_url=source_url,
        )
        return ProviderResult(
            headword=headword,
            lemma=normalize_word(headword),
            senses=senses,
            pronunciations=pronunciations,
            examples=all_examples,
            attribution=attr,
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        return []


def _clean_terms(raw_list: Any, *, exclude: set[str], limit: int = 10) -> list[str]:
    if not isinstance(raw_list, list):
        return []
    seen = set(exclude)
    out: list[str] = []
    for item in raw_list:
        val = str(item).strip()
        key = val.lower()
        if not val or key in seen:
            continue
        seen.add(key)
        out.append(val)
        if len(out) >= limit:
            break
    return out
