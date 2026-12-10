"""Attribution and licensing registry for DiDicktionary components and datasets."""

from __future__ import annotations

from didicktionary.models import Attribution

APP_ATTRIBUTION = Attribution(
    source_name="DiDicktionary",
    license_name="MIT",
    license_url="https://opensource.org/licenses/MIT",
    source_url="https://github.com/didicktionary/didicktionary",
    notes="Original application code (MIT License, subject to final licensing verification).",
)

LIBRARY_ATTRIBUTIONS: list[Attribution] = [
    Attribution(
        source_name="Rich (Textualize/rich)",
        license_name="MIT",
        license_url="https://github.com/Textualize/rich/blob/master/LICENSE",
        source_url="https://github.com/Textualize/rich",
        notes="Terminal tables, panels, progress bars, and rich text rendering.",
    ),
    Attribution(
        source_name="wn (goodmami/wn)",
        license_name="MIT",
        license_url="https://github.com/goodmami/wn/blob/main/LICENSE",
        source_url="https://github.com/goodmami/wn",
        notes="Python WordNet interface and SQLite lexicon backend.",
    ),
]


def oewn_attribution(version: str = "2025+") -> Attribution:
    """Return attribution metadata for Open English WordNet."""
    return Attribution(
        source_name="Open English WordNet",
        license_name="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        source_url="https://github.com/globalwordnet/english-wordnet",
        version=version,
        notes="English lexical database of synsets, definitions, and semantic relations.",
    )


def kaikki_attribution(version: str = "") -> Attribution:
    """Return attribution metadata for Kaikki.org / English Wiktionary."""
    return Attribution(
        source_name="Kaikki.org / Wiktionary",
        license_name="CC BY-SA 4.0 & GFDL",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        source_url="https://kaikki.org/dictionary/English/",
        version=version,
        notes=(
            "Pre-extracted English Wiktionary entries (Wiktextract / Wikimedia contributors), "
            "stored in an isolated local SQLite index."
        ),
    )


def tatoeba_attribution(version: str = "") -> Attribution:
    """Return attribution metadata for Tatoeba English sentences."""
    return Attribution(
        source_name="Tatoeba",
        license_name="CC BY 2.0 FR",
        license_url="https://creativecommons.org/licenses/by/2.0/fr/",
        source_url="https://tatoeba.org/",
        version=version,
        notes="Crowdsourced English example sentences with individual contributor attribution.",
    )


def deduplicate_attributions(attributions: list[Attribution]) -> list[Attribution]:
    """Preserve order while removing duplicate attributions by (source_name, version)."""
    seen: set[tuple[str, str]] = set()
    unique: list[Attribution] = []
    for attr in attributions:
        key = (attr.source_name, attr.version)
        if key not in seen:
            seen.add(key)
            unique.append(attr)
    return unique
