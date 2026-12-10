"""IPA pronunciation parsing, phonetic respelling, and syllable formatting.

Guarantees:
- Uses reliable IPA metadata whenever available (OEWN 2025+ and future Kaikki).
- Never artificially splits one-syllable words into multiple syllables.
- Produces beginner-friendly phonetic respelling with stressed syllables in CAPS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Tie-bars and narrow phonetic combining marks stripped prior to respelling.
_TIE_BARS = ("\u0361", "\u035c")  # combining double inverted breve (͡) & double breve below (͜)
_STRIP_COMBINING_RE = re.compile(r"[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff]")

# Ordered longest-first IPA tokens -> easy-to-read English phonetic respelling.
_IPA_MAP: list[tuple[str, str]] = [
    # Triphthongs / R-colored / Diphthongs
    ("aɪə", "y-uh"),
    ("aʊə", "ow-uh"),
    ("juː", "yoo"),
    ("jʊə", "yoor"),
    ("tʃ", "ch"),
    ("dʒ", "j"),
    ("aɪ", "eye"),
    ("aʊ", "ow"),
    ("eɪ", "ay"),
    ("oʊ", "oh"),
    ("əʊ", "oh"),
    ("ɔɪ", "oy"),
    ("ɪə", "eer"),
    ("eə", "air"),
    ("ɛə", "air"),
    ("ʊə", "oor"),
    ("ɑː", "ah"),
    ("ɔː", "aw"),
    ("iː", "ee"),
    ("uː", "oo"),
    ("ɜː", "ur"),
    ("ɝ", "ur"),
    ("ɚ", "er"),
    # Consonants
    ("ŋk", "ngk"),
    ("ŋɡ", "ngg"),
    ("ŋ", "ng"),
    ("θ", "th"),
    ("ð", "th"),
    ("ʃ", "sh"),
    ("ʒ", "zh"),
    ("ɹ", "r"),
    ("ɻ", "r"),
    ("ɾ", "r"),
    ("ɫ", "l"),
    ("ɡ", "g"),
    ("j", "y"),
    ("ʋ", "v"),
    ("ʔ", ""),
    # Short vowels
    ("æ", "a"),
    ("ɑ", "ah"),
    ("ɒ", "o"),
    ("ɔ", "aw"),
    ("ɛ", "eh"),
    ("e", "eh"),
    ("ɪ", "ih"),
    ("ɨ", "ih"),
    ("i", "ee"),
    ("ʊ", "oo"),
    ("ʉ", "oo"),
    ("u", "oo"),
    ("ʌ", "uh"),
    ("ɐ", "uh"),
    ("ə", "uh"),
    ("ɵ", "uh"),
    ("ɜ", "ur"),
    ("a", "ah"),
    ("o", "oh"),
    # Length / modifier letters stripped after mapping
    ("ː", ""),
    ("ˑ", ""),
    ("ʰ", ""),
    ("ʷ", ""),
    ("ʲ", ""),
]

# IPA vowel nucleus pattern (diphthongs/long vowels counted as a single nucleus).
_VOWEL_NUCLEUS_RE = re.compile(
    r"(?:aɪə|aʊə|aɪ|aʊ|eɪ|oʊ|əʊ|ɔɪ|ɪə|eə|ɛə|ʊə|juː|"
    r"[ɑɔiuɜæɒɛeɪʊʌəaoɝɚ]ː?|"
    r"[lmnɹ]̩)"
)

# Valid English onset clusters for Maximal Onset syllable splitting when IPA lacks `.`.
_VALID_ONSETS = frozenset(
    {
        "p",
        "b",
        "t",
        "d",
        "k",
        "g",
        "ɡ",
        "f",
        "v",
        "θ",
        "ð",
        "s",
        "z",
        "ʃ",
        "ʒ",
        "h",
        "m",
        "n",
        "l",
        "r",
        "ɹ",
        "w",
        "j",
        "tʃ",
        "dʒ",
        "pl",
        "pr",
        "pɹ",
        "pj",
        "bl",
        "br",
        "bɹ",
        "bj",
        "tr",
        "tɹ",
        "tw",
        "tj",
        "dr",
        "dɹ",
        "dw",
        "dj",
        "kl",
        "kr",
        "kɹ",
        "kw",
        "kj",
        "gl",
        "ɡl",
        "gr",
        "ɡr",
        "ɡɹ",
        "gw",
        "ɡw",
        "fl",
        "fr",
        "fɹ",
        "fj",
        "vj",
        "θr",
        "θɹ",
        "θw",
        "sp",
        "st",
        "sk",
        "sm",
        "sn",
        "sl",
        "sw",
        "sj",
        "sf",
        "ʃr",
        "ʃɹ",
        "mj",
        "nj",
        "hj",
        "spl",
        "spr",
        "spɹ",
        "str",
        "stɹ",
        "skr",
        "skɹ",
        "skw",
    }
)


@dataclass(frozen=True)
class FormattedPronunciation:
    """Structured pronunciation details derived from IPA."""

    ipa: str
    respelling: str
    syllables: list[str]
    syllable_count: int


def _strip_ipa_wrappers(raw_ipa: str) -> tuple[str, bool]:
    """Unwrap nested `/.../` and `[...]` brackets, tracking whether transcription is phonetic."""
    text = raw_ipa.strip()
    is_phonetic = False
    while len(text) >= 2:
        if text[0] == "/" and text[-1] == "/":
            text = text[1:-1].strip()
        elif text[0] == "[" and text[-1] == "]":
            is_phonetic = True
            text = text[1:-1].strip()
        else:
            break
    # Clean any stray unbalanced outer delimiter fragments.
    text = text.strip("/[] ")
    return text, is_phonetic


def normalize_ipa_display(raw_ipa: str) -> str:
    """Return cleanly wrapped IPA (`/…/` or `[…]`) with no nested or duplicated brackets."""
    body, is_phonetic = _strip_ipa_wrappers(raw_ipa)
    if not body:
        return ""
    return f"[{body}]" if is_phonetic else f"/{body}/"


def _clean_ipa(raw_ipa: str) -> str:
    body, _ = _strip_ipa_wrappers(raw_ipa)
    return body


def _normalize_for_phonetic_parse(ipa_body: str) -> str:
    """Remove tie-bars and combining phonetic diacritics so affricates/vowels match cleanly."""
    cleaned = ipa_body
    for tie in _TIE_BARS:
        cleaned = cleaned.replace(tie, "")
    # Preserve syllabic consonant marker U+0329 only long enough for nucleus counting if needed;
    # here strip combining diacritics cleanly.
    return _STRIP_COMBINING_RE.sub("", cleaned)


def _count_ipa_syllables(ipa_body: str) -> int:
    """Count syllables from IPA vowel nuclei (guaranteed >= 1 for non-empty IPA)."""
    if not ipa_body:
        return 0
    # Strip tie-bars, stress & separator marks first so diphthongs match cleanly.
    stripped = ipa_body.replace(".", "").replace("ˈ", "").replace("ˌ", "")
    for tie in _TIE_BARS:
        stripped = stripped.replace(tie, "")
    # Strip non-syllabic & modifier combining marks except syllabic U+0329.
    stripped = "".join(
        ch for ch in stripped if ch == "\u0329" or not _STRIP_COMBINING_RE.fullmatch(ch)
    )
    matches = _VOWEL_NUCLEUS_RE.findall(stripped)
    return max(1, len(matches))


def _split_ipa_without_dots(ipa_body: str) -> list[str]:
    """Split multisyllabic IPA lacking explicit `.` markers using vowel nuclei & stress."""
    # First split on explicit stress markers while retaining the marker on the following chunk.
    chunks = [c for c in re.split(r"(?=[ˈˌ])", ipa_body) if c]
    syllables: list[str] = []

    for chunk in chunks:
        stress = ""
        body = chunk
        if body and body[0] in ("ˈ", "ˌ"):
            stress = body[0]
            body = body[1:]

        matches = list(_VOWEL_NUCLEUS_RE.finditer(body))
        if len(matches) <= 1:
            if body:
                syllables.append(stress + body)
            continue

        # Split between consecutive vowel nuclei using Maximal Onset Principle.
        start_idx = 0
        for i in range(len(matches) - 1):
            v_end = matches[i].end()
            next_v_start = matches[i + 1].start()
            inter = body[v_end:next_v_start]

            # Find longest valid onset suffix of `inter`.
            split_offset = len(inter)
            for k in range(len(inter)):
                candidate_onset = inter[k:]
                if candidate_onset in _VALID_ONSETS:
                    split_offset = k
                    break

            cut = v_end + split_offset
            part = body[start_idx:cut]
            if i == 0:
                part = stress + part
            if part:
                syllables.append(part)
            start_idx = cut

        tail = body[start_idx:]
        if tail:
            syllables.append(tail)

    return syllables


def _split_ipa_syllables(ipa_body: str) -> list[str]:
    """Split IPA into syllables, strictly preserving one-syllable words intact."""
    syl_count = _count_ipa_syllables(ipa_body)
    if syl_count <= 1:
        return [ipa_body]

    if "." in ipa_body:
        # Respect authoritative dot boundaries, also splitting on internal stress marks.
        raw_parts: list[str] = []
        for dot_part in ipa_body.split("."):
            if not dot_part:
                continue
            sub = [s for s in re.split(r"(?=[ˈˌ])", dot_part) if s]
            raw_parts.extend(sub)
        # Ensure each resulting part actually contains a vowel; otherwise merge back.
        merged: list[str] = []
        for part in raw_parts:
            if merged and not _VOWEL_NUCLEUS_RE.search(part):
                merged[-1] += part
            else:
                merged.append(part)
        if len(merged) >= 2:
            return merged

    parts = _split_ipa_without_dots(ipa_body)
    return parts if parts else [ipa_body]


def _ipa_syllable_to_respelling(ipa_syl: str, *, multisyllable: bool) -> str:
    """Convert a single IPA syllable into an easy-to-read English phonetic spelling."""
    primary_stressed = "ˈ" in ipa_syl
    s = _normalize_for_phonetic_parse(ipa_syl.replace("ˈ", "").replace("ˌ", "").replace(".", ""))

    out: list[str] = []
    i = 0
    while i < len(s):
        matched = False
        for token, replacement in _IPA_MAP:
            if s.startswith(token, i):
                out.append(replacement)
                i += len(token)
                matched = True
                break
        if not matched:
            ch = s[i]
            if ch.isalpha():
                out.append(ch)
            i += 1

    respelled = "".join(out)
    # Polish common readable endings (e.g., final "uh" + "l" -> "uhl", "ee" stays "ee").
    respelled = respelled.replace("eeuh", "ee-uh")
    if multisyllable and primary_stressed:
        return respelled.upper()
    return respelled.lower()


def format_ipa_pronunciation(raw_ipa: str) -> FormattedPronunciation:
    """Convert raw IPA metadata into respelling, syllable list, and syllable count.

    One-syllable words are never artificially split into multiple syllables.
    """
    body, is_phonetic = _strip_ipa_wrappers(raw_ipa)
    if not body:
        return FormattedPronunciation(ipa="", respelling="", syllables=[], syllable_count=0)

    formatted_ipa = f"[{body}]" if is_phonetic else f"/{body}/"
    parse_body = body
    for tie in _TIE_BARS:
        parse_body = parse_body.replace(tie, "")
    ipa_syllables = _split_ipa_syllables(parse_body)
    syl_count = len(ipa_syllables)
    multisyllable = syl_count > 1

    respelled_syllables = [
        _ipa_syllable_to_respelling(syl, multisyllable=multisyllable) for syl in ipa_syllables
    ]
    respelled_syllables = [s for s in respelled_syllables if s]

    if not respelled_syllables:
        return FormattedPronunciation(
            ipa=formatted_ipa,
            respelling="",
            syllables=[],
            syllable_count=syl_count,
        )

    if len(respelled_syllables) == 1:
        # Strictly single syllable: never hyphenate or split.
        single = respelled_syllables[0].lower()
        return FormattedPronunciation(
            ipa=formatted_ipa,
            respelling=single,
            syllables=[single],
            syllable_count=1,
        )

    return FormattedPronunciation(
        ipa=formatted_ipa,
        respelling="-".join(respelled_syllables),
        syllables=respelled_syllables,
        syllable_count=len(respelled_syllables),
    )
