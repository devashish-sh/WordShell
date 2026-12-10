"""Offline Kaikki.org / English Wiktionary provider reading isolated `kaikki_en.db`."""

from __future__ import annotations

import difflib
import json
import sqlite3
import zlib
from pathlib import Path
from typing import Any

from didicktionary.core.attribution import kaikki_attribution
from didicktionary.core.pronunciation import format_ipa_pronunciation
from didicktionary.models import (
    Attribution,
    Example,
    Pronunciation,
    Sense,
    SenseRelations,
    normalize_pos,
    normalize_word,
)
from didicktionary.providers.base import ProviderResult

KAIKKI_SOURCE_NAME = "Kaikki.org / Wiktionary"
KAIKKI_LICENSE_NAME = "CC BY-SA 4.0 & GFDL"


class KaikkiProvider:
    """Offline dictionary provider backed by locally indexed `kaikki_en.db`."""

    def __init__(self, db_path: Path, *, version_hint: str = "") -> None:
        self.db_path = Path(db_path)
        self._version_hint = version_hint

    @property
    def name(self) -> str:
        return "kaikki"

    def is_available(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    def attribution(self) -> Attribution:
        return kaikki_attribution(version=self._version_hint)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def lookup(self, word: str, *, pos: str | None = None) -> ProviderResult:
        cleaned = " ".join(word.strip().split())
        norm = normalize_word(cleaned)
        if not norm or not self.is_available():
            return ProviderResult(
                headword=cleaned,
                lemma=norm,
                attribution=self.attribution(),
            )

        norm_pos = normalize_pos(pos) if pos else None

        try:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, word, pos, payload_zlib FROM entries WHERE word_lower = ?",
                    (norm,),
                ).fetchall()

                resolved_lemma = norm
                if not rows:
                    form_rows = conn.execute(
                        "SELECT DISTINCT base_word_lower FROM forms WHERE form_lower = ? LIMIT 5",
                        (norm,),
                    ).fetchall()
                    for frow in form_rows:
                        base_lower = str(frow["base_word_lower"])
                        candidate_rows = conn.execute(
                            "SELECT id, word, pos, payload_zlib FROM entries WHERE word_lower = ?",
                            (base_lower,),
                        ).fetchall()
                        if candidate_rows:
                            rows = candidate_rows
                            resolved_lemma = base_lower
                            break
        except sqlite3.Error:
            return ProviderResult(
                headword=cleaned,
                lemma=norm,
                attribution=self.attribution(),
            )

        if not rows:
            return ProviderResult(
                headword=cleaned,
                lemma=norm,
                attribution=self.attribution(),
            )

        # Prioritize exact-case entries (e.g., "cat" before "CAT").
        rows = sorted(
            rows,
            key=lambda r: (
                0 if str(r["word"]) == cleaned else (1 if str(r["word"]).lower() == norm else 2),
                0 if not str(r["word"]).isupper() else 1,
                int(r["id"]),
            ),
        )

        primary_word = str(rows[0]["word"])
        headword = primary_word if normalize_word(primary_word) == norm else cleaned
        lemma = primary_word if resolved_lemma != norm else primary_word

        senses: list[Sense] = []
        pronunciations: list[Pronunciation] = []
        all_examples: list[Example] = []
        word_forms: list[str] = []

        seen_pron: set[tuple[str, str | None]] = set()
        seen_forms: set[str] = set()
        query_exclude = {norm, normalize_word(primary_word)}

        for row in rows:
            row_pos = normalize_pos(str(row["pos"]))
            if norm_pos and row_pos != norm_pos:
                continue

            try:
                payload: dict[str, Any] = json.loads(
                    zlib.decompress(row["payload_zlib"]).decode("utf-8")
                )
            except (zlib.error, json.JSONDecodeError, UnicodeDecodeError):
                continue

            # Pronunciations
            for p_item in payload.get("p", []):
                ipa = str(p_item.get("ipa") or "").strip()
                if not ipa:
                    continue
                variety = str(p_item.get("v") or "").strip() or None
                pkey = (ipa, variety)
                if pkey not in seen_pron:
                    seen_pron.add(pkey)
                    fmt = format_ipa_pronunciation(ipa)
                    pronunciations.append(
                        Pronunciation(
                            ipa=ipa,
                            variety=variety,
                            notation="IPA",
                            source=KAIKKI_SOURCE_NAME,
                            respelling=fmt.respelling,
                            syllables=fmt.syllables,
                            syllable_count=fmt.syllable_count,
                        )
                    )

            # Word forms
            for fval in payload.get("f", []):
                clean_f = str(fval).strip()
                fkey = clean_f.lower()
                if clean_f and fkey not in seen_forms:
                    seen_forms.add(fkey)
                    word_forms.append(clean_f)

            entry_syn = [
                str(x) for x in payload.get("syn", []) if str(x).lower() not in query_exclude
            ]
            entry_ant = [
                str(x) for x in payload.get("ant", []) if str(x).lower() not in query_exclude
            ]

            raw_senses = payload.get("s", [])
            non_form_senses = [
                s for s in raw_senses if "form-of" not in {str(t).lower() for t in s.get("t", [])}
            ]
            effective_senses = non_form_senses if non_form_senses else raw_senses

            entry_id = int(row["id"])
            for s_idx, s_item in enumerate(effective_senses, start=1):
                gloss = str(s_item.get("g") or "").strip()
                if not gloss:
                    continue
                sense_id = f"kaikki-{entry_id}-{s_idx}"
                tags = [str(t) for t in s_item.get("t", [])]

                sense_examples: list[Example] = []
                for ex_text in s_item.get("ex", []):
                    ex = Example(
                        text=str(ex_text).strip(),
                        source=KAIKKI_SOURCE_NAME,
                        license_name=KAIKKI_LICENSE_NAME,
                        author=None,
                        pos=row_pos,
                        sense_id=sense_id,
                    )
                    sense_examples.append(ex)
                    all_examples.append(ex)

                synonyms = [
                    str(x)
                    for x in (s_item.get("syn") or (entry_syn if s_idx == 1 else []))
                    if str(x).lower() not in query_exclude
                ]
                antonyms = [
                    str(x)
                    for x in (s_item.get("ant") or (entry_ant if s_idx == 1 else []))
                    if str(x).lower() not in query_exclude
                ]
                hypernyms = [
                    str(x) for x in s_item.get("hyp", []) if str(x).lower() not in query_exclude
                ]
                hyponyms = [
                    str(x) for x in s_item.get("hyo", []) if str(x).lower() not in query_exclude
                ]

                senses.append(
                    Sense(
                        sense_id=sense_id,
                        pos=row_pos,
                        original_definition=gloss,
                        source=KAIKKI_SOURCE_NAME,
                        license_name=KAIKKI_LICENSE_NAME,
                        tags=tags,
                        examples=sense_examples,
                        relations=SenseRelations(
                            synonyms=synonyms[:10],
                            antonyms=antonyms[:8],
                            hypernyms=hypernyms[:8],
                            hyponyms=hyponyms[:8],
                        ),
                        frequency_rank=s_idx,
                    )
                )

        return ProviderResult(
            headword=headword,
            lemma=lemma,
            senses=senses,
            pronunciations=pronunciations,
            examples=all_examples,
            forms=word_forms,
            attribution=self.attribution(),
        )

    def suggest(self, word: str, *, limit: int = 5) -> list[str]:
        norm = normalize_word(word)
        if not norm or not self.is_available():
            return []

        candidates: list[str] = []
        seen: set[str] = set()
        prefix_lengths = sorted({min(len(norm), n) for n in (4, 3, 2)}, reverse=True)
        try:
            with self._connect() as conn:
                for plen in prefix_lengths:
                    rows = conn.execute(
                        "SELECT DISTINCT word FROM entries WHERE word_lower LIKE ? LIMIT 400",
                        (f"{norm[:plen]}%",),
                    ).fetchall()
                    for row in rows:
                        val = str(row["word"]).strip()
                        key = val.lower()
                        if val and key not in seen:
                            seen.add(key)
                            candidates.append(val)
                    if len(candidates) >= 80:
                        break
        except sqlite3.Error:
            return []

        if not candidates:
            return []
        return difflib.get_close_matches(norm, candidates, n=limit, cutoff=0.6)
