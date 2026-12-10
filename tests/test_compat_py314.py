"""Python 3.14 compatibility verification tests for `wn`, `rich`, and SQLite FTS5."""

from __future__ import annotations

import sqlite3
import sys

import rich
import wn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from wn import morphy


def test_python_runtime_and_sqlite_fts5() -> None:
    assert sys.version_info >= (3, 10)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE docs USING fts5(content)")
    conn.execute("INSERT INTO docs(content) VALUES ('offline dictionary test')")
    row = conn.execute("SELECT content FROM docs WHERE docs MATCH 'dictionary'").fetchone()
    conn.close()
    assert row is not None and "dictionary" in row[0]


def test_wn_compatibility() -> None:
    assert hasattr(wn, "__version__")
    assert "oewn" in wn.config.index
    assert "2025+" in wn.config.index["oewn"]["versions"]
    assert callable(morphy.morphy)


def test_rich_compatibility() -> None:
    assert rich is not None
    console = Console(record=True, width=80)
    table = Table(title="Compat")
    table.add_column("Word")
    table.add_column("Simple Meaning")
    table.add_row("ephemeral", "Lasting a very short time")
    console.print(Panel(table, title="DiDicktionary"))
    rendered = console.export_text()
    assert "DiDicktionary" in rendered
    assert "ephemeral" in rendered
