"""Online provider for Simple English Wiktionary via the Wikimedia REST API.

Endpoint: https://simple.wiktionary.org/api/rest_v1/page/definition/{word}
License: CC BY-SA 4.0 & GFDL (Wikimedia contributors)
Provides: Plain-English definitions written specifically for learners and younger readers.
"""

from __future__ import annotations

import urllib.parse

from wordshell.config import ONLINE_REQUEST_TIMEOUT_SECONDS
from wordshell.models import (
    Attribution,
    Example,
    Sense,
    normalize_pos,
    normalize_word,
)
from wordshell.providers.base import ProviderResult
from wordshell.providers.online import JsonFetcher, OnlineRequestError, default_fetch_json
from wordshell.providers.online.wiktionary_api import _strip_html

SIMPLE_WIKTIONARY_REST_URL = "https://simple.wiktionary.org/api/rest_v1/page/definition/"
SIMPLE_WIKTIONARY_SOURCE_NAME = "Simple English Wiktionary"
SIMPLE_WIKTIONARY_LICENSE_NAME = "CC BY-SA 4.0 & GFDL"
SIMPLE_WIKTIONARY_LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"


def simple_wiktionary_attribution(
    source_url: str = "https://simple.wiktionary.org/",
) -> Attribution:
    return Attribution(
        source_name=SIMPLE_WIKTIONARY_SOURCE_NAME,
        license_name=SIMPLE_WIKTIONARY_LICENSE_NAME,
        license_url=SIMPLE_WIKTIONARY_LICENSE_URL,
        source_url=source_url,
        notes="Simple English Wiktionary definitions via official Wikimedia REST API.",
    )


class SimpleWiktionaryOnlineProvider:
    """Online `DictionaryProvider` backed by Simple English Wiktionary."""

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
        return "online_simple_wiktionary"

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return simple_wiktionary_attribution()

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        cleaned = " ".join(word.strip().split())
        norm = normalize_word(cleaned)
        if not norm:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        encoded = urllib.parse.quote(cleaned.lower(), safe="")
        url = f"{SIMPLE_WIKTIONARY_REST_URL}{encoded}"
        try:
            payload = self._fetcher(url, self.timeout)
        except OnlineRequestError:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        if not isinstance(payload, dict):
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        blocks = payload.get("en") or payload.get("simple") or payload.get("other")
        if not isinstance(blocks, list) or not blocks:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        norm_pos = normalize_pos(pos) if pos else None
        senses: list[Sense] = []
        all_examples: list[Example] = []

        for b_idx, block in enumerate(blocks, start=1):
            if not isinstance(block, dict):
                continue
            b_pos = normalize_pos(str(block.get("partOfSpeech") or "other"))
            if norm_pos and b_pos != norm_pos:
                continue

            for d_idx, def_obj in enumerate(block.get("definitions") or [], start=1):
                if not isinstance(def_obj, dict):
                    continue
                raw_def = str(def_obj.get("definition") or "")
                clean_def = _strip_html(raw_def)
                if not clean_def:
                    continue

                sense_id = f"simple-wiktionary-{b_idx}-{d_idx}"
                sense_examples: list[Example] = []
                raw_examples = def_obj.get("parsedExamples") or def_obj.get("examples") or []
                for ex_item in raw_examples[:3]:
                    if isinstance(ex_item, dict):
                        ex_html = str(ex_item.get("example") or "")
                    elif isinstance(ex_item, str):
                        ex_html = ex_item
                    else:
                        continue
                    ex_text = _strip_html(ex_html)
                    if not ex_text:
                        continue
                    ex = Example(
                        text=ex_text,
                        source=SIMPLE_WIKTIONARY_SOURCE_NAME,
                        license_name=SIMPLE_WIKTIONARY_LICENSE_NAME,
                        author=None,
                        pos=b_pos,
                        sense_id=sense_id,
                    )
                    sense_examples.append(ex)
                    all_examples.append(ex)

                senses.append(
                    Sense(
                        sense_id=sense_id,
                        pos=b_pos,
                        original_definition=clean_def,
                        source=SIMPLE_WIKTIONARY_SOURCE_NAME,
                        license_name=SIMPLE_WIKTIONARY_LICENSE_NAME,
                        examples=sense_examples,
                        frequency_rank=d_idx,
                    )
                )

        source_page = f"https://simple.wiktionary.org/wiki/{encoded}"
        return ProviderResult(
            headword=cleaned,
            lemma=norm,
            senses=senses,
            examples=all_examples,
            attribution=simple_wiktionary_attribution(source_url=source_page),
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        return []
