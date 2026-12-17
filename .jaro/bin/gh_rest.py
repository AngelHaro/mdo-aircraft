"""GitHub access through the REST API only (via `gh api`).

`gh issue ...` / `gh pr ...` use GraphQL, which Claude Code cloud sessions do
not allow, so every Jaro script, agent and command goes through here.
Works the same on Ángel's PC and in the cloud.

CLI (prints JSON):
  gh_rest.py issue-view N [--body-out F]   (--body-out: also write the body to F, for editing)
  gh_rest.py issue-list [--label L] [--assignee me] [--state open|closed|all]
  gh_rest.py issue-create --title T --body-file F [--label L ...]
  gh_rest.py issue-set-body N --body-file F
  gh_rest.py issue-comment N --body-file F | --body TEXT
  gh_rest.py issue-comments N
  gh_rest.py labels N [--add L ...] [--remove L ...]
  gh_rest.py assign-me N
  gh_rest.py label-ensure NAME COLOR
  gh_rest.py pr-view N
  gh_rest.py pr-list [--state open|closed|all] [--head BRANCH] [--mine] [--merged]
  gh_rest.py pr-create --title T --body-file F --head BRANCH [--base main] [--repo owner/name]
  gh_rest.py pr-edit N [--title T] [--body-file F]
  gh_rest.py pr-ready N
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

from jaro_lib import emit, repo_root, repo_slug


def api(method: str, path: str, data: dict | None = None) -> Any:
    """One REST call. Lists use per_page=100 (one page): queues and PR lists stay far below that."""
    cmd = ["gh", "api", "-X", method, path, "-H", "Accept: application/vnd.github+json"]
    if data is not None:
        cmd += ["--input", "-"]
    res = subprocess.run(
        cmd,
        input=json.dumps(data) if data is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"gh api {method} {path} failed: {res.stderr.strip() or res.stdout.strip()}"
        )
    out = res.stdout.strip()
    return json.loads(out) if out else None


def api_text(path: str) -> str:
    """One GET whose answer is plain text (a job log); '' if it fails."""
    res = subprocess.run(
        ["gh", "api", path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


@cache
def repo() -> str:
    return repo_slug(repo_root())


@cache
def me() -> str:
    return api("GET", "user")["login"]


def _issue(d: dict) -> dict:
    return {
        "number": d["number"],
        "title": d["title"],
        "body": d.get("body") or "",
        "state": d["state"].upper(),
        "stateReason": (d.get("state_reason") or "").upper() or None,
        "labels": [lb["name"] for lb in d.get("labels", [])],
        "assignees": [a["login"] for a in d.get("assignees", [])],
        "is_pr": "pull_request" in d,
        "url": d.get("html_url"),
        "milestone": (d.get("milestone") or {}).get("title") or "",
        "milestone_number": (d.get("milestone") or {}).get("number"),
    }


def _pr(d: dict) -> dict:
    state = "MERGED" if d.get("merged_at") else d["state"].upper()
    return {
        "number": d["number"],
        "title": d["title"],
        "body": d.get("body") or "",
        "state": state,
        "headRefName": d["head"]["ref"],
        "baseRefName": d["base"]["ref"],
        "isDraft": d.get("draft", False),
        "author": d["user"]["login"],
        "url": d["html_url"],
        "mergedAt": d.get("merged_at"),
    }


# ------------------------------------------------------------------ issues
def issue_view(n: int) -> dict:
    return _issue(api("GET", f"repos/{repo()}/issues/{n}"))


def issue_list(
    label: str | None = None, assignee: str | None = None, state: str = "open"
) -> list[dict]:
    q = f"state={state}&per_page=100"
    if label:
        q += f"&labels={label}"
    if assignee:
        q += f"&assignee={me() if assignee in ('me', '@me') else assignee}"
    items = api("GET", f"repos/{repo()}/issues?{q}") or []
    return [_issue(i) for i in items if "pull_request" not in i]


def issue_create(
    title: str, body: str, labels: list[str], milestone: int | None = None
) -> dict:
    data: dict = {"title": title, "body": body, "labels": labels}
    if milestone:
        data["milestone"] = milestone
    return _issue(api("POST", f"repos/{repo()}/issues", data))


def implementation_of(body: str) -> int | None:
    """The implementation issue of a step: `Implementation: S9 (#140)`."""
    m = re.search(r"(?mi)^Implementation:.*?#(\d+)", body or "")
    return int(m.group(1)) if m else None


def step_milestone(n: int) -> tuple[str, int | None]:
    """1.4 (Y4): the step's milestone, or its implementation's when the step has none. In
    commonroad-planner #163–#184 and mdo-aircraft #73 the steps had none, so reports and
    follow-ups went to "no milestone" and H8 fed the builder another set's follow-ups."""
    d = issue_view(n)
    if d.get("milestone"):
        return d["milestone"], d.get("milestone_number")
    impl = implementation_of(d.get("body", ""))
    if impl:
        try:
            i = issue_view(impl)
        except Exception:  # noqa: BLE001 - a missing implementation leaves no milestone
            return "no milestone", None
        if i.get("milestone"):
            return i["milestone"], i.get("milestone_number")
    return "no milestone", None


def milestone_inherit(n: int) -> dict:
    """Give step `n` its implementation's milestone when it has none (new-step, after creation)."""
    title, number = step_milestone(n)
    d = issue_view(n)
    if d.get("milestone") or not number:
        return {"issue": n, "milestone": d.get("milestone") or "", "changed": False}
    api("PATCH", f"repos/{repo()}/issues/{n}", {"milestone": number})
    return {"issue": n, "milestone": title, "changed": True}


def issue_set_body(n: int, body: str) -> dict:
    return _issue(api("PATCH", f"repos/{repo()}/issues/{n}", {"body": body}))


def issue_comment(n: int, body: str) -> dict:
    d = api("POST", f"repos/{repo()}/issues/{n}/comments", {"body": body})
    return {"id": d["id"], "url": d["html_url"]}


def issue_comments(n: int) -> list[dict]:
    items = api("GET", f"repos/{repo()}/issues/{n}/comments?per_page=100") or []
    return [
        {
            "author": c["user"]["login"],
            "body": c.get("body") or "",
            "created_at": c["created_at"],
        }
        for c in items
    ]


def labels(
    n: int, add: list[str] | None = None, remove: list[str] | None = None
) -> list[str]:
    if add:
        api("POST", f"repos/{repo()}/issues/{n}/labels", {"labels": add})
    for lb in remove or []:
        try:
            api("DELETE", f"repos/{repo()}/issues/{n}/labels/{lb}")
        except RuntimeError:
            pass  # label was not there
    return issue_view(n)["labels"]


def assign_me(n: int) -> list[str]:
    d = api("POST", f"repos/{repo()}/issues/{n}/assignees", {"assignees": [me()]})
    return [a["login"] for a in d.get("assignees", [])]


def label_ensure(name: str, color: str) -> dict:
    try:
        api(
            "POST", f"repos/{repo()}/labels", {"name": name, "color": color.lstrip("#")}
        )
        return {"label": name, "created": True}
    except RuntimeError as exc:
        if "already_exists" in str(exc) or "422" in str(exc):
            return {"label": name, "created": False}
        raise


# ------------------------------------------------------------------ pull requests
def pr_view(n: int) -> dict:
    d = _pr(api("GET", f"repos/{repo()}/pulls/{n}"))
    d["comments"] = issue_comments(n)
    return d


def pr_list(
    state: str = "open",
    head: str | None = None,
    mine: bool = False,
    merged: bool = False,
) -> list[dict]:
    q = f"state={'closed' if merged else state}&per_page=100"
    if head:
        q += f"&head={repo().split('/')[0]}:{head}"
    items = [_pr(p) for p in (api("GET", f"repos/{repo()}/pulls?{q}") or [])]
    if mine:
        items = [p for p in items if p["author"] == me()]
    if merged:
        items = [p for p in items if p["mergedAt"]]
    return items


def pr_create(
    title: str, body: str, head: str, base: str = "main", target_repo: str | None = None
) -> dict:
    d = api(
        "POST",
        f"repos/{target_repo or repo()}/pulls",
        {"title": title, "body": body, "head": head, "base": base, "draft": False},
    )
    return _pr(d)


def pr_edit(
    n: int, title: str | None = None, body: str | None = None, base: str | None = None
) -> dict:
    data = {
        k: v
        for k, v in (("title", title), ("body", body), ("base", base))
        if v is not None
    }
    return _pr(api("PATCH", f"repos/{repo()}/pulls/{n}", data))


def pr_ready(n: int) -> dict:
    """Draft -> ready. `gh pr ready` (GraphQL) locally; the cloud-session REST route otherwise."""
    res = subprocess.run(
        ["gh", "pr", "ready", str(n), "-R", repo()],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode == 0:
        return {"ready": True, "via": "gh"}
    api("POST", f"repos/{repo()}/pulls/{n}/ccr/ready_for_review")
    return {"ready": True, "via": "rest"}


def find_pr_for_issue(n: int, state: str = "open") -> dict | None:
    for p in pr_list(state=state):
        if re.search(rf"(?im)^\s*(closes|fixes|resolves|refs)\s+#{n}\b", p["body"]):
            return p
    return None


# ------------------------------------------------------------------ CLI
def _read(path: str | None, text: str | None = None) -> str:
    if text is not None:
        return text
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("issue-view")
    s.add_argument("n", type=int)
    s.add_argument("--body-out")
    s = sub.add_parser("issue-list")
    s.add_argument("--label")
    s.add_argument("--assignee")
    s.add_argument("--state", default="open")
    s = sub.add_parser("issue-create")
    s.add_argument("--title", required=True)
    s.add_argument("--body-file", required=True)
    s.add_argument("--label", action="append", default=[])
    s = sub.add_parser("milestone-inherit")
    s.add_argument("n", type=int)
    s = sub.add_parser("issue-set-body")
    s.add_argument("n", type=int)
    s.add_argument("--body-file", required=True)
    s = sub.add_parser("issue-comment")
    s.add_argument("n", type=int)
    s.add_argument("--body-file")
    s.add_argument("--body")
    s = sub.add_parser("issue-comments")
    s.add_argument("n", type=int)
    s = sub.add_parser("labels")
    s.add_argument("n", type=int)
    s.add_argument("--add", action="append", default=[])
    s.add_argument("--remove", action="append", default=[])
    s = sub.add_parser("assign-me")
    s.add_argument("n", type=int)
    s = sub.add_parser("label-ensure")
    s.add_argument("name")
    s.add_argument("color")
    s = sub.add_parser("pr-view")
    s.add_argument("n", type=int)
    s = sub.add_parser("pr-list")
    s.add_argument("--state", default="open")
    s.add_argument("--head")
    s.add_argument("--mine", action="store_true")
    s.add_argument("--merged", action="store_true")
    s = sub.add_parser("pr-create")
    s.add_argument("--title", required=True)
    s.add_argument("--body-file", required=True)
    s.add_argument("--head", required=True)
    s.add_argument("--base", default="main")
    s.add_argument("--repo")
    s = sub.add_parser("pr-edit")
    s.add_argument("n", type=int)
    s.add_argument("--title")
    s.add_argument("--body-file")
    s = sub.add_parser("pr-ready")
    s.add_argument("n", type=int)
    a = ap.parse_args()
    c = a.cmd
    if c == "issue-view":
        d = issue_view(a.n)
        if a.body_out:
            Path(a.body_out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.body_out).write_text(d["body"], encoding="utf-8")
            d = {k: v for k, v in d.items() if k != "body"} | {"body_file": a.body_out}
        emit(d)
    elif c == "issue-list":
        emit(issue_list(a.label, a.assignee, a.state))
    elif c == "issue-create":
        emit(issue_create(a.title, _read(a.body_file), a.label))
    elif c == "milestone-inherit":
        emit(milestone_inherit(a.n))
    elif c == "issue-set-body":
        emit(issue_set_body(a.n, _read(a.body_file)))
    elif c == "issue-comment":
        emit(issue_comment(a.n, _read(a.body_file, a.body)))
    elif c == "issue-comments":
        emit(issue_comments(a.n))
    elif c == "labels":
        emit(labels(a.n, a.add, a.remove))
    elif c == "assign-me":
        emit(assign_me(a.n))
    elif c == "label-ensure":
        emit(label_ensure(a.name, a.color))
    elif c == "pr-view":
        emit(pr_view(a.n))
    elif c == "pr-list":
        emit(pr_list(a.state, a.head, a.mine, a.merged))
    elif c == "pr-create":
        emit(pr_create(a.title, _read(a.body_file), a.head, a.base, a.repo))
    elif c == "pr-edit":
        emit(pr_edit(a.n, a.title, _read(a.body_file) if a.body_file else None))
    elif c == "pr-ready":
        emit(pr_ready(a.n))


if __name__ == "__main__":
    main()
