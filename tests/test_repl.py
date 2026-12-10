"""Tests for the interactive DiDicktionary v0.2 REPL and backward-compatible CLI."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console

from didicktionary.cli import run_cli
from didicktionary.core.orchestrator import LookupOrchestrator
from didicktionary.providers.oewn_provider import OEWNProvider
from didicktionary.repl import DictionaryREPL
from didicktionary.storage.user_db import UserDatabase
from tests.conftest import FakeDictionaryProvider, FakeTatoebaProvider


def _make_repl(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
    fake_tatoeba: FakeTatoebaProvider,
    console: Console,
) -> DictionaryREPL:
    orch = LookupOrchestrator(
        dictionary_providers=[fake_provider],
        example_providers=[fake_tatoeba],
        user_db=user_db,
    )
    return DictionaryREPL(
        user_db=user_db,
        orchestrator=orch,
        oewn_provider=fake_provider,  # type: ignore[arg-type]
        console=console,
    )


def test_repl_full_interactive_session_commands(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
    fake_tatoeba: FakeTatoebaProvider,
) -> None:
    console = Console(record=True, width=100)
    repl = _make_repl(user_db, fake_provider, fake_tatoeba, console)

    scripted_inputs = iter(
        [
            "search bank",
            "history",
            "history-details",
            'fav add bank --note "river or money"',
            "favorites",
            "fav remove bank",
            "credits",
            "help",
            "help search",
            "clear",
            "exit",
        ]
    )

    rc = repl.run(input_fn=lambda _prompt: next(scripted_inputs))
    assert rc == 0

    output = console.export_text()
    assert "DiDicktionary v1.0.0" in output
    assert "Your Personal Vocabulary Companion" in output
    assert "Bank" in output
    assert "Search History" in output
    assert "Detailed Search History" in output
    assert "river or money" in output
    assert "Removed 'bank' from favorites." in output
    assert "Goodbye!" in output


def test_repl_handles_invalid_commands_ctrl_c_and_ctrl_d(
    user_db: UserDatabase,
    fake_provider: FakeDictionaryProvider,
    fake_tatoeba: FakeTatoebaProvider,
) -> None:
    console = Console(record=True, width=100)
    repl = _make_repl(user_db, fake_provider, fake_tatoeba, console)

    events: list[object] = [
        "",  # blank line ignored
        "serch bank",  # typo -> suggests `search`
        "search",  # missing argument -> graceful usage hint
        'fav add "unclosed quote',  # bad shell quoting -> handled gracefully
        KeyboardInterrupt(),  # Ctrl+C -> stays alive!
        "quit",  # clean exit
    ]
    it = iter(events)

    def _reader(_prompt: str) -> str:
        ev = next(it)
        if isinstance(ev, BaseException):
            raise ev
        return str(ev)

    rc = repl.run(input_fn=_reader, show_banner=False)
    assert rc == 0
    out = console.export_text()
    assert "Unknown command: 'serch'" in out
    assert "search" in out
    assert "Usage:" in out
    assert "Check your quotes" in out
    assert "^C" in out
    assert "Goodbye!" in out

    # Also test Ctrl+D (EOFError) exits cleanly with code 0.
    console_eof = Console(record=True, width=100)
    repl_eof = _make_repl(user_db, fake_provider, fake_tatoeba, console_eof)

    def _eof_reader(_prompt: str) -> str:
        raise EOFError

    assert repl_eof.run(input_fn=_eof_reader, show_banner=False) == 0
    assert "Goodbye!" in console_eof.export_text()


def test_cli_no_args_launches_repl_and_preserves_one_shot_commands(tmp_path: Path) -> None:
    data_dir = tmp_path / "repl_cli_data"
    console = Console(record=True, width=100)

    # Launching CLI with no args (`dictionary`) enters the REPL!
    rc = run_cli(
        ["--data-dir", str(data_dir)],
        console=console,
        input_fn=lambda _p: "exit",
    )
    assert rc == 0
    out = console.export_text()
    assert "DiDicktionary v1.0.0" in out
    assert "Your Personal Vocabulary Companion" in out

    # One-shot `favorites` command also works cleanly.
    c_fav = Console(record=True, width=100)
    assert run_cli(["--data-dir", str(data_dir), "favorites"], console=c_fav) == 0

    # Ensure OEWNProvider class remains intact and untouched for backward compatibility.
    assert OEWNProvider(data_dir / "datasets" / "wn").is_available() is False
