"""Mechanical checks of a step spec before the preflight (v1.3.1). Deterministic: 0 tokens.

  spec_check.py --issue N [--base main]     the spec in the issue body (after "## Step spec")
  spec_check.py --file steps/N-x.md         a spec file

Checks the items of METHOD.md §4 that need no judgement, so the spec reviewer spends its reasoning on the
rest (interfaces and framework quirks, open decisions, Touches, gates, validation):
  1 spec        every template section is present (or says "None.")
  2 paths       every repo path in *Context to read* and every "Modify:" path of *Files* exists on the
                base (paths outside the repo, globs, package specs and installed-package modules skipped)
  4 criteria    every plan step has an acceptance criterion, named tests and its still-failing line
  6 dependency  every issue in "Blocked by" is closed (its PR merged)
  3 interfaces  (v1.3.1) a step that joins or reads data files, or states "every row ...", has a
                "### Data contracts" subsection in *Interfaces*; a step with "Type: measurement" has a
                "### Run" subsection with a mini-run list
  7 touches     (1.0.4) every path of *Files* is inside *Touches*
  8 type        (1.0.4) a step whose Touches are only documents (and tests) says "Type: design"

Prints {"problems": [{"kind", "detail"}], "checked": [...]}.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from jaro_lib import (
    emit,
    load_config,
    parse_issue_fields,
    repo_root,
    run,
    unknown_aliases,
)

SECTIONS = [
    "Goal",
    "Done when",
    "Context to read",
    "Interfaces",
    "Files",
    "Plan steps",
    "Decisions",
    "Out of scope",
    "Validation",
    "Pre-approved",
]
PATH_RE = re.compile(r"`([^`\s]+/[^`\s]*|[^`\s]+\.[A-Za-z0-9]{1,5})`")


def spec_part(body: str) -> str:
    """The step spec inside an issue body (after the '## Step spec' line), else the whole text."""
    m = re.search(r"(?m)^## Step spec\s*$", body or "")
    return body[m.end() :] if m else (body or "")


def sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            cur = m.group(1)
            out[cur] = ""
        elif cur:
            out[cur] += line + "\n"
    return out


def paths_to_check(secs: dict[str, str]) -> list[str]:
    paths = PATH_RE.findall(secs.get("Context to read", ""))
    for line in secs.get("Files", "").splitlines():
        if re.match(r"^\s*-\s*Modify\s*:", line):
            paths += PATH_RE.findall(line)
    clean = []
    for p in paths:
        p = p.split("::")[0].split("#")[0].rstrip(".,:;")
        if (
            not p
            or p.startswith(("http", "<", "~", "/", "$"))
            or any(c in p for c in "*?[]=@ ")
            or p in clean
        ):
            continue  # URLs, placeholders, paths outside the repo, globs, package specs
        clean.append(p)
    return clean


def repo_relative(root: Path, base: str, paths: list[str]) -> list[str]:
    """Only paths whose first segment is a top-level entry of the repository on the base: the rest
    (modules of installed packages, other checkouts) are outside this check."""
    top = set(
        run(
            ["git", "ls-tree", "--name-only", f"origin/{base}"], cwd=root, check=False
        ).split()
    )
    return [p for p in paths if p.split("/")[0] in top]


def exists_on_base(root: Path, base: str, path: str) -> bool:
    """The path (file or folder) exists on origin/<base>."""
    out = run(
        ["git", "ls-tree", "--name-only", f"origin/{base}", "--", path.rstrip("/")],
        cwd=root,
        check=False,
    )
    return bool(out.strip())


def plan_step_problems(text: str) -> list[dict]:
    problems = []
    steps = re.split(r"(?m)^### (P\d+)\b", sections(text).get("Plan steps", ""))
    names = steps[1::2]
    bodies = steps[2::2]
    if not names:
        return [{"kind": "criteria", "detail": "no plan steps (### P1 ...)"}]
    for name, body in zip(names, bodies):
        crit = re.search(r"(?m)Acceptance criterion:\**[ \t]*(.*)$", body)
        tests = re.search(r"(?m)Tests:\**[ \t]*(.*)$", body)
        still = re.search(r"(?m)Still failing[^:\n]*:\**[ \t]*(.*)$", body)
        if not crit or not crit.group(1).strip():
            problems.append(
                {"kind": "criteria", "detail": f"{name}: no acceptance criterion"}
            )
        if not tests or "::" not in tests.group(1):
            problems.append(
                {"kind": "criteria", "detail": f"{name}: no named test (path::name)"}
            )
        if not still or not still.group(1).strip():
            problems.append(
                {
                    "kind": "criteria",
                    "detail": f"{name}: no still-failing line (or 'None.')",
                }
            )
    return problems


# Words of a join or a universal claim about rows, or a tabular data file. Not ".json" (configs) and not
# "merge" (merged PRs): they flagged code steps for nothing.
DATA_HINT = re.compile(
    r"(?i)\b(join(ed|s|ing)?|every (valid |non-valid )?rows?|all rows)\b|"
    r"`[^`\s]+\.(csv|jsonl|parquet|tsv)`"
)


def step_type(text: str) -> str:
    """'code' (default), 'measurement' or 'design', from a 'Type:' line in the spec preamble."""
    m = re.search(r"(?mi)^Type:\s*(\w+)", text.split("\n## ", 1)[0])
    return m.group(1).lower() if m else "code"


def data_problems(text: str) -> list[dict]:
    """v1.3.1: data contracts and measurement steps."""
    secs = sections(text)
    iface = secs.get("Interfaces", "")
    problems = []
    scope = "\n".join(
        secs.get(k, "") for k in ("Interfaces", "Files", "Plan steps", "Validation")
    )
    if DATA_HINT.search(scope) and not re.search(r"(?mi)^### Data contracts", iface):
        # "### Data contracts" with "None." is a valid answer: the author looked and found none.
        problems.append(
            {
                "kind": "interfaces",
                "detail": "the step reads or joins data files (or states 'every row ...') but "
                "*Interfaces* has no '### Data contracts' subsection (keys compared, documented "
                "states/prefixes, evidence or 'not verified' + the decision for the other case)",
            }
        )
    if step_type(text) == "measurement":
        run_sec = re.search(r"(?ms)^### Run\s*$(.*?)(?=^### |\Z)", iface)
        if not run_sec:
            problems.append(
                {
                    "kind": "spec",
                    "detail": "Type: measurement but *Interfaces* has no '### Run' subsection",
                }
            )
        elif not re.search(r"(?i)mini[- ]run", run_sec.group(1)):
            problems.append(
                {
                    "kind": "spec",
                    "detail": "Type: measurement: '### Run' names no mini-run (the small list run "
                    "before the full run)",
                }
            )
    return problems


MEASUREMENT_FIELDS = (
    ("Reference", r"Reference"),
    ("Comparison key", r"Comparison key"),
    ("Conditions", r"Conditions"),
    ("Near-limit rule", r"Near[- ]limit"),
    ("Premises", r"Premises?"),
    ("Recalibration", r"Recalibration"),
    ("Comparable subsets", r"Comparable subsets?"),
    ("Gate", r"Gate"),
    ("Generalisation", r"Generali[sz]ation"),
    ("Baseline", r"Baseline"),  # 1.5 (A2): the best earlier result of the same artifact
)
REFERENCE_HINT = re.compile(r"(?i)/reference/|reference (?:run|results)|results\.csv")


def measurement_problems(text: str) -> list[dict]:
    """1.1 (C8): a step that measures, or commits reference results, says how its numbers are
    judged: reference, per-case comparison, matching conditions, near-limit rule, premises,
    recalibration, comparable subsets, gate and generalisation. Written by hand into the specs of
    commonroad-planner block C (#19, #20, #22), it removed the misreadings of block B."""
    secs = sections(text)
    iface = secs.get("Interfaces", "")
    measures = step_type(text) == "measurement" or bool(
        REFERENCE_HINT.search(secs.get("Files", ""))
    )
    if not measures:
        return []
    m = re.search(r"(?ms)^### Measurement\s*$(.*?)(?=^### |\Z)", iface)
    if not m:
        return [
            {
                "kind": "measurement",
                "detail": "the step measures or commits reference results but *Interfaces* has no "
                "'### Measurement' subsection (template: reference, comparison key, conditions, "
                "near-limit rule, premises, recalibration, comparable subsets, gate, generalisation)",
            }
        ]
    body = m.group(1)
    missing = [
        name
        for name, pat in MEASUREMENT_FIELDS
        if not re.search(rf"(?mi)^\s*-\s*\**{pat}\b[^:\n]*:", body)
    ]
    out = []
    if missing:
        out.append(
            {
                "kind": "measurement",
                "detail": "'### Measurement' lacks: "
                + ", ".join(missing)
                + " (write 'None.' "
                "after the label when it does not apply)",
            }
        )
    prem = re.search(
        r"(?mis)^\s*-\s*\**Premises?\b[^:\n]*:(.*?)(?=^\s*-\s*\**[A-Z]|\Z)", body
    )
    if (
        prem
        and not re.match(r"\s*None\b", prem.group(1))
        and "check:" not in prem.group(1)
    ):
        # 1.1.1: commonroad-planner #24's expansion-rate premise was found violated only after the
        # full run; a 2-row check in P2 would have shown it.
        out.append(
            {
                "kind": "measurement",
                "detail": "'Premises' has no `check:` (how and in which plan step each premise is "
                "measured cheaply before any full run) and `if violated:` (continue | report-only "
                "| block)",
            }
        )
    gate = re.search(r"(?mi)^\s*-\s*\**Gate\b[^:\n]*:(.*)$", body)
    if gate and WEAK_GATE.search(gate.group(1)):
        band = re.search(r"(?i)noise band\s*:\s*(\S[^·\n]*)", gate.group(1))
        if not band or re.match(r"(?i)\s*(none|<)", band.group(1)):
            # 1.2 (H1): commonroad-planner #28 "valid15(v10) ≥ valid15(v9)" was met at 442 = 442;
            # 10–12 valid rows sat in [12, 18) s, so ±1 row was timing noise.
            out.append(
                {
                    "kind": "measurement",
                    "detail": "weak gate: '≥' / 'no worse' on a count with no `Noise band:` (which "
                    "cases near the time limit are re-run or counted apart, so a tie or a ±1 is "
                    "not read as met)",
                }
            )
    return out


WEAK_GATE = re.compile(
    r"(≥|>=|≤|<=|no worse|not worse|does not drop|not lower|not higher|at least as)",
    re.IGNORECASE,
)


FILE_LINE_RE = re.compile(
    r"^\s*-\s*(Create|Modify|Delete|Rename|Move)\s*:", re.IGNORECASE
)
DOC_DIRS = ("docs/", "doc/", "decisions/", "knowledge/", "adr/")
DOC_EXT = (".md", ".rst", ".txt", ".tex", ".bib")


def files_paths(text: str) -> list[str]:
    """The paths each *Files* line is about: the backticked paths before its " — " description;
    a bare file name after a path lives in that path's folder ("`a/b.py`, `c.py`" → a/c.py)."""
    out: list[str] = []
    for line in sections(text).get("Files", "").splitlines():
        if not FILE_LINE_RE.match(line):
            continue
        head = re.split(r"\s[—–-]\s", line.split(":", 1)[1], maxsplit=1)[0]
        first = ""
        for p in PATH_RE.findall(head):
            p = p.split("::")[0].rstrip(".,:;")
            if not p or p.startswith(("http", "<", "~", "/", "$")):
                continue
            if "/" not in p.rstrip("/") and "/" in first:
                p = first.rsplit("/", 1)[0] + "/" + p
            first = first or p
            if p not in out:
                out.append(p)
    return out


def _covered(path: str, touches: list[str]) -> bool:
    for t in touches:
        t = t.rstrip("/")
        if path.rstrip("/") == t or path.startswith(t + "/"):
            return True
        if any(c in t for c in "*?") and Path(path).match(t):
            return True
    return False


def touches_problems(text: str, touches: list[str]) -> list[dict]:
    """Every file the spec creates, modifies or deletes must be inside Touches (gates.py and the
    reviewer judge the step by Touches; commonroad-planner #12 had files outside them)."""
    if not touches:
        return []
    outside = [p for p in files_paths(text) if not _covered(p, touches)]
    if not outside:
        return []
    return [
        {
            "kind": "files-in-touches",
            "detail": "paths of *Files* outside Touches: " + ", ".join(outside),
        }
    ]


def _is_doc_or_test(path: str) -> bool:
    p = path.lstrip("./")
    name = p.rstrip("/").split("/")[-1]
    return (
        p.startswith(DOC_DIRS)
        or "/adr/" in f"/{p}"
        or p.lower().endswith(DOC_EXT)
        or p.startswith("tests/")
        or name.startswith("test_")
    )


def type_problems(text: str, touches: list[str]) -> list[dict]:
    """A step that only writes documents (and their tests) is a design step: its review checks the
    contract against its consumers and its tests stay on what is worth testing. commonroad-planner
    #13 (architecture and ADRs) was filed as `Type: code` and got a code review."""
    if not touches or step_type(text) == "design":
        return []
    if all(_is_doc_or_test(t) for t in touches):
        return [
            {
                "kind": "type-design",
                "detail": "Touches has only documents and tests: if this step fixes a design or a "
                "contract for later steps, mark it `Type: design`",
            }
        ]
    return []


FIXED_OUT_RE = re.compile(
    r"(?:--out(?:put)?(?:-dir)?|-o)[ =]+(?!\{run\})(?!\.jaro/runs)(\S+)"
)


def smoke_problems(text: str, cfg: dict) -> list[dict]:
    """1.3 (M3): a smoke line any shell can run, twice. commonroad-planner #131 used the alias
    `PYCR` (the builder patched the spec, outside Touches); #32 wrote to a fixed `--out` that the
    tool wants new, so a second run failed (follow-up #136)."""
    clean = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    m = re.search(r"(?mi)^Smoke:[ \t]*(.*?)[ \t]*$", clean)
    if not m:
        return []
    cmd = m.group(1).strip().strip("`").strip()
    if cmd.lower().rstrip(".") in ("", "none", "-", "n/a"):
        return []
    out = []
    for name in unknown_aliases(cmd, cfg):
        out.append({
            "kind": "spec",
            "detail": f"Smoke uses `{name}`, which no shell knows: write the command, or declare "
            f"it under `aliases:` in .jaro/config.yml",
        })  # fmt: skip
    fixed = FIXED_OUT_RE.search(cmd)
    if fixed:
        out.append({
            "kind": "criteria",
            "detail": f"Smoke writes to a fixed output `{fixed.group(1)}`: if the tool wants a new "
            "folder a second run fails; use `{run}` (a fresh folder under .jaro/runs/<N>/)",
        })  # fmt: skip
    return out


CONTEXT_MAX_KB = 40
WALL_CLOCK = re.compile(
    r"(?i)\b(runtime|timeouts?|time limit|wall[- ]clock|seconds per)\b"
)


def context_problems(secs: dict[str, str], root: Path, base: str) -> list[dict]:
    """1.4 (C1): a file over 40 kB in *Context to read* without an anchor (`file.md#section`)
    makes the builder read it whole (commonroad-planner `docs/exercise/overview.md`, 155 kB)."""
    out = []
    for raw in PATH_RE.findall(secs.get("Context to read", "")):
        if "#" in raw or "§" in raw:
            continue
        p = raw.split("::")[0].rstrip(".,:;")
        if (
            not p
            or p.startswith(("http", "<", "~", "/", "$"))
            or any(c in p for c in "*?[]=@ ")
        ):
            continue
        size = run(
            ["git", "cat-file", "-s", f"origin/{base}:{p}"], cwd=root, check=False
        ).strip()
        if size.isdigit() and int(size) > CONTEXT_MAX_KB * 1024:
            out.append({
                "kind": "context",
                "detail": f"*Context to read* lists {p} ({int(size) // 1024} kB) without an anchor: "
                f"name the section (`{p}#<section>`) so the builder reads only that",
            })  # fmt: skip
    return out


def rerun_problems(text: str) -> list[dict]:
    """1.4 (T1, T2): a measurement with a wall-clock criterion says, before measuring, when a run
    may be repeated (`Re-run rule:`) and how each run measures the machine's speed
    (`Calibration:`). commonroad-planner #183 replaced a run on its own judgement."""
    iface = sections(text).get("Interfaces", "")
    m = re.search(r"(?ms)^### Measurement\s*$(.*?)(?=^### |\Z)", iface)
    if not m or not WALL_CLOCK.search(m.group(1)):
        return []
    missing = [
        name
        for name, pat in (
            ("Re-run rule", r"Re-?run rule"),
            ("Calibration", r"Calibration"),
        )
        if not re.search(rf"(?mi)^\s*-\s*\**{pat}\b[^:\n]*:", m.group(1))
    ]
    if not missing:
        return []
    return [{
        "kind": "measurement",
        "detail": "'### Measurement' has a wall-clock criterion but lacks: " + ", ".join(missing)
        + " (when a run may be repeated, decided now; how each run measures the machine's speed)",
    }]  # fmt: skip


RUNS_IF = re.compile(r"#(\d+)\s+gate\s+(met|not met|missed)\b", re.IGNORECASE)


def runs_if_problems(body: str) -> list[dict]:
    """1.4 (Y2): `Runs if:` names a step that is also in `Blocked by:`."""
    f = parse_issue_fields(body)
    cond = f.get("runs_if")
    if not cond:
        return []
    m = RUNS_IF.search(cond)
    if not m:
        return [{"kind": "dependency",
                 "detail": f"unreadable `Runs if: {cond}` (write `#<N> gate met` or `missed`)"}]  # fmt: skip
    if int(m.group(1)) not in f.get("blocked_by", []):
        return [{"kind": "dependency",
                 "detail": f"`Runs if:` names #{m.group(1)}, which is not in `Blocked by:`"}]  # fmt: skip
    return []


BLOCKER_SECTIONS = ("Interfaces", "Out of scope", "Validation")
BLOCKER_SECTION_CHARS = 2000


def queue_blockers(body: str, view=None, queued=None) -> list[dict]:
    """1.5 (A3): what the blockers in the same queue promise this step: their *Interfaces*, *Out of
    scope* and *Validation*, cut to a size the spec reviewer reads at once. A spec reviewed against
    the base alone misses what a blocker of the queue changes before this step runs."""
    out = []
    for n in parse_issue_fields(body).get("blocked_by", []):
        if queued is not None and n not in queued:
            continue
        try:
            b = view(n) if view else {}
        except Exception:  # noqa: BLE001, S112 - unknown blocker: nothing to add
            continue
        secs = sections(spec_part(b.get("body", "")))
        out.append({
            "issue": n,
            "title": b.get("title", ""),
            **{k.lower().replace(" ", "_"): (secs.get(k) or "").strip()[:BLOCKER_SECTION_CHARS]
               for k in BLOCKER_SECTIONS},
        })  # fmt: skip
    return out


def check(text: str, body: str, root: Path, base: str, blocked_state=None) -> dict:
    secs = sections(text)
    problems = []
    for name in SECTIONS:
        if name not in secs:
            problems.append({"kind": "spec", "detail": f"missing section: ## {name}"})
        elif not secs[name].strip() and name != "Pre-approved":
            problems.append(
                {"kind": "spec", "detail": f"empty section: ## {name} (write 'None.')"}
            )
    for p in repo_relative(root, base, paths_to_check(secs)):
        if not exists_on_base(root, base, p):
            problems.append({"kind": "paths", "detail": f"not on origin/{base}: {p}"})
    problems += plan_step_problems(text)
    problems += data_problems(text)
    problems += measurement_problems(text)
    problems += rerun_problems(text)
    problems += context_problems(secs, root, base)
    problems += runs_if_problems(body)
    try:
        cfg = load_config(root)
    except Exception:  # noqa: BLE001 - no config: aliases unknown
        cfg = {}
    problems += smoke_problems(text, cfg)
    touches = parse_issue_fields(body).get("touches", [])
    problems += touches_problems(text, touches)
    problems += type_problems(text, touches)
    for n in parse_issue_fields(body).get("blocked_by", []):
        state = blocked_state(n) if blocked_state else None
        if state and state != "CLOSED":
            problems.append(
                {"kind": "dependency", "detail": f"Blocked by #{n} is still open"}
            )
    return {
        "problems": problems,
        "checked": [
            "spec",
            "paths",
            "criteria",
            "dependency",
            "data-contracts",
            "measurement",
            "files-in-touches",
            "type",
            "smoke",
            "context",
            "re-run",
            "runs-if",
        ],
        "type": step_type(text),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--issue", type=int)
    g.add_argument("--file")
    ap.add_argument("--base", default="main")
    a = ap.parse_args(argv)
    root = repo_root()
    if a.issue:
        import gh_rest as gh

        body = gh.issue_view(a.issue)["body"]
        text = spec_part(body)
        res = check(text, body, root, a.base, lambda n: gh.issue_view(n)["state"])
        try:
            queued = {int(i["number"]) for i in gh.issue_list(label="queued")}
            blockers = queue_blockers(body, gh.issue_view, queued)
            if blockers:
                res["queue_blockers"] = blockers
        except Exception:  # noqa: BLE001, S110 - GitHub down: the other checks still count
            pass
        try:  # 1.4 (Y4): reports and follow-ups are filed by milestone
            if gh.step_milestone(a.issue)[0] == "no milestone":
                res["problems"].append({
                    "kind": "spec",
                    "detail": "the step and its implementation have no milestone: "
                    "`gh_rest.py milestone-inherit` after giving the implementation one",
                })  # fmt: skip
        except Exception:  # noqa: BLE001, S110 - GitHub down: the other checks still count
            pass
        emit(res)
    else:
        text = Path(a.file).read_text(encoding="utf-8")
        emit(check(text, text, root, a.base))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
