# Third-party components

Every dependency and model is recorded here **before** it is added. Policy: no GPL/AGPL.

## Python dependencies
| Name | Version | License | Why |
|---|---|---|---|
| typer | 0.29.3 | MIT | CLI framework (`deepsearch` command) |
| rich | 15.0.0 | MIT | (via typer) formatted terminal output |
| pydantic | 2.14.4 | MIT | Validated, typed settings (later: API schemas) |
| pydantic-core | 2.50.5 | MIT | (via pydantic) compiled validation core |
| PyYAML | 6.0.4 | MIT | Reading `config.yaml` |

### Development only
| Name | Version | License | Why |
|---|---|---|---|
| uv_build | 0.13.x | MIT OR Apache-2.0 | Build backend |
| ruff | 0.17.6 | MIT | Lint + format |
| pyright | 1.1.414 | MIT | Static type checking (strict on `text/`, `search/`, `store/`) |
| pytest | 9.2.0 | MIT | Test runner |
| pytest-cov | 7.1.0 | MIT | Coverage |
| pre-commit | 4.7.0 | MIT | Git hook runner |
| pre-commit-hooks | 6.0.0 | MIT | Whitespace, EOF, large-file, private-key, YAML/TOML checks |
| pip-licenses | (CI only, `uv run --with`) | MIT | License policy check in CI |
| hypothesis | 6.155.7 (pinned) | MPL-2.0 | Property-based tests. MPL-2.0 is file-level copyleft, fine for an unmodified dev tool. Pinned to the last pure-Python release: newer ones ship only a compiled extension that Windows Smart App Control blocks on the dev machine. |

## Models
| Name | Source | License | Used for |
|---|---|---|---|

## Inspiration (no code used)
- [Mesa](https://github.com/biantsh/mesa) — MIT. Ideas only (hybrid search, per-category z-score
  normalization, per-chunk locators, blended query vectors). If any implementation ends up closely
  mirroring a specific Mesa function, it is marked in a code comment and Mesa's MIT notice is added here.
