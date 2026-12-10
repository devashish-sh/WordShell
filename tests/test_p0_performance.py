"""Regression and verification tests for Phase 1 (P0) performance optimizations."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from wordshell.core.orchestrator import LookupOrchestrator, evaluate_local_completeness
from wordshell.ingestion.kaikki_setup import setup_kaikki
from wordshell.models import (
    Attribution,
    DatasetMeta,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
)
from wordshell.providers.base import ProviderResult
from wordshell.providers.kaikki_provider import KaikkiProvider, _prefix_upper_bound
from wordshell.providers.oewn_provider import OEWNProvider
from wordshell.providers.online.free_dictionary import FreeDictionaryOnlineProvider
from wordshell.providers.online.tatoeba_api import TatoebaOnlineProvider
from wordshell.providers.online.wiktionary_api import WiktionaryOnlineProvider
from wordshell.storage.online_cache import OnlineCacheDatabase
from wordshell.storage.user_db import UserDatabase


class _StubLocalDictProvider:
    def __init__(
        self,
        name: str,
        result_map: dict[str, ProviderResult],
        source_name: str = "Open English WordNet",
    ) -> None:
        self._name = name
        self._result_map = result_map
        self._attr = Attribution(
            source_name=source_name,
            license_name="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            source_url="https://example.org",
        )
        self.calls = 0

    @property
    def name(self) -> str:
        return self._name

    def is_available(self) -> bool:
        return True

    def attribution(self) -> Attribution:
        return self._attr

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        self.calls += 1
        res = self._result_map.get(word.lower())
        if res is None:
            return ProviderResult(headword=word, lemma=word.lower(), attribution=self._attr)
        return ProviderResult(
            headword=res.headword,
            lemma=res.lemma,
            senses=[Sense.from_dict(s.to_dict()) for s in res.senses],
            pronunciations=list(res.pronunciations),
            examples=list(res.examples),
            forms=list(res.forms),
            attribution=res.attribution or self._attr,
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        return []


def test_auto_mode_suppresses_online_requests_when_local_is_complete(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    """When local providers supply definitions, IPA, examples, and synonyms, Auto skips network."""
    complete_sense = Sense(
        sense_id="oewn-emp-1",
        pos="noun",
        original_definition="understanding and entering into another's feelings",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        examples=[
            Example(
                text="She showed empathy toward her classmate.",
                source="Open English WordNet",
                license_name="CC BY 4.0",
                pos="noun",
                sense_id="oewn-emp-1",
            )
        ],
        relations=SenseRelations(synonyms=["compassion", "understanding"]),
    )
    local_res = ProviderResult(
        headword="empathy",
        lemma="empathy",
        senses=[complete_sense],
        pronunciations=[Pronunciation(ipa="/ˈɛm.pə.θi/", source="Kaikki.org / Wiktionary")],
        examples=list(complete_sense.examples),
    )
    assert evaluate_local_completeness([local_res]).is_complete is True

    local = _StubLocalDictProvider("local_complete", {"empathy": local_res})

    def _forbidden(_url: str, _timeout: float) -> Any:
        raise AssertionError("Complete local data must suppress online calls in Auto mode!")

    orch = LookupOrchestrator(
        dictionary_providers=[local],
        online_dictionary_providers=[
            FreeDictionaryOnlineProvider(fetcher=_forbidden),
            WiktionaryOnlineProvider(fetcher=_forbidden),
        ],
        online_example_providers=[TatoebaOnlineProvider(fetcher=_forbidden)],
        online_cache=OnlineCacheDatabase(tmp_path / "online_cache.db"),
        user_db=user_db,
    )

    entry = orch.lookup("empathy", mode="auto")
    assert entry.found is True
    assert entry.pronunciations[0].ipa == "/ˈɛm.pə.θi/"
    assert "compassion" in entry.senses[0].relations.synonyms
    assert local.calls == 1


def test_auto_mode_does_not_treat_bare_single_sense_as_complete(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    """One local sense without IPA/examples/synonyms must still enrich online in Auto mode."""
    bare_sense = Sense(
        sense_id="oewn-only-1",
        pos="noun",
        original_definition="understanding and entering into another's feelings",
        source="Open English WordNet",
        license_name="CC BY 4.0",
    )
    local = _StubLocalDictProvider(
        "local_bare",
        {
            "empathy": ProviderResult(
                headword="empathy",
                lemma="empathy",
                senses=[bare_sense],
            )
        },
    )
    online_called = {"count": 0}

    def _fd_fetch(_url: str, _timeout: float) -> Any:
        online_called["count"] += 1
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
                                "definition": "The ability to share the feelings of another.",
                                "example": "Empathy helps friends support each other.",
                                "synonyms": ["compassion"],
                            }
                        ],
                    }
                ],
                "license": {
                    "name": "CC BY-SA 3.0",
                    "url": "https://creativecommons.org/licenses/by-sa/3.0/",
                },
                "sourceUrls": ["https://en.wiktionary.org/wiki/empathy"],
            }
        ]

    orch = LookupOrchestrator(
        dictionary_providers=[local],
        online_dictionary_providers=[FreeDictionaryOnlineProvider(fetcher=_fd_fetch)],
        online_cache=OnlineCacheDatabase(tmp_path / "online_cache.db"),
        user_db=user_db,
    )
    entry = orch.lookup("empathy", mode="auto")
    assert entry.found is True
    assert online_called["count"] == 1
    assert entry.pronunciations[0].ipa == "/ˈɛm.pə.θi/"


def test_parallel_online_providers_enforce_shared_deadline_and_return_fast_result(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    """Slow hanging provider must not block a fast provider or exceed the wall-clock deadline."""

    def _slow_hanging_fetch(_url: str, _timeout: float) -> Any:
        time.sleep(2.5)
        return []

    def _fast_wiktionary_fetch(_url: str, _timeout: float) -> Any:
        time.sleep(0.05)
        return {
            "en": [
                {
                    "partOfSpeech": "Noun",
                    "definitions": [
                        {"definition": "Fast parallel definition returned well before deadline."}
                    ],
                }
            ]
        }

    orch = LookupOrchestrator(
        dictionary_providers=[],
        online_dictionary_providers=[
            FreeDictionaryOnlineProvider(fetcher=_slow_hanging_fetch),
            WiktionaryOnlineProvider(fetcher=_fast_wiktionary_fetch),
        ],
        online_cache=OnlineCacheDatabase(tmp_path / "online_cache.db"),
        user_db=user_db,
        online_deadline_seconds=0.35,
    )

    t0 = time.monotonic()
    entry = orch.lookup("neologism", mode="online", use_cache=False)
    elapsed = time.monotonic() - t0

    assert entry.found is True
    assert "Fast parallel definition" in entry.senses[0].original_definition
    # Must finish right around the 0.35s deadline, nowhere near the 2.5s slow provider!
    assert elapsed < 0.85


def test_kaikki_suggest_uses_sqlite_index_and_handles_unicode_and_empty(
    tmp_path: Path,
) -> None:
    """Verify Kaikki range query uses `idx_entries_word_lower` via EXPLAIN QUERY PLAN."""
    from wordshell.config import resolve_app_paths

    paths = resolve_app_paths(data_dir=tmp_path / "kaikki_idx")
    paths.ensure_directories()
    db = UserDatabase(paths.user_db_path)

    jsonl = tmp_path / "sample.jsonl"
    import json

    records = [
        {
            "word": "ephemeral",
            "lang_code": "en",
            "pos": "adj",
            "senses": [{"glosses": ["short-lived"]}],
        },
        {
            "word": "ephemera",
            "lang_code": "en",
            "pos": "noun",
            "senses": [{"glosses": ["short-lived items"]}],
        },
        {
            "word": "café",
            "lang_code": "en",
            "pos": "noun",
            "senses": [{"glosses": ["coffee shop"]}],
        },
        {
            "word": "cafeteria",
            "lang_code": "en",
            "pos": "noun",
            "senses": [{"glosses": ["dining hall"]}],
        },
    ]
    jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    setup_kaikki(paths, db, local_file=jsonl, force=True)

    provider = KaikkiProvider(paths.kaikki_db_path)
    assert provider.suggest("") == []
    assert provider.suggest("   ") == []
    assert "ephemeral" in provider.suggest("EPHEMRAL", limit=5)
    assert "café" in provider.suggest("café", limit=5)

    # Check Unicode upper bound edge cases
    assert _prefix_upper_bound("") is None
    assert _prefix_upper_bound("caf") == "cag"
    assert _prefix_upper_bound("\U0010ffff") is None

    # Verify SQLite EXPLAIN QUERY PLAN uses the B-tree index on `word_lower`!
    prefix = "ephe"
    upper = _prefix_upper_bound(prefix)
    assert upper is not None
    with sqlite3.connect(paths.kaikki_db_path) as conn:
        plan_rows = conn.execute(
            "EXPLAIN QUERY PLAN SELECT DISTINCT word FROM entries "
            "WHERE word_lower >= ? AND word_lower < ? LIMIT 400",
            (prefix, upper),
        ).fetchall()
    plan_text = " ".join(str(row[-1]) for row in plan_rows)
    assert "USING INDEX idx_entries_word_lower" in plan_text
    assert "SCAN entries" not in plan_text


def test_oewn_fast_lookup_avoids_n_plus_one_while_comprehensive_keeps_relations() -> None:
    """Fast OEWN mode skips unused hypernym/hyponym/derivation queries; detailed mode keeps them."""
    live_wn_dir = Path("/home/devashish/Softwares By Me/Dictionary/data/datasets/wn")
    provider = OEWNProvider(live_wn_dir)
    if not provider.is_available():
        return

    t0 = time.perf_counter()
    fast_res = provider.lookup("run", include_full_relations=False)
    fast_ms = (time.perf_counter() - t0) * 1000.0

    full_res = provider.lookup("run", include_full_relations=True)

    # Fast mode must preserve ALL distinct senses without truncation.
    assert len(fast_res.senses) == len(full_res.senses)
    assert len(fast_res.senses) >= 20
    # Fast mode keeps synonyms & examples while skipping heavy secondary graph traversals.
    assert any(s.relations.synonyms for s in fast_res.senses)
    assert any(s.examples for s in fast_res.senses)
    assert all(not s.relations.hypernyms for s in fast_res.senses)
    assert all(not s.relations.hyponyms for s in fast_res.senses)
    # Comprehensive mode still populates hypernyms/hyponyms/derivations.
    assert any(s.relations.hypernyms for s in full_res.senses)
    assert fast_ms < 80.0


def test_cli_lazy_imports_do_not_eagerly_load_wn_or_setup_modules() -> None:
    """Importing `wordshell.cli` must not eagerly pull in `wn`, ingestion, or online providers."""
    code = (
        "import sys, wordshell.cli; "
        "loaded = [m for m in ('wn', 'wordshell.ingestion.oewn_setup', "
        "'wordshell.ingestion.kaikki_setup', 'wordshell.providers.online.free_dictionary') "
        "if m in sys.modules]; "
        "print(','.join(loaded))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == ""


def test_auto_snapshot_cache_ttl_and_dataset_invalidation(
    user_db: UserDatabase,
    tmp_path: Path,
) -> None:
    """Auto snapshot cache serves warm hits, refreshes on TTL expiry, and clears on change."""
    sense = Sense(
        sense_id="oewn-dog-1",
        pos="noun",
        original_definition="a domestic mammal kept as a pet",
        source="Open English WordNet",
        license_name="CC BY 4.0",
        examples=[
            Example(
                text="The dog wagged its tail.",
                source="Open English WordNet",
                license_name="CC BY 4.0",
                pos="noun",
                sense_id="oewn-dog-1",
            )
        ],
        relations=SenseRelations(synonyms=["hound"]),
    )
    local = _StubLocalDictProvider(
        "local_dog",
        {
            "dog": ProviderResult(
                headword="dog",
                lemma="dog",
                senses=[sense],
                pronunciations=[Pronunciation(ipa="/dɒɡ/", source="Kaikki.org / Wiktionary")],
                examples=list(sense.examples),
            )
        },
    )

    orch = LookupOrchestrator(
        dictionary_providers=[local],
        online_cache=OnlineCacheDatabase(tmp_path / "online_cache.db", default_ttl_seconds=300),
        user_db=user_db,
        snapshot_cache_ttl_seconds=300,
    )

    t0 = 1_800_000_000.0
    # 1. Cold auto lookup hits local provider.
    first = orch.lookup("dog", mode="auto", now_epoch=t0)
    assert first.found is True
    assert local.calls == 1

    # 2. Warm auto lookup before TTL expiry hits snapshot cache (0 provider calls!).
    second = orch.lookup("dog", mode="auto", now_epoch=t0 + 100.0)
    assert second.found is True
    assert local.calls == 1

    # 3. After TTL expiry, auto lookup refreshes from providers.
    third = orch.lookup("dog", mode="auto", now_epoch=t0 + 400.0)
    assert third.found is True
    assert local.calls == 2

    # 4. Dataset metadata update changes fingerprint & invalidates cache immediately.
    user_db.upsert_dataset_meta(
        DatasetMeta(
            name="oewn",
            version="2026",
            source_url="https://example.org",
            license_name="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            checksum_sha256="abcdef123456",
            installed_at="2026-12-10T00:00:00Z",
            entry_count=100,
            db_path="/tmp/wn.db",
            size_bytes=1024,
        )
    )
    fourth = orch.lookup("dog", mode="auto", now_epoch=t0 + 410.0)
    assert fourth.found is True
    assert local.calls == 3
