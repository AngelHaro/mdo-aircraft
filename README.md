# mdo-aircraft

Small multidisciplinary design optimisation framework, applied to the A320ceo → A320neo re-engining.

## Status

Early development. Order of the work: `STRATEGY.md`.

## Setup

Windows, from the VS Code integrated terminal (PowerShell), at the repository root:

```powershell
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

## Usage

<!-- Fill in with the first command that does something useful. -->

## Development

| Purpose | Command |
|---|---|
| Tests | `.venv/Scripts/python -m pytest` |
| Lint | `.venv/Scripts/python -m ruff check .` and `.venv/Scripts/python -m ruff format --check .` |

Every pull request runs the same checks in CI. Commands for agents and humans: `COMMANDS.md`.

## Author

Ángel Haro Solís
