# Commands

`PY` is `.venv/Scripts/python` (Windows, PowerShell, at the repository root).

| Purpose | Command |
|---|---|
| Install (dev + docs) | `PY -m pip install -e ".[dev,docs]"` |
| Tests | `PY -m pytest` |
| Format check | `PY -m ruff format --check .` |
| Lint | `PY -m ruff check .` |
| Docs (strict, as CI) | `PY tools/build_docs.py --no-open` |
| Docs, open in the browser | `PY tools/build_docs.py` (`--live` rebuilds on every save) |

## Definition of done

A change is done when tests, format check, lint and the strict docs build all pass, the same
checks the CI runs on every pull request.
