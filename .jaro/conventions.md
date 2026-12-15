# Project conventions (builder)

- Python code blocks inside Markdown files outside the ruff exclusions (e.g. `docs/knowledge/spec/*.md`) must pass `ruff format --check`: ruff formats them too, and an unformatted block fails CI. Write them formatted (one space before `#`, two blank lines between top-level classes and functions, no column-aligned comments) or run `ruff format <file>` before committing. Source: PR #54 (15 Dec 2026).
