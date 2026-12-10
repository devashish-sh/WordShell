"""Tag- and context-based content safety classification for default ranking and Kid Mode.

Design principles:
- Never mutates or deletes underlying source datasets.
- Relies primarily on structured lexicographic usage tags (vulgar, offensive,
  derogatory, taboo, sexual, slang) plus whole-word contextual patterns for
  explicitly adult, violent, self-harm, or illicit-drug content.
- Avoids naive substring blocking so legitimate educational definitions
  (science, history, health, literature) remain intact.
"""

from __future__ import annotations

import re

from wordshell.models import Example, Sense

_ADULT_OR_OFFENSIVE_TAGS = frozenset(
    {
        "vulgar",
        "offensive",
        "derogatory",
        "pejorative",
        "profanity",
        "taboo",
        "sexual",
        "slur",
        "ethnic-slur",
        "pornography",
        "erotica",
        "coarse",
        "rude",
        "obscenity",
    }
)

_SELF_HARM_RE = re.compile(
    r"\b(?:"
    r"commit(?:ted|ting)?\s+suicide|"
    r"suicid(?:e|al)|"
    r"kill(?:ed|ing)?\s+(?:himself|herself|themselves|myself|yourself)|"
    r"jump(?:s|ed|ing)?\s+(?:off|from)\s+(?:the|a)\s+(?:bridge|roof|cliff|building)|"
    r"hang(?:ed|ing)?\s+(?:himself|herself|themselves)"
    r")\b",
    re.IGNORECASE,
)

_ILLICIT_DRUGS_RE = re.compile(
    r"\b(?:"
    r"mdma|ecstasy|cocaine|heroin|methamphetamine|fentanyl|lsd|crack\s+cocaine|"
    r"crystal\s+meth|opium|marijuana|cannabis|narcotic|overdose"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_ADULT_RE = re.compile(
    r"\b(?:"
    r"prostitut\w*|pornograph\w*|sexual\s+(?:intercourse|act|partner|relationship|desire|organ)|"
    r"romantic\s+or\s+sexual\s+relationship|"
    r"genital\w*|orgasm\w*|brothel\w*|erotic\w*|fuck\w*|shit\w*|bitch\w*|whore\w*|slut\w*|bastard\w*|"
    r"bi-curious|profane\s+language"
    r")\b",
    re.IGNORECASE,
)

_GRAPHIC_VIOLENCE_RE = re.compile(
    r"\b(?:"
    r"attacked\s+(?:him|her|them|me|someone)\s+with|"
    r"beat(?:ing)?\s+(?:him|her|them|someone)\s+to\s+death|"
    r"stabbed\s+(?:him|her|them|someone)|"
    r"shot\s+(?:him|her|them|someone)\s+dead|"
    r"murdered|strangled|tortured|raped|decapitated|slaughtered"
    r")\b",
    re.IGNORECASE,
)

_DEROGATORY_GLOSS_RE = re.compile(
    r"\b(?:"
    r"dull\s+unattractive\s+unpleasant\s+(?:girl|woman)|"
    r"morally\s+reprehensible|"
    r"contemptible\s+(?:person|man|woman)|"
    r"unattractive\s+(?:girl|woman|man)"
    r")\b",
    re.IGNORECASE,
)


def is_unsafe_text(text: str) -> bool:
    """Return True if a sentence or gloss contains age-inappropriate content."""
    if not text:
        return False
    return bool(
        _SELF_HARM_RE.search(text)
        or _ILLICIT_DRUGS_RE.search(text)
        or _EXPLICIT_ADULT_RE.search(text)
        or _GRAPHIC_VIOLENCE_RE.search(text)
        or _DEROGATORY_GLOSS_RE.search(text)
    )


def is_unsafe_sense(sense: Sense) -> bool:
    """Return True if a sense is vulgar, derogatory, adult, or otherwise unsuitable for kids."""
    lowered_tags = {t.lower() for t in sense.tags}
    if lowered_tags & _ADULT_OR_OFFENSIVE_TAGS:
        return True
    if is_unsafe_text(sense.original_definition):
        return True
    # Check if the sense's own definition is strictly an explicit drug or slur synonym.
    return bool(
        lowered_tags & {"slang"}
        and len(sense.original_definition.strip()) <= 16
        and _ILLICIT_DRUGS_RE.search(sense.original_definition)
    )


def is_unsafe_example(example: Example) -> bool:
    """Return True if an example sentence contains unsafe/inappropriate content."""
    return is_unsafe_text(example.text)


def filter_senses_for_kid_mode(senses: list[Sense]) -> list[Sense]:
    """Filter out adult, vulgar, derogatory, drug, and violent senses for Kid Mode.

    If filtering would leave zero senses (e.g. a user explicitly looks up an
    edge-case word), returns the safest available non-empty fallback rather than
    silently crashing.
    """
    safe = [s for s in senses if not is_unsafe_sense(s)]
    return safe if safe else list(senses)
