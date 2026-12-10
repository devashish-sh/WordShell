"""Interactive terminal REPL environment for WordShell."""

from __future__ import annotations

import contextlib
import difflib
import shlex
from collections.abc import Callable

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from wordshell import __version__
from wordshell.core.orchestrator import LookupOrchestrator, SearchMode
from wordshell.launcher import is_in_spawned_window
from wordshell.providers.oewn_provider import OEWNProvider
from wordshell.storage.user_db import UserDatabase
from wordshell.ui.credits_view import render_credits, render_datasets
from wordshell.ui.history_view import (
    render_detailed_history,
    render_favorites,
    render_simple_history,
)
from wordshell.ui.word_view import render_word_entry

PROMPT_TEXT = "wordshell >> "

REPL_COMMANDS: list[tuple[str, str, str]] = [
    (
        "search <word>",
        "Look up a word (--online, --offline, --kid-mode, --pos <pos>, --all)",
        "search",
    ),
    ("history", "Show previous words and simple meanings (2-column table)", "history"),
    ("history-details", "Show detailed history (POS, IPA, counts, timestamps)", "history-details"),
    ("favorites", "List saved favorite words", "favorites"),
    ("fav add <word>", "Save a word to favorites (optional --note '...')", "fav"),
    ("fav remove <word>", "Remove a word from favorites", "fav"),
    ("datasets", "Show installed offline datasets and versions", "datasets"),
    ("credits", "Display open-source attributions and license info", "credits"),
    ("help", "Show available commands (or `help <command>`)", "help"),
    ("clear", "Clear the terminal screen", "clear"),
    ("exit / quit", "Leave the interactive WordShell environment", "exit"),
]

_KNOWN_COMMAND_NAMES = sorted(
    {
        "search",
        "lookup",
        "history",
        "history-details",
        "favorites",
        "fav",
        "datasets",
        "credits",
        "help",
        "clear",
        "exit",
        "quit",
    }
)

_VALID_POS_VALUES = frozenset({"noun", "verb", "adjective", "adverb", "n", "v", "a", "r"})


def _try_enable_readline() -> None:
    """Enable arrow-key navigation & session history when running in a real TTY."""
    with contextlib.suppress(ImportError):
        import readline  # noqa: F401


class DictionaryREPL:
    """Persistent interactive terminal environment for WordShell."""

    def __init__(
        self,
        *,
        user_db: UserDatabase,
        orchestrator: LookupOrchestrator,
        oewn_provider: OEWNProvider,
        console: Console | None = None,
    ) -> None:
        self.user_db = user_db
        self.orchestrator = orchestrator
        self.oewn_provider = oewn_provider
        self.console = console or Console()

    def render_banner(self) -> None:
        banner = Text()
        banner.append(f"WordShell v{__version__}\n", style="bold bright_cyan")
        banner.append("Your Personal Vocabulary Companion\n", style="italic white")
        banner.append(
            "\nType `search <word>` to look up a word, `help` for commands, or `exit` to quit.",
            style="dim",
        )
        self.console.print(
            Panel(
                banner,
                border_style="cyan",
                padding=(1, 2),
            )
        )
        self.render_help(compact=True)

    def render_help(self, *, topic: str | None = None, compact: bool = False) -> None:
        if topic:
            topic_clean = topic.strip().lower()
            matches = [
                row
                for row in REPL_COMMANDS
                if topic_clean in row[0].lower() or row[2] == topic_clean
            ]
            if not matches:
                self._render_unknown_command(topic_clean)
                return
            table = Table(
                title=f"Help: {topic_clean}",
                box=box.ROUNDED,
                header_style="bold cyan",
            )
            table.add_column("Command", style="bold white", no_wrap=True)
            table.add_column("Description", style="white")
            for cmd, desc, _ in matches:
                table.add_row(cmd, desc)
            self.console.print(table)
            return

        table = Table(
            title="Available Commands" if not compact else None,
            box=box.SIMPLE if compact else box.ROUNDED,
            header_style="bold cyan",
            show_header=not compact,
            pad_edge=not compact,
        )
        table.add_column("Command", style="bold cyan", no_wrap=True)
        table.add_column("Description", style="white")
        for cmd, desc, _ in REPL_COMMANDS:
            table.add_row(cmd, desc)
        self.console.print(table)

    def _render_unknown_command(self, cmd: str) -> None:
        suggestions = difflib.get_close_matches(cmd, _KNOWN_COMMAND_NAMES, n=3, cutoff=0.5)
        msg = Text(f"Unknown command: '{cmd}'.", style="bold yellow")
        if suggestions:
            msg.append(" Did you mean: ", style="white")
            msg.append(", ".join(suggestions), style="bold cyan")
            msg.append("?", style="white")
        msg.append("\nType `help` to see all available commands.", style="dim")
        self.console.print(msg)

    def _handle_search(self, tokens: list[str]) -> None:
        if not tokens:
            self.console.print(
                "[yellow]Usage:[/yellow] search <word> [--online|--offline|--auto] "
                "[--kid-mode] [--pos noun|verb|adjective|adverb] [--all]"
            )
            return

        pos_filter: str | None = None
        show_all = False
        kid_mode = False
        mode: SearchMode = "auto"
        word_parts: list[str] = []

        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "--all":
                show_all = True
                idx += 1
            elif tok == "--kid-mode":
                kid_mode = True
                idx += 1
            elif tok == "--online":
                mode = "online"
                idx += 1
            elif tok == "--offline":
                mode = "offline"
                idx += 1
            elif tok == "--auto":
                mode = "auto"
                idx += 1
            elif tok == "--pos":
                if idx + 1 >= len(tokens):
                    self.console.print(
                        "[yellow]Option `--pos` requires a value "
                        "(noun, verb, adjective, adverb).[/yellow]"
                    )
                    return
                candidate_pos = tokens[idx + 1].lower()
                if candidate_pos not in _VALID_POS_VALUES:
                    self.console.print(
                        f"[yellow]Invalid --pos '{tokens[idx + 1]}'. "
                        "Use noun, verb, adjective, or adverb.[/yellow]"
                    )
                    return
                pos_filter = candidate_pos
                idx += 2
            elif tok.startswith("--pos="):
                candidate_pos = tok.split("=", 1)[1].lower()
                if candidate_pos not in _VALID_POS_VALUES:
                    self.console.print(
                        f"[yellow]Invalid --pos '{candidate_pos}'. "
                        "Use noun, verb, adjective, or adverb.[/yellow]"
                    )
                    return
                pos_filter = candidate_pos
                idx += 1
            elif tok.startswith("-"):
                self.console.print(f"[yellow]Unknown option '{tok}' for search.[/yellow]")
                return
            else:
                word_parts.append(tok)
                idx += 1

        if not word_parts:
            self.console.print(
                "[yellow]Please specify a word to search, e.g. `search bank`.[/yellow]"
            )
            return

        query = " ".join(word_parts)
        entry = self.orchestrator.lookup(
            query,
            pos=pos_filter,
            mode=mode,
            detailed=show_all,
            kid_mode=kid_mode,
        )
        if (
            not entry.found
            and mode == "offline"
            and not any(p.is_available() for p in self.orchestrator.dictionary_providers)
        ):
            self.console.print(
                "[bold yellow]No offline dictionary dataset is installed yet.[/bold yellow]\n"
                "Exit the REPL and run [bold cyan]wordshell setup --lite[/bold cyan] or "
                "[bold cyan]wordshell setup --full[/bold cyan]."
            )
            return
        render_word_entry(entry, self.console, show_all_senses=show_all)

    def _parse_limit_and_clear(self, tokens: list[str]) -> tuple[int, bool] | None:
        limit = 25
        clear_flag = False
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "--clear":
                clear_flag = True
                idx += 1
            elif tok == "--limit":
                if idx + 1 >= len(tokens) or not tokens[idx + 1].isdigit():
                    self.console.print(
                        "[yellow]Option `--limit` expects a positive integer.[/yellow]"
                    )
                    return None
                limit = int(tokens[idx + 1])
                idx += 2
            elif tok.startswith("--limit="):
                val = tok.split("=", 1)[1]
                if not val.isdigit():
                    self.console.print(
                        "[yellow]Option `--limit` expects a positive integer.[/yellow]"
                    )
                    return None
                limit = int(val)
                idx += 1
            else:
                self.console.print(f"[yellow]Unknown option '{tok}'.[/yellow]")
                return None
        return limit, clear_flag

    def _handle_fav(self, tokens: list[str]) -> None:
        if not tokens:
            self.console.print(
                "[yellow]Usage:[/yellow] fav add <word> [--note '...'] "
                "| fav remove <word> | fav list"
            )
            return

        action = tokens[0].lower()
        rest = tokens[1:]

        if action == "list":
            render_favorites(self.user_db.list_favorites(), self.console)
            return

        if action == "add":
            note: str | None = None
            word_parts: list[str] = []
            idx = 0
            while idx < len(rest):
                tok = rest[idx]
                if tok == "--note":
                    if idx + 1 >= len(rest):
                        self.console.print("[yellow]Option `--note` requires text.[/yellow]")
                        return
                    note = rest[idx + 1]
                    idx += 2
                elif tok.startswith("--note="):
                    note = tok.split("=", 1)[1]
                    idx += 1
                else:
                    word_parts.append(tok)
                    idx += 1

            if not word_parts:
                self.console.print("[yellow]Usage:[/yellow] fav add <word> [--note '...']")
                return

            word_str = " ".join(word_parts)
            simple_meaning = ""
            hist = self.user_db.get_history_entry(word_str)
            if hist:
                simple_meaning = hist.simple_meaning
            elif self.oewn_provider.is_available():
                entry = self.orchestrator.lookup(word_str, record_history=False)
                if entry.found and entry.simple_explanation:
                    simple_meaning = entry.simple_explanation.text
                    word_str = entry.headword

            fav = self.user_db.add_favorite(word_str, simple_meaning=simple_meaning, note=note)
            self.console.print(f"[yellow]★ Saved '{fav.word}' to favorites.[/yellow]")
            return

        if action == "remove":
            if not rest:
                self.console.print("[yellow]Usage:[/yellow] fav remove <word>")
                return
            word_str = " ".join(rest)
            if self.user_db.remove_favorite(word_str):
                self.console.print(f"[green]Removed '{word_str}' from favorites.[/green]")
            else:
                self.console.print(f"[yellow]'{word_str}' was not in favorites.[/yellow]")
            return

        self.console.print(
            f"[yellow]Unknown fav action '{action}'. "
            "Use `fav add`, `fav remove`, or `fav list`.[/yellow]"
        )

    def handle_line(self, raw_line: str) -> bool:
        """Execute a single REPL command line. Returns False when the REPL should exit."""
        stripped = raw_line.strip()
        if not stripped:
            return True

        try:
            tokens = shlex.split(stripped)
        except ValueError as exc:
            self.console.print(
                f"[yellow]Could not parse command ({exc}). Check your quotes.[/yellow]"
            )
            return True

        cmd = tokens[0].lower()
        args = tokens[1:]

        if cmd in ("exit", "quit"):
            self.console.print("[dim]Goodbye! Happy learning with WordShell.[/dim]")
            return False

        if cmd == "clear":
            self.console.clear()
            return True

        if cmd == "help":
            self.render_help(topic=args[0] if args else None)
            return True

        if cmd in ("search", "lookup"):
            self._handle_search(args)
            return True

        if cmd == "history":
            parsed = self._parse_limit_and_clear(args)
            if parsed is None:
                return True
            limit, clear_flag = parsed
            if clear_flag:
                deleted = self.user_db.clear_history()
                self.console.print(f"[green]Cleared {deleted} history entries.[/green]")
            else:
                render_simple_history(self.user_db.get_history(limit=limit), self.console)
            return True

        if cmd == "history-details":
            parsed = self._parse_limit_and_clear(args)
            if parsed is None:
                return True
            limit, _ = parsed
            render_detailed_history(self.user_db.get_history(limit=limit), self.console)
            return True

        if cmd == "favorites":
            render_favorites(self.user_db.list_favorites(), self.console)
            return True

        if cmd == "fav":
            self._handle_fav(args)
            return True

        if cmd == "datasets":
            render_datasets(self.user_db.list_datasets(), self.console)
            return True

        if cmd == "credits":
            render_credits(self.user_db.list_datasets(), self.console)
            return True

        self._render_unknown_command(cmd)
        return True

    def run(
        self,
        *,
        input_fn: Callable[[str], str] | None = None,
        show_banner: bool = True,
    ) -> int:
        """Start the persistent interactive REPL loop."""
        if input_fn is None:
            _try_enable_readline()
            reader: Callable[[str], str] = input
        else:
            reader = input_fn

        if show_banner:
            if input_fn is None and is_in_spawned_window():
                self.console.clear()
            self.render_banner()

        while True:
            try:
                line = reader(PROMPT_TEXT)
            except KeyboardInterrupt:
                self.console.print("\n[dim]^C — type 'exit' or 'quit' to leave.[/dim]")
                continue
            except EOFError:
                self.console.print("\n[dim]Goodbye! Happy learning with WordShell.[/dim]")
                return 0

            try:
                should_continue = self.handle_line(line)
            except Exception as exc:
                self.console.print(f"[bold red]Error:[/bold red] {exc}")
                continue

            if not should_continue:
                return 0
