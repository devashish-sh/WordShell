# Third-Party Software Licenses

WordShell's original application code is licensed under the [MIT License](LICENSE). Below are the
licenses of all direct and transitive runtime Python dependencies used in WordShell v1.0.0.

## Direct Runtime Dependencies

| Package | Repository | License | Role |
| :--- | :--- | :--- | :--- |
| `rich` | https://github.com/Textualize/rich | MIT | Terminal UI rendering (single-panel document layout, tables, progress bars) |
| `wn` | https://github.com/goodmami/wn | MIT | Open English WordNet SQLite interface & `morphy` lemmatizer |

## Transitive Runtime Dependencies

| Package | Pulled By | License |
| :--- | :--- | :--- |
| `markdown-it-py` | `rich` | MIT |
| `mdurl` | `markdown-it-py` | MIT |
| `pygments` | `rich` | BSD-2-Clause |
| `httpx` | `wn` | BSD-3-Clause |
| `httpcore` | `httpx` | BSD-3-Clause |
| `anyio` | `httpx` | MIT |
| `h11` | `httpcore` | MIT |
| `idna` | `httpx` | BSD-3-Clause |
| `certifi` | `httpx` | MPL-2.0 |
| `typing_extensions` | `anyio` | PSF-2.0 |

## Explicitly Excluded from Runtime Imports

- **PyGlossary** (`GPL-3.0-or-later`): Not imported or bundled in WordShell to avoid strong
  copyleft obligations on the MIT-licensed codebase.
- **Tatoeba Web (`tatoeba2`)** (`AGPL-3.0`): Never imported or copied; only Tatoeba's open
  sentence data exports (`eng_sentences_detailed.tsv.bz2`, CC BY 2.0 FR) are indexed locally.
- **sdcv** (`GPL-2.0-or-later`): Not linked or imported in-process.
