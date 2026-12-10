# WordShell

**Your Personal Vocabulary Companion** — an offline-first, modular open-source Python terminal
dictionary combining **Open English WordNet**, **Kaikki.org / English Wiktionary**, and **Tatoeba**
into one clean single-panel terminal interface.

## Highlights (v1.0.0)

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
- **Interactive Terminal Environment (`wordshell` / `dictionary`):**
  - Running `wordshell` (with no arguments) on a Linux desktop session (`Wayland` / `X11`) opens a
    **fresh standalone terminal window** (`kitty`, `alacritty`, `ghostty`, `wezterm`, `foot`,
    `konsole`, `gnome-terminal`, `xfce4-terminal`, or `xterm`) with the `wordshell >> ` REPL.
  - Typing `exit`, `quit`, or pressing `Ctrl+D` **automatically closes** that window.
  - Pass `--inline` (or `--no-window`) to stay in your current terminal; SSH/headless environments
    automatically fall back to inline mode.
- **Hybrid Online + Offline Search (`--auto`, `--online`, `--offline`):**
  - **`auto` (default):** Searches local SQLite datasets first, enriches with public open online
    APIs (`Free Dictionary API / Wiktionary`, `Wiktionary REST API`, `Tatoeba API`), deduplicates
    identical senses, and caches results persistently in `cache/online_cache.db` (7-day TTL).
    Gracefully continues offline if internet access fails.
  - **`--online`:** Prioritizes online providers with local databases as fallback.
  - **`--offline`:** Never makes network requests; uses local datasets and previously cached online
    entries.
- **Minimal Dashed Terminal UI:**
  - Clean editorial output separated by horizontal dashed lines (`----...`) with zero nested boxes
    or decorative clutter: centered bold blue word heading, restrained neutral palette, genuine
    synonyms only, and strict conditional sections (missing IPA, examples, synonyms, or extra
    contexts are omitted completely rather than displaying empty headings or placeholders).
- **SQLite History, Favorites & Safe Dataset Management:**
  - Separate `user_data.db` storing a clean 2-column default history table (`Word`,
    `Simple Meaning`), detailed history (`history-details`), favorites, version-fingerprinted
    lookup cache, and verified dataset setup (disk-space validation, HTTP `Range` resumable
    downloads, SHA-256 verification, `PRAGMA integrity_check`, and atomic SQLite replacement).
- **Minimal Runtime Dependencies:** Only **`rich`** and **`wn`**—everything else uses the Python
  standard library (`sqlite3` FTS5, `argparse`, `gzip`, `bz2`, `zlib`, `json`, `csv`,
  `urllib.request`).

## Example Output

```text
----------------------------------------------------------------------
                               EMPATHY
----------------------------------------------------------------------

PRONUNCIATION
/ˈɛmpəθi/  ·  EHM-puh-thee

MEANING

Simple meaning
Understanding and entering into another's feelings.

Original definition
understanding and entering into another's feelings  [Open English WordNet]

EXAMPLE

"Sami has no empathy for people's feelings whatsoever."
— Tatoeba (@OsoHombre, CC BY 2.0 FR)

OTHER CONTEXTS

01. Identification (noun)
Identification with or understanding of the thoughts, feelings, or emotional
state of another person.  [Kaikki.org / Wiktionary]
"She had a lot of empathy for her neighbor; she knew what it was like to lose a
parent too."  — Kaikki.org / Wiktionary (CC BY-SA 4.0 & GFDL)

----------------------------------------------------------------------
Sources: Open English WordNet 2025+ (CC BY 4.0) · Kaikki.org / Wiktionary
2026-12-10 (CC BY-SA 4.0 & GFDL) · Tatoeba 2026-12-10 (CC BY 2.0 FR)
```

## Installation

Requires **Python >= 3.10** (tested through Python 3.14) with SQLite FTS5 enabled (included in
standard Python distributions).

```bash
git clone https://github.com/devashish-sh/WordShell.git
cd WordShell

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Offline Dataset Setup

Datasets are downloaded directly from official upstream sources into separate local SQLite files
under `~/.local/share/wordshell/datasets/` (or `$WORDSHELL_DATA_DIR/datasets/`):

```bash
# Lite setup (~108 MiB indexed): Open English WordNet only
wordshell setup --lite

# Full setup (~715 MiB indexed): OEWN + Kaikki English + Tatoeba English
wordshell setup --full

# Install or update individual datasets (all downloads support HTTP Range resume):
wordshell setup --dataset oewn
wordshell setup --dataset tatoeba
wordshell setup --dataset kaikki

# Index from already-downloaded local archives completely offline:
wordshell setup --kaikki-file /path/to/kaikki.org-dictionary-English.jsonl.gz
wordshell setup --tatoeba-file /path/to/eng_sentences_detailed.tsv.bz2
```

### Optional: Global Terminal Command (Without Activating `.venv`)

To launch `wordshell` from any directory at any time, create a thin wrapper in `~/.local/bin`
(make sure `~/.local/bin` is on your `$PATH`):

```bash
mkdir -p ~/.local/bin
cat <<'EOF' > ~/.local/bin/wordshell
#!/usr/bin/env bash
exec "/path/to/WordShell/.venv/bin/wordshell" "$@"
EOF
chmod +x ~/.local/bin/wordshell
```

## Usage

### Interactive Mode (Default)

```bash
# Opens in a fresh terminal window on GUI sessions (closes automatically on exit)
wordshell

# Run directly inside your current terminal
wordshell --inline
```

| REPL Command | Description |
| :--- | :--- |
| `search <word>` | Look up a word (`--online`, `--offline`, `--auto`, `--pos <pos>`, `--all`) |
| `history` | Show previous words and simple meanings (**Word** and **Simple Meaning** columns only) |
| `history-details` | Show detailed history (POS, IPA, favorite star, lookup count, last looked up) |
| `favorites` | List saved favorite words |
| `fav add <word>` | Bookmark a word (optional `--note "..."`) |
| `fav remove <word>` | Remove a word from favorites |
| `datasets` | Show installed offline datasets, versions, sizes, and SHA-256 digests |
| `credits` | Display open-source attribution and license documentation |
| `help [command]` | Show available commands or help for a specific command |
| `clear` | Clear the terminal screen |
| `exit` / `quit` | Exit WordShell (closes the fresh window automatically; `Ctrl+D` also exits cleanly) |

### One-Shot CLI Mode (`wordshell`, `dictionary`)

```bash
wordshell search empathy               # Auto mode (offline-first + online enrichment)
wordshell search empathy --online      # Prioritize online dictionary providers
wordshell search empathy --offline     # Strictly offline (zero network requests)
wordshell bank
wordshell lookup ephemeral --all
wordshell search running --pos verb
wordshell history
wordshell history-details
wordshell fav add bank --note "river or finance"
wordshell favorites
wordshell datasets
wordshell credits
```

### Environment Variables

| Variable | Purpose |
| :--- | :--- |
| `WORDSHELL_DATA_DIR` | Override offline datasets & `user_data.db` directory (default: `~/.local/share/wordshell`) |
| `WORDSHELL_CONFIG_DIR` | Override config directory (default: `~/.config/wordshell`) |
| `WORDSHELL_TERMINAL` | Preferred terminal emulator binary when spawning a fresh window (e.g., `kitty`, `alacritty`) |

## Architecture & Data Isolation

Each dataset lives in its own isolated SQLite file and is composed only ephemerally in memory at
query time:

```text
~/.local/share/wordshell/  (or $WORDSHELL_DATA_DIR)
├── user_data.db                  # Personal history, favorites, dataset metadata
├── cache/
│   └── online_cache.db           # Persistent TTL cache for online API lookups (available offline)
└── datasets/
    ├── wn/wn.db                  # Open English WordNet (CC BY 4.0)
    ├── kaikki/kaikki_en.db       # Kaikki.org / English Wiktionary (CC BY-SA 4.0 & GFDL)
    └── tatoeba/tatoeba_en.db     # Tatoeba English FTS5 corpus (CC BY 2.0 FR)
```

## Development & Testing

```bash
ruff check src tests
ruff format --check src tests
pytest -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.

## Licensing & Attribution

Original WordShell application code is licensed under the [MIT License](LICENSE). Upstream
datasets retain their own licenses and attributions; WordShell never redistributes a merged
derivative database. See [ATTRIBUTION.md](ATTRIBUTION.md) and
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for full details.
