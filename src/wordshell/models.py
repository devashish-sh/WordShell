"""Domain data models for WordShell."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

POS_LABELS: dict[str, str] = {
    "n": "noun",
    "v": "verb",
    "a": "adjective",
    "s": "adjective",
    "r": "adverb",
    "adj": "adjective",
    "adv": "adverb",
    "noun": "noun",
    "verb": "verb",
    "adjective": "adjective",
    "adjective satellite": "adjective",
    "adverb": "adverb",
    "intj": "interjection",
    "interjection": "interjection",
    "prep": "preposition",
    "preposition": "preposition",
    "conj": "conjunction",
    "conjunction": "conjunction",
    "pron": "pronoun",
    "pronoun": "pronoun",
    "det": "determiner",
    "determiner": "determiner",
    "num": "numeral",
    "numeral": "numeral",
    "name": "proper noun",
}


def normalize_pos(raw_pos: str | None) -> str:
    """Normalize short POS codes (e.g. WordNet 'n', 's') to readable names."""
    if not raw_pos:
        return "other"
    cleaned = raw_pos.strip().lower()
    return POS_LABELS.get(cleaned, cleaned)


def normalize_word(word: str) -> str:
    """Normalize a lookup word for indexing and deduplication."""
    return " ".join(word.strip().lower().split())


@dataclass(frozen=True)
class Attribution:
    """Source and licensing credit metadata for a dataset or provider."""

    source_name: str
    license_name: str
    license_url: str
    source_url: str
    version: str = ""
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Attribution:
        return cls(**data)


@dataclass(frozen=True)
class Pronunciation:
    """Pronunciation record (IPA, easy-to-read respelling, and syllable metadata)."""

    ipa: str
    variety: str | None = None
    notation: str = "IPA"
    source: str = ""
    respelling: str = ""
    syllables: list[str] = field(default_factory=list)
    syllable_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Pronunciation:
        return cls(
            ipa=data["ipa"],
            variety=data.get("variety"),
            notation=data.get("notation", "IPA"),
            source=data.get("source", ""),
            respelling=data.get("respelling", ""),
            syllables=list(data.get("syllables", [])),
            syllable_count=int(data.get("syllable_count", 0)),
        )


@dataclass(frozen=True)
class Example:
    """Contextual example sentence with source and contributor attribution."""

    text: str
    source: str
    license_name: str
    author: str | None = None
    pos: str | None = None
    sense_id: str | None = None
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Example:
        return cls(**data)


@dataclass
class SenseRelations:
    """Semantic relationships associated with a specific word sense."""

    synonyms: list[str] = field(default_factory=list)
    antonyms: list[str] = field(default_factory=list)
    hypernyms: list[str] = field(default_factory=list)
    hyponyms: list[str] = field(default_factory=list)
    similar: list[str] = field(default_factory=list)
    derivations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SenseRelations:
        return cls(**data)


@dataclass
class Sense:
    """A single distinct meaning of a word under a specific part of speech.

    Unrelated meanings are intentionally kept as separate `Sense` objects so
    polysemous words retain full lexical precision and never lose their original
    dictionary definitions.
    """

    sense_id: str
    pos: str
    original_definition: str
    source: str
    license_name: str
    lexfile: str | None = None
    tags: list[str] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)
    relations: SenseRelations = field(default_factory=SenseRelations)
    frequency_rank: int | None = None
    corpus_count: int = 0
    meaning_label: str = ""
    simple_explanation: str = ""
    is_simplified: bool = False
    contextual_example: Example | None = None
    more_examples: list[Example] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sense_id": self.sense_id,
            "pos": self.pos,
            "original_definition": self.original_definition,
            "source": self.source,
            "license_name": self.license_name,
            "lexfile": self.lexfile,
            "tags": list(self.tags),
            "examples": [ex.to_dict() for ex in self.examples],
            "relations": self.relations.to_dict(),
            "frequency_rank": self.frequency_rank,
            "corpus_count": self.corpus_count,
            "meaning_label": self.meaning_label,
            "simple_explanation": self.simple_explanation,
            "is_simplified": self.is_simplified,
            "contextual_example": (
                self.contextual_example.to_dict() if self.contextual_example else None
            ),
            "more_examples": [ex.to_dict() for ex in self.more_examples],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Sense:
        ctx_raw = data.get("contextual_example")
        return cls(
            sense_id=data["sense_id"],
            pos=data["pos"],
            original_definition=data["original_definition"],
            source=data["source"],
            license_name=data["license_name"],
            lexfile=data.get("lexfile"),
            tags=list(data.get("tags", [])),
            examples=[Example.from_dict(e) for e in data.get("examples", [])],
            relations=SenseRelations.from_dict(data.get("relations", {})),
            frequency_rank=data.get("frequency_rank"),
            corpus_count=int(data.get("corpus_count", 0)),
            meaning_label=data.get("meaning_label", ""),
            simple_explanation=data.get("simple_explanation", ""),
            is_simplified=bool(data.get("is_simplified", False)),
            contextual_example=Example.from_dict(ctx_raw) if ctx_raw else None,
            more_examples=[Example.from_dict(e) for e in data.get("more_examples", [])],
        )


@dataclass
class SimpleExplanation:
    """Concise plain-language explanation derived without modifying original senses."""

    text: str
    pos: str = ""
    sense_id: str | None = None
    provider: str = "deterministic"
    is_ai_generated: bool = False
    is_simplified: bool = True
    alternate_pos_meanings: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SimpleExplanation:
        return cls(
            text=data["text"],
            pos=data.get("pos", ""),
            sense_id=data.get("sense_id"),
            provider=data.get("provider", "deterministic"),
            is_ai_generated=bool(data.get("is_ai_generated", False)),
            is_simplified=bool(data.get("is_simplified", True)),
            alternate_pos_meanings=dict(data.get("alternate_pos_meanings", {})),
        )


@dataclass(frozen=True)
class GrammarInfo:
    """Grammatical and morphological metadata for a searched word."""

    inflection_note: str = ""
    base_lemma: str = ""
    word_forms: list[str] = field(default_factory=list)

    @property
    def has_content(self) -> bool:
        return bool(self.inflection_note or self.word_forms)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GrammarInfo:
        return cls(
            inflection_note=str(data.get("inflection_note", "")),
            base_lemma=str(data.get("base_lemma", "")),
            word_forms=list(data.get("word_forms", [])),
        )


@dataclass
class WordEntry:
    """Unified, in-memory dictionary lookup result composed from offline providers."""

    query: str
    headword: str
    lemma: str
    senses: list[Sense] = field(default_factory=list)
    pronunciations: list[Pronunciation] = field(default_factory=list)
    grammar: GrammarInfo | None = None
    simple_explanation: SimpleExplanation | None = None
    spotlight_example: Example | None = None
    examples: list[Example] = field(default_factory=list)
    attributions: list[Attribution] = field(default_factory=list)
    is_favorite: bool = False
    favorite_note: str | None = None
    suggestions: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return len(self.senses) > 0

    @property
    def primary_pos(self) -> str:
        if self.simple_explanation and self.simple_explanation.pos:
            return self.simple_explanation.pos
        if self.senses:
            return self.senses[0].pos
        return ""

    @property
    def primary_ipa(self) -> str:
        if self.pronunciations:
            return self.pronunciations[0].ipa
        return ""

    def senses_by_pos(self) -> dict[str, list[Sense]]:
        """Group distinct senses by part of speech while preserving sense order."""
        grouped: dict[str, list[Sense]] = {}
        for sense in self.senses:
            grouped.setdefault(sense.pos, []).append(sense)
        return grouped

    def aggregated_relations(self) -> SenseRelations:
        """Collect unique related words across senses for overview display."""
        seen: dict[str, set[str]] = {
            "synonyms": set(),
            "antonyms": set(),
            "hypernyms": set(),
            "hyponyms": set(),
            "similar": set(),
            "derivations": set(),
        }
        result = SenseRelations()
        head_lower = normalize_word(self.headword)
        lemma_lower = normalize_word(self.lemma)

        for sense in self.senses:
            for field_name in seen:
                target_list: list[str] = getattr(result, field_name)
                for item in getattr(sense.relations, field_name):
                    key = normalize_word(item)
                    if not key or key in seen[field_name]:
                        continue
                    if field_name == "synonyms" and key in (head_lower, lemma_lower):
                        continue
                    seen[field_name].add(key)
                    target_list.append(item)
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "headword": self.headword,
            "lemma": self.lemma,
            "senses": [s.to_dict() for s in self.senses],
            "pronunciations": [p.to_dict() for p in self.pronunciations],
            "grammar": self.grammar.to_dict() if self.grammar else None,
            "simple_explanation": (
                self.simple_explanation.to_dict() if self.simple_explanation else None
            ),
            "spotlight_example": (
                self.spotlight_example.to_dict() if self.spotlight_example else None
            ),
            "examples": [e.to_dict() for e in self.examples],
            "attributions": [a.to_dict() for a in self.attributions],
            "is_favorite": self.is_favorite,
            "favorite_note": self.favorite_note,
            "suggestions": list(self.suggestions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WordEntry:
        simple_raw = data.get("simple_explanation")
        spot_raw = data.get("spotlight_example")
        grammar_raw = data.get("grammar")
        return cls(
            query=data["query"],
            headword=data["headword"],
            lemma=data["lemma"],
            senses=[Sense.from_dict(s) for s in data.get("senses", [])],
            pronunciations=[Pronunciation.from_dict(p) for p in data.get("pronunciations", [])],
            grammar=GrammarInfo.from_dict(grammar_raw) if grammar_raw else None,
            simple_explanation=SimpleExplanation.from_dict(simple_raw) if simple_raw else None,
            spotlight_example=Example.from_dict(spot_raw) if spot_raw else None,
            examples=[Example.from_dict(e) for e in data.get("examples", [])],
            attributions=[Attribution.from_dict(a) for a in data.get("attributions", [])],
            is_favorite=bool(data.get("is_favorite", False)),
            favorite_note=data.get("favorite_note"),
            suggestions=list(data.get("suggestions", [])),
        )


@dataclass(frozen=True)
class HistoryRecord:
    """Stored lookup history row."""

    word: str
    normalized_word: str
    simple_meaning: str
    pos: str
    ipa: str
    lookup_count: int
    first_looked_up_at: str
    last_looked_up_at: str
    is_favorite: bool = False


@dataclass(frozen=True)
class FavoriteRecord:
    """Stored favorite/bookmarked word."""

    word: str
    normalized_word: str
    simple_meaning: str
    note: str | None
    created_at: str


@dataclass(frozen=True)
class DatasetMeta:
    """Version and integrity tracking metadata for an installed offline dataset."""

    name: str
    version: str
    source_url: str
    license_name: str
    license_url: str
    checksum_sha256: str
    installed_at: str
    entry_count: int
    db_path: str
    size_bytes: int
