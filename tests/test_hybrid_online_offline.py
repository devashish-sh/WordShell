"""Tests for hybrid auto/online/offline lookup modes, online providers, and TTL cache."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rich.console import Console

from wordshell.cli import run_cli
from wordshell.core.orchestrator import LookupOrchestrator
from wordshell.models import Attribution, Pronunciation, Sense, SenseRelations
from wordshell.providers.base import ProviderResult
from wordshell.providers.online import OnlineRequestError
from wordshell.providers.online.free_dictionary import FreeDictionaryOnlineProvider
from wordshell.providers.online.tatoeba_api import TatoebaOnlineProvider
from wordshell.providers.online.wiktionary_api import WiktionaryOnlineProvider
from wordshell.storage.online_cache import OnlineCacheDatabase
from wordshell.storage.user_db import UserDatabase


def _sample_free_dict_payload() -> list[dict[str, Any]]:
    return [
        {
            "word": "empathy",
            "phonetic": "/ˈɛm.pə.θi/",
            "phonetics": [{"text": "/ˈɛm.pə.θi/"}],
            "meanings": [
                {
                    "partOfSpeech": "noun",
                    "definitions": [
                        {
                            "definition": (
                                "The ability to understand and share the feelings of another."
                            ),
                            "example": (
                                "She showed empathy towards her friend during a difficult time."
                            ),
                            "synonyms": ["understanding", "compassion"],
                            "antonyms": ["apathy"],
                        }
                    ],
                    "synonyms": ["sensitivity"],
                    "antonyms": [],
                }
            ],
            "license": {
                "name": "CC BY-SA 3.0",
                "url": "https://creativecommons.org/licenses/by-sa/3.0/",
            },
            "sourceUrls": ["https://en.wiktionary.org/wiki/empathy"],
        }
    ]


def _sample_wiktionary_payload() -> dict[str, Any]:
    return {
        "en": [
            {
                "partOfSpeech": "Noun",
                "definitions": [
                    {
                        "definition": (
                            "The <i>intellectual</i> identification of the thoughts "
                            "or feelings of another."
                        ),
                        "parsedExamples": [
                            {"example": "Good leaders rely on <b>empathy</b> in tough moments."}
                        ],
                    }
                ],
            }
        ]
    }


def _sample_tatoeba_payload() -> dict[str, Any]:
    return {
        "results": [
            {
                "id": 9001,
                "lang": "eng",
                "text": "True empathy grows when we really listen to one another.",
                "user": {"username": "CK"},
                "license": "CC BY 2.0 FR",
            }
        ]
    }


class _LocalIncompleteProvider:
    """Local provider with definition only (missing IPA and synonyms)."""

    name = "local_partial"

    def __init__(self, words: dict[str, list[Sense]]) -> None:
        self._words = words
        self._attr = Attribution(
            source_name="Open English WordNet",
            license_name="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            source_url="https://github.com/globalwordnet/english-wordnet",
            version="2025+",
        )

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return self._attr

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        senses = [Sense.from_dict(s.to_dict()) for s in self._words.get(word.lower(), [])]
        if pos:
            senses = [s for s in senses if s.pos == pos]
        return ProviderResult(
            headword=word.lower(),
            lemma=word.lower(),
            senses=senses,
            pronunciations=[],
            examples=[ex for s in senses for ex in s.examples],
            attribution=self._attr,
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        return []


def test_online_providers_parse_documented_schemas_and_attribution() -> None:
    fd = FreeDictionaryOnlineProvider(fetcher=lambda _u, _t: _sample_free_dict_payload())
    fd_res = fd.lookup("empathy")
    assert len(fd_res.senses) == 1
    assert fd_res.senses[0].original_definition == (
        "The ability to understand and share the feelings of another."
    )
    assert fd_res.pronunciations[0].ipa == "/ˈɛm.pə.θi/"
    assert (
        fd_res.pronunciations[0].respelling == "EHM-puh-thee" or fd_res.pronunciations[0].respelling
    )
    assert "understanding" in fd_res.senses[0].relations.synonyms
    assert fd_res.attribution is not None
    assert fd_res.attribution.license_name == "CC BY-SA 3.0"

    wk = WiktionaryOnlineProvider(fetcher=lambda _u, _t: _sample_wiktionary_payload())
    wk_res = wk.lookup("empathy")
    assert len(wk_res.senses) == 1
    assert "<i>" not in wk_res.senses[0].original_definition
    assert "intellectual identification" in wk_res.senses[0].original_definition
    assert wk_res.attribution is not None
    assert wk_res.attribution.license_name == "CC BY-SA 4.0 & GFDL"

    tb = TatoebaOnlineProvider(fetcher=lambda _u, _t: _sample_tatoeba_payload())
    tb_ex = tb.fetch_examples("empathy")
    assert len(tb_ex) == 1
    assert tb_ex[0].author == "CK"
    assert tb_ex[0].license_name == "CC BY 2.0 FR"


def test_auto_mode_enriches_local_caches_and_reuses_cache(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    cache = OnlineCacheDatabase(tmp_path / "online_cache.db", default_ttl_seconds=3600)
    calls = {"fd": 0, "tb": 0}

    def _fd_fetch(_url: str, _timeout: float) -> Any:
        calls["fd"] += 1
        return _sample_free_dict_payload()

    def _tb_fetch(_url: str, _timeout: float) -> Any:
        calls["tb"] += 1
        return _sample_tatoeba_payload()

    local_sense = Sense(
        sense_id="oewn-emp-1",
        pos="noun",
        original_definition="understanding and entering into another's feelings",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    local_provider = _LocalIncompleteProvider({"empathy": [local_sense]})
    online_fd = FreeDictionaryOnlineProvider(fetcher=_fd_fetch)
    online_tb = TatoebaOnlineProvider(fetcher=_tb_fetch)

    orch = LookupOrchestrator(
        dictionary_providers=[local_provider],
        online_dictionary_providers=[online_fd],
        online_example_providers=[online_tb],
        online_cache=cache,
        user_db=user_db,
    )

    # First lookup in auto mode: local + online enrichment, persists to online_cache.db.
    t0 = 1_700_000_000.0
    first = orch.lookup("empathy", mode="auto", now_epoch=t0)
    assert first.found is True
    assert calls["fd"] == 1
    assert calls["tb"] == 1
    assert first.pronunciations  # Enriched with IPA from online provider!
    assert len(first.senses) == 2  # Local + distinct online sense preserved
    sources = {a.source_name for a in first.attributions}
    assert "Open English WordNet" in sources
    assert "Free Dictionary API / Wiktionary" in sources
    assert "Tatoeba" in sources

    # Second lookup before TTL expires: served from online_cache.db with 0 network calls!
    second = orch.lookup("empathy", mode="auto", now_epoch=t0 + 60.0)
    assert second.found is True
    assert calls["fd"] == 1
    assert calls["tb"] == 1

    # Third lookup AFTER TTL expires: refreshes online providers cleanly!
    third = orch.lookup("empathy", mode="auto", now_epoch=t0 + 4000.0)
    assert third.found is True
    assert calls["fd"] == 2
    assert calls["tb"] == 2


def test_offline_mode_never_touches_network_and_uses_cached_online_results(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    cache = OnlineCacheDatabase(tmp_path / "online_cache.db", default_ttl_seconds=60)
    t0 = 1_700_000_000.0

    # Seed cache via an online lookup for a word not present in local DB.
    online_fd = FreeDictionaryOnlineProvider(fetcher=lambda _u, _t: _sample_free_dict_payload())
    seed_orch = LookupOrchestrator(
        dictionary_providers=[],
        online_dictionary_providers=[online_fd],
        online_cache=cache,
        user_db=user_db,
    )
    seeded = seed_orch.lookup("empathy", mode="online", now_epoch=t0)
    assert seeded.found is True

    # Now disable network completely: any fetch attempt would fail the test!
    def _forbidden_fetch(_url: str, _timeout: float) -> Any:
        raise AssertionError("Offline mode must NEVER make network requests!")

    offline_orch = LookupOrchestrator(
        dictionary_providers=[],
        online_dictionary_providers=[FreeDictionaryOnlineProvider(fetcher=_forbidden_fetch)],
        online_example_providers=[TatoebaOnlineProvider(fetcher=_forbidden_fetch)],
        online_cache=cache,
        user_db=user_db,
    )

    # Even after TTL expiry, offline mode serves cached online results with zero network calls!
    offline_entry = offline_orch.lookup("empathy", mode="offline", now_epoch=t0 + 999_999.0)
    assert offline_entry.found is True
    assert offline_entry.pronunciations[0].ipa == "/ˈɛm.pə.θi/"
    assert "Free Dictionary API / Wiktionary" in {a.source_name for a in offline_entry.attributions}


def test_auto_mode_without_internet_and_timeout_isolation(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    cache = OnlineCacheDatabase(tmp_path / "online_cache.db")

    def _timeout_fetch(_url: str, _timeout: float) -> Any:
        raise OnlineRequestError("Request timed out")

    local_sense = Sense(
        sense_id="oewn-emp-1",
        pos="noun",
        original_definition="understanding and entering into another's feelings",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    local_provider = _LocalIncompleteProvider({"empathy": [local_sense]})

    # Scenario 1: All online providers time out -> auto mode still succeeds using local DB!
    orch_down = LookupOrchestrator(
        dictionary_providers=[local_provider],
        online_dictionary_providers=[
            FreeDictionaryOnlineProvider(fetcher=_timeout_fetch),
            WiktionaryOnlineProvider(fetcher=_timeout_fetch),
        ],
        online_example_providers=[TatoebaOnlineProvider(fetcher=_timeout_fetch)],
        online_cache=cache,
        user_db=user_db,
    )
    res_down = orch_down.lookup("empathy", mode="auto")
    assert res_down.found is True
    assert res_down.senses[0].source == "Open English WordNet"

    # Scenario 2: One online provider times out, second online provider succeeds!
    orch_partial = LookupOrchestrator(
        dictionary_providers=[],
        online_dictionary_providers=[
            FreeDictionaryOnlineProvider(fetcher=_timeout_fetch),
            WiktionaryOnlineProvider(fetcher=lambda _u, _t: _sample_wiktionary_payload()),
        ],
        online_cache=cache,
        user_db=user_db,
    )
    res_partial = orch_partial.lookup("empathy", mode="online")
    assert res_partial.found is True
    assert res_partial.senses[0].source == "Wiktionary REST API"


def test_online_mode_prioritizes_online_and_deduplicates_identical_definitions(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    cache = OnlineCacheDatabase(tmp_path / "online_cache.db")

    # Local has the exact same definition text as online Free Dictionary API.
    local_dup = Sense(
        sense_id="local-dup-1",
        pos="noun",
        original_definition="The ability to understand and share the feelings of another.",
        source="Kaikki.org / Wiktionary",
        license_name="CC BY-SA 4.0 & GFDL",
        relations=SenseRelations(synonyms=["fellowship"]),
    )
    local_distinct = Sense(
        sense_id="local-other-2",
        pos="noun",
        original_definition="a distinct secondary meaning from local data",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    local_provider = _LocalIncompleteProvider({"empathy": [local_dup, local_distinct]})
    online_fd = FreeDictionaryOnlineProvider(fetcher=lambda _u, _t: _sample_free_dict_payload())

    orch = LookupOrchestrator(
        dictionary_providers=[local_provider],
        online_dictionary_providers=[online_fd],
        online_cache=cache,
        user_db=user_db,
    )

    entry = orch.lookup("empathy", mode="online")
    assert entry.found is True
    # Online provider is prioritized first in `online` mode.
    assert entry.senses[0].source == "Free Dictionary API / Wiktionary"
    # Identical definition deduplicated (2 unique senses total), merging genuine synonyms.
    assert len(entry.senses) == 2
    assert "understanding" in entry.senses[0].relations.synonyms
    assert "fellowship" in entry.senses[0].relations.synonyms


def test_cli_offline_flag_works_without_network(tmp_path: Path) -> None:
    data_dir = tmp_path / "cli_mode_test"
    cache = OnlineCacheDatabase(data_dir / "cache" / "online_cache.db")
    cache.set_provider_result(
        "online_free_dictionary",
        "empathy",
        ProviderResult(
            headword="empathy",
            lemma="empathy",
            senses=[
                Sense(
                    sense_id="fd-1",
                    pos="noun",
                    original_definition=(
                        "The ability to understand and share the feelings of another."
                    ),
                    source="Free Dictionary API / Wiktionary",
                    license_name="CC BY-SA 3.0",
                    relations=SenseRelations(synonyms=["understanding", "compassion"]),
                )
            ],
            pronunciations=[
                Pronunciation(ipa="/ˈɛm.pə.θi/", source="Free Dictionary API / Wiktionary")
            ],
            attribution=Attribution(
                source_name="Free Dictionary API / Wiktionary",
                license_name="CC BY-SA 3.0",
                license_url="https://creativecommons.org/licenses/by-sa/3.0/",
                source_url="https://en.wiktionary.org/wiki/empathy",
            ),
        ),
    )

    console = Console(record=True, width=80)
    rc = run_cli(
        ["--data-dir", str(data_dir), "search", "empathy", "--offline"],
        console=console,
    )
    assert rc == 0
    out = console.export_text()
    assert "EMPATHY" in out
    assert "PRONUNCIATION" in out
    assert "MEANING" in out
    assert "SYNONYMS" in out
    assert "understanding · compassion" in out
    assert "Free Dictionary API / Wiktionary" in out
