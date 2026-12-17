"""Close a step mechanically. Deterministic: 0 tokens.

  session_log.py --record .jaro/runs/N/record.json

Everything here comes from facts, never from a model's memory: the run record (written by the
builder), the branch history and the PR body.

1. Session log `log/<timestamp>-<issue>-<slug>.md`: one row per commit with its real time, the decision
   files each commit added, the PR's *Review findings*, *Pending improvements and notes*, *Changes
   outside Touches* and *Next steps* copied verbatim, resume information and process statistics.
2. STRATEGY.md, team mode: the Status cell of the step's row set to `done` (and the Step spec cell
   filled if it is empty or "—"); `strategy: "not-found"` when there is no such row (reported, never
   blocking). Solo mode: `strategy: "after-merge"`: mark_merged_done() sets the rows of merged steps
   at the start of the next step, so steps of one queue never conflict on neighbouring rows.

The repository's rules win: in team mode, or when the repo's `log/TEMPLATE.md` uses another table
than Jaro's, the log is written as a draft (`.jaro/runs/N/log-draft.md`, same facts) and
`log_format: "custom"` is returned: the builder rewrites it in the repository's format.

Prints {"ok", "log", "log_format", "log_name", "strategy"}.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, run

STATUS_HEADER = re.compile(r"(?i)^status$")
SPEC_HEADER = re.compile(r"(?i)^(step )?spec$")


def pr_section(body: str, title: str) -> list[str]:
    """Bullet lines of a '## <title>' section of the PR body (verbatim)."""
    m = re.search(rf"(?ms)^##\s*{re.escape(title)}\s*$(.*?)(?=^##\s|\Z)", body or "")
    if not m:
        return []
    return [ln.strip() for ln in m.group(1).splitlines() if ln.strip().startswith("- ")]


def commits(root: Path, base: str) -> list[dict]:
    out = run(
        [
            "git",
            "log",
            "--reverse",
            f"origin/{base}..HEAD",
            "--date=format:%H:%M",
            "--format=%h%x1f%ad%x1f%s",
        ],
        cwd=root,
        check=False,
    )
    rows = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 3:
            rows.append({"sha": parts[0], "time": parts[1], "subject": parts[2]})
    return rows


def decisions_of(root: Path, sha: str, folder: str) -> list[tuple[str, str]]:
    """(id, title) of the decision files a commit added."""
    names = run(
        [
            "git",
            "show",
            "--name-only",
            "--diff-filter=A",
            "--format=",
            sha,
            "--",
            f"{folder}/",
        ],
        cwd=root,
        check=False,
    ).split()
    out = []
    for n in names:
        p = root / n
        first = p.read_text(encoding="utf-8").splitlines()[0] if p.exists() else ""
        m = re.match(r"#\s*(\S+)\s+—\s+(.*)", first)
        out.append((m.group(1), m.group(2)) if m else (Path(n).stem, ""))
    return out


CELL_MAX = 400


def cell(text: str, limit: int = CELL_MAX) -> str:
    """One table cell. 1.4 (T4): a long text is cut at the last sentence end before `limit`,
    never mid-sentence (commonroad-planner #183's log ended rows in "…now asserts they follow
    `go |"), and says where the rest is."""
    s = str(text).replace("|", "\\|").replace("\n", " ").strip()
    if len(s) <= limit:
        return s
    head = s[: limit - 12]
    cut = max(head.rfind(". "), head.rfind("; "), head.rfind(": "))
    if cut < limit // 3:
        cut = head.rfind(" ")
    return head[: cut + 1].rstrip() + " … (see PR)"


def build_log(rec: dict, root: Path, cfg: dict) -> str:
    ini = (cfg.get("member", {}).get("initials") or "AH").upper()
    who = f"{ini}-agent"
    base = rec.get("base", "main")
    folder = cfg.get("paths", {}).get("decisions", "decisions")
    body = rec.get("pr_body", "")
    issue = rec["issue"]
    lines = [
        f"# Session {rec.get('timestamp', '')} — #{issue} {rec.get('title', '')}",
        "",
        "| Time | Who | What | Ref |",
        "|---|---|---|---|",
    ]
    last_time = ""
    for c in commits(root, base):
        last_time = c["time"]
        lines.append(f"| {c['time']} | {who} | {cell(c['subject'])} | {c['sha']} |")
        for did, title in decisions_of(root, c["sha"], folder):
            lines.append(f"| {c['time']} | {who} | Decision: {cell(title)} | {did} |")
    r = rec.get("resumed") or {}
    if r.get("tests_done") or r.get("done_steps"):
        done = ", ".join(f"P{n}" for n in r.get("done_steps", [])) or "none"
        lines.append(
            f"| {last_time} | {who} | Resumed: tests {'done' if r.get('tests_done') else 'not done'}, "
            f"plan steps already committed: {done} | answer to the block |"
        )
    for title, label in (
        ("Review findings", "Finding"),
        ("Pending improvements and notes", "Pending"),
        ("Changes outside Touches", "Out of Touches"),
        ("Next steps", "Next step"),
    ):
        for b in pr_section(body, title):
            lines.append(f"| {last_time} | {who} | {label}: {cell(b[2:])} | PR |")
    lines.append(
        f"| {last_time} | {who} | Token, cost and time metrics are posted by jaro_metrics.py as a PR comment | PR |"
    )
    st = rec.get("stats") or {}
    lines += [
        "",
        "## Process statistics",
        "",
        "| Plan step | Attempts to green |",
        "|---|---|",
    ]
    for n, it in sorted((st.get("iterations") or {}).items(), key=lambda x: int(x[0])):
        lines.append(f"| {n} | {it} |")
    so = st.get("second_opinion") or {}
    lines += [
        "",
        "| Item | Value |",
        "|---|---|",
        *[
            f"| Review findings {k} | {st['findings'][k]} |"
            for k in ("total", "fixed", "not_fixed")
            if k in (st.get("findings") or {})
        ],
        *([f"| Long runs | {st['long_runs']} |"] if st.get("long_runs") else []),
        *[f"| {k} | {v} |" for k, v in sorted((st.get("observations") or {}).items())],
        *(
            [
                "| Second opinion | "
                + (
                    f"skipped ({so['skipped']})"
                    if so.get("skipped")
                    else "found {found}, confirmed {confirmed}, new {new}".format(
                        **{k: so.get(k, 0) for k in ("found", "confirmed", "new")}
                    )
                )
                + " |"
            ]
            if so
            else []
        ),
        "",
    ]
    if rec.get("retrospective"):
        lines += ["## Process notes", "", rec["retrospective"].strip(), ""]
    return "\n".join(lines)


def update_strategy(text: str, issue: int, spec_rel: str) -> tuple[str, str]:
    """Set the Status cell of the step's row to 'done'. Returns (text, 'updated'|'already'|'not-found')."""
    lines = text.splitlines()
    header = None
    for i, ln in enumerate(lines):
        if not ln.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        if not any(re.fullmatch(rf"#{issue}(\s.*)?", c) for c in cells):
            continue
        st = next((k for k, h in enumerate(header) if STATUS_HEADER.match(h)), None)
        if st is None or st >= len(cells):
            return text, "not-found"
        if cells[st] == "done":
            return text, "already"
        cells[st] = "done"
        sp = next((k for k, h in enumerate(header) if SPEC_HEADER.match(h)), None)
        if (
            sp is not None
            and sp < len(cells)
            and cells[sp] in ("", "—", "-")
            and spec_rel
        ):
            cells[sp] = f"[{spec_rel}]({spec_rel})"
        lines[i] = "| " + " | ".join(cells) + " |"
        return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), "updated"
    return text, "not-found"


def mark_merged_done(
    root: Path, cfg: dict, closed: list[dict] | None = None
) -> list[int]:
    """Set to done the STRATEGY rows of steps whose issue was closed as completed (its PR merged)
    and fill an empty Step spec cell with the spec file on this branch. Returns the issues updated.
    `closed` (tests) replaces the GitHub query: [{"number", "stateReason"}]."""
    sp = root / "STRATEGY.md"
    if not sp.exists():
        return []
    text = sp.read_text(encoding="utf-8")
    refs = {int(n) for n in re.findall(r"(?m)^\|.*?#(\d+)\b", text)}
    if not refs:
        return []
    if closed is None:
        import gh_rest

        closed = gh_rest.issue_list(state="closed")
    # 1.2 (G1): an issue closed while still `queued` / `in-progress` was not closed by its own PR.
    done = {
        int(i["number"])
        for i in closed
        if (i.get("stateReason") or "COMPLETED") == "COMPLETED"
        and not {"queued", "in-progress"} & set(i.get("labels") or [])
    }
    steps_dir = (cfg.get("paths") or {}).get("steps") or "plans"
    updated = []
    for n in sorted(refs & done):
        spec = next(iter(sorted((root / steps_dir).glob(f"{n}-*.md"))), None)
        rel = spec.relative_to(root).as_posix() if spec else ""
        text, state = update_strategy(text, n, rel)
        if state == "updated":
            updated.append(n)
    if updated:
        sp.write_text(text, encoding="utf-8")
    return updated


OUR_HEADER = "| Time | Who | What | Ref |"


def custom_log_format(root: Path, cfg: dict) -> bool:
    """True when the repository has its own log format (team mode, or a log template whose table is not
    Jaro's): the repo's rules win, so the facts go to a draft that the builder reformats."""
    if cfg.get("mode") == "team":
        return True
    tpl = root / cfg.get("paths", {}).get("log", "log") / "TEMPLATE.md"
    if not tpl.exists():
        return False
    first = next(
        (
            ln.strip()
            for ln in tpl.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("|")
        ),
        "",
    )
    return bool(first) and first != OUR_HEADER


def close(rec: dict, root: Path, cfg: dict) -> dict:
    if not rec.get("pr_body") and rec.get("pr_body_file"):
        f = root / rec["pr_body_file"]
        rec["pr_body"] = f.read_text(encoding="utf-8") if f.exists() else ""
    slug = Path(rec.get("spec") or f"{rec['issue']}").stem
    log_dir = root / cfg.get("paths", {}).get("log", "log")
    log_dir.mkdir(parents=True, exist_ok=True)
    name = f"{rec.get('timestamp', 'session')}-{slug}.md"
    if not slug.startswith(f"{rec['issue']}-"):
        name = f"{rec.get('timestamp', 'session')}-{rec['issue']}-{slug}.md"
    custom = custom_log_format(root, cfg)
    if custom:
        draft = root / ".jaro" / "runs" / str(rec["issue"]) / "log-draft.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(build_log(rec, root, cfg), encoding="utf-8")
    else:
        (log_dir / name).write_text(build_log(rec, root, cfg), encoding="utf-8")
    strategy = "not-found"
    sp = root / "STRATEGY.md"
    if cfg.get("mode") != "team":
        # Solo: the row is set to done when the PR is merged (mark_merged_done, at the next step's
        # start), so two steps of one queue never conflict on neighbouring STRATEGY rows.
        strategy = "after-merge"
    elif sp.exists():
        new, strategy = update_strategy(
            sp.read_text(encoding="utf-8"), rec["issue"], rec.get("spec", "")
        )
        if strategy == "updated":
            sp.write_text(new, encoding="utf-8")
    return {
        "ok": True,
        "log": f".jaro/runs/{rec['issue']}/log-draft.md"
        if custom
        else f"{log_dir.name}/{name}",
        "log_format": "custom" if custom else "jaro",
        "log_name": f"{log_dir.name}/{name}",
        "strategy": strategy,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", required=True)
    a = ap.parse_args(argv)
    root = repo_root()
    rec = json.loads(Path(a.record).read_text(encoding="utf-8"))
    emit(close(rec, root, load_config(root)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
