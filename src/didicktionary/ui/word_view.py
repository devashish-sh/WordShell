"""Rich terminal rendering for DiDicktionary v0.2.1 — single-panel document layout.

Design rules:
- Exactly ONE outer Rich Panel surrounds the entire word entry.
- Zero nested panels and zero individually boxed sections.
- Clear editorial typography hierarchy using Text, Group, padding, and one
  borderless-frame Rich Table (`box.SIMPLE_HEAD`) for sense-specific related words.
- Ordinary bullet points (`- `) for additional examples.
- Strict per-sense isolation: meanings, examples, and related words are never
  cross-contaminated across unrelated senses.
"""

from __future__ import annotations

import re

from rich import box
from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from didicktionary.core.pronunciation import format_ipa_pronunciation
from didicktionary.core.simplifier import generate_meaning_label, simplify_sense_definition
from didicktionary.models import Example, Pronunciation, Sense, WordEntry
from didicktionary.ui.theme import pos_style

# Human-friendly domain labels for WordNet lexicographer files (lexfile).
_LEXFILE_LABELS: dict[str, str] = {
    "noun.act": "Action / Activity",
    "noun.animal": "Animal / Biology",
    "noun.artifact": "Artifact / Object",
    "noun.attribute": "Attribute / Quality",
    "noun.body": "Anatomy / Body",
    "noun.cognition": "Thought / Concept",
    "noun.communication": "Communication",
    "noun.event": "Event",
    "noun.feeling": "Emotion / Feeling",
    "noun.food": "Food & Drink",
    "noun.group": "Organization / Group",
    "noun.location": "Location / Geography",
    "noun.motive": "Motivation",
    "noun.object": "Natural / Physical Feature",
    "noun.person": "Person / Role",
    "noun.phenomenon": "Natural Phenomenon",
    "noun.plant": "Plant / Botany",
    "noun.possession": "Possession / Finance",
    "noun.process": "Process",
    "noun.quantity": "Quantity / Measure",
    "noun.relation": "Relationship",
    "noun.shape": "Shape / Form",
    "noun.state": "State / Condition",
    "noun.substance": "Substance / Material",
    "noun.time": "Time",
    "verb.body": "Bodily Action",
    "verb.change": "Change / Transformation",
    "verb.cognition": "Mental Action",
    "verb.communication": "Communication",
    "verb.competition": "Competition",
    "verb.consumption": "Consumption",
    "verb.contact": "Physical Contact",
    "verb.creation": "Creation",
    "verb.emotion": "Emotion",
    "verb.motion": "Motion / Movement",
    "verb.perception": "Perception",
    "verb.possession": "Finance / Possession",
    "verb.social": "Social Activity",
    "verb.stative": "State / Relation",
    "verb.weather": "Weather",
    "adj.all": "Descriptive",
    "adj.pert": "Relational",
    "adv.all": "Adverbial",
}


def _highlight_term(sentence: str, word: str, lemma: str) -> Text:
    """Highlight whole-word occurrences of the looked-up term inside an example."""
    terms = sorted({t for t in (word.strip(), lemma.strip()) if t}, key=len, reverse=True)
    text = Text(sentence)
    if not terms:
        return text

    stems: set[str] = set()
    for term in terms:
        stems.add(re.escape(term))
        if len(term) >= 4 and term.lower().endswith("e"):
            stems.add(re.escape(term[:-1]))
    pattern = re.compile(
        rf"\b(?:{'|'.join(sorted(stems, key=len, reverse=True))})(?:s|es|ed|d|ing|er|est|ly)?\b",
        re.IGNORECASE,
    )
    for match in pattern.finditer(sentence):
        text.stylize("bold bright_yellow", match.start(), match.end())
    return text


def _format_example_credit(example: Example) -> str:
    if example.author:
        return f"{example.source} (@{example.author}, {example.license_name})"
    return f"{example.source} ({example.license_name})"


def _normalize_pronunciation(pron: Pronunciation) -> Pronunciation:
    if pron.respelling or not pron.ipa:
        return pron
    fmt = format_ipa_pronunciation(pron.ipa)
    return Pronunciation(
        ipa=pron.ipa,
        variety=pron.variety,
        notation=pron.notation,
        source=pron.source,
        respelling=fmt.respelling,
        syllables=fmt.syllables,
        syllable_count=fmt.syllable_count,
    )


def _format_domain(lexfile: str | None) -> str:
    if not lexfile:
        return ""
    if lexfile in _LEXFILE_LABELS:
        return _LEXFILE_LABELS[lexfile]
    return lexfile.split(".")[-1].replace("_", " ").title()


def _collect_sense_related_terms(sense: Sense, limit: int = 7) -> str:
    """Build a concise, strictly sense-specific related-words summary."""
    rel = sense.relations
    ordered_pool = rel.synonyms + rel.similar + rel.hyponyms + rel.hypernyms + rel.derivations
    seen: set[str] = set()
    chosen: list[str] = []
    for term in ordered_pool:
        key = term.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        chosen.append(term.strip())
        if len(chosen) >= limit:
            break

    parts: list[str] = []
    if chosen:
        parts.append(", ".join(chosen))
    if rel.antonyms:
        ant_list = ", ".join(rel.antonyms[:3])
        parts.append(f"opp: {ant_list}")
    return " · ".join(parts)


def build_word_panel(
    entry: WordEntry,
    *,
    show_all_senses: bool = False,
    max_senses_per_pos: int = 3,
) -> Panel:
    """Build the single outer Rich Panel representing a complete dictionary entry."""
    if not entry.found:
        body = Text(f"No offline entry found for '{entry.query}'.", style="yellow")
        if entry.suggestions:
            body.append("\n\nDid you mean: ", style="bold white")
            body.append(", ".join(entry.suggestions), style="cyan")
        return Panel(
            body,
            title="[bold]DiDicktionary[/bold]",
            border_style="yellow",
            padding=(1, 2),
        )

    blocks: list[RenderableType] = []

    # ------------------------------------------------------------------
    # 1. Word Header (Typography, POS, IPA, Respelling, Syllables)
    # ------------------------------------------------------------------
    title_block = Text()
    display_word = entry.headword[0].upper() + entry.headword[1:] if entry.headword else ""
    title_block.append(display_word, style="bold bright_white")
    if entry.lemma and entry.lemma.lower() != entry.headword.lower():
        title_block.append(f"  (lemma: {entry.lemma})", style="dim cyan")
    if entry.is_favorite:
        title_block.append("   ★ Favorite", style="bold yellow")

    pos_list = list(entry.senses_by_pos().keys())
    if pos_list:
        title_block.append("\n")
        for idx, pos in enumerate(pos_list):
            if idx > 0:
                title_block.append(" · ", style="dim")
            title_block.append(pos.upper(), style=f"bold {pos_style(pos)}")

    if entry.pronunciations:
        prons = [_normalize_pronunciation(p) for p in entry.pronunciations[:4]]
        ipa_parts: list[str] = []
        for p in prons:
            ipa_val = p.ipa if (p.ipa.startswith("/") and p.ipa.endswith("/")) else f"/{p.ipa}/"
            ipa_parts.append(f"{p.variety} {ipa_val}" if p.variety else ipa_val)
        title_block.append("\n\n")
        title_block.append("  ·  ".join(ipa_parts), style="bold bright_cyan")

        primary = prons[0]
        pron_meta: list[str] = []
        if primary.respelling:
            pron_meta.append(primary.respelling)
        if primary.syllable_count == 1:
            pron_meta.append("One syllable")
        elif primary.syllable_count > 1:
            division = " · ".join(primary.syllables)
            pron_meta.append(f"{primary.syllable_count} syllables ({division})")

        if pron_meta:
            title_block.append("\nPronunciation: ", style="bold dim")
            title_block.append(" · ".join(pron_meta), style="bright_green")
    else:
        title_block.append("\n\nPronunciation: ", style="bold dim")
        title_block.append("IPA not available in current offline dataset", style="dim italic")

    if entry.is_favorite and entry.favorite_note:
        title_block.append("\nNote: ", style="bold yellow")
        title_block.append(entry.favorite_note, style="italic yellow")

    blocks.append(title_block)

    # ------------------------------------------------------------------
    # 2. Separately Grouped Representations of the Same Word
    # ------------------------------------------------------------------
    grouped = entry.senses_by_pos()
    visible_senses: list[Sense] = []
    hidden_count = 0
    for _pos, pos_senses in grouped.items():
        if show_all_senses:
            visible_senses.extend(pos_senses)
        else:
            visible_senses.extend(pos_senses[:max_senses_per_pos])
            hidden_count += max(0, len(pos_senses) - max_senses_per_pos)

    blocks.append(Text(""))
    blocks.append(Rule(style="dim"))

    section_heading = Text()
    if len(entry.senses) > 1:
        section_heading.append("Other representations of the same word", style="bold bright_white")
        if hidden_count > 0:
            section_heading.append(
                f"  (showing {len(visible_senses)} of {len(entry.senses)} distinct meanings)",
                style="dim",
            )
    else:
        section_heading.append("Meaning", style="bold bright_white")
    blocks.append(section_heading)

    for idx, sense in enumerate(visible_senses, start=1):
        color = pos_style(sense.pos)
        label = sense.meaning_label or generate_meaning_label(sense)
        simple = sense.simple_explanation or simplify_sense_definition(sense)
        domain = _format_domain(sense.lexfile)

        sense_text = Text()
        sense_text.append("\n")
        sense_text.append(f"{idx:02d}. {display_word} — {label}", style="bold bright_white")
        sense_text.append(f"  ({sense.sense_id})", style="dim")

        sense_text.append("\n")
        sense_text.append(sense.pos.title(), style=f"bold {color}")
        if domain:
            sense_text.append(f" · {domain}", style="dim")

        # Beginner-friendly simple explanation
        sense_text.append("\n")
        sense_text.append(simple, style="white")

        # Original dictionary definition preserved verbatim
        sense_text.append("\nOriginal: ", style="dim bold")
        sense_text.append(sense.original_definition, style="dim")
        sense_text.append(f"  [{sense.source}]", style="dim")

        # Sense-specific contextual example (never borrowed from unrelated senses)
        sense_text.append("\nExample: ", style="bold yellow")
        if sense.contextual_example is not None:
            sense_text.append_text(
                _highlight_term(sense.contextual_example.text, entry.headword, entry.lemma)
            )
            sense_text.append(
                f"  — {_format_example_credit(sense.contextual_example)}",
                style="dim",
            )
        else:
            sense_text.append(
                "No contextual example available for this meaning.",
                style="dim italic",
            )

        blocks.append(sense_text)

    if hidden_count > 0:
        blocks.append(
            Text(
                f"\n… {hidden_count} additional distinct meaning(s) available. "
                "Use --all or --pos <part_of_speech> to view more.",
                style="dim italic",
            )
        )

    # ------------------------------------------------------------------
    # 3. Related Words (Clean Borderless-Frame Table — Strictly Per-Sense)
    # ------------------------------------------------------------------
    related_rows: list[tuple[str, str]] = []
    for idx, sense in enumerate(visible_senses, start=1):
        terms_str = _collect_sense_related_terms(sense)
        if not terms_str:
            continue
        label = sense.meaning_label or generate_meaning_label(sense)
        meaning_col = f"{idx:02d}. {label} ({sense.pos})"
        related_rows.append((meaning_col, terms_str))

    if related_rows:
        blocks.append(Text(""))
        blocks.append(Rule(style="dim"))
        blocks.append(Text("Related words", style="bold magenta"))

        rel_table = Table(
            box=box.SIMPLE_HEAD,
            expand=True,
            pad_edge=False,
            header_style="bold cyan",
        )
        rel_table.add_column("Meaning", style="bold white", ratio=2, min_width=18)
        rel_table.add_column("Related words", style="white", ratio=3, min_width=20)
        for meaning_col, terms_str in related_rows:
            rel_table.add_row(meaning_col, terms_str)
        blocks.append(rel_table)

    # ------------------------------------------------------------------
    # 4. More Examples (Ordinary Bullet Points — Sense-Attributed)
    # ------------------------------------------------------------------
    more_bullets: list[tuple[int, Example]] = []
    for idx, sense in enumerate(visible_senses, start=1):
        for ex in sense.more_examples[:3]:
            more_bullets.append((idx, ex))

    if more_bullets:
        blocks.append(Text(""))
        blocks.append(Rule(style="dim"))
        more_block = Text()
        more_block.append("More examples\n", style="bold cyan")
        for idx, ex in more_bullets:
            more_block.append("- ", style="bold cyan")
            more_block.append_text(_highlight_term(ex.text, entry.headword, entry.lemma))
            more_block.append(f"  [{idx:02d} · {_format_example_credit(ex)}]\n", style="dim")
        blocks.append(more_block)

    # ------------------------------------------------------------------
    # 5. Source & License Attribution Footer (inside the single outer panel)
    # ------------------------------------------------------------------
    if entry.attributions:
        credits_str = " · ".join(
            f"{a.source_name}{f' {a.version}' if a.version else ''} ({a.license_name})"
            for a in entry.attributions
        )
        blocks.append(Text(f"\nSources: {credits_str}", style="dim"))

    return Panel(
        Group(*blocks),
        title="[bold cyan]DiDicktionary[/bold cyan]",
        border_style="cyan",
        padding=(1, 2),
    )


def render_word_entry(
    entry: WordEntry,
    console: Console,
    *,
    show_all_senses: bool = False,
    max_senses_per_pos: int = 3,
) -> None:
    """Render a complete `WordEntry` inside exactly one outer Rich Panel."""
    console.print(
        build_word_panel(
            entry,
            show_all_senses=show_all_senses,
            max_senses_per_pos=max_senses_per_pos,
        )
    )
