"""Shared pytest fixtures for DiDicktionary tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from didicktionary.config import AppPaths
from didicktionary.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    normalize_word,
)
from didicktionary.providers.base import ProviderResult
from didicktionary.storage.user_db import UserDatabase


@pytest.fixture
def app_paths(tmp_path: Path) -> AppPaths:
    paths = AppPaths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    paths.ensure_directories()
    return paths


@pytest.fixture
def user_db(app_paths: AppPaths) -> UserDatabase:
    return UserDatabase(app_paths.user_db_path)


class FakeDictionaryProvider:
    """Deterministic in-memory provider with polysemous & multi-POS test words."""

    name = "fake_oewn"

    def __init__(self) -> None:
        self._attr = Attribution(
            source_name="Open English WordNet",
            license_name="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            source_url="https://github.com/globalwordnet/english-wordnet",
            version="test-2025+",
        )

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return self._attr

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        norm = normalize_word(word)
        if norm == "bank":
            senses = [
                Sense(
                    sense_id="oewn-bank-n-1",
                    pos="noun",
                    original_definition=(
                        "a financial institution that accepts deposits and "
                        "channels the money into lending activities"
                    ),
                    source="Open English WordNet",
                    license_name="CC BY 4.0",
                    lexfile="noun.group",
                    examples=[
                        Example(
                            text="She deposited her paycheck at the local bank before noon.",
                            source="Open English WordNet",
                            license_name="CC BY 4.0",
                            pos="noun",
                            sense_id="oewn-bank-n-1",
                        )
                    ],
                    relations=SenseRelations(
                        synonyms=["depository financial institution", "banking company"],
                        hypernyms=["financial institution"],
                        hyponyms=["commercial bank", "credit union"],
                    ),
                ),
                Sense(
                    sense_id="oewn-bank-n-2",
                    pos="noun",
                    original_definition=(
                        "sloping land (especially the slope beside a body of water)"
                    ),
                    source="Open English WordNet",
                    license_name="CC BY 4.0",
                    lexfile="noun.object",
                    examples=[
                        Example(
                            text="They pulled the canoe up onto the muddy river bank.",
                            source="Open English WordNet",
                            license_name="CC BY 4.0",
                            pos="noun",
                            sense_id="oewn-bank-n-2",
                        )
                    ],
                    relations=SenseRelations(
                        synonyms=["riverbank"],
                        hypernyms=["slope"],
                    ),
                ),
                Sense(
                    sense_id="oewn-bank-v-1",
                    pos="verb",
                    original_definition="tip laterally, as an aircraft turning in flight",
                    source="Open English WordNet",
                    license_name="CC BY 4.0",
                    lexfile="verb.motion",
                    examples=[
                        Example(
                            text="The pilot had to bank the plane sharply to avoid the storm.",
                            source="Open English WordNet",
                            license_name="CC BY 4.0",
                            pos="verb",
                            sense_id="oewn-bank-v-1",
                        )
                    ],
                    relations=SenseRelations(
                        synonyms=["tilt", "lean"],
                        hypernyms=["tip"],
                    ),
                ),
            ]
            if pos:
                senses = [s for s in senses if s.pos == pos]
            examples = [ex for s in senses for ex in s.examples]
            return ProviderResult(
                headword="bank",
                lemma="bank",
                senses=senses,
                pronunciations=[
                    Pronunciation(ipa="bæŋk", variety="US", source="Open English WordNet")
                ],
                examples=examples,
                attribution=self._attr,
            )

        if norm == "ephemeral":
            senses = [
                Sense(
                    sense_id="oewn-ephemeral-a-1",
                    pos="adjective",
                    original_definition="lasting a very short time",
                    source="Open English WordNet",
                    license_name="CC BY 4.0",
                    lexfile="adj.all",
                    examples=[
                        Example(
                            text="Fame on social media is often ephemeral.",
                            source="Open English WordNet",
                            license_name="CC BY 4.0",
                            pos="adjective",
                            sense_id="oewn-ephemeral-a-1",
                        )
                    ],
                    relations=SenseRelations(
                        synonyms=["transient", "short-lived", "fleeting"],
                        antonyms=["permanent", "lasting"],
                        similar=["brief"],
                    ),
                )
            ]
            if pos and pos != "adjective":
                senses = []
            return ProviderResult(
                headword="ephemeral",
                lemma="ephemeral",
                senses=senses,
                pronunciations=[
                    Pronunciation(ipa="ɪˈfɛm.ə.ɹəl", variety="US", source="Open English WordNet")
                ],
                examples=[ex for s in senses for ex in s.examples],
                attribution=self._attr,
            )

        return ProviderResult(headword=word, lemma=norm, attribution=self._attr)

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        if normalize_word(word).startswith("ephem"):
            return ["ephemeral"]
        return []


class FakeTatoebaProvider:
    """Simulated Phase 3 Tatoeba provider verifying contributor attribution & priority."""

    name = "tatoeba"

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return Attribution(
            source_name="Tatoeba",
            license_name="CC BY 2.0 FR",
            license_url="https://creativecommons.org/licenses/by/2.0/fr/",
            source_url="https://tatoeba.org/",
        )

    def fetch_examples(
        self,
        word: str,
        *,
        lemma: str | None = None,
        pos: str | None = None,
        limit: int = 25,
    ) -> list[Example]:
        if normalize_word(word) == "bank":
            return [
                Example(
                    text="I need to visit the bank to deposit my check and check my loan.",
                    source="Tatoeba",
                    license_name="CC BY 2.0 FR",
                    author="CK",
                ),
                Example(
                    text="We had a picnic along the grassy bank near the quiet river.",
                    source="Tatoeba",
                    license_name="CC BY 2.0 FR",
                    author="tom_user",
                ),
            ]
        return []


@pytest.fixture
def fake_provider() -> FakeDictionaryProvider:
    return FakeDictionaryProvider()


@pytest.fixture
def fake_tatoeba() -> FakeTatoebaProvider:
    return FakeTatoebaProvider()
