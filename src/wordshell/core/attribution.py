"""Attribution and licensing registry for WordShell components and datasets."""

from __future__ import annotations

from wordshell.models import Attribution

APP_ATTRIBUTION = Attribution(
    source_name="WordShell",
    license_name="MIT",
    license_url="https://opensource.org/licenses/MIT",
    source_url="https://github.com/devashish-sh/WordShell",
    notes="Original WordShell application code (MIT License).",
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


def free_dictionary_attribution(
    *,
    license_name: str = "CC BY-SA 3.0",
    license_url: str = "https://creativecommons.org/licenses/by-sa/3.0/",
    source_url: str = "https://dictionaryapi.dev/",
) -> Attribution:
    """Return attribution metadata for Free Dictionary API (Wiktionary-sourced)."""
    return Attribution(
        source_name="Free Dictionary API / Wiktionary",
        license_name=license_name,
        license_url=license_url,
        source_url=source_url,
        notes="Online English definitions, IPA, examples, and synonyms derived from Wiktionary.",
    )


def wiktionary_api_attribution(source_url: str = "https://en.wiktionary.org/") -> Attribution:
    """Return attribution metadata for the official Wiktionary REST API."""
    return Attribution(
        source_name="Wiktionary REST API",
        license_name="CC BY-SA 4.0 & GFDL",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        source_url=source_url,
        notes="Official Wikimedia REST API serving English Wiktionary definitions and examples.",
    )


def tatoeba_api_attribution() -> Attribution:
    """Return attribution metadata for the official Tatoeba public search API."""
    return Attribution(
        source_name="Tatoeba",
        license_name="CC BY 2.0 FR",
        license_url="https://creativecommons.org/licenses/by/2.0/fr/",
        source_url="https://tatoeba.org/",
        notes="Online English example sentences via Tatoeba public API with contributor credit.",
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
