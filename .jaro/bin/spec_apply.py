"""Apply Ángel's preflight answers to a step spec in its issue body. Deterministic: 0 tokens.

  spec_apply.py questions                   the spec reviewer's questions of every step in
                                            .jaro/runs/preflight/<N>.json, in batches of at most 4
                                            for AskUserQuestion, recommended option first
  spec_apply.py apply --issue N --answers '{"q1": "a", "q2": "free text"}'
                                            apply the patch of each chosen option to the issue
                                            body (one REST call); answers that are not an option
                                            are returned as `needs_writer` for the model

1.1 (D1): in commonroad-planner block C the preflight cost 1,126k units, of which 212k were a Sonnet
call that only wrote the chosen answers into the specs and 186k the queue session reading the
reviewers' output. The spec reviewer now writes, with each option, the exact text it adds or
replaces (its `patch`), and this script applies it. The review itself does not change.

Patch forms (a list per option):
  {"section": "Decisions", "append": "- <line> (AH, preflight)"}       end of `## Decisions`
  {"section": "Plan steps/P2", "append": "- **Note:** ..."}            end of `### P2 …`
  {"replace": "<exact text, once in the spec>", "with": "<new text>"}
  {"touches_add": ["path/a.py"]}                                       header `Touches:` line
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from jaro_lib import emit, repo_root, runs_dir

MAX_PER_CALL = 4
STEP_SPEC = re.compile(r"(?im)^##\s*Step spec\s*$")


class PatchError(ValueError):
    pass


def _section_span(text: str, section: str) -> tuple[int, int]:
    """Start and end offsets of the body of `## Section` (or `## Section/### Sub…`) in text."""
    parts = section.split("/", 1)
    m = re.search(rf"(?m)^##\s+{re.escape(parts[0].strip())}\s*$", text)
    if not m:
        raise PatchError(f"section not found: ## {parts[0]}")
    start = m.end()
    nxt = re.search(r"(?m)^##\s", text[start:])
    end = start + nxt.start() if nxt else len(text)
    if len(parts) == 2:
        sub = parts[1].strip()
        sm = re.search(rf"(?m)^###\s+{re.escape(sub)}\b.*$", text[start:end])
        if not sm:
            raise PatchError(f"subsection not found: ### {sub} in ## {parts[0]}")
        s_start = start + sm.end()
        s_next = re.search(r"(?m)^###?\s", text[s_start:end])
        return s_start, s_start + s_next.start() if s_next else end
    return start, end


def apply_patch(body: str, patch: dict) -> str:
    """One patch on the issue body. Section patches only touch the step spec part (after the
    `## Step spec` line), so a heading of the same name in the issue's preamble is never hit."""
    m = STEP_SPEC.search(body)
    head, spec = (body[: m.end()], body[m.end() :]) if m else ("", body)
    if "touches_add" in patch:
        lm = re.search(r"(?mi)^Touches:\s*(.*)$", head or body)
        if not lm:
            raise PatchError("no `Touches:` line in the issue header")
        have = [t.strip() for t in lm.group(1).split(",") if t.strip()]
        new = have + [t for t in patch["touches_add"] if t not in have]
        line = "Touches: " + ", ".join(new)
        if head:
            head = head[: lm.start()] + line + head[lm.end() :]
        else:
            spec = spec[: lm.start()] + line + spec[lm.end() :]
        return head + spec
    if "replace" in patch:
        old, new = patch["replace"], patch.get("with", "")
        n = spec.count(old)
        if n != 1:
            raise PatchError(
                f"text to replace found {n} times (must be exactly once): {old[:80]!r}"
            )
        return head + spec.replace(old, new, 1)
    if "append" in patch and "section" in patch:
        start, end = _section_span(spec, patch["section"])
        chunk = spec[start:end].rstrip("\n")
        if re.fullmatch(r"\s*None\.?\s*", chunk):
            chunk = ""  # "None." gives way to the first real line
        new_chunk = (
            (chunk + "\n" if chunk else "\n") + patch["append"].rstrip() + "\n\n"
        )
        return head + spec[:start] + new_chunk + spec[end:].lstrip("\n")
    raise PatchError(f"unknown patch: {sorted(patch)}")


def _option(problem: dict, answer: str) -> dict | None:
    key = (answer or "").strip().lower().rstrip(").")
    for opt in problem.get("options") or []:
        if str(opt.get("key", "")).lower() == key:
            return opt
    return None


def apply_answers(body: str, problems: list[dict], answers: dict) -> dict:
    """Apply the patches of the chosen options; free-text answers go back as needs_writer."""
    applied, needs = [], []
    for p in problems:
        qid = p.get("id")
        if qid not in answers:
            continue
        opt = _option(p, str(answers[qid]))
        if opt is None or not opt.get("patch"):
            needs.append(
                {"id": qid, "question": p.get("question", ""), "answer": answers[qid]}
            )
            continue
        for patch in opt["patch"]:
            body = apply_patch(body, patch)
        applied.append(qid)
    return {"body": body, "applied": applied, "needs_writer": needs}


def load_reviews(root: Path) -> dict[int, dict]:
    out = {}
    for f in sorted((runs_dir(root) / "preflight").glob("*.json")):
        if f.stem.startswith("applied-"):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out[int(data.get("issue") or f.stem)] = data
    return out


def questions(root: Path) -> dict:
    """All the questions of the preflight, ready for AskUserQuestion: Spanish text, options with
    the recommended one first and marked, in batches of at most 4."""
    flat = []
    for issue, data in load_reviews(root).items():
        for p in data.get("problems") or []:
            opts = list(p.get("options") or [])
            rec = str(p.get("recommendation") or "").lower()
            opts.sort(key=lambda o: str(o.get("key", "")).lower() != rec)
            flat.append(
                {
                    "issue": issue,
                    "id": p.get("id"),
                    "kind": p.get("kind"),
                    "question": f"#{issue}: {p.get('question', '')}",
                    "options": [
                        {
                            "key": o.get("key"),
                            "label": (o.get("text") or "")[:60]
                            + (
                                " (Recomendado)"
                                if str(o.get("key", "")).lower() == rec
                                else ""
                            ),
                            "description": o.get("tradeoff", ""),
                        }
                        for o in opts
                    ],
                }
            )
    batches = [flat[i : i + MAX_PER_CALL] for i in range(0, len(flat), MAX_PER_CALL)]
    return {"ok": True, "count": len(flat), "batches": batches}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("questions")
    a_ = sub.add_parser("apply")
    a_.add_argument("--issue", type=int, required=True)
    a_.add_argument(
        "--answers", required=True, help='JSON: {"q1": "a", "q2": "free text"}'
    )
    a = ap.parse_args(argv)
    root = repo_root()
    if a.cmd == "questions":
        emit(questions(root))
        return 0
    import gh_rest as gh

    review = load_reviews(root).get(a.issue) or {}
    try:
        answers = json.loads(a.answers)
        body = gh.issue_view(a.issue).get("body", "")
        res = apply_answers(body, review.get("problems") or [], answers)
    except (ValueError, PatchError) as exc:
        emit({"ok": False, "issue": a.issue, "error": str(exc)})
        return 1
    if res["applied"]:
        gh.issue_set_body(a.issue, res["body"])
    try:  # 1.2 (G7): what the preflight changed, for the metrics comment
        (runs_dir(root) / "preflight" / f"applied-{a.issue}.json").write_text(
            json.dumps(
                {"applied": res["applied"], "needs_writer": len(res["needs_writer"])}
            ),
            encoding="utf-8",
        )
    except OSError:
        pass
    emit(
        {
            "ok": True,
            "issue": a.issue,
            "applied": res["applied"],
            "needs_writer": res["needs_writer"],
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
