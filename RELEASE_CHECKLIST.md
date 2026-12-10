# WordShell v1.0.0 release checklist

## Repository publication

- [x] Public repository created.
- [x] Initial README, attribution notes, contributing guide, and Git ignore rules committed.
- [ ] Push application package source (`src/`).
- [ ] Push test suite (`tests/`).
- [ ] Push `pyproject.toml` and any required packaging/configuration files.
- [ ] Confirm no local databases, downloaded corpora, virtual environments, secrets, or user data are included.

## Local verification

Developer-reported checks from the v1.0.0 completion report:

- [x] Ruff: `ruff check src tests` passed.
- [x] Pytest: 39 tests passed.
- [x] OEWN installed and indexed.
- [x] Kaikki English installed and indexed.
- [x] Tatoeba English installed and indexed.
- [x] Interactive lookup inspected locally.

These checks must be rerun after the source is available in the repository.

## Release

- [ ] Add CI workflow for supported Python versions.
- [ ] Verify installation from a clean virtual environment.
- [ ] Verify Lite and Full dataset setup.
- [ ] Confirm final application software licence.
- [ ] Review attribution against exact upstream dataset versions.
- [ ] Add terminal screenshot/demo.
- [ ] Create and publish Git tag `v1.0.0`.
- [ ] Publish GitHub Release notes.

Do not describe the GitHub release as complete until the source, tests, and required metadata are present.
