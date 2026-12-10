"""Rich views for installed datasets and license/attribution documentation."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from wordshell.core.attribution import APP_ATTRIBUTION, LIBRARY_ATTRIBUTIONS
from wordshell.models import DatasetMeta


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KiB"
    return f"{num_bytes / (1024 * 1024):.1f} MiB"


def render_datasets(datasets: list[DatasetMeta], console: Console) -> None:
    """Render installed offline datasets with version, license, and checksum details."""
    if not datasets:
        console.print(
            "[yellow]No offline datasets installed yet. "
            "Run `wordshell setup --lite` (OEWN) or `wordshell setup --full` "
            "(OEWN + Kaikki + Tatoeba).[/yellow]"
        )
        return

    table = Table(title="Installed Offline Datasets", box=box.ROUNDED, header_style="bold cyan")
    table.add_column("Dataset", style="bold white", no_wrap=True)
    table.add_column("Version", style="cyan", no_wrap=True)
    table.add_column("License", style="green", no_wrap=True)
    table.add_column("Entries", justify="right", no_wrap=True)
    table.add_column("Size", justify="right", no_wrap=True)
    table.add_column("SHA-256", style="dim")
    table.add_column("Installed", style="dim")

    for ds in datasets:
        digest_short = ds.checksum_sha256[:10] + "…" if ds.checksum_sha256 else "-"
        table.add_row(
            ds.name,
            ds.version,
            ds.license_name,
            f"{ds.entry_count:,}",
            _fmt_size(ds.size_bytes),
            digest_short,
            ds.installed_at[:10],
        )
    console.print(table)


def render_credits(datasets: list[DatasetMeta], console: Console) -> None:
    """Render full application, library, and dataset attribution & license info."""
    header = Text()
    header.append(f"{APP_ATTRIBUTION.source_name}\n", style="bold cyan")
    header.append(
        f"License: {APP_ATTRIBUTION.license_name} ({APP_ATTRIBUTION.license_url})\n", style="white"
    )
    header.append(APP_ATTRIBUTION.notes, style="dim")
    console.print(Panel(header, title="[bold]Application License[/bold]", border_style="cyan"))

    lib_table = Table(title="Open-Source Libraries", box=box.ROUNDED, header_style="bold green")
    lib_table.add_column("Library", style="bold white")
    lib_table.add_column("License", style="green", no_wrap=True)
    lib_table.add_column("Repository / Role", style="dim")
    for lib in LIBRARY_ATTRIBUTIONS:
        lib_table.add_row(lib.source_name, lib.license_name, f"{lib.source_url} — {lib.notes}")
    console.print(lib_table)

    ds_table = Table(
        title="Linguistic Datasets & Attribution", box=box.ROUNDED, header_style="bold magenta"
    )
    ds_table.add_column("Dataset", style="bold white")
    ds_table.add_column("Version", style="cyan", no_wrap=True)
    ds_table.add_column("License", style="green")
    ds_table.add_column("Source & License URL", style="dim")

    if datasets:
        for ds in datasets:
            ds_table.add_row(
                ds.name,
                ds.version,
                ds.license_name,
                f"{ds.source_url}\n{ds.license_url}",
            )
    else:
        ds_table.add_row(
            "Open English WordNet (not yet installed)",
            "-",
            "CC BY 4.0",
            "https://github.com/globalwordnet/english-wordnet\nhttps://creativecommons.org/licenses/by/4.0/",
        )
        ds_table.add_row(
            "Kaikki.org / Wiktionary (not yet installed)",
            "-",
            "CC BY-SA 4.0 & GFDL",
            "https://kaikki.org/dictionary/English/\nhttps://creativecommons.org/licenses/by-sa/4.0/",
        )
        ds_table.add_row(
            "Tatoeba English (not yet installed)",
            "-",
            "CC BY 2.0 FR",
            "https://tatoeba.org/\nhttps://creativecommons.org/licenses/by/2.0/fr/",
        )
    console.print(ds_table)
    console.print(
        Text(
            "Policy: Each dataset is stored in its own local SQLite database and composed only "
            "at runtime; WordShell never redistributes merged derivative databases.",
            style="dim italic",
        )
    )
