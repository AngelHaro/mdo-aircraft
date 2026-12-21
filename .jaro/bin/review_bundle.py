"""Everything a reviewer needs, in one call. 0 tokens.

  review_bundle.py --issue N --mode final [--out .jaro/runs/N/bundle.json]   (what Jaro uses)
  review_bundle.py --issue N --mode step --plan-step P [--since-review] [--exclude T ...]

Prints one compact JSON object (with --out: writes it there and prints only the checks result, so
the builder never reads its own diff back; the reviewer reads the file):
  spec     path of the step spec
  checks   checks.py result (targeted in step mode, --full in final mode), failures only; the run is
           recorded in checks.jsonl like any other (it is the evidence step_commit.py --require-green reads)
  touches  touches.py classify: free / justified / prohibited files
  notes    the builder's notes file (--notes FILE), verbatim, if it exists
  stat     git diff --stat of the whole plan step (step: last commit -> working tree, untracked
           included) or of the whole branch (final: merge-base -> HEAD)
  diff     the diff with 3 lines of context. With --since-review and a mark from the previous review
           (.jaro/runs/N/reviewed-P<p>.tree, or reviewed-final.tree), only what changed since then
           ("delta": true); without a mark, the whole plan step / branch.
  summarized  data and generated files (review.summarize_globs, or larger than review.summarize_kb):
           name, size, +added -removed and the first changed lines, never the whole diff
  omitted  files left out of `diff` because it passed review.max_diff_kb (code first, then tests,
           then the rest); open them if you need them

The reviewed tree is marked at the end, so the next review can ask for the delta.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

from checks import log_run, run_checks
from frozen_tests import branch_test_changes
from jaro_lib import current_run, load_config, repo_root, run, runs_dir, tree_id
from spec_check import step_type
from touches import classify_all

DEFAULT_GLOBS = [
    "results/*.csv",
    "results/*.parquet",
    "results/*.json",
    "experiments/*.csv",
    "experiments/*.parquet",
    "experiments/*.json",
    "data/*.csv",
    "data/*.parquet",
    "data/*.json",
    "*.lock",
]
CODE_EXT = (
    ".py",
    ".js",
    ".ts",
    ".c",
    ".cpp",
    ".h",
    ".f90",
    ".m",
    ".rs",
    ".go",
    ".java",
)


def mark_path(root: Path, issue, label: str) -> Path:
    d = runs_dir(root) / str(issue)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"reviewed-{label}.tree"


def diff_ends(
    root: Path, mode: str, base: str, label: str, issue, since: bool
) -> tuple:
    """(from, to, delta) trees/commits for the diff, and whether it is a delta."""
    now = tree_id(root)
    if mode == "final":
        start = run(
            ["git", "merge-base", f"origin/{base}", "HEAD"], cwd=root, check=False
        ).strip()
    else:
        start = run(["git", "rev-parse", "HEAD^{tree}"], cwd=root, check=False).strip()
    mark = mark_path(root, issue, label)
    if since and mark.exists():
        prev = mark.read_text(encoding="utf-8").strip()
        if (
            prev
            and run(["git", "cat-file", "-t", prev], cwd=root, check=False).strip()
            == "tree"
        ):
            return start, prev, now, True
    return start, start, now, False


def numstat(root: Path, a: str, b: str) -> list[tuple[str, str, str]]:
    out = run(["git", "diff", "--numstat", a, b], cwd=root, check=False)
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            rows.append((parts[0], parts[1], parts[2]))
    return rows


def blob_size(root: Path, tree: str, path: str) -> int:
    out = run(
        ["git", "cat-file", "-s", f"{tree}:{path}"], cwd=root, check=False
    ).strip()
    return int(out) if out.isdigit() else 0


def is_summarized(path: str, size: int, globs: list[str], limit_kb: int) -> bool:
    return size > limit_kb * 1024 or any(fnmatch.fnmatch(path, g) for g in globs)


def rank(path: str) -> int:
    name = Path(path).name
    if path.endswith(CODE_EXT) and not (
        name.startswith("test_") or "/tests/" in f"/{path}"
    ):
        return 0
    if path.endswith(CODE_EXT):
        return 1
    return 2


CONSUMER_MAX = 8
CONSUMER_CHARS = 3000


def consumers(issue) -> list[dict]:
    """Design steps (1.0.4): the open steps that list this one in *Blocked by*, with the parts of
    their specs that use the contract (Goal, Interfaces, Context to read). The reviewer checks the
    design against what its consumers need (commonroad-planner #13 got 0 findings in 1 min)."""
    try:
        import gh_rest as gh
        from jaro_lib import parse_issue_fields
        from spec_check import sections, spec_part

        out = []
        for it in gh.issue_list(state="open"):
            body = it.get("body") or ""
            if int(issue) not in parse_issue_fields(body).get("blocked_by", []):
                continue
            secs = sections(spec_part(body))
            parts = [
                f"## {k}\n{secs[k].strip()}"
                for k in ("Goal", "Interfaces", "Context to read")
                if secs.get(k, "").strip()
            ]
            text = "\n\n".join(parts) or body
            out.append(
                {
                    "issue": it["number"],
                    "title": it["title"],
                    "uses": text[:CONSUMER_CHARS],
                }
            )
            if len(out) >= CONSUMER_MAX:
                break
        return out
    except Exception as exc:  # noqa: BLE001 - the bundle never fails on GitHub problems
        return [{"error": f"consumers not read: {exc}"[:200]}]


DEFAULT_RESULTS_GLOBS = [
    "experiments/**/reference/**",
    "**/results.csv",
    "**/run.json",
    "decisions/**",
]


def results_review(root: Path, cfg: dict, spec_text: str, kind: str, base: str) -> dict:
    """1.1 (C2): a step that measures, or commits reference results, gets the reviewer's
    "Results" section: the committed result files and the claims of its PR body. Turned on by
    data, never by the model (commonroad-planner block B: a false causal claim and a lost status
    went through a 1-minute review)."""
    globs = (cfg.get("review") or {}).get("results_globs") or DEFAULT_RESULTS_GLOBS
    changed = run(
        ["git", "diff", "--name-only", f"origin/{base}...HEAD"], cwd=root, check=False
    ).splitlines()
    files = [f for f in changed if any(fnmatch.fnmatch(f, g) for g in globs)]
    measures = kind == "measurement" or "### Measurement" in spec_text
    if not measures and not any(
        fnmatch.fnmatch(f, g) for f in files for g in globs[:3]
    ):
        return {}
    run_dir = runs_dir(root) / str((current_run(root) or {}).get("issue") or "")
    body = run_dir / "pr-body.md"
    return {
        "on": True,
        "result_files": files[:40],
        "pr_body": body.read_text(encoding="utf-8")[:6000] if body.exists() else "",
        "docs_changed": [f for f in changed if f.startswith(("docs/", "README"))][:20],
    }


UPSTREAM = re.compile(r"(?i)\bfrom\s+#\d+\b")
SKIP_DOC_CHECK = (
    "tests/",
    "test/",
    ".jaro/",
    "log/",
    "plans/",
    "decisions/",
    ".github/",
)


def pr_section(body: str, head: str, limit: int = 3000) -> str:
    m = re.search(rf"(?ms)^{re.escape(head)}\s*$(.*?)(?=^## |\Z)", body)
    return m.group(1).strip()[:limit] if m else ""


def author_claims(root: Path, issue: int) -> dict:
    """1.5 (A5): what the author decided alone, read next to the spec's criteria and *Decisions*.
    The reviewer of one diff cannot see a decision written only in the PR body."""
    body_p = runs_dir(root) / str(issue) / "pr-body.md"
    body = body_p.read_text(encoding="utf-8") if body_p.exists() else ""
    out = {}
    for key, head in (
        ("decisions_without_asking", "## Decisions taken without asking"),
        ("spec_criteria_not_met", "## Spec criteria not met"),
    ):
        text = pr_section(body, head)
        if text and not re.fullmatch(r"(?i)none\.?", text):
            out[key] = text
    return out


TOP_LAYER_END = re.compile(r"(?m)^---\s*$|^\*\*Details for the next session\*\*")


def block_answers(issue: int, limit: int = 2000) -> list[dict]:
    """Every block of this step with Ángel's answer to it (1.6, D4). Before, an answer that changed
    a criterion ("keep 1e-5") reached the builder but not the reviewer, who compared with the spec
    and could report the answered value as a changed criterion."""
    import gh_rest as gh
    from queue_state import BLOCK_PREFIXES, block_answer

    try:
        comments = gh.issue_comments(issue)
    except Exception:  # noqa: BLE001 - context only
        return []
    marks = [
        i for i, c in enumerate(comments)
        if (c.get("body") or "").lstrip().startswith(BLOCK_PREFIXES)
    ]  # fmt: skip
    out = []
    for k, i in enumerate(marks):
        end = marks[k + 1] if k + 1 < len(marks) else len(comments)
        ans = block_answer(comments[:end])
        if ans.get("answer"):
            out.append({"block": (ans.get("block_reason") or "")[:limit],
                        "answer": ans["answer"][:limit]})  # fmt: skip
    return out


def blocker_deliveries(blocked_by: list[int], limit: int = 3000) -> list[dict]:
    """1.5 (E2): what each blocker's open PR told the next step (its top layer: result, checks,
    follow-ups). A step's review read its own diff only, so a value or a warning the previous step
    left for this one went unseen."""
    import gh_rest as gh

    out = []
    for b in blocked_by:
        try:
            pr = gh.find_pr_for_issue(b) or gh.find_pr_for_issue(b, state="closed")
        except Exception:  # noqa: BLE001, S112 - GitHub down: the bundle goes without it
            continue
        if not pr:
            continue
        body = pr.get("body") or ""
        m = TOP_LAYER_END.search(body)
        out.append(
            {
                "issue": b,
                "pr": pr["number"],
                "top": (body[: m.start()] if m else body)[:limit].strip(),
            }
        )
    return out


def undocumented_new_files(root: Path, base: str) -> list[str]:
    """1.5 (A5): files the branch adds that neither SPECIFICATIONS.md nor the README mentions
    (by path, name or folder). 0 tokens; the reviewer judges whether a doc must name them."""
    docs = ""
    for name in ("SPECIFICATIONS.md", "README.md"):
        f = root / name
        if f.is_file():
            docs += f.read_text(encoding="utf-8", errors="replace")
    if not docs:
        return []
    added = run(["git", "diff", "--name-only", "--diff-filter=A", f"origin/{base}...HEAD"],
                cwd=root, check=False).split()  # fmt: skip
    out = []
    for rel in added:
        name = Path(rel).name
        if (
            rel.startswith(SKIP_DOC_CHECK)
            or name.startswith("test_")
            or name == "__init__.py"
        ):
            continue
        parent = str(Path(rel).parent).replace("\\", "/")
        if (
            rel in docs
            or name in docs
            or (parent not in (".", "") and parent + "/" in docs)
        ):
            continue
        out.append(rel)
    return out[:30]


COPY_MIN_SHARE = 0.6
COPY_MIN_LINES = 40


def near_copies(root: Path, base: str) -> list[dict]:
    """1.4 (T5): files the branch adds that repeat most of an existing file of the same kind
    (commonroad-planner `test_v16/v17/v18_reference.py`, 576 → 626 → 681 lines, each a copy of the
    last). Deterministic: line multisets compared with the base's files of the same suffix in the
    same folder; 0 tokens."""
    from collections import Counter

    added = run(["git", "diff", "--name-only", "--diff-filter=A", f"origin/{base}...HEAD"],
                cwd=root, check=False).split()  # fmt: skip
    out = []
    for rel in added:
        f = root / rel
        if f.suffix not in (".py", ".md", ".yaml", ".yml") or not f.is_file():
            continue
        lines = [ln.strip() for ln in f.read_text(encoding="utf-8", errors="replace").splitlines()
                 if len(ln.strip()) > 3]  # fmt: skip
        if len(lines) < COPY_MIN_LINES:
            continue
        mine = Counter(lines)
        best = (0.0, "")
        for other in f.parent.glob(f"*{f.suffix}"):
            orel = str(other.relative_to(root)).replace("\\", "/")
            if orel == rel or orel in added:
                continue
            theirs = Counter(ln.strip() for ln in other.read_text(encoding="utf-8", errors="replace")
                             .splitlines() if len(ln.strip()) > 3)  # fmt: skip
            share = sum((mine & theirs).values()) / max(1, len(lines))
            if share > best[0]:
                best = (share, orel)
        if best[0] >= COPY_MIN_SHARE:
            out.append(
                {"file": rel, "copy_of": best[1], "shared_lines": round(best[0], 2)}
            )
    return out


def build(root: Path, cfg: dict, state: dict, a) -> dict:
    issue = a.issue
    base = state.get("base", "main")
    review_cfg = cfg.get("review", {}) or {}
    globs = review_cfg.get("summarize_globs") or DEFAULT_GLOBS
    limit_kb = int(review_cfg.get("summarize_kb", 200))
    max_kb = int(review_cfg.get("max_diff_kb", 60))
    label = "final" if a.mode == "final" else f"P{a.plan_step}"

    import time

    t0 = time.time()
    report = run_checks(root, cfg, state, a.mode == "final", a.exclude)
    try:
        log_run(root, state.get("issue") or issue, report, time.time() - t0)
    except OSError:
        pass
    checks = {"ok": report["ok"]}
    for k in ("tests", "lint", "smoke"):
        if k in report:
            r = report[k]
            checks[k] = {
                x: r[x] for x in ("ok", "skipped", "summary", "tail") if x in r
            }

    out: dict = {
        "mode": a.mode,
        "label": label,
        "spec": state.get("spec") or state.get("plan") or "",
        "checks": checks,
    }
    spec_rel = out["spec"]
    spec_text = (
        (root / spec_rel).read_text(encoding="utf-8", errors="replace")
        if spec_rel and (root / spec_rel).is_file()
        else ""
    )
    out["type"] = step_type(spec_text)
    if out["type"] == "design" and a.mode == "final":
        out["consumers"] = consumers(issue)
    if a.mode == "final":
        rr = results_review(root, cfg, spec_text, out["type"], base)
        if rr:
            from close_step import baseline_of

            bl = baseline_of(spec_text)
            if bl:
                rr["baseline"] = (
                    bl  # 1.5 (A2): the PR's `Against …` line is checked against it
                )
            out["results_review"] = rr
        out.update(author_claims(root, issue))
        upstream = [ln.strip() for ln in spec_text.splitlines() if UPSTREAM.search(ln)]
        if upstream:
            out["upstream_values"] = upstream[
                :20
            ]  # 1.5 (A3): values another step delivers
        try:
            undoc = undocumented_new_files(root, base)
        except Exception:  # noqa: BLE001 - a hint never breaks the bundle
            undoc = []
        if undoc:
            out["undocumented_new_files"] = undoc
        deliveries = blocker_deliveries(state.get("blocked_by") or [])
        if deliveries:
            out["blocker_deliveries"] = deliveries
        answers = block_answers(issue)
        if (
            answers
        ):  # 1.6 (D4): Ángel's answers override the spec; the reviewer must know them
            out["block_answers"] = answers
    out["touches"] = classify_all(root, cfg, state, f"origin/{base}")
    out["test_changes"] = branch_test_changes(root, base)
    if a.mode == "final":
        try:
            copies = near_copies(root, base)
        except Exception:  # noqa: BLE001 - a hint never breaks the bundle
            copies = []
        if copies:
            out["copies"] = copies
    if a.notes and Path(a.notes).exists():
        out["notes"] = Path(a.notes).read_text(encoding="utf-8")[:6000]

    start, frm, to, delta = diff_ends(root, a.mode, base, label, issue, a.since_review)
    if a.mode == "final":
        to_ref = "HEAD"
        frm = frm if delta else start
    else:
        to_ref = to
    out["stat"] = run(
        ["git", "diff", "--stat", start, to_ref], cwd=root, check=False
    ).strip()[-4000:]
    out["delta"] = delta

    budget = max_kb * 1024
    diffs, summarized, omitted = [], [], []
    rows = sorted(numstat(root, frm, to_ref), key=lambda r: (rank(r[2]), r[2]))
    tree_for_size = (
        to
        if a.mode != "final"
        else run(["git", "rev-parse", "HEAD^{tree}"], cwd=root, check=False).strip()
    )
    for added, removed, path in rows:
        size = blob_size(root, tree_for_size, path)
        binary = added == "-"
        if binary or is_summarized(path, size, globs, limit_kb):
            patch = run(
                ["git", "diff", "-U0", frm, to_ref, "--", path], cwd=root, check=False
            )
            first = [
                ln
                for ln in patch.splitlines()
                if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
            ][:5]
            summarized.append(
                {
                    "file": path,
                    "bytes": size,
                    "added": added,
                    "removed": removed,
                    "first_lines": first,
                }
            )
            continue
        patch = run(
            ["git", "diff", "-U3", frm, to_ref, "--", path], cwd=root, check=False
        )
        if len(patch.encode("utf-8")) > budget:
            omitted.append({"file": path, "added": added, "removed": removed})
            continue
        budget -= len(patch.encode("utf-8"))
        diffs.append(patch)
    out["diff"] = "\n".join(diffs)
    if summarized:
        out["summarized"] = summarized
    if omitted:
        out["omitted"] = omitted
    mark_path(root, issue, label).write_text(to + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", type=int, required=True)
    ap.add_argument("--mode", choices=["step", "final"], required=True)
    ap.add_argument("--plan-step", type=int, default=0)
    ap.add_argument("--since-review", action="store_true")
    ap.add_argument("--notes", default="")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument(
        "--out", default="", help="write the bundle here; print only a summary"
    )
    ap.add_argument(
        "--wait",
        action="store_true",
        help="wait for a bundle being built in the background",
    )
    raw = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(raw)
    root = repo_root()
    cfg = load_config(root)
    state = current_run(root) or {"issue": a.issue}
    from checks import reusable_full

    excl = list(dict.fromkeys(a.exclude + (state.get("known_failing") or [])))
    if a.mode == "final" and not reusable_full(root, cfg, state, excl):
        # 1.5 (C1): its full checks may outlive the prompt cache; 1.6 (T2): not if already green
        import bg

        own = [
            sys.executable,
            str(Path(__file__).resolve()),
            *(x for x in raw if x != "--wait"),
        ]
        code = bg.maybe(root, cfg, a.issue, "bundle-final", own, a.wait)
        if code is not None:
            return code
    bundle = build(root, cfg, state, a)
    text = json.dumps(bundle, indent=1, ensure_ascii=False) + "\n"
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        summary = {
            "ok": bundle["checks"]["ok"],
            "checks": bundle["checks"],
            "out": a.out,
            "files": len(bundle.get("stat", "").splitlines()),
            **({"omitted": bundle["omitted"]} if bundle.get("omitted") else {}),
        }
        sys.stdout.write(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(text)
    return 0 if bundle["checks"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
