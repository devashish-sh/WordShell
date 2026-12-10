"""Live offline integration tests against installed Open English WordNet (OEWN)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.console import Console

from didicktionary.cli import run_cli
from didicktionary.config import resolve_app_paths
from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.providers.oewn_provider import OEWNProvider
from didicktionary.storage.user_db import UserDatabase


def _installed_wn_dir() -> Path | None:
    paths = resolve_app_paths()
    if paths.wn_db_path.exists() and paths.wn_db_path.stat().st_size > 0:
        return paths.wn_dir
    env_dir = os.environ.get("DIDICKTIONARY_TEST_WN_DIR")
    if env_dir:
        candidate = Path(env_dir)
        if (candidate / "wn.db").exists():
            return candidate
    return None


@pytest.mark.skipif(_installed_wn_dir() is None, reason="OEWN dataset not yet installed locally")
def test_live_oewn_offline_lookups_and_morphy(tmp_path: Path) -> None:
    wn_dir = _installed_wn_dir()
    assert wn_dir is not None

    user_db = UserDatabase(tmp_path / "user_data.db")
    provider = OEWNProvider(wn_dir)
    orch = LookupOrchestrator(dictionary_providers=[provider], user_db=user_db)

    # 1. Single clear adjective with synonyms & antonyms
    ephem = orch.lookup("ephemeral")
    assert ephem.found is True
    assert ephem.simple_explanation is not None
    assert len(ephem.senses) >= 1
    rel = ephem.aggregated_relations()
    assert len(rel.synonyms) > 0 or len(rel.similar) > 0

    # 2. Polysemous multi-POS word ("bank") must keep noun & verb senses distinct
    bank = orch.lookup("bank")
    assert bank.found is True
    grouped = bank.senses_by_pos()
    assert "noun" in grouped and "verb" in grouped
    assert len(grouped["noun"]) >= 2

    # 3. Inflected word lemmatization via wn.morphy ("running" -> "run" / "running")
    running = orch.lookup("running")
    assert running.found is True
    assert len(running.senses) >= 1

    # 4. Misspelled word returns offline suggestions
    typo = orch.lookup("ephemral")
    assert typo.found is False
    assert len(typo.suggestions) >= 1

    # 5. End-to-end CLI test against the installed data dir
    paths = resolve_app_paths()
    if paths.wn_db_path.exists():
        console = Console(record=True, width=100)
        rc = run_cli(["lookup", "ephemeral", "--no-history"], console=console)
        assert rc == 0
        out = console.export_text()
        assert "ephemeral" in out
        assert "Open English WordNet" in out
