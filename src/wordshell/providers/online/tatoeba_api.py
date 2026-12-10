"""Online example provider backed by the official Tatoeba public search API.

Endpoint: https://tatoeba.org/en/api_v0/search
License: CC BY 2.0 FR (or CC0 per sentence) — preserves contributor usernames.
"""

from __future__ import annotations

import urllib.parse

from wordshell.config import ONLINE_REQUEST_TIMEOUT_SECONDS
from wordshell.core.attribution import tatoeba_api_attribution
from wordshell.models import Attribution, Example
from wordshell.providers.online import JsonFetcher, OnlineRequestError, default_fetch_json

TATOEBA_API_URL = "https://tatoeba.org/en/api_v0/search"
TATOEBA_SOURCE_NAME = "Tatoeba"
TATOEBA_DEFAULT_LICENSE = "CC BY 2.0 FR"


class TatoebaOnlineProvider:
    """Online `ExampleProvider` querying Tatoeba's public JSON search API."""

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
        return "online_tatoeba"

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return tatoeba_api_attribution()

    def fetch_examples(
        self,
        word: str,
        *,
        lemma: str | None = None,
        pos: str | None = None,
        limit: int = 15,
    ) -> list[Example]:
        query_term = " ".join(word.strip().split())
        if not query_term:
            return []

        params = urllib.parse.urlencode(
            {
                "from": "eng",
                "query": f'"{query_term}"',
                "orphans": "no",
                "unapproved": "no",
                "sort": "relevance",
            }
        )
        url = f"{TATOEBA_API_URL}?{params}"
        try:
            payload = self._fetcher(url, self.timeout)
        except OnlineRequestError:
            return []

        if not isinstance(payload, dict):
            return []

        results = payload.get("results")
        if not isinstance(results, list):
            return []

        examples: list[Example] = []
        for item in results[: max(1, min(limit, 30))]:
            if not isinstance(item, dict):
                continue
            lang = str(item.get("lang") or "eng").lower()
            if lang != "eng":
                continue
            text = " ".join(str(item.get("text") or "").split())
            if not text:
                continue

            # Preserve contributor attribution verbatim (CC BY 2.0 FR requirement).
            user_obj = item.get("user")
            author: str | None = None
            if isinstance(user_obj, dict) and user_obj.get("username"):
                author = str(user_obj["username"]).strip() or None
            elif item.get("user_name"):
                author = str(item["user_name"]).strip() or None

            lic_raw = str(item.get("license") or "").strip()
            license_name = lic_raw if lic_raw else TATOEBA_DEFAULT_LICENSE

            examples.append(
                Example(
                    text=text,
                    source=TATOEBA_SOURCE_NAME,
                    license_name=license_name,
                    author=author,
                    pos=None,
                    sense_id=None,
                )
            )

        return examples
