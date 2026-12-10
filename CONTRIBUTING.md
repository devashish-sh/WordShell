# Contributing to WordShell

Thanks for your interest in WordShell.

## Before contributing

1. Check existing issues and discussions before starting substantial work.
2. Keep changes focused; WordShell's v1.0.0 MVP intentionally avoids unrelated features.
3. Preserve the separation between OEWN, Kaikki/Wiktionary, Tatoeba, and personal user data.
4. Preserve upstream attribution and contributor credits.
5. Do not commit downloaded datasets, local database files, caches, credentials, or personal user data.

## Development checks

After installing the development dependencies, run:

```bash
ruff check src tests
pytest -v
```

Add or update tests when changing dataset ingestion, provider behavior, CLI commands, REPL behavior, storage, or attribution.

## Pull requests

A useful pull request should explain:

- What changed and why.
- How the change was tested.
- Whether it affects offline behavior or dataset compatibility.
- Whether it changes displayed attribution or licensing behavior.

Keep the terminal interface consistent with the existing single-panel, sense-separated design unless a change is necessary to fix a defect.
