"""Abstract provider protocols for modular dictionary and example integrations.

WordShell ships with `OEWNProvider`, `KaikkiProvider`, and `TatoebaProvider`
implementing these protocols; additional offline providers (such as an optional
`sdcv` adapter) can plug in without modifying the orchestrator or UI layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from wordshell.models import Attribution, Example, Pronunciation, Sense


@dataclass
class ProviderResult:
    """Structured lexical data returned by a single dictionary provider."""

    headword: str
    lemma: str
    senses: list[Sense] = field(default_factory=list)
    pronunciations: list[Pronunciation] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)
    forms: list[str] = field(default_factory=list)
    forms_by_pos: dict[str, list[str]] = field(default_factory=dict)
    grammar_notes: list[tuple[str, str, list[str]]] = field(default_factory=list)
    primary_pos_in_source: str | None = None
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
    """Contract for dedicated contextual example corpora (e.g., Tatoeba)."""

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
