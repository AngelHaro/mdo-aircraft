"""Close a step and open its PR in one call. Deterministic: 0 tokens.

  close_step.py --issue N --title T --body-file F --base B --commit-message C [--message M] [--record R]
  close_step.py --open-only --issue N --title T --body-file F --base B --commit-message C [--message M]

1. (not --open-only) session_log.py's close: session log and STRATEGY line. The run record comes from
   facts (run state, findings.md, long runs, checks.jsonl) unless --record gives one.
2. If the repository has its own log format, stop here: {"ok": true, "needs": ["log-format"],
   "draft": ..., "log_name": ...}. The builder rewrites the draft in the repository's format at
   log_name and calls this script again with --open-only.
3. Otherwise: step_commit.py --status done (docs, log, STRATEGY) and the PR opened with --finish
   (pr_check.py). Prints {"ok", "url", "number", ...the close fields}.
   1.1: in a step that measures, the output of the repository's `commands.results_summary` (if
   set) goes into the PR's `## Measurement` (C6); after the PR, the bullets of `## Follow-ups`
   go to the milestone's follow-up issue (D3).
   1.1.1: the PR title is normalised to the commit format's prefix (`S3 #26: …`); the script adds
   `## Frozen tests changed` (every `Test-change:` trailer of the branch) and `## Large files`
   (files over `pr.large_file_kb`, default 100 kB); the follow-up result is kept in
   `.jaro/runs/<N>/follow-ups.json` for the metrics comment.
   1.5: before anything else, the PR body and findings.md are checked against the facts (A1, A2,
   A5): every reviewer finding of `review.json` has its line in findings.md, a finding with a
   literal fix is not left unfixed, and a step whose spec has a `Baseline:` reports the line
   `Against <baseline>: …`. A problem stops with {"ok": false, "fix": [...]}: the builder corrects
   pr-body.md or findings.md and runs the same command again. A spec criterion not met (a section
   `## Spec criteria not met`, or a `spec-criterion` finding not fixed) makes the PR
   `needs-decision`: the section is added if missing, `Closes` becomes `Refs`, the PR gets the
   label and `.jaro/runs/<N>/needs-decision.json` marks it for the queue.
Any other failure stops with {"ok": false, "error"}: the builder blocks the step with that error.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, runs_dir


def attempts_per_plan_step(
    root: Path, issue: int, base: str, checks: list[dict]
) -> dict:
    """Checks runs per plan step: the runs recorded after the previous commit and up to the plan
    step's own commit (its attempts to green, the last one green)."""
    import datetime as dt
    import re

    from jaro_lib import run

    log = run(
        ["git", "log", "--reverse", "--format=%cI%x09%s", f"origin/{base}..HEAD"],
        cwd=root,
        check=False,
    ).splitlines()
    out: dict = {}
    prev = None
    for ln in log:
        stamp, _, subject = ln.partition("\t")
        try:
            when = dt.datetime.fromisoformat(stamp)
        except ValueError:
            continue
        m = re.search(rf"#{issue} P(\d+):", subject)
        if m:
            n = 0
            for r in checks:
                try:
                    t = dt.datetime.fromisoformat(r.get("time", ""))
                except ValueError:
                    continue
                if (prev is None or t > prev) and t <= when:
                    n += 1
            out[m.group(1)] = n
        prev = when
    return out


def build_record(root: Path, issue: int, body_file: str) -> dict:
    """The run record from facts: the run state, findings.md, the long-run records and checks.jsonl."""
    import datetime as dt
    import re

    from jaro_lib import current_run, read_checks_log, runs_dir

    state = current_run(root) or {}
    d = runs_dir(root) / str(issue)
    findings = d / "findings.md"
    rows = [
        ln
        for ln in (
            findings.read_text(encoding="utf-8").splitlines()
            if findings.exists()
            else []
        )
        if ln.strip().startswith(("- ", "* "))
        or re.match(r"^\s*\S+\s+(blocker|major|minor)\b", ln)
    ]
    fixed = sum(1 for ln in rows if re.search(r"—\s*fixed\b", ln))
    checks = read_checks_log(root, issue)
    reds = sum(1 for r in checks if not r.get("ok"))
    iterations = attempts_per_plan_step(root, issue, state.get("base", "main"), checks)
    return {
        "issue": issue,
        "title": state.get("title", ""),
        "spec": state.get("spec", ""),
        "base": state.get("base", "main"),
        "timestamp": dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M"),
        "pr_body_file": body_file,
        "resumed": state.get("resume") or {},
        "stats": {
            "iterations": iterations,
            "findings": {
                "total": len(rows),
                "fixed": fixed,
                "not_fixed": len(rows) - fixed,
            },
            "long_runs": len(list(d.glob("long-*.json"))),
            "observations": {"red checks runs": reds},
        },
    }


def commit_and_open(root: Path, a) -> dict:
    import step_commit
    from pr_check import open_pr

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = step_commit.main(
            ["--issue", str(a.issue), "--message", a.commit_message, "--status", "done"]
        )
    try:
        committed = json.loads(buf.getvalue() or "{}")
    except json.JSONDecodeError:
        committed = {}
    if code != 0 or not committed.get("ok", False):
        return {"ok": False, "error": committed.get("error") or "step_commit failed"}
    body = Path(a.body_file).read_text(encoding="utf-8")
    cfg = load_config(root)
    body = with_results_summary(root, cfg, body)
    body = with_script_sections(root, cfg, body, a.base)
    body = with_asleep_line(root, a.issue, body)
    unmet = unmet_criteria(review_findings(root, a.issue), finding_lines(root, a.issue))
    body, decide = with_needs_decision(body, unmet)
    message = a.message
    if decide and "decisión" not in message:
        message = (
            message + " · necesita tu decisión: criterio de la spec no cumplido"
        ).strip(" ·")
    title = pr_title(cfg, a.issue, a.title, root)
    out = open_pr(root, a.issue, title, body, a.base, True, message)
    if decide and out.get("number"):
        _keep(root, a.issue, "needs-decision.json",
              {"pr": out["number"], "criteria": [f.get("title", "") for f in unmet]})  # fmt: skip
        try:
            import gh_rest as gh

            gh.label_ensure("needs-decision", "d93f0b")
            gh.labels(int(out["number"]), add=["needs-decision"])
        except Exception:  # noqa: BLE001, S110 - the mark file already tells the queue
            pass
        out["gate"] = "needs decision"
    out["sha"] = committed.get("sha", "")
    if out.get("ok", True) and out.get("url"):
        out["follow_ups"] = follow_ups(cfg, a.issue, body, out["url"])
        _keep(root, a.issue, "follow-ups.json", out["follow_ups"])
    return out


SPEC_CRITERIA_HEAD = "## Spec criteria not met"
FALLBACK_HEAD = "## Spec fallback applied outside its trigger"
NOT_FIXED = re.compile(r"—\s*not fixed\b(.*)$", re.IGNORECASE)


def review_findings(root: Path, issue: int) -> list[dict]:
    """The reviewer's findings as it returned them (`review.json`, saved by the builder)."""
    try:
        data = json.loads(
            (runs_dir(root) / str(issue) / "review.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return []
    return [
        f for f in (data.get("findings") or []) if isinstance(f, dict) and f.get("id")
    ]


def finding_lines(root: Path, issue: int) -> dict[str, str]:
    """findings.md: finding id -> its line."""
    p = runs_dir(root) / str(issue) / "findings.md"
    out: dict[str, str] = {}
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in text.splitlines():
        m = re.match(r"^\s*[-*]\s*(\S+)", ln)
        if m:
            out.setdefault(m.group(1), ln.strip())
    return out


def _tags(f: dict) -> list[str]:
    t = f.get("tags") or []
    return [str(x).lower() for x in (t if isinstance(t, list) else [t])]


def unmet_criteria(review: list[dict], lines: dict[str, str]) -> list[dict]:
    """Reviewer findings tagged `spec-criterion` that findings.md leaves not fixed."""
    return [
        f for f in review
        if "spec-criterion" in _tags(f) and NOT_FIXED.search(lines.get(f["id"], ""))
    ]  # fmt: skip


def findings_problems(review: list[dict], lines: dict[str, str]) -> list[str]:
    """1.5 (A5): every finding answered; a literal fix applied (or refused with the spec)."""
    out = []
    for f in review:
        ln = lines.get(f["id"])
        if ln is None:
            out.append(f"findings.md has no line for {f['id']} ({f.get('title', '')})")
            continue
        m = NOT_FIXED.search(ln)
        if m and f.get("literal") and "spec" not in m.group(1).lower():
            out.append(
                f"{f['id']} has a literal fix ({f.get('suggested_fix', '')[:120]}): apply it, "
                "or give the line of the spec that rules it out"
            )
    return out


def spec_text(root: Path) -> str:
    from jaro_lib import current_run

    spec = (current_run(root) or {}).get("spec") or ""
    try:
        return (root / spec).read_text(encoding="utf-8") if spec else ""
    except OSError:
        return ""


BASELINE = re.compile(r"(?im)^\s*[-*]\s*Baseline:\s*(.+)$")


def baseline_of(text: str) -> str:
    """1.5 (A2): the spec's `Baseline:` ('' when absent or `None …`)."""
    m = BASELINE.search(text or "")
    if not m:
        return ""
    v = m.group(1).strip()
    return "" if re.match(r"(?i)none\b", v) or v.startswith("<") else v


AGAINST = re.compile(r"(?im)^\W*Against\b[^:\n]*:")


def body_problems(body: str, spec: str) -> list[str]:
    out = []
    if baseline_of(spec) and not AGAINST.search(body):
        out.append(
            "the spec has a Baseline: add the line `Against <baseline>: X better / Y worse / "
            "Z lost` before the gate in `## Measurement`"
        )
    return out


def with_needs_decision(body: str, unmet: list[dict]) -> tuple[str, bool]:
    """1.5 (A1): a spec criterion not met makes the PR a decision for Ángel."""
    has = (
        SPEC_CRITERIA_HEAD in body or FALLBACK_HEAD in body
    )  # 1.6 (D2): a fallback too
    if not has and not unmet:
        return body, False
    if not has:
        rows = "\n".join(
            f"- {f.get('title', '')} ({f.get('file_line', '')}): {f.get('evidence', '')}".strip()
            for f in unmet
        )
        section = (
            f"{SPEC_CRITERIA_HEAD}\n\nThe review found a criterion of the spec changed or "
            f"relaxed, and it was not restored. Ángel decides:\n\n{rows}\n"
        )
        lines = body.split("\n")
        i = next(
            (k for k, ln in enumerate(lines) if ln.strip() and not ln.startswith(">")),
            0,
        )
        body = (
            "\n".join(lines[: i + 1])
            + "\n\n"
            + section
            + "\n"
            + "\n".join(lines[i + 1 :])
        )
    body = re.sub(r"(?im)^(\s*)(?:closes|fixes|resolves)(\s+#\d+)", r"\1Refs\2", body)
    return body, True


def precheck(root: Path, issue: int, body: str) -> list[str]:
    review = review_findings(root, issue)
    lines = finding_lines(root, issue)
    return findings_problems(review, lines) + body_problems(body, spec_text(root))


def _keep(root: Path, issue: int, name: str, data: dict) -> None:
    """Bookkeeping next to the step's run files (read by the metrics comment); never fails."""
    from jaro_lib import runs_dir

    try:
        d = runs_dir(root) / str(issue)
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


TITLE_PREFIX = re.compile(r"^\s*(?:\[[^\]]*\]\s*|[A-Z]+\d*\s+#\d+\s*:\s*|#\d+\s*:\s*)+")


def pr_title(cfg: dict, issue: int, title: str, root: Path | None = None) -> str:
    """1.1.1: the PR title follows the commit format's prefix, whatever the builder wrote
    (commonroad-planner #115 came out as `[3.4] Goals with …` instead of `S3 #26: Goals with …`).
    The prefix is the part of `commit_format` before `{step}`; a leading `[x.y]` or an existing
    prefix in the given title is dropped."""
    from jaro_lib import current_run

    fmt = cfg.get("commit_format") or "S{impl} #{issue} {step}: {summary}"
    head = fmt.split("{step}", 1)[0].strip()
    if "{issue}" not in head:
        return title
    state = current_run(root) or {}
    if "{impl}" in head and not state.get("impl"):
        return title  # no implementation number known: leave the title as written
    try:
        prefix = head.format(
            impl=state.get("impl"),
            issue=issue,
            initials=(cfg.get("member") or {}).get("initials") or "AH",
        )
    except (KeyError, IndexError, ValueError):
        return title
    rest = TITLE_PREFIX.sub("", title).strip() or title.strip()
    return f"{prefix}: {rest}"


def insert_section(body: str, text: str, before: tuple[str, ...]) -> str:
    """Put a `## ...` section before the first of the `before` headings that the body has, else
    before the last `Closes/Refs #N` line, else at the end."""
    for head in before:
        i = body.find(f"\n{head}")
        if i >= 0:
            return body[: i + 1] + text.rstrip() + "\n\n" + body[i + 1 :]
    m = list(re.finditer(r"(?im)^\s*(?:closes|fixes|resolves|refs)\s+#\d+\b", body))
    if m:
        i = m[-1].start()
        return body[:i].rstrip() + "\n\n" + text.rstrip() + "\n\n" + body[i:]
    return body.rstrip() + "\n\n" + text.rstrip() + "\n"


# 1.4 (P): the PR has two layers (write-pr): the top for Ángel ends at `## Follow-ups`; the
# sections written from git belong to the detail layer, so they go before its first section.
AFTER_DECISIONS = (
    "## Changes outside Touches",
    "## Pending improvements and notes",
    "## Evidence",
    "## Next steps",
)


def with_asleep_line(root: Path, issue: int, body: str) -> str:
    """1.4 (T2): a long run during which the machine slept is said at the top of the PR (in
    commonroad-planner #183 the builder found a ~2 h suspension with `uptime`; now long_run.py
    measures it)."""
    lines = []
    for f in sorted((runs_dir(root) / str(issue)).glob("long-*.json")):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        slept = float(rec.get("suspended_s") or 0)
        if slept:
            lines.append(
                f"> The laptop slept {slept / 60:.0f} min during the long run "
                f"`{rec.get('name', f.stem[5:])}`: its wall-clock timings are not reliable."
            )
    if not lines or lines[0] in body:
        return body
    head = body.splitlines()
    i = 0
    while i < len(head) and head[i].startswith(">"):
        i += 1
    return "\n".join(head[:i] + lines + head[i:])


def frozen_section(root: Path, base: str) -> str:
    """1.1.1: every allowed change to a committed test, from the commits' `Test-change:` trailers,
    in its own section (in commonroad-planner #23, #24 and #31 they were mixed into the decisions)."""
    from frozen_tests import branch_test_changes

    changes = branch_test_changes(root, base)
    if not changes:
        return ""
    lines = [f"- `{c['commit']}` {c['change']}" for c in changes]
    return "## Frozen tests changed\n" + "\n".join(lines)


def large_files(root: Path, base: str, limit_kb: float) -> list[tuple[str, int]]:
    """Files added or changed by the branch whose size at HEAD is over `limit_kb`."""
    from jaro_lib import run

    start = run(
        ["git", "merge-base", f"origin/{base}", "HEAD"], cwd=root, check=False
    ).strip()
    if not start:
        return []
    names = run(
        ["git", "diff", "--name-only", "--diff-filter=AM", f"{start}..HEAD"],
        cwd=root,
        check=False,
    ).splitlines()
    out = []
    for name in names:
        size = run(
            ["git", "cat-file", "-s", f"HEAD:{name}"], cwd=root, check=False
        ).strip()
        if size.isdigit() and int(size) > limit_kb * 1024:
            out.append((name, int(size)))
    return out


def large_section(root: Path, cfg: dict, base: str) -> str:
    """1.1.1: a file over the limit is named in the PR (commonroad-planner #27 committed a 248 kB
    indented JSON fixture: 23,604 diff lines that hid the code and inflated the metrics)."""
    limit = float((cfg.get("pr") or {}).get("large_file_kb") or 100)
    found = large_files(root, base, limit)
    if not found:
        return ""
    lines = [f"- `{n}` ({s / 1024:,.0f} kB)" for n, s in found]
    return f"## Large files (over {limit:g} kB)\n" + "\n".join(lines)


def with_script_sections(root: Path, cfg: dict, body: str, base: str) -> str:
    """The sections the script writes from git, not the builder (1.1.1)."""
    for make, head in (
        (lambda: frozen_section(root, base), "## Frozen tests changed"),
        (lambda: large_section(root, cfg, base), "## Large files"),
    ):
        if head in body:
            continue
        try:
            text = make()
        except Exception:  # noqa: BLE001 - bookkeeping never stops the PR
            text = ""
        if text:
            body = insert_section(body, text, AFTER_DECISIONS)
    return body


def with_results_summary(root: Path, cfg: dict, body: str) -> str:
    """C6: the repository's own summary of the results (per-case table, subsets), generated by
    its command, inside `## Measurement`. Only when the PR body has that section."""
    cmd = (cfg.get("commands") or {}).get("results_summary")
    if not cmd or "## Measurement" not in body:
        return body
    from checks import command_output

    text = command_output(cmd, root, 60).strip()
    if not text:
        return body
    block = f"\n<details><summary>Results summary (`{cmd}`)</summary>\n\n```text\n{text}\n```\n</details>\n"
    head, rest = body.split("## Measurement", 1)
    nxt = rest.find("\n## ")
    if nxt < 0:
        return head + "## Measurement" + rest.rstrip() + "\n" + block
    return head + "## Measurement" + rest[:nxt].rstrip() + "\n" + block + rest[nxt:]


FOLLOW_UP = ("⚠", "pending", "debt:", "follow-up:", "follow up:")


def _section(body: str, head: str) -> str:
    sec = body.split(f"## {head}", 1)
    if len(sec) < 2:
        return ""
    return sec[1].split("\n## ", 1)[0]


def follow_up_lines(body: str) -> list[str]:
    """D3: the work the builder left for later. 1.1.1: every bullet of `## Follow-ups`; in 1.1 only
    lines with a "⚠ / Pending / Debt: / Follow-up:" prefix in `## Pending improvements and notes`
    counted, and the builder was never told to write them, so nothing reached the issue in
    commonroad-planner #113–#117 (the `failures.py` budget stops came back in four PRs). Those
    prefixed lines still count."""
    out = []
    for ln in _section(body, "Follow-ups").splitlines():
        t = ln.strip()
        if t.startswith(("- ", "* ")) and t[2:].strip():
            out.append(f"- {t[2:].strip()}")
    for ln in _section(body, "Pending improvements and notes").splitlines():
        t = ln.strip().lstrip("-*").strip()
        if t and t.lower().startswith(FOLLOW_UP) and f"- {t}" not in out:
            out.append(f"- {t}")
    return out


def follow_ups(cfg: dict, issue: int, body: str, url: str) -> dict:
    """One comment per PR on the milestone's follow-up issue, created the first time. Never fails
    the step (commonroad-planner #22 left a ⚠ about failures.py that nobody picked up)."""
    if (cfg.get("follow_ups") or "issue") == "off":
        return {"skipped": "off"}
    lines = follow_up_lines(body)
    if not lines:
        return {"lines": 0}
    try:
        import gh_rest as gh

        ms, ms_number = gh.step_milestone(issue)
        title = f"Follow-ups — {ms}"
        found = next(
            (i for i in gh.issue_list(label="follow-up") if i["title"] == title), None
        )
        if not found:
            gh.label_ensure("follow-up", "c5def5")
            found = gh.issue_create(
                title,
                "Notes the builder left for later in its PRs (one comment per PR). "
                "Triaged in the next design session.",
                ["follow-up"],
                **({"milestone": ms_number} if ms_number else {}),
            )
        gh.issue_comment(
            found["number"], f"From {url} (#{issue}):\n\n" + "\n".join(lines)
        )
        resolved = sum(1 for ln in lines if ln.lower().startswith("- resolves:"))
        return {
            "issue": found["number"],
            "lines": len(lines) - resolved,
            "resolved": resolved,
        }
    except Exception as exc:  # noqa: BLE001 - bookkeeping never fails the step
        return {"error": str(exc)[:200]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", default="")
    ap.add_argument("--open-only", action="store_true")
    ap.add_argument("--issue", type=int, required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--body-file", required=True)
    ap.add_argument("--base", default="main")
    ap.add_argument("--commit-message", required=True)
    ap.add_argument("--message", default="")
    a = ap.parse_args(argv)
    root = repo_root()
    try:
        fix = precheck(root, a.issue, Path(a.body_file).read_text(encoding="utf-8"))
    except OSError as exc:
        fix = [f"cannot read {a.body_file}: {exc}"]
    if fix:
        emit({"ok": False, "fix": fix, "needs": []})
        return 1
    closed: dict = {}
    if not a.open_only:
        from session_log import close

        try:
            rec = (
                json.loads(Path(a.record).read_text(encoding="utf-8"))
                if a.record
                else build_record(root, a.issue, a.body_file)
            )
            closed = close(rec, root, load_config(root))
        except Exception as exc:  # noqa: BLE001 - one error line for the block comment
            emit({"ok": False, "error": f"session_log: {exc}"[:500]})
            return 1
        if closed.get("log_format") == "custom":
            emit({**closed, "needs": ["log-format"], "draft": closed["log"]})
            return 0
    try:
        out = commit_and_open(root, a)
    except Exception as exc:  # noqa: BLE001 - one error line for the block comment
        out = {"ok": False, "error": str(exc)[:1500]}
    emit({**closed, **out, "needs": []})
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
