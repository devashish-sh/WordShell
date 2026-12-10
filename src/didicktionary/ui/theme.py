"""Shared visual styling constants for DiDicktionary's Rich terminal UI."""

from __future__ import annotations

POS_COLORS: dict[str, str] = {
    "noun": "cyan",
    "verb": "green",
    "adjective": "magenta",
    "adverb": "yellow",
    "interjection": "bright_red",
    "preposition": "blue",
    "conjunction": "blue",
    "pronoun": "cyan",
}


def pos_style(pos: str) -> str:
    """Return a Rich style color for a normalized part of speech."""
    return POS_COLORS.get(pos.strip().lower(), "white")
