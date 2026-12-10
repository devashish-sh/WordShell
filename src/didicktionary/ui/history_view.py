"""Rich tables for search history (simple & detailed) and favorites."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.table import Table

from didicktionary.models import FavoriteRecord, HistoryRecord


def build_simple_history_table(records: list[HistoryRecord]) -> Table:
    """Build the default history table containing STRICTLY ONLY `Word` and `Simple Meaning`."""
    table = Table(
        title="Search History",
        box=box.ROUNDED,
        header_style="bold cyan",
        show_lines=False,
    )
    table.add_column("Word", style="bold white", no_wrap=True)
    table.add_column("Simple Meaning", style="white")
    for rec in records:
        table.add_row(rec.word, rec.simple_meaning)
    return table


def render_simple_history(records: list[HistoryRecord], console: Console) -> None:
    """Render the default 2-column search history table (Word + Simple Meaning only)."""
    if not records:
        console.print("[dim]No search history yet. Look up a word to start building history.[/dim]")
        return
    console.print(build_simple_history_table(records))


def build_detailed_history_table(records: list[HistoryRecord]) -> Table:
    """Build the advanced history table for the separate `history-details` command."""
    table = Table(
        title="Detailed Search History",
        box=box.ROUNDED,
        header_style="bold cyan",
        show_lines=False,
    )
    table.add_column("Word", style="bold white", no_wrap=True)
    table.add_column("POS", style="cyan", no_wrap=True)
    table.add_column("IPA", style="bright_cyan")
    table.add_column("Simple Meaning", style="white", min_width=22, ratio=2)
    table.add_column("Fav", justify="center", style="yellow", no_wrap=True)
    table.add_column("Lookups", justify="right", style="green", no_wrap=True)
    table.add_column("Last Looked Up", style="dim")

    for rec in records:
        table.add_row(
            rec.word,
            rec.pos or "-",
            rec.ipa or "-",
            rec.simple_meaning,
            "★" if rec.is_favorite else "",
            str(rec.lookup_count),
            rec.last_looked_up_at,
        )
    return table


def render_detailed_history(records: list[HistoryRecord], console: Console) -> None:
    """Render the advanced history table."""
    if not records:
        console.print("[dim]No search history yet.[/dim]")
        return
    console.print(build_detailed_history_table(records))


def build_favorites_table(records: list[FavoriteRecord]) -> Table:
    """Build the favorites table."""
    table = Table(
        title="Favorites",
        box=box.ROUNDED,
        header_style="bold yellow",
        show_lines=False,
    )
    table.add_column("Word", style="bold white", no_wrap=True)
    table.add_column("Simple Meaning", style="white")
    table.add_column("Note", style="italic yellow")
    table.add_column("Saved At", style="dim", no_wrap=True)
    for rec in records:
        table.add_row(
            rec.word,
            rec.simple_meaning or "-",
            rec.note or "",
            rec.created_at,
        )
    return table


def render_favorites(records: list[FavoriteRecord], console: Console) -> None:
    if not records:
        console.print("[dim]No favorites saved yet. Use `didicktionary fav add <word>`.[/dim]")
        return
    console.print(build_favorites_table(records))
