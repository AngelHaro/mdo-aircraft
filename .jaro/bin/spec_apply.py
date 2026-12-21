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
  {"header": "Blocked by", "set": "#12, #14"}                          set a header field
  {"header": "Touches", "add": ["path/b.py"]}                          add to a list field
  {"plan_p0": "<what>", "files": ["config/x.yaml"]}                   P0 plan step + Touches
  {"design_issue": "<title>", "body": "<what Ángel does>"}             issue that blocks the step

1.4 (S): `Blocked by:` lives in the issue header, where `replace` never looked ("found 0 times"),
and one failed patch threw away every answer of the issue. Header fields now have their own
patch, `replace` falls back to exactly one header field line, and each question is applied on its
own: a failed one goes to `needs_writer` with its error and the rest is kept.
1.4 (Q1): an answer that asks for edits outside the spec (data files, docs) had no owner in the
queue (mdo-aircraft #20 q1, #22 q2). It becomes a P0 plan step of this step, with the files in
Touches, or a design issue for Ángel that blocks the step.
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


HEADER_FIELDS = ("Blocked by", "After", "Touches", "Needs", "Done when", "Runs if")
LIST_FIELDS = ("Blocked by", "Touches", "Needs")
BLOCKED_VALUE = re.compile(r"^(none|#\d+(\s*,\s*#\d+)*)$", re.IGNORECASE)


def _header_field(head: str, name: str) -> re.Match | None:
    return re.search(rf"(?mi)^{re.escape(name)}:[ \t]*(.*)$", head)


def _split_list(value: str) -> list[str]:
    if value.strip().lower() in ("", "none", "-"):
        return []
    return [t.strip() for t in value.split(",") if t.strip()]


def _header_patch(head: str, spec: str, patch: dict) -> tuple[str, str]:
    """Set or extend one header field (before `## Step spec`). A missing field is added after the
    last header field line. `Blocked by` is validated (`none` or `#a, #b`)."""
    name = next(
        (f for f in HEADER_FIELDS if f.lower() == str(patch["header"]).strip().lower()),
        None,
    )
    if name is None:
        raise PatchError(
            f"unknown header field: {patch['header']!r} (one of {', '.join(HEADER_FIELDS)})"
        )
    target_is_head = bool(head)
    text = head if target_is_head else spec
    m = _header_field(text, name)
    if "set" in patch:
        value = str(patch["set"]).strip()
    elif "add" in patch:
        if name not in LIST_FIELDS:
            raise PatchError(
                f"`add` only applies to list fields ({', '.join(LIST_FIELDS)})"
            )
        have = _split_list(m.group(1)) if m else []
        add = [str(x).strip() for x in patch["add"]]
        value = ", ".join(have + [x for x in add if x not in have])
    else:
        raise PatchError("a header patch needs `set` or `add`")
    if name == "Blocked by":
        value = value or "none"
        if not BLOCKED_VALUE.match(value):
            raise PatchError(f"malformed `Blocked by` value: {value!r} (none | #a, #b)")
    line = f"{name}: {value}"
    if m:
        text = text[: m.start()] + line + text[m.end() :]
    else:
        last = None
        for last in re.finditer(
            r"(?mi)^(Blocked by|After|Touches|Needs|Spec|Plan|Implementation|Done when|Runs if):.*$",
            text,
        ):
            pass
        if last is None:
            raise PatchError("no header field lines to add a field after")
        text = text[: last.end()] + "\n" + line + text[last.end() :]
    return (text, spec) if target_is_head else (head, text)


def _plan_p0(spec: str, what: str) -> str:
    """Insert `### P0 — Edits asked by the preflight answers` before the first plan step."""
    if re.search(r"(?m)^###\s+P0\b", spec):
        start, end = _section_span(spec, "Plan steps/P0")
        chunk = spec[start:end].rstrip("\n")
        return (
            spec[:start]
            + chunk
            + "\n- "
            + what.strip()
            + "\n\n"
            + spec[end:].lstrip("\n")
        )
    m = re.search(r"(?m)^###\s+P1\b", spec)
    if not m:
        raise PatchError("no `### P1` plan step to put P0 before")
    block = (
        "### P0 — Edits asked by the preflight answers\n"
        f"- **What:** {what.strip()}\n"
        "- **Acceptance criterion:** each edit is in the files listed in Touches, with its source "
        "where the answer gives one.\n"
        "- **Tests:** the existing tests of those files pass.\n"
        "- **Still failing after this step (owned by later steps):** None.\n\n"
    )
    return spec[: m.start()] + block + spec[m.start() :]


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
    if "header" in patch:
        head, spec = _header_patch(head, spec, patch)
        return head + spec
    if "plan_p0" in patch:
        spec = _plan_p0(spec, str(patch["plan_p0"]))
        if patch.get("files"):
            return apply_patch(head + spec, {"touches_add": list(patch["files"])})
        return head + spec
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
        if n == 0 and head:
            hits = [
                fm
                for fm in re.finditer(
                    r"(?mi)^(Blocked by|After|Touches|Needs|Done when|Runs if):.*$",
                    head,
                )
                if old in fm.group(0)
            ]
            if len(hits) == 1 and head.count(old) == 1:
                return head.replace(old, new, 1) + spec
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
    applied, needs, design = [], [], []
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
        trial = body
        try:
            for patch in opt["patch"]:
                if "design_issue" in patch:
                    design.append(
                        {
                            "id": qid,
                            "title": str(patch["design_issue"]),
                            "body": str(patch.get("body", "")),
                        }
                    )
                    continue
                trial = apply_patch(trial, patch)
        except PatchError as exc:  # 1.4 (S): one failed question never loses the others
            needs.append(
                {
                    "id": qid,
                    "question": p.get("question", ""),
                    "answer": answers[qid],
                    "error": str(exc),
                }
            )
            design = [d for d in design if d["id"] != qid]
            continue
        body = trial
        applied.append(qid)
    return {
        "body": body,
        "applied": applied,
        "needs_writer": needs,
        "design_issues": design,
    }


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


PLAIN_FILE = "preflight-plain-language.json"  # outside preflight/: not a review
LABEL_MAX = 90  # 1.5 (B1): AskUserQuestion shows labels whole up to here; 1.4 cut at 60, mid-word
HEADER_MAX = 12
RECOMMENDED = {"en": " (Recommended)", "es": " (Recomendado)"}
# A name from the code: snake_case, CamelCase with an inner capital, a path, a dotted call, or
# anything in backticks. Inside parentheses it is fine: that is where B1 puts them.
CODE_NAME = re.compile(
    r"`[^`]+`|\b[a-z]+_[a-z0-9_]+\b|\b[a-z]+[A-Z]\w*\b|\b[\w.-]+/[\w./-]+|\b\w+\.\w+\("
)


def _words_cut(text: str, limit: int) -> tuple[str, str]:
    """Cut at a word boundary: (label, rest). Nothing is lost: the rest goes to the description."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text, ""
    cut = text.rfind(" ", 0, limit - 1)
    cut = cut if cut > limit // 2 else limit - 1
    return text[:cut].rstrip(" ,;:") + "…", "…" + text[cut:].strip()


def code_names_outside_parens(text: str) -> int:
    depth, plain = 0, []
    for ch in text or "":
        depth += ch == "("
        plain.append(ch if depth == 0 else " ")
        depth -= ch == ")" and depth > 0
    return len(CODE_NAME.findall("".join(plain)))


def preview(patches: list[dict]) -> str:
    """The exact change an option writes into the spec, said plainly (AskUserQuestion preview)."""
    out = []
    for p in patches or []:
        if "append" in p:
            out.append(f"Adds to *{p.get('section', '')}*:\n{p['append']}")
        elif "replace" in p:
            out.append(f"Replaces:\n{p['replace']}\nwith:\n{p.get('with', '')}")
        elif "touches_add" in p:
            out.append("Adds to Touches: " + ", ".join(p["touches_add"]))
        elif "header" in p:
            val = p.get("set") if "set" in p else ", ".join(p.get("add") or [])
            verb = "Sets" if "set" in p else "Adds to"
            out.append(f"{verb} the header field {p['header']}: {val}")
        elif "plan_p0" in p:
            out.append(
                f"Adds plan step P0: {p['plan_p0']} (files: {', '.join(p.get('files') or [])})"
            )
        elif "design_issue" in p:
            out.append(
                f"Opens a task for you that blocks the step: {p['design_issue']}"
            )
    return "\n\n".join(out) or "No change to the spec."


def questions(root: Path, language: str = "") -> dict:
    """All the questions of the preflight, ready for AskUserQuestion, in batches of at most 4.
    1.5 (B1): each says which step it is about and why it matters (`context`), each option what
    happens if chosen (`consequence`) and, as a preview, the exact change it writes into the
    spec. Labels are cut at a word, the rest goes to the description. Questions that lean on code
    names are counted (`plain_language_warnings`), not rewritten."""
    if not language:
        try:
            from jaro_lib import load_config

            language = (
                (load_config(root).get("preflight") or {}).get("language")
            ) or "en"
        except Exception:  # noqa: BLE001 - no config: the default
            language = "en"
    mark = RECOMMENDED.get(language, RECOMMENDED["en"])
    flat, warnings = [], []
    for issue, data in load_reviews(root).items():
        title = " ".join(str(data.get("title") or "").split())
        for p in data.get("problems") or []:
            opts = list(p.get("options") or [])
            rec = str(p.get("recommendation") or "").lower()
            opts.sort(key=lambda o: str(o.get("key", "")).lower() != rec)
            head = f"#{issue} {title}".strip() if title else f"#{issue}"
            context = " ".join(str(p.get("context") or "").split())
            question = " ".join(str(p.get("question") or "").split())
            options = []
            for o in opts:
                is_rec = str(o.get("key", "")).lower() == rec
                label, rest = _words_cut(
                    o.get("text") or "", LABEL_MAX - len(mark) * is_rec
                )
                desc = o.get("consequence") or o.get("tradeoff") or ""
                options.append({
                    "key": o.get("key"),
                    "label": label + (mark if is_rec else ""),
                    "description": " ".join(x for x in (rest, desc) if x),
                    "preview": preview(o.get("patch") or []),
                })  # fmt: skip
            text = f"{head}: " + " ".join(x for x in (context, question) if x)
            n_code = code_names_outside_parens(
                " ".join([context, question, *[str(o.get("text") or "") for o in opts]])
            )
            if n_code > 2:
                warnings.append(
                    {"issue": issue, "id": p.get("id"), "code_names": n_code}
                )
            flat.append({
                "issue": issue,
                "id": p.get("id"),
                "kind": p.get("kind"),
                "header": f"#{issue} {p.get('kind') or ''}".strip()[:HEADER_MAX],
                "question": text,
                "options": options,
            })  # fmt: skip
    batches = [flat[i : i + MAX_PER_CALL] for i in range(0, len(flat), MAX_PER_CALL)]
    if flat:
        try:
            (runs_dir(root) / PLAIN_FILE).write_text(
                json.dumps({"questions": len(flat), "warnings": warnings}),
                encoding="utf-8",
            )
        except OSError:
            pass
    return {
        "ok": True,
        "count": len(flat),
        "batches": batches,
        "plain_language_warnings": warnings,
    }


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
    created = []
    for d in res["design_issues"]:  # 1.4 (Q1): Ángel's own task, blocking this step
        try:
            gh.label_ensure("design", "d4c5f9")
            issue = gh.issue_create(
                f"Design for #{a.issue}: {d['title']}",
                (d["body"] or d["title"])
                + f"\n\nAsked by the preflight answer {d['id']} of #{a.issue}.",
                ["design"],
            )
            num = int(issue.get("number"))
            res["body"] = apply_patch(
                res["body"], {"header": "Blocked by", "add": [f"#{num}"]}
            )
            created.append(num)
        except (PatchError, ValueError, TypeError, RuntimeError, OSError) as exc:
            res["needs_writer"].append(
                {
                    "id": d["id"],
                    "question": d["title"],
                    "answer": "design issue",
                    "error": str(exc),
                }
            )
    if res["applied"] or created:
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
            "design_issues": created,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
