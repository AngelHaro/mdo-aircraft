"""Review of a whole chain of stacked steps at the end of a queue run (1.3, M1).

Each step's reviewer reads only its own step. In commonroad-planner M4 three good PRs left a
contradictory checklist for the human step that followed: #32 said "re-run the full delivery",
#33 said "commit the targets as they are now", and the tag named a commit that DELIVERY.json no
longer recorded. Nobody saw it, because no check reads the chain as a whole.

  chain_review.py bundle   write .jaro/runs/chain-review.json for the run in queue.json
  chain_review.py run      bundle + one reviewer call (`# TASK chain-review`) → findings JSON

The queue process calls `run` before the chain report when the run opened ≥ 2 PRs and they carry
instructions for people (PR sections *Next steps* / *Check before merging*, or user-facing docs).
`chain_review: off` in .jaro/config.yml turns it off. Never fails the run.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from jaro_lib import emit, load_config, py_env, repo_root, run, runs_dir

SECTIONS = ("Next steps", "Check before merging", "Checklist", "Manual steps")
DOC_RE = re.compile(r"(^docs/|^README|^COMMANDS\.md$|^[^/]+\.md$)", re.IGNORECASE)
SKIP_RE = re.compile(r"^(log|plans|steps|decisions|\.jaro|\.claude)/")
RECORD_RE = re.compile(r"\.(json|ya?ml|csv)$", re.IGNORECASE)
MAX_DOC = 12_000
MAX_RECORD = 6_000
BUNDLE = "chain-review.json"
TIMEOUT_S = 900


def _sections(body: str) -> dict[str, str]:
    """The PR body's sections meant for people (heading → text)."""
    out: dict[str, str] = {}
    parts = re.split(r"(?m)^##+\s+", body or "")
    for part in parts[1:]:
        head, _, text = part.partition("\n")
        if any(head.strip().lower().startswith(s.lower()) for s in SECTIONS):
            out[head.strip()] = text.strip()[:4000]
    return out


def _show(root: Path, ref: str, path: str, limit: int) -> str:
    text = run(["git", "show", f"{ref}:{path}"], cwd=root, check=False)
    return text if len(text) <= limit else text[:limit] + "\n…(truncated)"


def bundle(root: Path, state: dict) -> dict:
    """What the chain left for people to do: each PR's sections for people, the final version of
    every user-facing document the chain touched, and the small records next to them."""
    import gh_rest as gh

    prs = [e for e in state.get("log", []) if e.get("kind") == "pr" and e.get("pr")]
    out: dict = {"prs": [], "docs": {}, "records": {}}
    last_ref = ""
    paths: list[str] = []
    for e in prs:
        try:
            pr = gh.pr_view(int(e["pr"]))
            files = (
                gh.api("GET", f"repos/{gh.repo()}/pulls/{e['pr']}/files?per_page=100")
                or []
            )
        except Exception:  # noqa: BLE001, S112 - a PR we cannot read is left out
            continue
        last_ref = f"origin/{pr.get('headRefName')}"
        out["prs"].append(
            {
                "issue": e["issue"],
                "pr": e["pr"],
                "title": pr.get("title", ""),
                "sections": _sections(pr.get("body") or ""),
            }
        )
        paths += [f["filename"] for f in files if f.get("status") != "removed"]
    if last_ref:
        run(["git", "fetch", "origin"], cwd=root, check=False)
        for p in dict.fromkeys(paths):
            if SKIP_RE.match(p):
                continue
            if DOC_RE.search(p):
                out["docs"][p] = _show(root, last_ref, p, MAX_DOC)
            elif RECORD_RE.search(p):
                text = _show(root, last_ref, p, MAX_RECORD + 1)
                if text and len(text) <= MAX_RECORD:
                    out["records"][p] = text
    out["ref"] = last_ref
    return out


def needed(b: dict) -> bool:
    return len(b.get("prs", [])) >= 2 and (
        any(p["sections"] for p in b["prs"]) or bool(b.get("docs"))
    )


def _agent_prompt(root: Path) -> Path | None:
    """The reviewer's rules without their frontmatter (project copy first, then the plugin)."""
    here = Path(__file__).resolve().parent
    cands = [
        root / ".claude" / "agents" / "reviewer.md",
        here.parent / "agents" / "reviewer.md",
    ]
    try:
        import projects

        plugin = projects.installed_plugin()[1]
        if plugin:
            cands.append(plugin / "agents" / "reviewer.md")
    except Exception:  # noqa: BLE001, S110 - the other places are enough
        pass
    for f in cands:
        if f.exists():
            text = f.read_text(encoding="utf-8")
            if text.startswith("---"):
                text = text.split("---", 2)[2]
            tmp = Path(tempfile.mkdtemp()) / "reviewer.md"
            tmp.write_text(text, encoding="utf-8")
            return tmp
    return None


def review(root: Path, cfg: dict, state: dict) -> dict:
    """{'ok', 'findings', 'handoff', 'checked'} or {'skipped': why}."""
    if (cfg.get("chain_review") or "auto") == "off" or state.get("cloud"):
        return {"skipped": "off"}
    try:
        b = bundle(root, state)
    except Exception as exc:  # noqa: BLE001 - never fails the run
        return {"skipped": f"bundle: {exc}"[:200]}
    if not needed(b):
        return {"skipped": "not needed"}
    f = runs_dir(root) / BUNDLE
    f.write_text(json.dumps(b, indent=2, ensure_ascii=False), encoding="utf-8")
    import jaro_step

    exe = jaro_step.claude_exe()
    prompt = _agent_prompt(root)
    if not exe or not prompt:
        return {"skipped": "no claude or no reviewer agent"}
    model = (cfg.get("builder") or {}).get("model") or "opus"
    cmd = [
        exe, "-p", "--model", model, "--output-format", "json",
        "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
        "--tools", "Read", "Grep", "Glob", "Bash",
        "--append-system-prompt-file", str(prompt),
    ]  # fmt: skip
    task = f"# TASK chain-review\nBundle: .jaro/runs/{BUNDLE}\n"
    try:
        res = subprocess.run(
            cmd, input=task, cwd=root, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=TIMEOUT_S, check=False, env=py_env(),
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"skipped": f"reviewer: {exc}"[:200]}
    return parse(res.stdout)


def parse(stdout: str) -> dict:
    try:
        text = json.loads(stdout or "{}").get("result", "") or ""
    except ValueError:
        text = stdout or ""
    m = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict) or "findings" not in data:
        return {"skipped": "no JSON from the reviewer", "raw": text[-500:]}
    return {"ok": True, **data}


def render(res: dict) -> list[str]:
    """Lines for the top of the chain report."""
    if not res.get("ok"):
        return []
    lines = ["## Chain review (instructions for people across the chain)"]
    found = res.get("findings") or []
    if not found:
        lines.append(
            "No contradictions between the chain's instructions and its records."
        )
    for x in found:
        lines.append(
            f"- **{x.get('severity', '?')}** {x.get('title', '')} — {x.get('file_line', '')}: "
            f"{x.get('evidence', '')} → {x.get('suggested_fix', '')}"
        )
    if res.get("handoff"):
        lines += ["", "### Hand-off for the next human step (checked against the records)", "",
                  "```bash", str(res["handoff"]).strip(), "```"]  # fmt: skip
    return lines + [""]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["bundle", "run"])
    a = ap.parse_args(argv)
    root = repo_root()
    try:
        state = json.loads((runs_dir(root) / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        emit({"ok": False, "error": "no queue.json"})
        return 0
    if a.cmd == "bundle":
        b = bundle(root, state)
        (runs_dir(root) / BUNDLE).write_text(
            json.dumps(b, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        emit(
            {
                "ok": True,
                "needed": needed(b),
                "prs": len(b["prs"]),
                "docs": list(b["docs"]),
            }
        )
    else:
        emit(review(root, load_config(root), state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
