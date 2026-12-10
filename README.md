# DiDicktionary v1.0.0

**Your Personal Vocabulary Companion** — an offline-first, modular open-source Python terminal
dictionary combining **Open English WordNet**, **Kaikki.org / English Wiktionary**, and **Tatoeba**
into one clean single-panel terminal interface.

## Features (v1.0.0 MVP)

- **Three Isolated Offline Datasets (Zero Merged Derivative DBs):**
  - **Open English WordNet (`wn.db`, CC BY 4.0):** Structured English synsets, semantic relations
    (synonyms, antonyms, hypernyms, hyponyms, similar, derivations), `wn.morphy` lemmatization, and
    IPA pronunciations where available.
  - **Kaikki.org / English Wiktionary (`kaikki_en.db`, CC BY-SA 4.0 & GFDL):** Rich multi-sense
    Wiktionary definitions, US/UK/AU IPA pronunciations, modern vocabulary, and inflected form
    resolution—stream-indexed directly from `kaikki.org-dictionary-English.jsonl.gz` (or local file).
  - **Tatoeba English Corpus (`tatoeba_en.db`, CC BY 2.0 FR):** Over 2 million natural English
    example sentences indexed in SQLite FTS5 with mandatory contributor (`@username`) attribution
    and sense-aware contextual routing.
- **Interactive Terminal Environment (`dictionary`):** Run `dictionary` (or `didicktionary` /
  `ddict` with no arguments) to open a persistent REPL (`dictionary >> `) supporting `search`,
  `history`, `history-details`, `favorites`, `fav add|remove`, `datasets`, `credits`, `help`,
  `clear`, `exit`, `quit`, `Ctrl+C`, and `Ctrl+D`.
- **Single-Panel Document-Style Word Presentation:** Every word lookup renders inside one outer
  Rich `Panel` with zero nested boxes—showing large bold word heading, POS summary, IPA + phonetic
  respelling + syllable info (never artificially splitting one-syllable words), numbered distinct
  meanings (`01.`, `02.`, …), a clean sense-specific **Related words** table, bulleted **More
  examples**, and a source/license attribution footer.
- **SQLite History, Favorites & Dataset Management:** Separate `user_data.db` storing a strict
  2-column default history (`Word`, `Simple Meaning`), detailed history (`history-details`),
  favorites, version-fingerprinted lookup cache, and resumable/verified dataset installs (disk
  space validation, HTTP `Range` resume, SHA-256 verification, `PRAGMA integrity_check`, and atomic
  SQLite swap).
- **Minimal Runtime Dependencies:** Only `rich` and `wn` (everything else uses the Python standard
  library: `sqlite3` FTS5, `argparse`, `gzip`, `bz2`, `zlib`, `json`, `csv`, `urllib.request`).

## Installation & Setup Commands

```bash
# 1. Create a virtual environment and install DiDicktionary (Python >= 3.10, tested on 3.14)
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 2. Choose your offline dataset setup tier:
# Lite (~108 MiB indexed): Open English WordNet only
dictionary setup --lite

# Full (~700+ MiB indexed): OEWN + Kaikki English + Tatoeba English
dictionary setup --full

# Or install individual datasets independently (all downloads are HTTP-Range resumable):
dictionary setup --dataset oewn
dictionary setup --dataset tatoeba
dictionary setup --dataset kaikki

# Or index from already-downloaded local archives offline:
dictionary setup --kaikki-file /path/to/kaikki.org-dictionary-English.jsonl.gz
dictionary setup --tatoeba-file /path/to/eng_sentences_detailed.tsv.bz2
```

## Usage

### Interactive Mode (Default)

```bash
dictionary
```

```text
DiDicktionary v1.0.0
Your Personal Vocabulary Companion

dictionary >> search bank
dictionary >> search ephemeral
dictionary >> search running --pos verb
dictionary >> history
dictionary >> history-details
dictionary >> fav add ephemeral --note "short-lived"
dictionary >> favorites
dictionary >> datasets
dictionary >> credits
dictionary >> help
dictionary >> exit
```

### One-Shot CLI Mode (`dictionary`, `didicktionary`, `ddict`)

```bash
dictionary bank
dictionary lookup ephemeral --all
dictionary search running --pos verb
dictionary history
dictionary history-details
dictionary fav add bank --note "river or finance"
dictionary favorites
dictionary datasets
dictionary credits
```

## Testing & Linting

```bash
ruff check src tests
pytest -v
```

## Licensing & Attribution

Original DiDicktionary application code is licensed under the [MIT License](LICENSE). Each
upstream linguistic dataset is stored in its own isolated local SQLite file (`wn.db`,
`kaikki_en.db`, `tatoeba_en.db`) and attributed at runtime—DiDicktionary never redistributes a
merged derivative database. See [ATTRIBUTION.md](ATTRIBUTION.md) and
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for complete details.
