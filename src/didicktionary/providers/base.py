"""Abstract provider protocols for modular dictionary and example integrations.

Phase 1 implements `OEWNProvider`. Phases 2–4 plug in Kaikki/Wiktionary,
Tatoeba, and optional `sdcv` adapters against these exact protocols without
altering the orchestrator or UI layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from didicktionary.models import Attribution, Example, Pronunciation, Sense


@dataclass
class ProviderResult:
    """Structured lexical data returned by a single dictionary provider."""

    headword: str
    lemma: str
    senses: list[Sense] = field(default_factory=list)
    pronunciations: list[Pronunciation] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)
    forms: list[str] = field(default_factory=list)
    attribution: Attribution | None = None


@runtime_checkable
class DictionaryProvider(Protocol):
    """Contract for an offline dictionary data source."""

    @property
    def name(self) -> str: ...

    def is_available(self) -> bool: ...

    def attribution(self) -> Attribution: ...

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult: ...

    def suggest(self, word: str, *, limit: int = 5) -> list[str]: ...


@runtime_checkable
class ExampleProvider(Protocol):
    """Contract for dedicated contextual example corpora (e.g., Phase 3 Tatoeba)."""

    @property
    def name(self) -> str: ...

    def is_available(self) -> bool: ...

    def attribution(self) -> Attribution: ...

    def fetch_examples(
        self,
        word: str,
        *,
        lemma: str | None = None,
        pos: str | None = None,
        limit: int = 25,
    ) -> list[Example]: ...
