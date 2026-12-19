"""The preflight's shared context, written once for every spec reviewer (1.5, E1). 0 tokens.

  preflight_pack.py [--only 7,8] [--base main]    writes .jaro/runs/preflight/context.md

Each spec reviewer used to find the same things on its own, in parallel: the repository's rules,
the Jaro config, STRATEGY and its own spec_check result (≈17 turns and ≈300k units per spec in the
pilots). The pack gives them at once: the rule sections of CLAUDE.md and AGENTS.md, the config
values the checklist uses, the STRATEGY rows of the queued steps and, per step, the spec_check
problems and what its blockers in the queue fix (`queue_blockers`).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, runs_dir

RULE_HEAD = re.compile(
    r"(?i)rule|constraint|convention|must|never|policy|stack|approved"
)
SECTION_CHARS = 4000


def rule_sections(text: str) -> str:
    """The sections of a rules file whose heading names rules or constraints (the whole file
    when it is short or has no such heading)."""
    if len(text) <= SECTION_CHARS:
        return text.strip()
    parts = re.split(r"(?m)^(?=#{1,3} )", text)
    keep = [
        p.strip()
        for p in parts
        if p.startswith("#") and RULE_HEAD.search(p.splitlines()[0])
    ]
    return ("\n\n".join(keep) or text)[: 3 * SECTION_CHARS].strip()


def config_extract(cfg: dict) -> dict:
    return {
        "approved_packages": cfg.get("approved_packages") or [],
        "long_run_minutes": (cfg.get("gates") or {}).get("long_run_minutes", 45),
        "data_facts": (cfg.get("decisions") or {}).get("data_facts", "accept"),
        "preflight_language": (cfg.get("preflight") or {}).get("language", "en"),
        "commands": {k: v for k, v in (cfg.get("commands") or {}).items() if v},
        "aliases": cfg.get("aliases") or {},
    }


def strategy_rows(root: Path, issues: list[int]) -> list[str]:
    f = root / "STRATEGY.md"
    if not f.exists():
        return []
    rows = []
    for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if any(re.search(rf"#{n}\b", ln) for n in issues):
            rows.append(ln.strip())
    return rows


def build(root: Path, steps: dict[int, str], base: str, view=None, queued=None) -> str:
    """steps: issue -> issue body."""
    import spec_check

    out = [
        "# Preflight context (written by preflight_pack.py; read it instead of the sources)",
        "",
    ]
    for name in ("CLAUDE.md", "AGENTS.md"):
        f = root / name
        if f.exists():
            out += [
                f"## Rules from {name}",
                "",
                rule_sections(f.read_text(encoding="utf-8")),
                "",
            ]
    out += ["## Jaro config (what the checklist uses)", "", "```json",
            json.dumps(config_extract(load_config(root)), indent=1, ensure_ascii=False), "```", ""]  # fmt: skip
    rows = strategy_rows(root, list(steps))
    out += ["## STRATEGY rows of the queued steps", "", *(rows or ["None."]), ""]
    for n, body in steps.items():
        text = spec_check.spec_part(body)
        res = spec_check.check(
            text, body, root, base, (lambda b: view(b)["state"]) if view else None
        )
        out += [f"## #{n}: spec_check", "", "```json",
                json.dumps(res["problems"], indent=1, ensure_ascii=False), "```", ""]  # fmt: skip
        blockers = spec_check.queue_blockers(body, view, queued) if view else []
        if blockers:
            out += [f"### #{n}: what its blockers in the queue fix", "", "```json",
                    json.dumps(blockers, indent=1, ensure_ascii=False), "```", ""]  # fmt: skip
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", default="")
    ap.add_argument("--base", default="main")
    a = ap.parse_args(argv)
    root = repo_root()
    import gh_rest as gh

    only = [int(x) for x in re.findall(r"\d+", a.only)]
    items = gh.issue_list(label="queued")
    queued = {int(i["number"]) for i in items}
    steps = {
        int(i["number"]): i.get("body", "")
        for i in items
        if not only or int(i["number"]) in only
    }
    text = build(root, steps, a.base, gh.issue_view, queued)
    d = runs_dir(root) / "preflight"
    d.mkdir(parents=True, exist_ok=True)
    (d / "context.md").write_text(text, encoding="utf-8")
    emit({"ok": True, "out": ".jaro/runs/preflight/context.md", "steps": sorted(steps),
          "chars": len(text)})  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
