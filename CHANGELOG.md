# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow the
phase scheme in [ROADMAP.md](ROADMAP.md) (`v0.<phase>.x`).

## [Unreleased]

### Added
- Project instructions, roadmap and Claude Code commands.
- Repository hygiene: MIT license, `.gitignore`, `.gitattributes`, README, changelog, third-party
  register, ADR template.
- Python package skeleton (`src/deepsearch`, uv, Python 3.12) and `deepsearch --version`.
- Settings: defaults < `config.yaml` < `DEEPSEARCH_<SECTION>__<KEY>` env vars, with clear errors
  for typos and invalid values (`config.yaml.example` documents every key).
- Automated check that SQLite FTS5 (with `unicode61 remove_diacritics 2`) is available.
- Test layout with level markers applied from the folder (`unit`, `integration`, `e2e`, `e2e_ui`).
