"""argparse CLI entry point for WordShell."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from wordshell import __version__
from wordshell.config import DEFAULT_OEWN_VERSION, AppPaths, resolve_app_paths
from wordshell.launcher import (
    has_gui_display,
    is_in_spawned_window,
    launch_in_new_terminal,
)

if TYPE_CHECKING:
    from rich.console import Console

    from wordshell.core.orchestrator import LookupOrchestrator, SearchMode
    from wordshell.providers.oewn_provider import OEWNProvider
    from wordshell.storage.user_db import UserDatabase

RESERVED_SUBCOMMANDS = frozenset(
    {
        "lookup",
        "search",
        "history",
        "history-details",
        "fav",
        "favorites",
        "setup",
        "datasets",
        "credits",
        "repl",
    }
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wordshell",
        description=(
            "WordShell — Offline-first modular open-source terminal dictionary. "
            "Run with no arguments to open the interactive environment."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override local data directory (default: XDG data dir or WORDSHELL_DATA_DIR).",
    )
    window_group = parser.add_mutually_exclusive_group()
    window_group.add_argument(
        "--new-window",
        action="store_true",
        help="Open interactive WordShell in a fresh terminal window (closes on exit).",
    )
    window_group.add_argument(
        "--inline",
        "--no-window",
        action="store_true",
        dest="inline",
        help="Run interactive WordShell directly in the current terminal.",
    )

    subparsers = parser.add_subparsers(dest="command")

    # lookup (with `search` alias for consistency with the REPL)
    p_lookup = subparsers.add_parser(
        "lookup",
        aliases=["search"],
        help="Look up a word (auto hybrid by default; supports --online and --offline).",
    )
    p_lookup.add_argument("word", nargs="+", help="Word or phrase to look up.")
    mode_group = p_lookup.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--auto",
        action="store_const",
        const="auto",
        dest="mode",
        help="Offline-first with online enrichment and caching (default).",
    )
    mode_group.add_argument(
        "--online",
        action="store_const",
        const="online",
        dest="mode",
        help="Prioritize online dictionary providers with local fallback.",
    )
    mode_group.add_argument(
        "--offline",
        action="store_const",
        const="offline",
        dest="mode",
        help="Use only local databases and cached results (never make network requests).",
    )
    p_lookup.set_defaults(mode="auto")
    p_lookup.add_argument(
        "--pos",
        choices=["noun", "verb", "adjective", "adverb", "n", "v", "a", "r"],
        default=None,
        help="Filter meanings by part of speech.",
    )
    p_lookup.add_argument(
        "--all",
        action="store_true",
        dest="show_all",
        help="Display all senses per part of speech without truncation.",
    )
    p_lookup.add_argument(
        "--kid-mode",
        action="store_true",
        help="Filter out adult, vulgar, derogatory, violent, and age-inappropriate content.",
    )
    p_lookup.add_argument(
        "--no-history",
        action="store_true",
        help="Do not record this lookup in search history.",
    )
    p_lookup.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass the local lookup cache and query providers directly.",
    )

    # history (STRICTLY ONLY Word and Simple Meaning columns)
    p_hist = subparsers.add_parser(
        "history",
        help="Show search history table (Word and Simple Meaning only).",
    )
    p_hist.add_argument("--limit", type=int, default=25, help="Maximum rows to display.")
    p_hist.add_argument("--clear", action="store_true", help="Clear all search history.")

    # history-details (separate command for advanced history info)
    p_hdet = subparsers.add_parser(
        "history-details",
        help="Show detailed search history (POS, IPA, favorites, lookup counts, timestamps).",
    )
    p_hdet.add_argument("--limit", type=int, default=25, help="Maximum rows to display.")

    # fav
    p_fav = subparsers.add_parser("fav", help="Manage favorite words.")
    fav_sub = p_fav.add_subparsers(dest="fav_action", required=True)

    p_fav_add = fav_sub.add_parser("add", help="Add a word to favorites.")
    p_fav_add.add_argument("word", nargs="+", help="Word to bookmark.")
    p_fav_add.add_argument("--note", type=str, default=None, help="Optional personal note.")

    p_fav_rm = fav_sub.add_parser("remove", help="Remove a word from favorites.")
    p_fav_rm.add_argument("word", nargs="+", help="Word to remove from favorites.")

    fav_sub.add_parser("list", help="List all favorite words.")

    # favorites (one-shot shortcut matching REPL `favorites`)
    subparsers.add_parser("favorites", help="List all favorite words.")

    # repl (explicit interactive mode)
    subparsers.add_parser("repl", help="Start the interactive WordShell environment.")

    # setup
    p_setup = subparsers.add_parser(
        "setup",
        help="Download, verify, and install offline dictionary datasets.",
    )
    p_setup.add_argument(
        "--lite",
        action="store_true",
        default=False,
        help="Install Lite offline dataset (Open English WordNet only).",
    )
    p_setup.add_argument(
        "--full",
        action="store_true",
        default=False,
        help="Install Full offline stack (OEWN + Kaikki English + Tatoeba English).",
    )
    p_setup.add_argument(
        "--dataset",
        choices=["oewn", "kaikki", "tatoeba", "all"],
        default=None,
        help="Install or update a specific dataset (oewn, kaikki, tatoeba, or all).",
    )
    p_setup.add_argument(
        "--oewn-version",
        default=DEFAULT_OEWN_VERSION,
        help=f"Open English WordNet version to install (default: {DEFAULT_OEWN_VERSION}).",
    )
    p_setup.add_argument(
        "--kaikki-file",
        type=Path,
        default=None,
        help="Optional local Kaikki English .jsonl or .jsonl.gz file to index offline.",
    )
    p_setup.add_argument(
        "--tatoeba-file",
        type=Path,
        default=None,
        help="Optional local Tatoeba eng_sentences_detailed.tsv(.bz2) file to index offline.",
    )
    p_setup.add_argument(
        "--sha256",
        default=None,
        help="Optional expected SHA-256 digest to enforce during archive verification.",
    )
    p_setup.add_argument(
        "--force",
        action="store_true",
        help="Force re-download and safe atomic rebuild of the dataset.",
    )

    # datasets
    subparsers.add_parser("datasets", help="Show installed offline datasets and versions.")

    # credits
    subparsers.add_parser("credits", help="Display attribution and license documentation.")

    return parser


def _normalize_argv(argv: list[str]) -> list[str]:
    """Allow `wordshell <word>` as a direct shortcut for `wordshell lookup <word>`."""
    if not argv:
        return argv

    # Find first positional token after global options (e.g., --data-dir PATH).
    idx = 0
    while idx < len(argv):
        token = argv[idx]
        if token in ("-h", "--help", "--version"):
            return argv
        if token in ("--inline", "--no-window", "--new-window"):
            idx += 1
            continue
        if token == "--data-dir":
            idx += 2
            continue
        if token.startswith("--data-dir="):
            idx += 1
            continue
        if token.startswith("-"):
            return argv
        # First positional argument found.
        if token not in RESERVED_SUBCOMMANDS:
            return argv[:idx] + ["lookup"] + argv[idx:]
        return argv
    return argv


def _open_user_db(paths: AppPaths) -> UserDatabase:
    from wordshell.storage.user_db import UserDatabase

    paths.ensure_directories()
    return UserDatabase(paths.user_db_path)


def _build_runtime(
    paths: AppPaths,
    *,
    include_online: bool = True,
) -> tuple[UserDatabase, LookupOrchestrator, OEWNProvider]:
    from wordshell.core.orchestrator import LookupOrchestrator
    from wordshell.providers.kaikki_provider import KaikkiProvider
    from wordshell.providers.oewn_provider import OEWNProvider
    from wordshell.providers.tatoeba_provider import TatoebaProvider

    user_db = _open_user_db(paths)
    oewn_meta = user_db.get_dataset_meta("oewn")
    kaikki_meta = user_db.get_dataset_meta("kaikki")
    tatoeba_meta = user_db.get_dataset_meta("tatoeba")

    oewn = OEWNProvider(
        paths.wn_dir,
        version_hint=oewn_meta.version if oewn_meta else DEFAULT_OEWN_VERSION,
    )
    kaikki = KaikkiProvider(
        paths.kaikki_db_path,
        version_hint=kaikki_meta.version if kaikki_meta else "",
    )
    tatoeba = TatoebaProvider(
        paths.tatoeba_db_path,
        version_hint=tatoeba_meta.version if tatoeba_meta else "",
    )

    online_dict_providers = []
    online_ex_providers = []
    online_cache = None
    if include_online or paths.online_cache_db_path.exists():
        from wordshell.providers.online.free_dictionary import FreeDictionaryOnlineProvider
        from wordshell.providers.online.simple_wiktionary import SimpleWiktionaryOnlineProvider
        from wordshell.providers.online.tatoeba_api import TatoebaOnlineProvider
        from wordshell.providers.online.wiktionary_api import WiktionaryOnlineProvider
        from wordshell.storage.online_cache import OnlineCacheDatabase

        online_cache = OnlineCacheDatabase(paths.online_cache_db_path)
        online_dict_providers = [
            FreeDictionaryOnlineProvider(),
            WiktionaryOnlineProvider(),
            SimpleWiktionaryOnlineProvider(),
        ]
        online_ex_providers = [
            TatoebaOnlineProvider(),
        ]

    orchestrator = LookupOrchestrator(
        dictionary_providers=[oewn, kaikki],
        example_providers=[tatoeba],
        online_dictionary_providers=online_dict_providers,
        online_example_providers=online_ex_providers,
        online_cache=online_cache,
        user_db=user_db,
    )
    return user_db, orchestrator, oewn


def run_cli(
    argv: list[str] | None = None,
    *,
    console: Console | None = None,
    input_fn=None,
) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    args = parser.parse_args(_normalize_argv(raw_args)) if raw_args else parser.parse_args([])
    paths = resolve_app_paths(data_dir=args.data_dir)

    if console is None:
        from rich.console import Console as RichConsole

        console = RichConsole()

    if args.command is None or args.command == "repl":
        should_spawn_window = (
            not args.inline
            and not is_in_spawned_window()
            and input_fn is None
            and (args.new_window or (sys.stdin.isatty() and has_gui_display()))
        )
        if should_spawn_window:
            target_cmd = [sys.executable, "-m", "wordshell", "--inline"]
            if args.data_dir is not None:
                target_cmd.extend(["--data-dir", str(args.data_dir)])
            if launch_in_new_terminal(target_cmd, title="WordShell"):
                return 0

        from wordshell.repl import DictionaryREPL

        user_db, orchestrator, oewn = _build_runtime(paths, include_online=True)
        repl = DictionaryREPL(
            user_db=user_db,
            orchestrator=orchestrator,
            oewn_provider=oewn,
            console=console,
        )
        return repl.run(input_fn=input_fn)

    if args.command == "setup":
        from wordshell.ingestion.dataset_manager import DatasetError
        from wordshell.ingestion.kaikki_setup import setup_kaikki
        from wordshell.ingestion.oewn_setup import setup_oewn
        from wordshell.ingestion.tatoeba_setup import setup_tatoeba

        user_db = _open_user_db(paths)
        targets: list[str]
        if args.dataset == "all" or args.full:
            targets = ["oewn", "kaikki", "tatoeba"]
        elif args.dataset is not None:
            targets = [args.dataset]
        elif args.kaikki_file is not None or args.tatoeba_file is not None:
            targets = []
            if args.kaikki_file is not None:
                targets.append("kaikki")
            if args.tatoeba_file is not None:
                targets.append("tatoeba")
        else:
            targets = ["oewn"]

        sha_for_single = args.sha256 if len(targets) == 1 else None
        try:
            for target in targets:
                if target == "oewn":
                    meta = setup_oewn(
                        paths,
                        user_db,
                        version=args.oewn_version,
                        expected_sha256=sha_for_single,
                        force=args.force,
                        console=console,
                    )
                    console.print(
                        f"[bold green]Installed Open English WordNet ({meta.version})[/bold green] "
                        f"— {meta.entry_count:,} synsets verified ({meta.license_name})."
                    )
                elif target == "kaikki":
                    meta = setup_kaikki(
                        paths,
                        user_db,
                        local_file=args.kaikki_file,
                        expected_sha256=sha_for_single,
                        force=args.force,
                        console=console,
                    )
                    console.print(
                        f"[bold green]Installed Kaikki English ({meta.version})[/bold green] "
                        f"— {meta.entry_count:,} entries indexed ({meta.license_name})."
                    )
                elif target == "tatoeba":
                    meta = setup_tatoeba(
                        paths,
                        user_db,
                        local_file=args.tatoeba_file,
                        expected_sha256=sha_for_single,
                        force=args.force,
                        console=console,
                    )
                    console.print(
                        f"[bold green]Installed Tatoeba English ({meta.version})[/bold green] "
                        f"— {meta.entry_count:,} sentences indexed ({meta.license_name})."
                    )
        except DatasetError as exc:
            console.print(f"[bold red]Setup failed:[/bold red] {exc}")
            return 1
        return 0

    if args.command in ("lookup", "search"):
        from wordshell.ui.word_view import render_word_entry

        search_mode: SearchMode = args.mode
        _, orchestrator, _ = _build_runtime(paths, include_online=(search_mode != "offline"))
        if search_mode == "offline" and not any(
            p.is_available() for p in orchestrator.dictionary_providers
        ):
            # In offline mode, allow cached online entries if present; otherwise inform user.
            query_preview = " ".join(args.word)
            entry = orchestrator.lookup(
                query_preview,
                pos=args.pos,
                mode="offline",
                record_history=not args.no_history,
                use_cache=not args.no_cache,
                detailed=args.show_all,
                kid_mode=args.kid_mode,
            )
            if not entry.found:
                console.print(
                    "[bold yellow]No offline dictionary dataset is installed yet.[/bold yellow]\n"
                    "Run [bold cyan]wordshell setup --lite[/bold cyan] (OEWN) or "
                    "[bold cyan]wordshell setup --full[/bold cyan] (OEWN + Kaikki + Tatoeba)."
                )
                return 2
            render_word_entry(entry, console, show_all_senses=args.show_all)
            return 0

        query = " ".join(args.word)
        entry = orchestrator.lookup(
            query,
            pos=args.pos,
            mode=search_mode,
            record_history=not args.no_history,
            use_cache=not args.no_cache,
            detailed=args.show_all,
            kid_mode=args.kid_mode,
        )
        render_word_entry(entry, console, show_all_senses=args.show_all)
        return 0 if entry.found else 1

    if args.command == "history":
        from wordshell.ui.history_view import render_simple_history

        user_db = _open_user_db(paths)
        if args.clear:
            deleted = user_db.clear_history()
            console.print(f"[green]Cleared {deleted} history entries.[/green]")
            return 0
        records = user_db.get_history(limit=args.limit)
        render_simple_history(records, console)
        return 0

    if args.command == "history-details":
        from wordshell.ui.history_view import render_detailed_history

        user_db = _open_user_db(paths)
        records = user_db.get_history(limit=args.limit)
        render_detailed_history(records, console)
        return 0

    if args.command == "fav":
        from wordshell.ui.history_view import render_favorites

        user_db = _open_user_db(paths)
        if args.fav_action == "list":
            render_favorites(user_db.list_favorites(), console)
            return 0
        word_str = " ".join(args.word)
        if args.fav_action == "add":
            simple_meaning = ""
            hist = user_db.get_history_entry(word_str)
            if hist:
                simple_meaning = hist.simple_meaning
            else:
                _, orchestrator, oewn = _build_runtime(paths, include_online=False)
                if oewn.is_available():
                    entry = orchestrator.lookup(word_str, mode="offline", record_history=False)
                    if entry.found and entry.simple_explanation:
                        simple_meaning = entry.simple_explanation.text
                        word_str = entry.headword
            fav = user_db.add_favorite(word_str, simple_meaning=simple_meaning, note=args.note)
            console.print(f"[yellow]★ Saved '{fav.word}' to favorites.[/yellow]")
            return 0
        if args.fav_action == "remove":
            removed = user_db.remove_favorite(word_str)
            if removed:
                console.print(f"[green]Removed '{word_str}' from favorites.[/green]")
                return 0
            console.print(f"[yellow]'{word_str}' was not in favorites.[/yellow]")
            return 1

    if args.command == "favorites":
        from wordshell.ui.history_view import render_favorites

        user_db = _open_user_db(paths)
        render_favorites(user_db.list_favorites(), console)
        return 0

    if args.command == "datasets":
        from wordshell.ui.credits_view import render_datasets

        user_db = _open_user_db(paths)
        render_datasets(user_db.list_datasets(), console)
        return 0

    if args.command == "credits":
        from wordshell.ui.credits_view import render_credits

        user_db = _open_user_db(paths)
        render_credits(user_db.list_datasets(), console)
        return 0

    parser.print_help()
    return 0


def main() -> int:
    return run_cli()
