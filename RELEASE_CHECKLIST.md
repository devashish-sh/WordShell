# WordShell v1.0.0 Release Checklist

## Repository Publication

- [x] Public repository created (`https://github.com/devashish-sh/WordShell`).
- [x] README, attribution notes, third-party licenses, contributing guide, and `.gitignore` ready.
- [x] Application package source (`src/wordshell/`) renamed and aligned with `WordShell`.
- [x] Automated test suite (`tests/`) aligned and passing.
- [x] Packaging metadata (`pyproject.toml`) updated with `wordshell` / `dictionary` entry points and repository URLs.
- [x] Confirmed no local databases, downloaded corpora, virtual environments, secrets, or user data are tracked by Git.

## Local Verification

- [x] Ruff lint: `ruff check src tests` passed (0 errors).
- [x] Ruff format: `ruff format --check src tests` passed.
- [x] Pytest: all automated unit and live offline integration tests passed.
- [x] Open English WordNet (`oewn:2025+`) installed and indexed (`wn.db`).
- [x] Kaikki English installed and indexed (`kaikki_en.db`).
- [x] Tatoeba English installed and indexed (`tatoeba_en.db`).
- [x] Interactive REPL, fresh-window terminal launcher, and single-panel lookup UI verified locally.

## Release Steps

- [x] GitHub Actions CI workflow added (`.github/workflows/ci.yml`) for Python 3.10–3.14.
- [x] MIT application license and upstream dataset attributions documented (`LICENSE`, `ATTRIBUTION.md`, `THIRD_PARTY_LICENSES.md`).
- [ ] Commit and push final WordShell rename & CI updates to `origin/main`.
- [ ] Verify green GitHub Actions CI run on `main`.
- [ ] Create and push Git tag `v1.0.0` (`git tag -a v1.0.0 -m "Release WordShell v1.0.0" && git push origin v1.0.0`).
- [ ] Publish GitHub Release notes.
