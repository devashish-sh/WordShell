"""Restrained visual styling constants for WordShell's Rich terminal UI."""

from __future__ import annotations

# Restrained primary palette for minimal terminal typography.
STYLE_WORD_HEADING = "bold blue"
STYLE_SECTION_HEADING = "dim bold"
STYLE_SUBHEADING = "dim"
STYLE_CONTEXT_TITLE = "bold"
STYLE_SEPARATOR = "dim"
STYLE_DEFINITION = ""
STYLE_ORIGINAL_DEFINITION = ""
STYLE_EXAMPLE = "italic"
STYLE_SOURCE = "dim"

POS_COLORS: dict[str, str] = {
    "noun": "blue",
    "verb": "blue",
    "adjective": "blue",
    "adverb": "blue",
    "interjection": "blue",
    "preposition": "blue",
    "conjunction": "blue",
    "pronoun": "blue",
}


def pos_style(pos: str) -> str:
    """Return a restrained Rich style color for a normalized part of speech."""
    return POS_COLORS.get(pos.strip().lower(), "")
