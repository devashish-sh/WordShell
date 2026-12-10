"""Minimal dashed terminal renderer for WordShell dictionary entries.

Design rules:
- Uses horizontal dashed separators (`---...`) exclusively; no boxes, no
  rounded borders, no box-drawing characters, and no nested Rich Panels.
- Main word heading is centered, uppercase, bold blue.
- Restrained neutral colour palette throughout.
- Strict conditional sections: missing pronunciation, examples, synonyms, or
  other contexts are completely omitted (never empty headings or placeholders).
- Synonyms section strictly renders genuine synonyms only (never hypernyms,
  hyponyms, derivations, or general related terms).
"""

from __future__ import annotations

from rich.console import Console, Group, RenderableType
from rich.text import Text

from wordshell.core.pronunciation import format_ipa_pronunciation, normalize_ipa_display
from wordshell.core.simplifier import (
    generate_meaning_label,
    is_genuinely_simplified,
    simplify_sense_definition,
)
from wordshell.models import Example, Pronunciation, Sense, WordEntry
from wordshell.ui.theme import (
    STYLE_CONTEXT_TITLE,
    STYLE_DEFINITION,
    STYLE_EXAMPLE,
    STYLE_ORIGINAL_DEFINITION,
    STYLE_SECTION_HEADING,
    STYLE_SEPARATOR,
    STYLE_SOURCE,
    STYLE_SUBHEADING,
    STYLE_WORD_HEADING,
)

DEFAULT_LINE_WIDTH = 70
MIN_LINE_WIDTH = 24

_LEXFILE_CONTEXTS: dict[str, str] = {
    "noun.act": "Activity",
    "noun.animal": "Biology",
    "noun.artifact": "Object",
    "noun.attribute": "Attribute",
    "noun.body": "Anatomy",
    "noun.cognition": "Concept",
    "noun.communication": "Communication",
    "noun.event": "Event",
    "noun.feeling": "Emotion",
    "noun.food": "Food & drink",
    "noun.group": "Organization",
    "noun.location": "Geography",
    "noun.motive": "Motivation",
    "noun.object": "Natural feature",
    "noun.person": "Person",
    "noun.phenomenon": "Phenomenon",
    "noun.plant": "Botany",
    "noun.possession": "Finance",
    "noun.process": "Process",
    "noun.quantity": "Quantity",
    "noun.relation": "Relation",
    "noun.shape": "Shape",
    "noun.state": "State",
    "noun.substance": "Substance",
    "noun.time": "Time",
    "verb.body": "Physical action",
    "verb.change": "Change",
    "verb.cognition": "Mental action",
    "verb.communication": "Communication",
    "verb.competition": "Competition",
    "verb.consumption": "Consumption",
    "verb.contact": "Physical contact",
    "verb.creation": "Creation",
    "verb.emotion": "Emotion",
    "verb.motion": "Motion",
    "verb.perception": "Perception",
    "verb.possession": "Financial activity",
    "verb.social": "Social activity",
    "verb.stative": "State",
    "verb.weather": "Weather",
}


def _compute_line_width(console_width: int) -> int:
    if console_width <= 0:
        return DEFAULT_LINE_WIDTH
    return max(MIN_LINE_WIDTH, min(console_width, DEFAULT_LINE_WIDTH))


def _dash_line(width: int) -> Text:
    return Text("-" * width, style=STYLE_SEPARATOR)


def _format_example_credit(example: Example) -> str:
    if example.author:
        return f"— {example.source} (@{example.author}, {example.license_name})"
    return f"— {example.source} ({example.license_name})"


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


def _select_primary_sense(entry: WordEntry) -> Sense:
    if entry.simple_explanation and entry.simple_explanation.sense_id:
        for sense in entry.senses:
            if sense.sense_id == entry.simple_explanation.sense_id:
                return sense
    return entry.senses[0]


def _context_heading(sense: Sense) -> str:
    """Build a clear, concise context title for an additional sense."""
    label = (sense.meaning_label or generate_meaning_label(sense)).strip()
    if label:
        return f"{label} ({sense.pos})"
    if sense.lexfile and sense.lexfile in _LEXFILE_CONTEXTS:
        return f"{_LEXFILE_CONTEXTS[sense.lexfile]} ({sense.pos})"
    return sense.pos.title()


def _format_pronunciation_line(pronunciations: list[Pronunciation]) -> str:
    normalized = [_normalize_pronunciation(p) for p in pronunciations if p.ipa.strip()]
    if not normalized:
        return ""

    # Prefer broad phonemic `/.../` transcriptions ahead of narrow phonetic `[...]` variants
    # while keeping accent variety ordering stable.
    ordered = sorted(
        normalized,
        key=lambda p: 0 if normalize_ipa_display(p.ipa).startswith("/") else 1,
    )

    ipa_parts: list[str] = []
    seen_ipa: set[str] = set()
    for p in ordered[:3]:
        ipa_val = normalize_ipa_display(p.ipa)
        if not ipa_val:
            continue
        key = f"{p.variety or ''}:{ipa_val}"
        if key in seen_ipa:
            continue
        seen_ipa.add(key)
        ipa_parts.append(f"{p.variety} {ipa_val}" if p.variety else ipa_val)

    primary = ordered[0]
    pieces = [" · ".join(ipa_parts)]
    if primary.respelling:
        pieces.append(primary.respelling)
    return "  ·  ".join(p for p in pieces if p)


def build_word_renderable(
    entry: WordEntry,
    *,
    width: int = DEFAULT_LINE_WIDTH,
    show_all_senses: bool = False,
    max_other_contexts: int = 5,
) -> Group:
    """Build the minimal dashed Rich `Group` for a dictionary `WordEntry`."""
    line_width = _compute_line_width(width)
    blocks: list[RenderableType] = []

    # ------------------------------------------------------------------
    # Word Heading (centered, bold blue, bordered by dashed lines)
    # ------------------------------------------------------------------
    blocks.append(_dash_line(line_width))
    heading_str = (entry.headword or entry.query).strip().upper()
    centered_heading = heading_str.center(line_width)
    blocks.append(Text(centered_heading, style=STYLE_WORD_HEADING))
    blocks.append(_dash_line(line_width))

    if not entry.found:
        blocks.append(Text(""))
        blocks.append(Text(f"No definition found for '{entry.query}'.", style=STYLE_DEFINITION))
        if entry.suggestions:
            sugg_line = Text()
            sugg_line.append("\nDid you mean: ", style=STYLE_SUBHEADING)
            sugg_line.append(", ".join(entry.suggestions), style=STYLE_DEFINITION)
            blocks.append(sugg_line)
        blocks.append(Text(""))
        blocks.append(_dash_line(line_width))
        return Group(*blocks)

    primary_sense = _select_primary_sense(entry)

    # ------------------------------------------------------------------
    # PART OF SPEECH (prominent primary POS right below the heading)
    # ------------------------------------------------------------------
    display_word = (entry.headword or entry.query).strip()
    if primary_sense.pos:
        blocks.append(Text(""))
        pos_line = Text()
        pos_line.append(display_word, style=STYLE_CONTEXT_TITLE)
        pos_line.append(" — ", style=STYLE_SEPARATOR)
        pos_line.append(primary_sense.pos.title(), style=STYLE_CONTEXT_TITLE)
        blocks.append(pos_line)

    # ------------------------------------------------------------------
    # PRONUNCIATION (strictly conditional: omitted completely if absent)
    # ------------------------------------------------------------------
    pron_line = _format_pronunciation_line(entry.pronunciations)
    if pron_line:
        blocks.append(Text(""))
        blocks.append(Text("PRONUNCIATION", style=STYLE_SECTION_HEADING))
        blocks.append(Text(pron_line, style=STYLE_DEFINITION))

    # ------------------------------------------------------------------
    # GRAMMAR (strictly conditional: inflection note & common forms)
    # ------------------------------------------------------------------
    if entry.grammar and entry.grammar.has_content:
        blocks.append(Text(""))
        blocks.append(Text("GRAMMAR", style=STYLE_SECTION_HEADING))
        if entry.grammar.inflection_note:
            blocks.append(Text(entry.grammar.inflection_note, style=STYLE_DEFINITION))
        if entry.grammar.word_forms:
            forms_line = Text()
            forms_line.append("Forms: ", style=STYLE_SUBHEADING)
            forms_line.append(" · ".join(entry.grammar.word_forms), style=STYLE_DEFINITION)
            blocks.append(forms_line)

    # ------------------------------------------------------------------
    # MEANING (Honest simple meaning when genuinely simplified + verbatim original)
    # ------------------------------------------------------------------
    has_simple_obj = (
        entry.simple_explanation is not None
        and entry.simple_explanation.sense_id == primary_sense.sense_id
    )
    simple_text = (
        entry.simple_explanation.text
        if has_simple_obj and entry.simple_explanation is not None
        else (primary_sense.simple_explanation or simplify_sense_definition(primary_sense))
    )
    if simple_text and simple_text[-1] not in ".!?…":
        simple_text = f"{simple_text}."

    show_simple_block = (
        (
            entry.simple_explanation.is_simplified
            and (
                entry.simple_explanation.is_ai_generated
                or entry.simple_explanation.provider == "simple_wiktionary"
                or is_genuinely_simplified(
                    simple_text,
                    primary_sense.original_definition,
                    pos=primary_sense.pos,
                )
            )
        )
        if has_simple_obj and entry.simple_explanation is not None
        else is_genuinely_simplified(
            simple_text,
            primary_sense.original_definition,
            pos=primary_sense.pos,
        )
    )

    blocks.append(Text(""))
    blocks.append(Text("MEANING", style=STYLE_SECTION_HEADING))
    blocks.append(Text(""))
    if show_simple_block:
        blocks.append(Text("Simple meaning", style=STYLE_SUBHEADING))
        blocks.append(Text(simple_text, style=STYLE_DEFINITION))
        blocks.append(Text(""))
        blocks.append(Text("Original definition", style=STYLE_SUBHEADING))
    else:
        blocks.append(Text("Definition", style=STYLE_SUBHEADING))
    orig_text = Text(primary_sense.original_definition, style=STYLE_ORIGINAL_DEFINITION)
    if primary_sense.source:
        orig_text.append(f"  [{primary_sense.source}]", style=STYLE_SOURCE)
    blocks.append(orig_text)

    # ------------------------------------------------------------------
    # EXAMPLE (strictly conditional: omitted completely if unavailable)
    # ------------------------------------------------------------------
    primary_example = primary_sense.contextual_example
    if primary_example is not None:
        blocks.append(Text(""))
        blocks.append(Text("EXAMPLE", style=STYLE_SECTION_HEADING))
        blocks.append(Text(""))
        blocks.append(Text(f'"{primary_example.text}"', style=STYLE_EXAMPLE))
        blocks.append(Text(_format_example_credit(primary_example), style=STYLE_SOURCE))

    # ------------------------------------------------------------------
    # SYNONYMS (strictly genuine synonyms only; omitted if none)
    # ------------------------------------------------------------------
    genuine_synonyms = [s.strip() for s in primary_sense.relations.synonyms if s.strip()]
    if genuine_synonyms:
        blocks.append(Text(""))
        blocks.append(Text("SYNONYMS", style=STYLE_SECTION_HEADING))
        blocks.append(Text(""))
        blocks.append(Text(" · ".join(genuine_synonyms[:8]), style=STYLE_DEFINITION))

    # ------------------------------------------------------------------
    # OTHER CONTEXTS (additional distinct senses; omitted if none)
    # ------------------------------------------------------------------
    primary_def_norm = primary_sense.original_definition.strip().lower().rstrip(".")
    other_senses: list[Sense] = []
    seen_other_defs: set[str] = {primary_def_norm}
    for sense in entry.senses:
        if sense.sense_id == primary_sense.sense_id and sense.source == primary_sense.source:
            continue
        norm_def = sense.original_definition.strip().lower().rstrip(".")
        if not norm_def or norm_def in seen_other_defs:
            continue
        seen_other_defs.add(norm_def)
        other_senses.append(sense)

    if other_senses:
        visible_others = other_senses if show_all_senses else other_senses[:max_other_contexts]
        hidden_others = max(0, len(other_senses) - len(visible_others))

        blocks.append(Text(""))
        blocks.append(Text("OTHER CONTEXTS", style=STYLE_SECTION_HEADING))

        for idx, sense in enumerate(visible_others, start=1):
            blocks.append(Text(""))
            blocks.append(Text(f"{idx:02d}. {_context_heading(sense)}", style=STYLE_CONTEXT_TITLE))

            ctx_simple = sense.simple_explanation or simplify_sense_definition(sense)
            if ctx_simple and ctx_simple[-1] not in ".!?…":
                ctx_simple = f"{ctx_simple}."
            ctx_line = Text(ctx_simple, style=STYLE_DEFINITION)
            if sense.source:
                ctx_line.append(f"  [{sense.source}]", style=STYLE_SOURCE)
            blocks.append(ctx_line)

            if sense.contextual_example is not None:
                ex_line = Text(f'"{sense.contextual_example.text}"', style=STYLE_EXAMPLE)
                ex_line.append(
                    f"  {_format_example_credit(sense.contextual_example)}",
                    style=STYLE_SOURCE,
                )
                blocks.append(ex_line)

        if hidden_others > 0:
            blocks.append(Text(""))
            blocks.append(
                Text(
                    f"... {hidden_others} additional context(s) available (use --all).",
                    style=STYLE_SOURCE,
                )
            )

    # ------------------------------------------------------------------
    # Closing dashed separator + subtle source attribution footer
    # ------------------------------------------------------------------
    blocks.append(Text(""))
    blocks.append(_dash_line(line_width))

    if entry.attributions:
        credits_str = " · ".join(
            f"{a.source_name}{f' {a.version}' if a.version else ''} ({a.license_name})"
            for a in entry.attributions
        )
        blocks.append(Text(f"Sources: {credits_str}", style=STYLE_SOURCE))

    return Group(*blocks)


def render_word_entry(
    entry: WordEntry,
    console: Console,
    *,
    show_all_senses: bool = False,
    max_senses_per_pos: int = 3,
) -> None:
    """Render a complete `WordEntry` using the minimal dashed terminal layout."""
    max_other = max(3, max_senses_per_pos * 2 - 1)
    renderable = build_word_renderable(
        entry,
        width=console.width,
        show_all_senses=show_all_senses,
        max_other_contexts=max_other,
    )
    console.print(renderable)
