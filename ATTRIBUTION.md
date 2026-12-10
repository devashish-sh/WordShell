# Attribution & Dataset Licensing

DiDicktionary integrates open-source linguistic datasets and libraries without bundling upstream
data in this repository. Each dataset is downloaded directly by the user from official upstream
sources into its own separate local SQLite database to preserve individual dataset licenses and
avoid unauthorized derivative database redistribution.

## Active v1.0.0 Offline Datasets

### 1. Open English WordNet (OEWN) — `datasets/wn/wn.db`
- **Project:** Global WordNet Association — Open English WordNet
- **Repository:** https://github.com/globalwordnet/english-wordnet
- **Website:** https://en-word.net/
- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0)
- **License URL:** https://creativecommons.org/licenses/by/4.0/
- **Usage:** Provides English synsets, original lexical definitions, part-of-speech groupings,
  semantic relations (synonyms, antonyms, hypernyms, hyponyms, derivations), pronunciations
  (where available in OEWN+), and example sentences via the `wn` Python library.
- **Modifications:** Original definitions are preserved verbatim. DiDicktionary derives concise
  beginner-friendly summaries deterministically at runtime without modifying the underlying OEWN
  database.

### 2. Kaikki.org / English Wiktionary — `datasets/kaikki/kaikki_en.db`
- **Source:** https://kaikki.org/dictionary/English/ (extracted via `tatuylonen/wiktextract`)
- **Upstream Content:** English Wiktionary (Wikimedia Foundation contributors)
- **Data License:** Dual-licensed under Creative Commons Attribution-ShareAlike 4.0 International
  (CC BY-SA 4.0) and GNU Free Documentation License (GFDL)
- **License URL:** https://creativecommons.org/licenses/by-sa/4.0/
- **Isolation Policy:** Stream-indexed locally on the user's machine into its own isolated
  `kaikki_en.db` file and composed only ephemerally in memory at runtime. Never merged into a
  redistributed combined database.

### 3. Tatoeba English Sentences — `datasets/tatoeba/tatoeba_en.db`
- **Source:** https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences_detailed.tsv.bz2
- **Website:** https://tatoeba.org/
- **Data License:** Creative Commons Attribution 2.0 France (CC BY 2.0 FR), with some entries under CC0
- **License URL:** https://creativecommons.org/licenses/by/2.0/fr/
- **Attribution Policy:** Individual sentence contributor usernames are stored in `tatoeba_en.db`
  and displayed (`@username`) alongside every rendered Tatoeba example sentence.

## Optional Future Extensions (Not Bundled)

- **sdcv** (`Dushistov/sdcv`, GPL-2.0-or-later): If integrated later, must be invoked strictly as
  an external CLI subprocess (`sdcv -n --json`), never linked or imported in-process.
- **FreeDict** (`freedict/fd-dictionaries`, mixed GPL/GFDL/CC BY-SA per dictionary): Optional
  user-installed bilingual StarDict packs.
- **PyGlossary** (`ilius/pyglossary`, GPL-3.0-or-later): Explicitly excluded from runtime imports
  to avoid GPLv3 copyleft contamination.
