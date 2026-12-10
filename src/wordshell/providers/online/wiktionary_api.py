"""Online provider for the official Wikimedia Wiktionary REST API.

Endpoint: https://en.wiktionary.org/api/rest_v1/page/definition/{word}
License: CC BY-SA 4.0 & GFDL (Wikimedia contributors)
Provides: Verbatim English Wiktionary definitions and usage examples.
"""

from __future__ import annotations

import html
import urllib.parse
from html.parser import HTMLParser

from wordshell.config import ONLINE_REQUEST_TIMEOUT_SECONDS
from wordshell.core.attribution import wiktionary_api_attribution
from wordshell.models import (
    Attribution,
    Example,
    Sense,
    normalize_pos,
    normalize_word,
)
from wordshell.providers.base import ProviderResult
from wordshell.providers.online import JsonFetcher, OnlineRequestError, default_fetch_json

WIKTIONARY_REST_URL = "https://en.wiktionary.org/api/rest_v1/page/definition/"
WIKTIONARY_SOURCE_NAME = "Wiktionary REST API"
WIKTIONARY_LICENSE_NAME = "CC BY-SA 4.0 & GFDL"


class _TextExtractor(HTMLParser):
    """Strip inline HTML markup from Wiktionary REST definitions without altering wording."""

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        return " ".join(html.unescape("".join(self._parts)).split())


def _strip_html(raw_html: str) -> str:
    parser = _TextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


class WiktionaryOnlineProvider:
    """Online `DictionaryProvider` backed by the official English Wiktionary REST API."""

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
        return "online_wiktionary"

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return wiktionary_api_attribution()

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        cleaned = " ".join(word.strip().split())
        norm = normalize_word(cleaned)
        if not norm:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        encoded = urllib.parse.quote(cleaned, safe="")
        url = f"{WIKTIONARY_REST_URL}{encoded}"
        try:
            payload = self._fetcher(url, self.timeout)
        except OnlineRequestError:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        if not isinstance(payload, dict):
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        en_blocks = payload.get("en")
        if not isinstance(en_blocks, list) or not en_blocks:
            return ProviderResult(headword=cleaned, lemma=norm, attribution=self.attribution())

        norm_pos = normalize_pos(pos) if pos else None
        senses: list[Sense] = []
        all_examples: list[Example] = []

        for b_idx, block in enumerate(en_blocks, start=1):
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

                sense_id = f"wiktionary-{b_idx}-{d_idx}"
                sense_examples: list[Example] = []

                raw_examples = def_obj.get("parsedExamples") or def_obj.get("examples") or []
                for ex_item in raw_examples[:4]:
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
                        source=WIKTIONARY_SOURCE_NAME,
                        license_name=WIKTIONARY_LICENSE_NAME,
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
                        source=WIKTIONARY_SOURCE_NAME,
                        license_name=WIKTIONARY_LICENSE_NAME,
                        examples=sense_examples,
                        frequency_rank=d_idx,
                    )
                )

        source_page = f"https://en.wiktionary.org/wiki/{encoded}"
        return ProviderResult(
            headword=cleaned,
            lemma=norm,
            senses=senses,
            examples=all_examples,
            attribution=wiktionary_api_attribution(source_url=source_page),
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        return []
