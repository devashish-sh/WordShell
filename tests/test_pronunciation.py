"""Tests for one-syllable and multisyllable IPA pronunciation formatting."""

from __future__ import annotations

from didicktionary.core.pronunciation import format_ipa_pronunciation


def test_one_syllable_words_are_never_artificially_split() -> None:
    for ipa, expected_respelling in [
        ("ɹʌn", "ruhn"),
        ("bæŋk", "bangk"),
        ("kæt", "kat"),
        ("/taɪm/", "teyem"),
    ]:
        fmt = format_ipa_pronunciation(ipa)
        assert fmt.syllable_count == 1
        assert len(fmt.syllables) == 1
        assert "-" not in fmt.respelling
        assert fmt.respelling == expected_respelling
        assert fmt.ipa.startswith("/") and fmt.ipa.endswith("/")


def test_multisyllable_ipa_with_explicit_dots() -> None:
    fmt = format_ipa_pronunciation("ɛˈfɛ.mə.ɹəl")
    assert fmt.ipa == "/ɛˈfɛ.mə.ɹəl/"
    assert fmt.syllable_count == 4
    assert len(fmt.syllables) == 4
    assert fmt.respelling == "eh-FEH-muh-ruhl"
    assert fmt.syllables[1] == "FEH"


def test_multisyllable_ipa_without_dots() -> None:
    beautiful = format_ipa_pronunciation("ˈbjuːtɪfəl")
    assert beautiful.syllable_count == 3
    assert len(beautiful.syllables) == 3
    assert beautiful.syllables[0].isupper()
    assert "-" in beautiful.respelling

    dictionary = format_ipa_pronunciation("ˈdɪkʃəˌnɛɹi")
    assert dictionary.syllable_count == 4
    assert len(dictionary.syllables) == 4
    assert dictionary.syllables[0].isupper()


def test_empty_ipa_handled_gracefully() -> None:
    fmt = format_ipa_pronunciation("")
    assert fmt.ipa == ""
    assert fmt.respelling == ""
    assert fmt.syllables == []
    assert fmt.syllable_count == 0
