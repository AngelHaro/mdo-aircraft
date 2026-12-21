"""Merge a chain of stacked PRs in order (1.5, B2). Only Ángel runs it: `jaro merge <PR> [project]`.
Deterministic: 0 tokens. `gates.py` denies it to every agent.

  merge_chain.py <PR> [--yes] [--method merge|rebase]

1. The chain is the PR's stack (`inbox.chains`): from its bottom to its top.
2. It shows the plan (order, CI of each PR, `Refs` issues that would stay open) and asks.
3. Bottom-up, for each PR: base set to the default branch if it is not already; its CI waited
   for (green, or no CI); merged with a merge commit (a squash would make the next PRs of a stack
   conflict). It stops at the first red CI, conflict or PR labelled `needs-decision`.
4. It asks, for each `Refs #N` issue of the merged PRs still open, whether to close it.
STRATEGY.md is not written on the default branch (the repositories' hooks refuse it): the rows that
are behind are listed, and the branch of the next step brings them up to date.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections.abc import Callable

import gh_rest as gh
from jaro_lib import repo_root

CI_POLL_S = 20
CI_TIMEOUT_S = 30 * 60
REFS = re.compile(r"(?im)^\s*refs\s+#(\d+)\b")


def chain_of(prs: list[dict], n: int) -> list[dict]:
    from inbox import chains

    for c in chains(prs):
        nums = [p["number"] for p in c]
        if n in nums:
            return c
    return []


def default_branch() -> str:
    try:
        return gh.api("GET", f"repos/{gh.repo()}")["default_branch"]
    except Exception:  # noqa: BLE001
        return "main"


def wait_ci(n: int, sleep: Callable[[float], None] = time.sleep, now=time.time) -> str:
    """'green' | 'none' | 'red' | 'ci-timeout' | 'cancelled' | 'pending' (timed out). 1.6 (T5):
    it waits as long as the repository's longest CI job may run, not a fixed 30 minutes."""
    import ci_check
    from jaro_lib import repo_root

    try:
        root = repo_root()
        limits = ci_check.job_limits(root)
    except Exception:  # noqa: BLE001
        limits = {}
    wait_s = (
        max(CI_TIMEOUT_S, 60 * max(limits.values()) + 300) if limits else CI_TIMEOUT_S
    )
    end = now() + wait_s
    while True:
        st = ci_check.classify(ci_check.check_runs(ci_check.head_sha(n)), limits)
        if st != "pending" or now() >= end:
            return st
        sleep(CI_POLL_S)


def merge_pr(n: int, method: str) -> dict:
    try:
        d = gh.api(
            "PUT", f"repos/{gh.repo()}/pulls/{n}/merge", {"merge_method": method}
        )
        return {
            "ok": bool(d.get("merged")),
            "sha": d.get("sha", ""),
            "message": d.get("message", ""),
        }
    except RuntimeError as exc:
        return {"ok": False, "message": str(exc)[:300]}


def plan_text(
    chain: list[dict], ci: dict[int, str], labels: dict[int, list[str]]
) -> str:
    rows = []
    for i, p in enumerate(chain, 1):
        flag = (
            " — NECESITA TU DECISIÓN (se para aquí)"
            if "needs-decision" in labels[p["number"]]
            else ""
        )
        rows.append(
            f"  {i}. #{p['number']} {p['title']} (base {p['baseRefName']}, CI {ci[p['number']]}){flag}"
        )
    refs = sorted({int(m) for p in chain for m in REFS.findall(p.get("body") or "")})
    tail = (
        f"\n  Issues con `Refs` que quedarían abiertos: {', '.join(f'#{r}' for r in refs)}"
        if refs
        else ""
    )
    return "Mergeo en este orden, con merge commit:\n" + "\n".join(rows) + tail


def run(
    n: int,
    method: str = "merge",
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
    ask_close: Callable[[str], str] | None = None,
) -> dict:
    import ci_check

    prs = gh.pr_list(state="open")
    chain = chain_of(prs, n)
    if not chain:
        return {"ok": False, "error": f"#{n} is not an open PR"}
    labels = {p["number"]: gh.issue_view(p["number"])["labels"] for p in chain}
    ci = {
        p["number"]: ci_check.classify(
            ci_check.check_runs(ci_check.head_sha(p["number"]))
        )
        for p in chain
    }
    say(plan_text(chain, ci, labels))
    if ask("¿Mergeo? [s/N] ").strip().lower() not in ("s", "si", "sí", "y", "yes"):
        return {"ok": False, "error": "cancelado"}
    main = default_branch()
    merged: list[int] = []
    for p in chain:
        num = p["number"]
        if "needs-decision" in labels[num]:
            return {
                "ok": False,
                "merged": merged,
                "stopped_at": num,
                "error": f"#{num} necesita tu decisión",
            }
        cur = gh._pr(gh.api("GET", f"repos/{gh.repo()}/pulls/{num}"))
        if cur["baseRefName"] != main:
            gh.pr_edit(num, base=main)
            say(f"#{num}: base → {main}")
        st = wait_ci(num, sleep)
        if st not in (
            "green",
            "none",
        ):  # 1.6 (T6): nothing is merged without a green CI
            what = {"red": "roja", "ci-timeout": "cortada por su límite de tiempo",
                    "cancelled": "cancelada"}.get(st, "sin terminar")  # fmt: skip
            return {"ok": False, "merged": merged, "stopped_at": num,
                    "error": f"#{num}: CI {what}"}  # fmt: skip
        res = merge_pr(num, method)
        if not res["ok"]:
            return {"ok": False, "merged": merged, "stopped_at": num,
                    "error": f"#{num} no se puede mergear: {res['message']}"}  # fmt: skip
        merged.append(num)
        say(f"#{num} mergeado ({res['sha'][:7]})")
    closed = []
    for r in sorted({int(m) for p in chain for m in REFS.findall(p.get("body") or "")}):
        info = gh.issue_view(r)
        if info["state"] != "OPEN":
            continue
        if (ask_close or ask)(
            f"¿Cierro #{r} ({info['title']})? [s/N] "
        ).strip().lower() in ("s", "si", "sí", "y", "yes"):
            gh.api(
                "PATCH",
                f"repos/{gh.repo()}/issues/{r}",
                {"state": "closed", "state_reason": "completed"},
            )
            closed.append(r)
    behind = []
    try:
        import strategy_sync

        behind = strategy_sync.sync(repo_root(), dry_run=True).get("changed") or []
    except Exception:  # noqa: BLE001, S110 - a report line, never a failure
        pass
    if behind:
        say("STRATEGY va por detrás en " + ", ".join(f"#{b}" for b in behind)
            + ": lo pone al día la rama del siguiente step.")  # fmt: skip
    return {"ok": True, "merged": merged, "closed": closed, "strategy_behind": behind}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pr", type=int)
    ap.add_argument("--yes", action="store_true", help="do not ask before merging")
    ap.add_argument("--method", choices=["merge", "rebase"], default="merge")
    a = ap.parse_args(argv)
    res = run(a.pr, a.method, ask=(lambda _q: "s") if a.yes else input, ask_close=input)
    print(
        res.get("error") or f"Hecho: {len(res['merged'])} PRs mergeados.",
        file=sys.stderr if not res["ok"] else sys.stdout,
    )
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
