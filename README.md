# WordShell

**An offline-first dictionary that lives in your terminal.**

WordShell brings together Open English WordNet, English Wiktionary (through Kaikki.org), and Tatoeba to provide word meanings, pronunciation, sense-aware examples, and related words without requiring an internet connection after setup.

> **Project status:** v1.0.0 MVP documentation. The implementation and test results described below are based on the developer's local completion report and terminal verification. The application source code has not yet been pushed to this repository.

## Features

- Interactive terminal REPL with a persistent `dictionary >>` prompt.
- One-shot lookup commands as well as interactive searching.
- Multiple meanings and parts of speech presented separately.
- IPA, pronunciation respelling, and syllable information when available in the installed data.
- Sense-specific related words and examples.
- Tatoeba sentence examples with contributor attribution.
- Offline lookup backed by local SQLite databases.
- Search history, detailed history, and favorites.
- Dataset and licence information through the CLI.
- A compact terminal interface built with Rich.

## Data sources

| Source | Role | Licence / attribution |
|---|---|---|
| Open English WordNet (OEWN) | Synsets, definitions, lexical relations | CC BY 4.0 |
| Kaikki.org / English Wiktionary | Detailed definitions, forms, IPA, examples and etymology | CC BY-SA 4.0 and GFDL |
| Tatoeba English | Example sentences and contributor credits | CC BY 2.0 FR |

WordShell keeps source datasets in separate local databases. Keep the relevant attribution and licence information with each dataset. In particular, do not strip Tatoeba contributor credits or Wiktionary attribution.

## Technology

- Python 3.14 (developer-tested environment)
- SQLite with FTS5
- `wn` for Open English WordNet access
- Rich for terminal presentation
- Python standard library for dataset ingestion and local storage

The project is designed as a lightweight integration layer over existing lexical datasets and tools, rather than as a dictionary corpus or lexical database created from scratch.

## Installation

The source code is not yet present in this GitHub repository. Once it has been pushed, clone the repository and install it from the project root:

```bash
git clone https://github.com/devashish-sh/WordShell.git
cd WordShell

python -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

The commands above assume the repository contains the Python package metadata (`pyproject.toml`) and development dependencies.

## Dataset setup

After the application source has been published and installed, the intended setup commands are:

```bash
# Minimal setup: Open English WordNet
dictionary setup --lite

# Full setup: OEWN, Kaikki English, and Tatoeba English
dictionary setup --full

# Install a specific dataset
dictionary setup --dataset kaikki
dictionary setup --dataset tatoeba
dictionary setup --dataset oewn
```

Dataset downloads and indexing can require substantial disk space and time. The datasets are intentionally stored locally and are not committed to Git.

## Usage

Launch the interactive shell:

```bash
dictionary
```

Example session:

```text
dictionary >> search empathy
dictionary >> search bank --all
dictionary >> history
dictionary >> history-details
dictionary >> favorites
dictionary >> fav add empathy
dictionary >> datasets
dictionary >> credits
dictionary >> help
dictionary >> exit
```

One-shot lookups are also supported:

```bash
dictionary empathy
dictionary bank --all
dictionary history
dictionary datasets
dictionary credits
```

## Local data layout

The application keeps independently sourced datasets separate from personal data. The expected database names include:

- `wn.db` — Open English WordNet
- `kaikki_en.db` — Kaikki English
- `tatoeba_en.db` — Tatoeba English
- `user_data.db` — local history, favorites, and user state

Exact paths can be configured using `DIDICKTIONARY_DATA_DIR`. Do not commit downloaded archives, generated SQLite dataset databases, cache files, or personal user data.

## Development and verification

The developer's v1.0.0 completion report records:

- `ruff check src tests` — passed.
- `pytest -v` — 39 tests passed.
- OEWN — 120,564 synsets indexed.
- Kaikki English — 1,497,967 entries indexed (local setup output).
- Tatoeba English — 2,041,537 English sentences indexed.

These are developer-reported local results, not CI results from this GitHub repository. Re-run the checks after the application source is pushed:

```bash
ruff check src tests
pytest -v
```

## Licence

The licence for the WordShell application code must be declared in the repository separately from the licences of the datasets it uses. Dataset licences are not replaced by the application's software licence.

See [ATTRIBUTION.md](ATTRIBUTION.md) for source-specific notices. Do not assume that all data displayed by the application is available under one common licence.

## Current release checklist

- [x] Public GitHub repository created.
- [x] Project overview and initial documentation added.
- [ ] Push the complete application source and tests.
- [ ] Add the final application software licence after confirming the intended licence.
- [ ] Verify dataset notices against the exact downloaded releases.
- [ ] Add a terminal screenshot or demo GIF.
- [ ] Run tests in GitHub Actions.
- [ ] Publish the v1.0.0 GitHub Release after the source is present.

## Author

Created by [@devashish-sh](https://github.com/devashish-sh).

Repository: [https://github.com/devashish-sh/WordShell](https://github.com/devashish-sh/WordShell)
