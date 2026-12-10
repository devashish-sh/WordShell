# Third-Party Software Licenses

DiDicktionary's original application code is licensed under the MIT License (`LICENSE`), subject to
final licensing verification. Below are the licenses of all direct and transitive runtime Python
dependencies used in Phase 1.

## Direct Runtime Dependencies

| Package | Repository | License | Role |
| :--- | :--- | :--- | :--- |
| `rich` | https://github.com/Textualize/rich | MIT | Terminal UI rendering (tables, panels, columns, progress bars) |
| `wn` | https://github.com/goodmami/wn | MIT | Open English WordNet SQLite interface & lemmatizer |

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

- **PyGlossary** (`GPL-3.0-or-later`): Not imported or bundled in DiDicktionary to avoid strong
  copyleft obligations on the MIT-licensed codebase.
- **Tatoeba Web (`tatoeba2`)** (`AGPL-3.0`): Never imported or copied; only raw open data exports
  are consumed in Phase 3.
