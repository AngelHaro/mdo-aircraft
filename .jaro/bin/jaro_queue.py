"""The queue's execution loop, in Python, so that it chains steps by itself. Deterministic: 0 tokens.

  jaro_queue.py begin [--cloud] [--only 7,8]    new queue run: .jaro/runs/queue.json with the
                                                preflight time, the filters and no processed steps
  jaro_queue.py preflighted --issue N           record that the spec of #N, as it is now in the
                                                issue, passed the spec reviewer (by hash)
  jaro_queue.py drive [--max 540]               run the queue for up to --max s: start the next
                                                step, wait for its builder, read its result, post
                                                its metrics and go on with the next one, until
                                                nothing is processable, a stop or the time budget
  jaro_queue.py show                            the queue run's state
  jaro_queue.py session                         whether this session was started by `jaro` (Sonnet)
  jaro_queue.py daemon start|run|status|stop    1.1: the same loop as its own detached process, so
                                                the queue goes on whatever its session does

`drive` returns {"state": "running", ...} while there is work left (call it again at once) and
{"state": "ended", "reason", "summary"} at the end, after the final phone notification. Before 1.0.4
the session model ran this loop and ended its turn after each PR, so a stacked step only started
when Ángel wrote again (commonroad-planner #13 → #12 → #94).

1.1: a block does not end the run (it waits for Ángel's answer and resumes the step), the usage
limit pauses a step until the reset (`paused-limit`), and `plan-step-done` starts the next plan
step in a new builder session. Waiting costs no tokens.

1.1.1: `begin` warns about open PRs measured on an older `main` (`queue_state.py stale`); at the
end of a run with PRs, a chain report (one row per step: PR, base, gate, CI, cost, long runs,
follow-ups, then the merge order and the repository's `commands.chain_summary`) goes to the
milestone's "Queue reports" issue and its link to the phone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, run, runs_dir

QUEUE_FILE = "queue.json"
PREFLIGHT_FILE = "preflight.json"
MIN_START_S = (
    120  # a step starts only with this much of the call's budget left (base checks)
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def queue_path(root: Path) -> Path:
    return runs_dir(root) / QUEUE_FILE


# --------------------------------------------------------------------------- preflight cache
def spec_hash(body: str) -> str:
    """Hash of a step issue body without its footer: the header fields (Blocked by, Touches) and
    the step spec, everything the spec reviewer judged."""
    from queue_state import strip_footer

    text = strip_footer((body or "").replace("\r\n", "\n"))
    norm = "\n".join(ln.rstrip() for ln in text.strip().splitlines())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def preflight_cache(root: Path) -> dict:
    return _load(runs_dir(root) / PREFLIGHT_FILE)


def is_preflighted(root: Path, issue: int, body: str) -> bool:
    return preflight_cache(root).get(str(issue)) == spec_hash(body)


def mark_preflighted(root: Path, issue: int, body: str) -> dict:
    cache = preflight_cache(root)
    cache[str(issue)] = spec_hash(body)
    _save(runs_dir(root) / PREFLIGHT_FILE, cache)
    try:  # 1.5 (B7): a redone step is a normal one after its preflight
        import gh_rest as gh

        if "redo" in gh.issue_view(issue)["labels"]:
            gh.labels(issue, remove=["redo"])
    except Exception:  # noqa: BLE001, S110 - a label never stops the preflight
        pass
    return {"ok": True, "issue": issue, "hash": cache[str(issue)]}


# --------------------------------------------------------------------------- the queue session
def session_info(root: Path) -> dict:
    """Whether this queue session was started by `jaro` (Sonnet, no git snapshot, named for Remote
    Control) and the model its transcript shows. 1.0.5: in commonroad-planner #14–#16 the queue and
    its preflight ran on Opus and only the metrics said so, afterwards."""
    import os

    via = os.environ.get("JARO_QUEUE_SESSION") == "1" or os.environ.get(
        "CLAUDE_REMOTE_CONTROL_SESSION_NAME_PREFIX", ""
    ).startswith("jaro-")
    model = ""
    try:
        from jaro_metrics import project_dir

        base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        files = sorted(
            project_dir(base / "projects", root).glob("*.jsonl"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        for line in reversed(
            files[0].read_text(encoding="utf-8", errors="replace").splitlines()
            if files
            else []
        ):
            try:
                msg = json.loads(line).get("message") or {}
            except ValueError:
                continue
            if (
                isinstance(msg, dict)
                and msg.get("role") == "assistant"
                and msg.get("model")
            ):
                model = msg["model"]
                break
    except Exception:  # noqa: BLE001 - unknown is not an error
        model = ""
    sonnet = ("sonnet" in model) if model else None
    return {
        "ok": via and sonnet is not False,
        "via_jaro": via,
        "model": model or "unknown",
    }


# --------------------------------------------------------------------------- run state
def begin(root: Path, cloud: bool, only: list[int], budget: int = 0) -> dict:
    # 1.1 (D1): the spec reviewers' questions of an earlier run are never asked again.
    for f in (runs_dir(root) / "preflight").glob("*.json"):
        f.unlink(missing_ok=True)
    old = _load(queue_path(root)) or {}
    state = {
        "preflight_at": _now(),
        "cloud": cloud,
        "only": only,
        "processed": [],
        "current": None,
        "log": [],
        "first_step_done": False,
        "blocked": {},
        **({"budget": budget} if budget else {}),
    }
    # 1.2 (F2): a step left half-done by a daemon that died keeps its place; the new daemon
    # resumes it (`_recover_interrupted`) instead of starting it again on a cleaned tree.
    prev = old.get("current") or {}
    if (
        prev.get("phase") == "building"
        and not old.get("ended")
        and not _daemon_alive(root)
    ):
        state["current"] = prev
        state["processed"] = [prev["issue"]]
    _save(queue_path(root), state)
    try:
        import queue_state

        state["retargeted"] = queue_state.retarget(root).get("retargeted", [])
    except Exception:  # noqa: BLE001 - housekeeping never stops the queue
        state["retargeted"] = []
    try:  # 1.1.1: an open PR whose measurement no longer matches main
        import queue_state

        stale = queue_state.stale_measurements(root, load_config(root))
        closed = queue_state.closed_queued(root)  # 1.2 (G1)
        state["stale"], state["closed_queued"] = stale, closed
        text = "; ".join(
            t
            for t in (
                "Medición desfasada: " + queue_state.stale_text(stale) if stale else "",
                queue_state.closed_queued_text(closed),
            )
            if t
        )
        if text:
            from notify import notify_event

            notify_event(root, "queue", None, text[:400])
    except Exception:  # noqa: BLE001, S110 - a warning never stops the queue
        pass
    _save(queue_path(root), state)
    return {"ok": True, **state}


def _event(state: dict, issue: int, kind: str, text: str, **extra) -> dict:
    ev = {"issue": issue, "kind": kind, "text": text, "time": _now(), **extra}
    state.setdefault("log", []).append(ev)
    return ev


def _metrics(root: Path, state: dict, cur: dict, pr_number) -> bool:
    """Post the step's metrics on its PR (never blocks the queue)."""
    n = cur["issue"]
    since = cur["started_at"] if state.get("first_step_done") else state["preflight_at"]
    try:  # 1.1 (A5): a step resumed in a later run counts from its first start
        if datetime.fromisoformat(cur["started_at"]) < datetime.fromisoformat(since):
            since = cur["started_at"]
    except (KeyError, ValueError, TypeError):
        pass
    step_json = runs_dir(root) / str(n) / "step.json"
    cmd = [
        sys.executable,
        str(Path(__file__).resolve().parent / "jaro_metrics.py"),
        "--issue", str(n), "--since", since, "--step-start", cur["started_at"],
        "--base", f"origin/{cur['base']}", "--label", f"#{n}",
        "--out", str(runs_dir(root) / str(n) / "metrics.md"),
    ]  # fmt: skip
    if step_json.exists():
        cmd += ["--step-json", str(step_json)]
    if pr_number:
        cmd += ["--post-pr", str(pr_number)]
    from jaro_lib import py_env

    try:
        res = subprocess.run(
            cmd,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
            env=py_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"metrics #{n}: {exc}", file=sys.stderr, flush=True)
        return False
    if res.returncode != 0:
        # 1.3 (X3): a failure is never silent (1.2 threw stderr away: #61 of mdo-aircraft had
        # `metrics: false` and no way to know why). The daemon's stderr is daemon.log.
        print(f"metrics #{n}: exit {res.returncode}: {(res.stderr or '')[-1500:]}",
              file=sys.stderr, flush=True)  # fmt: skip
    return res.returncode == 0


def _retry_metrics(root: Path, state: dict) -> int:
    """1.3 (X3): post the metrics that failed earlier in this run (at most 3 tries per PR):
    on every daemon turn and before the chain report. Returns how many were posted."""
    import jaro_step

    posted = 0
    for ev in state.get("log", []):
        if ev.get("kind") != "pr" or ev.get("metrics") is not False or not ev.get("pr"):
            continue
        if ev.get("metrics_tries", 0) >= 3:
            continue
        n = ev["issue"]
        step = _load(jaro_step.run_dir(root, n) / "step.json")
        if not step.get("started_at"):
            continue
        cur = {
            "issue": n,
            "started_at": step["started_at"],
            "base": ev.get("base") or "main",
        }
        ev["metrics_tries"] = ev.get("metrics_tries", 0) + 1
        if _metrics(root, state, cur, ev["pr"]):
            ev["metrics"] = True
            posted += 1
    return posted


def _clean_tree(root: Path, issue: int) -> str:
    """A failed step's leftovers belong to its branch: stash them so the next step starts clean."""
    dirty = [
        ln
        for ln in run(
            ["git", "status", "--porcelain"], cwd=root, check=False
        ).splitlines()
        if ln[3:] and not ln[3:].startswith(".jaro/runs")
    ]
    if not dirty:
        return ""
    run(
        ["git", "stash", "push", "-u", "-m", f"jaro #{issue} leftovers"],
        cwd=root,
        check=False,
    )
    return f"jaro #{issue} leftovers"


GONE_CHECK_S = 300.0  # 1.6 (R-a): how often a running step's issue is looked at


def _abandon_if_gone(root: Path, state: dict, cur: dict, force: bool = False) -> bool:
    """1.6 (R-a): True when the current step's issue was closed (by its PR merged by hand, or
    closed by Ángel): its builder is stopped, loose changes are stashed, its labels cleaned when
    the PR was merged, and the queue goes on with the next step. Looked at every GONE_CHECK_S while
    a step runs, and always (`force`) before a builder is started or resumed."""
    import jaro_step
    import queue_state
    from notify import notify_event

    n = cur.get("issue")
    if not n:
        return False
    if not force and _time() - float(cur.get("gone_checked") or 0) < GONE_CHECK_S:
        return False
    cur["gone_checked"] = _time()
    gone = queue_state.step_gone(n)
    if not gone:
        return False
    jaro_step.stop(root, n)
    stash = _clean_tree(root, n)
    queue_state.clear_status_labels(n, gone)
    what = (
        f"#{n} ya está cerrado con su PR #{gone['pr']} fusionado"
        if gone["why"] == "merged"
        else f"#{n} está cerrado"
    )
    _event(
        state,
        n,
        "gone",
        f"{what}: lo dejo" + (f" (cambios en {stash})" if stash else ""),
    )
    notify_event(root, "queue", n, f"{what}: lo dejo y sigo con la cola.")
    if n not in state.setdefault("processed", []):
        state["processed"].append(n)
    (state.get("blocked") or {}).pop(str(n), None)
    state["current"] = None
    from jaro_lib import write_current_run

    write_current_run(None, root)
    return True


def _handle_result(root: Path, cfg: dict, state: dict, cur: dict) -> str:
    """Act on a finished builder. Returns '' to go on, or the reason to end the run."""
    import ci_check
    import jaro_step
    import queue_state
    from notify import notify_event

    n = cur["issue"]
    res = jaro_step.result(root, n)
    status = res.get("status")
    if status != "pr_opened" and _abandon_if_gone(root, state, cur, force=True):
        return ""  # 1.6 (R-a): nothing to resume on a closed step
    if status == "pr_opened":
        if res.get("gate"):
            cur["gate"] = res["gate"]
        if queue_state.needs_decision(root, n):  # 1.5 (A1): close_step's mark wins
            cur["gate"] = "needs decision"
        cur["pr_number"] = res.get("pr_number") or cur.get("pr_number")
        cur["pr_url"] = res.get("pr_url") or cur.get("pr_url", "")
        if (
            cur["pr_number"]
            and ci_check.settings(cfg)["wait"]
            and not state.get("cloud")
        ):
            cur["phase"] = "ci"  # 1.0.5: the step ends when its CI is known
            cur["ci_since"] = time.time()
            cur.setdefault("ci_fixes", 0)
            return ""
        _finish_pr(root, state, cur, {"state": "off"})
        return ""
    if cur.get("ci_fixes") and status not in ("waiting-long-run",):
        # The CI fix round did not end in a PR update: the PR stays red, with its warning.
        state.setdefault("ci_red", []).append(n)
        _ci_warn(cur, cur.get("ci_last") or {}, cur["ci_fixes"])
        _metrics(root, state, cur, cur.get("pr_number"))
    if status == "plan-step-done":
        # 1.1 (E1): the next plan step runs in a new session with the hand-off, not in this one.
        after = res.get("after_plan_step", "?")
        r = jaro_step.fresh_session(root, cfg, n, HANDOFF_NOTE.format(n=n, after=after))
        if r.get("ok"):
            _event(
                state,
                n,
                "plan-step",
                f"#{n}: P{after} hecho; sigue en una sesión nueva",
            )
            cur["phase"] = "building"
            return ""
        res = {
            "status": "error",
            "where": f"cannot start the next session: {r.get('error')}",
        }
        status = "error"
    if status == "paused-limit":
        return _pause_for_limit(root, state, cur, res)
    if status == "paused-offline":  # 1.6 (R-c)
        cur.update(phase="offline", offline_since=cur.get("offline_since") or _time())
        _event(state, n, "offline", f"#{n} en pausa: sin conexión")
        return ""
    if status == "blocked":
        state["first_step_done"] = True
        state.setdefault("blocked", {})[str(n)] = _now()
        _event(state, n, "blocked", f"#{n} bloqueado ({res.get('kind', '?')})",
               block_kind=res.get("kind", ""))  # fmt: skip
    elif status == "paused":
        after = res.get("after_plan_step", "?")
        notify_event(
            root,
            "queue",
            n,
            f"Pausado #{n} tras P{after}; se retoma desde el siguiente paso.",
        )
        _event(state, n, "paused", f"#{n} pausado tras P{after}")
        state["current"] = None
        return "paused"
    elif status == "waiting-long-run":
        cur["phase"] = "long_run"
        cur["long_run"] = res.get("long_run") or ""
        return ""
    else:
        where = res.get("where") or res.get("error") or "unknown"
        if where == NO_RESULT and not cur.get("result_nudged"):
            # 1.4 (Y1): commonroad-planner #167 opened PR #175 and ended without result.json;
            # one cheap resume of the same (warm) session asks for it, nothing else.
            cur["result_nudged"] = True
            r = jaro_step.resume(root, cfg, n, RESULT_NUDGE.format(n=n))
            if r.get("ok"):
                _event(
                    state,
                    n,
                    "nudge",
                    f"#{n}: falta result.json; se le pide a la misma sesión",
                )
                cur["phase"] = "building"
                return ""
        if where == NO_RESULT:
            pr = _pr_of_step(n)
            if pr:
                cur["pr_number"] = pr["number"]
                cur["pr_url"] = pr.get("url", "")
                _metrics(
                    root, state, cur, pr["number"]
                )  # the metrics are published anyway
                where = (
                    f"{NO_RESULT}; its PR is {pr.get('url') or '#' + str(pr['number'])}"
                )
        queue_state.block(
            root,
            n,
            "error",
            f"Internal error: {where} {res.get('builder_result', '')}",
            wip=True,
            message=f"Error interno en #{n}; revisa la sesión.",
        )
        state["first_step_done"] = True
        state.setdefault("blocked", {})[str(n)] = _now()
        _event(state, n, "error", f"#{n} error interno: {where}"[:200])
    stash = _clean_tree(root, n)
    if stash:
        _event(state, n, "stash", f"cambios sueltos de #{n} guardados en git stash")
    state["current"] = None
    return ""


def _ci_warn(cur: dict, st: dict, attempts: int) -> None:
    import ci_check

    try:
        ci_check.warn(cur["pr_number"], ci_check.warn_text(st, attempts))
    except Exception:  # noqa: BLE001, S110 - the phone notification still says it
        pass


def _finish_pr(root: Path, state: dict, cur: dict, ci: dict) -> None:
    """The step is done: metrics on the PR, its phone notification (deferred until CI is known)
    and the event for the final summary."""
    from notify import notify_event

    n = cur["issue"]
    ok = _metrics(root, state, cur, cur.get("pr_number"))
    state["first_step_done"] = True
    note = {
        "green": " · CI verde",
        "none": " · sin CI",
        "red": " · CI EN ROJO",
        "timeout": " · CI sin terminar (la sigo vigilando)",
        "ci-timeout": " · CI cortada por su límite de tiempo",
        "cancelled": " · CI cancelada",
    }.get(ci.get("state", ""), "")
    if ci.get("state") in ("green", "none") and cur.get("ci_fixes"):
        note += " (tras arreglo)"
    if str(cur.get("gate") or "").lower() == "not met":
        note += " · gate NO alcanzado"
    url = cur.get("pr_url", "")
    if ci.get("state") in ("red", "ci-timeout", "cancelled"):
        import ci_check

        names = ", ".join(r["name"] for r in ci.get("failed", []))
        if ci["state"] == "ci-timeout":  # 1.6 (T5): the repository's CI, not the code
            names = ci_check.infra_text(ci)
        what = {"red": "en rojo", "ci-timeout": "cortada por su límite de tiempo",
                "cancelled": "cancelada"}[ci["state"]]  # fmt: skip
        msg = f"CI {what} en #{n} (PR #{cur.get('pr_number')}): {names or 'revisa el PR'}. No lo mergees aún."
        notify_event(root, "blocker", n, msg[:300], url)
    elif ci.get("state") != "off":
        f = runs_dir(root) / str(n) / "pr-notify.txt"
        text = f.read_text(encoding="utf-8").strip() if f.exists() else f"#{n}"
        notify_event(root, "pr", n, (text + note)[:300], url)
    _event(
        state,
        n,
        "pr",
        f"#{n} → {url}{note}",
        metrics=ok,
        ci=ci.get("state"),
        gate=cur.get("gate") or "",
        base=cur.get("base") or "",
        pr=cur.get("pr_number"),
        url=url,
    )
    stash = _clean_tree(root, n)
    if stash:
        _event(state, n, "stash", f"cambios sueltos de #{n} guardados en git stash")
    state["current"] = None


CI_FIX = """CI failed on the pull request you opened for this step (PR #{pr}, head `{sha}`): {names}.
The failing checks and their relevant log lines are in `.jaro/runs/{n}/ci-failure.md`. Your rules
still hold. Find the root cause before editing (`.jaro/plugin-conventions/procedures/diagnose.md`):
usually something the laptop has and CI does not (a package, data, an environment variable) or the
reverse. Never weaken or skip a test to make CI pass; a test that cannot run in CI is marked the way
the repository's rules say. If the fix needs anything your rules or the repository's rules do not
allow without approval (a new package, a download, a change to CI outside *Touches* without a clear
reason), block (§8) with kind `blocker` instead.
Otherwise: run `PY .jaro/bin/checks.py --full` until green, commit with
`PY .jaro/bin/step_commit.py --issue {n} --message "<commit format, step fix>: CI" --require-green`,
add one line to `## Review findings` of `.jaro/runs/{n}/pr-body.md` (`- CI: <what failed> — fixed
(<sha>)`), update the PR with `PY .jaro/bin/pr_check.py open --issue {n} --title "<the same title>"
--body-file .jaro/runs/{n}/pr-body.md --base {base} --finish --message "<Spanish line>"`, and end with
`result.json` as in §10."""


def _ci_fix(root: Path, cfg: dict, state: dict, cur: dict, st: dict) -> bool:
    """One builder round on the red CI: the builder session is resumed (its cache is usually still
    warm: CI ends a minute or two after the PR) with the failing log. False if it cannot start."""
    import ci_check
    import jaro_step
    from jaro_lib import write_current_run

    n = cur["issue"]
    d = runs_dir(root) / str(n)
    saved = _load(d / "run-state.json")
    if not saved:
        return False
    try:
        (d / "ci-failure.md").write_text(
            ci_check.failure_log(st.get("failed", [])), encoding="utf-8"
        )
    except Exception:  # noqa: BLE001 - the builder can still read the links
        (d / "ci-failure.md").write_text(
            "\n".join(f"- {r['name']}: {r['url']}" for r in st.get("failed", [])),
            encoding="utf-8",
        )
    branch = saved.get("branch") or ""
    here = run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False
    ).strip()
    if branch and here != branch:
        _clean_tree(root, n)
        run(["git", "checkout", branch], cwd=root, check=False)
    write_current_run(saved, root)
    names = ", ".join(r["name"] for r in st.get("failed", [])) or "a check"
    msg = CI_FIX.format(
        pr=cur.get("pr_number"), sha=(st.get("sha") or "")[:7], names=names, n=n,
        base=saved.get("base") or cur.get("base") or "main",
    )  # fmt: skip
    r = jaro_step.resume(root, cfg, n, msg)
    if not r.get("ok"):
        write_current_run(None, root)
        return False
    cur["ci_fixes"] = cur.get("ci_fixes", 0) + 1
    cur["ci_last"] = {k: st.get(k) for k in ("state", "sha", "failed")}
    cur["phase"] = "building"
    _event(
        state,
        n,
        "ci-fix",
        f"#{n}: CI en rojo ({names}); el builder lo intenta arreglar",
    )
    return True


def _after_ci(root: Path, cfg: dict, state: dict, cur: dict, st: dict) -> None:
    import ci_check

    attempts = ci_check.settings(cfg)["fix_attempts"]
    if (
        st["state"] == "red"
        and cur.get("ci_fixes", 0) < attempts
        and _ci_fix(root, cfg, state, cur, st)
    ):
        return
    if st["state"] in NOT_GREEN:
        state.setdefault("ci_red", []).append(cur["issue"])
        _ci_warn(cur, st, cur.get("ci_fixes", 0))
    if st["state"] == "timeout":  # 1.6 (T6): still running; followed until it ends
        state.setdefault("ci_watch", []).append(
            {
                "issue": cur["issue"],
                "pr": cur.get("pr_number"),
                "url": cur.get("pr_url", ""),
            }
        )
    _finish_pr(root, state, cur, st)


NOT_GREEN = ("red", "timeout", "ci-timeout", "cancelled")
CI_WATCH_S = (
    240.0  # 1.6 (T6): how often an unfinished CI of an earlier step is looked at
)


def watch_ci(root: Path, state: dict, force: bool = False) -> list[str]:
    """1.6 (T6): the CI of a PR the queue stopped waiting for is followed until it ends, while the
    queue goes on with the next steps (the queue never waits on a CI to go on). The end is told to
    the phone and on the PR: green clears the PR's warning; anything else stays as a warning, and
    `jaro merge` refuses a PR without a green CI. Returns the events."""
    import ci_check
    from notify import notify_event

    watch = state.get("ci_watch") or []
    if not watch or (
        not force and _time() - float(state.get("ci_watch_at") or 0) < CI_WATCH_S
    ):
        return []
    state["ci_watch_at"] = _time()
    out, keep = [], []
    for w in watch:
        try:
            st = ci_check.status(root, w["pr"])
        except Exception:  # noqa: BLE001 - offline or GitHub down: look again later
            keep.append(w)
            continue
        if st["state"] in ("pending", "none"):
            keep.append(w)
            continue
        n = w["issue"]
        if st["state"] == "green":
            try:
                ci_check.clear_warning(w["pr"])
            except Exception:  # noqa: BLE001, S110 - the phone still says it
                pass
            if n in (state.get("ci_red") or []):
                state["ci_red"].remove(n)
            text = f"CI de #{n} (PR #{w['pr']}) terminó en verde."
            notify_event(root, "pr", n, text, w.get("url"))
        else:
            try:
                ci_check.warn(w["pr"], ci_check.warn_text(st, 0))
            except Exception:  # noqa: BLE001, S110
                pass
            what = {"red": "en ROJO", "ci-timeout": "cortada por su límite de tiempo",
                    "cancelled": "cancelada"}.get(st["state"], st["state"])  # fmt: skip
            text = f"CI de #{n} (PR #{w['pr']}) {what}. No lo mergees aún."
            notify_event(root, "blocker", n, text, w.get("url"))
        _event(state, n, "ci-end", text, ci=st["state"], pr=w["pr"])
        out.append(text)
    state["ci_watch"] = keep
    return out


NO_RESULT = "builder ended without result.json"
RESULT_NUDGE = (
    "You ended without writing `.jaro/runs/{n}/result.json`. Write it now following your rules "
    "(§10), from what you already did: change nothing else, run nothing else."
)


def _pr_of_step(n: int) -> dict | None:
    try:
        import gh_rest as gh

        return gh.find_pr_for_issue(n)
    except Exception:  # noqa: BLE001
        return None


HANDOFF_NOTE = """## Next plan step in a new session
Plan step P{after} is committed. Read `.jaro/runs/{n}/handoff.md` (written by the previous session)
and `.jaro/runs/{n}/plan.md` first, then only the ranges the hand-off names and the spec sections
you need, and go on with the next plan step. Do not redo committed plan steps."""

LIMIT_NOTE = """## Resumed after the usage limit
The previous session was cut by the plan's usage limit. Committed plan steps are listed above; go
on from the next one (read `.jaro/runs/{n}/plan.md` and `.jaro/runs/{n}/handoff.md` if it exists)."""

INTERRUPTED_NOTE = """## Resumed after an interruption
The previous session stopped without finishing (the computer or the queue went down). Committed
plan steps are listed above; go on from the next one (read `.jaro/runs/{n}/plan.md` and
`.jaro/runs/{n}/handoff.md` if it exists)."""

INTERRUPTED_RESUME_MSG = (
    "Your session was interrupted (the computer or the queue went down) and is resumed now. Go on "
    "from exactly where you were (check `git status` for the uncommitted work), following your "
    "rules."
)

LIMIT_RESUME_MSG = (
    "Your session was cut by the plan's usage limit; it has been renewed. Go on from exactly where "
    "you were (check `git status` for the uncommitted work), following your rules."
)

ANSWER_POLL_S = 120.0  # GitHub labels while a step waits for Ángel's answer (0 tokens)
LIMIT_POLL_S = 1800.0  # probe interval when the limit message gives no reset time
LIMIT_MARGIN_S = 180.0  # after the announced reset
NAP_S = 5.0
_time = time.time  # injectable in tests
_sleep = time.sleep


def _stop_requested(root: Path) -> bool:
    return (runs_dir(root) / DAEMON_STOP).exists()


def _nap(root: Path, seconds: float) -> None:
    """Sleep up to `seconds`, waking early if the daemon was asked to stop."""
    end = _time() + max(0.0, seconds)
    while _time() < end and not _stop_requested(root):
        _sleep(min(NAP_S, max(0.0, end - _time())))


def _remaining_note(root: Path, cfg: dict, state: dict) -> str:
    """Steps left behind when nothing is processable (waiting for a blocker without PR)."""
    import queue_state

    try:
        items = queue_state.evaluate(
            root, cfg, state.get("cloud", False), state.get("only") or None, None
        )
    except Exception:  # noqa: BLE001 - the summary never fails the run
        return ""
    left = [
        e
        for e in items
        if e["status"] in ("waiting", "stacked", "ready")
        and e["number"] not in state.get("processed", [])
    ]
    parts = []
    for e in left:
        if e.get("waiting_for"):
            parts.append(f"#{e['number']} espera #{e['waiting_for']}")
        else:
            parts.append(f"#{e['number']} {e['status']}")
    return "; ".join(parts)


def _step_numbers(root: Path, n: int) -> dict:
    """Cost units, long-run minutes and follow-ups of a finished step, from its run files."""
    import re

    d = runs_dir(root) / str(n)
    out: dict = {}
    try:
        text = (d / "metrics.md").read_text(encoding="utf-8")
        m = re.search(r"\|\s*\*\*total\*\*.*?\|\s*([\d,]+)k\s*\|\s*100 %", text)
        if m:
            out["units_k"] = int(m.group(1).replace(",", ""))
        m = re.search(r"long runs ([\d.]+) min", text)
        if m:
            out["long_min"] = float(m.group(1))
        m = re.search(r"Cache rewrites \(builder\): [\d,]+k units, (\d+) %", text)
        if m:  # 1.5 (C4)
            out["rewrites_pct"] = int(m.group(1))
    except OSError:
        pass
    try:
        fu = json.loads((d / "follow-ups.json").read_text(encoding="utf-8"))
        out["follow_ups"] = fu.get("lines", 0)
        out["resolved"] = fu.get("resolved", 0)
        out["follow_issue"] = fu.get("issue")
    except (OSError, ValueError):
        pass
    return out


def gate_cell(gate: str) -> str:
    """1.2 (H1, H2): a qualified verdict is not shown as a plain ✔."""
    g = (gate or "").strip().lower()
    if not g:
        return "—"
    if g.startswith("not met"):
        return "✘ not met"
    if g.startswith("needs decision"):
        return "⚠ needs decision"
    if "within noise" in g:
        return "≈ met (within noise)"
    if "not generalised" in g or "not generalized" in g:
        return "⚠ met (not generalised)"
    return "✔ " + gate.strip()


DECISIONS_HEAD = "## Decisions taken without asking"
STOP = frozenset(
    [
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "on",
        "for",
        "and",
        "or",
        "is",
        "are",
        "be",
        "as",
        "by",
        "with",
        "from",
        "that",
        "this",
        "it",
        "its",
        "at",
        "not",
        "no",
        "was",
        "were",
        "so",
        "than",
        "then",
        "into",
        "we",
        "our",
    ]
)


def _decisions(root: Path, n: int) -> list[str]:
    try:
        body = (runs_dir(root) / str(n) / "pr-body.md").read_text(encoding="utf-8")
    except OSError:
        return []
    part = body.split(DECISIONS_HEAD, 1)
    if len(part) < 2:
        return []
    return [
        ln.strip()[2:].strip()
        for ln in part[1].split("\n## ", 1)[0].splitlines()
        if ln.strip().startswith(("- ", "* "))
    ]


def _words(text: str) -> set[str]:
    import re

    norm = re.sub(r"\d+", "#", text.lower())
    return {w for w in re.findall(r"[a-z_#][a-z0-9_#./-]{2,}", norm) if w not in STOP}


def repeated_decisions(root: Path, steps: list[int]) -> list[tuple[str, list[int]]]:
    """1.2 (H4): decisions the builder took without asking in two or more steps of the run, by
    word overlap (numbers ignored). commonroad-planner S3 G3 named its sweep YAMLs
    `<sweep>_<label>.yaml` three times because the specs said `<label>.yaml` and the loader wants
    name = stem: a convention to write down once."""
    items = [(n, d, _words(d)) for n in steps for d in _decisions(root, n)]
    groups: list[tuple[str, list[int]]] = []
    used: set[int] = set()
    for i, (n, d, w) in enumerate(items):
        if i in used or len(w) < 3:
            continue
        hit = [n]
        for j in range(i + 1, len(items)):
            m, _, v = items[j]
            if j in used or m in hit or len(v) < 3:
                continue
            if len(w & v) / len(w | v) >= 0.35:
                hit.append(m)
                used.add(j)
        if len(hit) >= 2:
            used.add(i)
            groups.append((d, hit))
    return groups


def _merge_kind(pr) -> str:
    """1.3 (X5): squash only for a PR that still carries a `wip` commit (made before 1.3)."""
    try:
        import gh_rest as gh
        from pr_check import WIP_NOTE

        return (
            "squash"
            if WIP_NOTE in (gh.pr_view(int(pr)).get("body") or "")
            else "merge commit"
        )
    except Exception:  # noqa: BLE001 - unknown: the PR's own note decides
        return "merge commit"


def chain_report(root: Path, cfg: dict, state: dict, review: dict | None = None) -> str:
    """1.1.1: the run in one table, for the next design session and for merging (commonroad-planner
    S3: after five PRs Ángel rebuilt by hand which gates passed, what to merge in which order and
    which notes came back). Deterministic; the repository adds its own cumulative numbers with
    `commands.chain_summary` (e.g. valid and SM1 per config)."""
    prs = [e for e in state.get("log", []) if e["kind"] == "pr"]
    if not prs:
        return ""
    lines = [f"# Queue run — {state.get('preflight_at', '')[:16]}", ""]
    if review:
        import chain_review

        lines += chain_review.render(review)
    lines += [
        "| Step | PR | Base | Gate | CI | Cost | Long runs | Follow-ups new / resolved |",
        "|---|---|---|---|---|--:|--:|--:|",
    ]
    total = 0
    for e in prs:
        n = e["issue"]
        k = _step_numbers(root, n)
        total += k.get("units_k", 0)
        lines.append(
            f"| #{n} | #{e.get('pr') or '?'} | `{e.get('base') or '?'}` "
            f"| {gate_cell(str(e.get('gate') or ''))} | {e.get('ci') or '—'} "
            f"| {k.get('units_k', 0):,}k"
            + (
                f" (⚠ {k['rewrites_pct']} % cache rewrites)"
                if k.get("rewrites_pct", 0) > 15
                else ""
            )
            + f" | {k.get('long_min', 0):.1f} min "
            f"| {k.get('follow_ups', 0)} / {k.get('resolved', 0)} |"
        )
    lines += [
        "",
        f"Total cost of the steps: {total:,}k units (preflight apart, in the first step's metrics).",
    ]
    blocked = [e for e in state.get("log", []) if e["kind"] in ("blocked", "error")]
    if blocked:
        lines += ["", "Blocked: " + "; ".join(e["text"] for e in blocked)]
    skipped = [e for e in state.get("log", []) if e["kind"] == "skipped"]
    if skipped:
        lines += [
            "",
            "Not launched (`Runs if:`): " + "; ".join(e["text"] for e in skipped),
        ]
    closed = state.get("closed_queued") or []
    if closed:
        lines += [
            "",
            "Closed without their PR, still queued (reopen them?): "
            + ", ".join(f"#{c['issue']}" for c in closed),
        ]
    rep = repeated_decisions(root, [e["issue"] for e in prs])
    if rep:
        lines += [
            "",
            "## Decisions repeated in this run (candidate conventions)",
            "Approve one with `/jaro:learn-from-pr <PR>` so the next specs and builders follow it.",
            "",
            *[f"- {d} (#{', #'.join(map(str, ns))})" for d, ns in rep],
        ]
    order = " → ".join(
        f"#{e.get('pr') or '?'} ({_merge_kind(e.get('pr'))})" for e in prs
    )
    sync = _load(runs_dir(root) / "sync-branch.json")
    first = f"Sync PR #{sync['pr']} first, then " if sync.get("pr") else ""
    lines += [
        "",
        (
            f"Merge order (each after its base): {first}{order}. "
            "A stacked PR is reviewed after the one below it."
        ),
    ]
    cmd = (cfg.get("commands") or {}).get("chain_summary")
    if cmd:
        try:
            from checks import command_output

            text = command_output(cmd, root, 80).strip()
        except Exception as exc:  # noqa: BLE001 - the report never fails the run
            text = f"(chain_summary failed: {exc})"
        if text:
            lines += ["", f"## `{cmd}`", "", "```text", text, "```"]
    return "\n".join(lines) + "\n"


def post_chain_report(
    root: Path, cfg: dict, state: dict, review: dict | None = None
) -> str:
    """Write the report to .jaro/runs/ and post it on the milestone's "Queue reports" issue
    (`chain_report: issue | off`). Returns the comment's issue URL, or ''."""
    text = chain_report(root, cfg, state, review)
    if not text:
        return ""
    stamp = (state.get("preflight_at") or _now())[:16].replace(":", "")
    try:
        (runs_dir(root) / f"chain-{stamp}.md").write_text(text, encoding="utf-8")
    except OSError:
        pass
    if (cfg.get("chain_report") or "issue") == "off" or state.get("cloud"):
        return ""
    try:
        import gh_rest as gh

        first = next(e["issue"] for e in state.get("log", []) if e["kind"] == "pr")
        ms, ms_number = gh.step_milestone(first)
        title = f"Queue reports — {ms}"
        found = next(
            (i for i in gh.issue_list(label="jaro-report") if i["title"] == title), None
        )
        if not found:
            gh.label_ensure("jaro-report", "bfd4f2")
            found = gh.issue_create(
                title,
                "One comment per queue run: gates, merge order, cost and follow-ups.",
                ["jaro-report"],
                **({"milestone": ms_number} if ms_number else {}),
            )
        gh.issue_comment(found["number"], text)
        return found.get("url") or f"#{found['number']}"
    except Exception:  # noqa: BLE001 - the report never fails the run
        return ""


def _strategy_at_end(root: Path, state: dict, prs: list[dict]) -> list[int]:
    """1.4 (Y5): at the end of a run, STRATEGY's rows of the chain say what GitHub says (in review,
    blocked…) in a `chore:` commit on the last PR's branch, when that branch is checked out."""
    if not prs or state.get("cloud"):
        return []
    try:
        import gh_rest as gh
        import strategy_sync

        pr = gh.pr_view(int(prs[-1].get("pr")))
        branch = run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False
        ).strip()
        if branch != pr["headRefName"]:
            return []
        res = strategy_sync.sync(root, commit=True)
        if res.get("committed"):
            run(["git", "push", "-q", "origin", branch], cwd=root, check=False)
        return res.get("changed") or []
    except Exception:  # noqa: BLE001 - bookkeeping never fails the run
        return []


def _end(root: Path, cfg: dict, state: dict, reason: str) -> dict:
    from notify import notify_event

    log = state.get("log", [])
    prs = [e for e in log if e["kind"] == "pr"]
    _strategy_at_end(root, state, prs)
    blocked = [e for e in log if e["kind"] in ("blocked", "error")]
    note = _remaining_note(root, cfg, state) if reason == "nothing_processable" else ""
    msg = f"Cola terminada: {len(prs)} PRs listos, {len(blocked)} bloqueados. {reason}"
    if note:
        msg += f". Quedan: {note}"
    _retry_metrics(root, state)
    review: dict = {}
    if len(prs) >= 2:
        try:  # 1.3 (M1): the chain's instructions for people, read together
            import chain_review

            review = chain_review.review(root, cfg, state)
        except Exception as exc:  # noqa: BLE001 - never fails the run
            review = {"skipped": str(exc)[:200]}
        state["chain_review"] = {
            "ok": bool(review.get("ok")),
            "skipped": review.get("skipped"),
            "findings": len(review.get("findings") or []),
        }
        serious = [
            x
            for x in review.get("findings") or []
            if x.get("severity") in ("blocker", "major")
        ]
        if serious:
            msg += f". Revisión de cadena: {len(serious)} contradicciones en las instrucciones"
    report = post_chain_report(root, cfg, state, review)
    if report:
        msg += f". Informe: {report}"
    try:  # 1.5 (B2): the phone gets this project's inbox, not only counts
        import inbox
        from projects import registry

        name = next(
            (
                k
                for k, v in registry().items()
                if Path(v["path"]).resolve() == root.resolve()
            ),
            root.name,
        )
        lines = inbox.phone_lines(inbox.collect(name, root))
        if lines:
            msg = f"Cola terminada ({reason}): {len(prs)} PRs.\n" + "\n".join(lines)
    except Exception:  # noqa: BLE001, S110 - the counts above still go out
        pass
    notify_event(root, "queue", None, msg[:900])
    state["ended"] = {"reason": reason, "time": _now(), "remaining": note}
    _save(queue_path(root), state)
    return {
        "ok": True,
        "state": "ended",
        "reason": reason,
        "remaining": note,
        "summary": [
            {"issue": e["issue"], "kind": e["kind"], "text": e["text"]}
            for e in log
            if e["kind"] != "stash"
        ],
        "stashed": [e["text"] for e in log if e["kind"] == "stash"],
    }


def _remove_worktree_later(root: Path) -> dict:
    """1.5 (B3): a queue that ran in its worktree has it removed once this process has exited
    (it still writes its heartbeat there, and Windows cannot remove a process's own folder)."""
    try:
        import worktree

        main = worktree.main_checkout(root)
        if main.resolve() == root.resolve():
            return {}
        from jaro_lib import spawn_detached
        from projects import name_of

        script = Path(__file__).resolve().parent / "worktree.py"
        proc = spawn_detached([sys.executable, str(script), "remove", "--name", name_of(main),
                               "--after-pid", str(os.getpid()), "--notify"], cwd=main)  # fmt: skip
        return {"cleaner_pid": proc.pid}
    except Exception as exc:  # noqa: BLE001 - housekeeping never fails the run's end
        return {"error": str(exc)[:200]}


LIST_LAG_S = 10.0  # GitHub may list a PR a few seconds after it was created
LIST_RETRIES = 3


def _reentries(state: dict) -> set[int]:
    """Blocked steps of this run whose block Ángel already answered (label removed): they may
    start again, the only exception to "no repeats" (1.1, A2)."""
    import queue_state

    return {
        int(n)
        for n in (state.get("blocked") or {})
        if queue_state.answered_since_block(int(n))
    }


def _next_step(root: Path, cfg: dict, state: dict) -> dict | None:
    """First processable step. A step that waits for one whose PR this run just opened is
    evaluated again after a short pause: the PR may not be listed yet, and the queue would end
    instead of stacking."""
    import queue_state

    with_pr = {e["issue"] for e in state.get("log", []) if e["kind"] == "pr"}
    back = _reentries(state)
    skip = [n for n in state.get("processed", []) if n not in back]
    for attempt in range(LIST_RETRIES + 1):
        items = queue_state.evaluate(
            root, cfg, state.get("cloud", False), state.get("only") or None, skip
        )
        for e in items:  # 1.4 (Y2): `Runs if:` does not hold → never launched
            if e["status"] == "skipped-condition":
                _skip_step(root, state, e)
        nxt = next(
            (e for e in items if e["status"] in ("ready", "stacked", "resume")), None
        )
        lagging = any(
            e["status"] == "waiting" and e.get("waiting_for") in with_pr for e in items
        )
        if nxt or not lagging or attempt == LIST_RETRIES:
            if nxt and nxt["number"] in back:
                state["blocked"].pop(str(nxt["number"]), None)
            return nxt
        _sleep(LIST_LAG_S)
    return None


def over_budget(root: Path, state: dict, issue: int, body: str = "") -> str:
    """1.5 (B5): '' or the Spanish reason not to start #issue: what this run spent (the steps'
    cost.json) plus the step's estimate would pass `--budget`. A step already running is never
    cut."""
    budget = state.get("budget") or 0
    if not budget:
        return ""
    import estimate

    spent = 0
    for n in state.get("processed", []):
        if n == issue:
            continue
        try:
            spent += json.loads(
                (runs_dir(root) / str(n) / "cost.json").read_text(encoding="utf-8")
            ).get("units", 0)
        except (OSError, ValueError):
            pass
    nxt = estimate.estimate(root, {issue: body}).get("units", 0) if body else 0
    if spent + nxt <= budget:
        return ""
    return (
        f"presupuesto: gastado {estimate._m(spent)} + #{issue} ~{estimate._m(nxt)} "
        f"> {estimate._m(budget)}"
    )


def _skip_step(root: Path, state: dict, entry: dict) -> None:
    """Label, phone and report line for a step whose condition does not hold; once per run."""
    n = entry["number"]
    if n in state.setdefault("processed", []):
        return
    state["processed"].append(n)
    reason = entry.get("condition") or "condition not met"
    _event(state, n, "skipped", f"#{n} skipped: {reason}")
    try:
        import gh_rest as gh
        import queue_state

        gh.label_ensure(queue_state.LABEL_SKIPPED, "ededed")
        gh.labels(n, add=[queue_state.LABEL_SKIPPED], remove=[queue_state.LABEL_QUEUED])
        gh.issue_comment(
            n,
            f"Not launched: its `Runs if:` condition does not hold ({reason}). "
            "Re-queue it if the condition changes.",
        )
    except Exception:  # noqa: BLE001, S110 - bookkeeping never stops the queue
        pass
    try:
        from notify import notify_event

        notify_event(root, "skipped", n, f"#{n} no se lanza: {reason}")
    except Exception:  # noqa: BLE001, S110
        pass


def _awaiting_answer(state: dict) -> list[int]:
    """Steps of this run still blocked (label on): the run waits for Ángel instead of ending."""
    back = _reentries(state)
    return sorted(int(n) for n in (state.get("blocked") or {}) if int(n) not in back)


def _pause_for_limit(root: Path, state: dict, cur: dict, res: dict) -> str:
    """1.1 (A4): the builder was cut by the plan's usage limit. The step keeps its tree (no stash),
    the run waits until the announced reset (+3 min) or probes every 30 min, then goes on alone."""
    from notify import notify_event

    n = cur["issue"]
    resets = res.get("resets_at")
    now = _time()
    if resets:
        try:
            ts = datetime.fromisoformat(resets).timestamp() + LIMIT_MARGIN_S
        except ValueError:
            ts, resets = now + LIMIT_POLL_S, None
    else:
        ts = now + LIMIT_POLL_S
    cur.update(
        phase="limit",
        resume_at=ts,
        probe=not resets,
        limit_kind=res.get("kind", "usage"),
        limit_since=_now(),
    )
    _step_pause(root, n, {"kind": "usage-limit", "from": _now()})
    when = datetime.fromtimestamp(ts).astimezone().strftime("%H:%M")
    if res.get("kind") == "weekly":
        when = datetime.fromtimestamp(ts).astimezone().strftime("%d/%m %H:%M")
    kind = (
        "semanal"
        if res.get("kind") == "weekly"
        else ("de 5 h" if "5" in str(res.get("kind")) else "de uso")
    )
    msg = (
        f"Límite {kind} agotado en #{n}. Sigo sola a las {when}."
        if resets
        else f"Límite de uso agotado en #{n}. Pruebo de nuevo cada 30 min y sigo sola."
    )
    notify_event(root, "queue", n, msg)
    _event(state, n, "limit", f"#{n} en pausa por límite de uso (hasta {when})")
    return ""


def _step_pause(root: Path, n: int, entry: dict, close: bool = False) -> None:
    """Record a pause (usage limit) in step.json, for the session log and the metrics."""
    f = runs_dir(root) / str(n) / "step.json"
    step = _load(f)
    if not step:
        return
    pauses = step.setdefault("pauses", [])
    if close and pauses and "to" not in pauses[-1]:
        pauses[-1]["to"] = _now()
    elif not close:
        pauses.append(entry)
    _save(f, step)


def _probe_limit(cfg: dict) -> bool:
    """True if a tiny call goes through (the limit is over). Costs a few hundred tokens."""
    import jaro_step

    exe = jaro_step.claude_exe()
    if not exe:
        return True
    model = (cfg.get("builder") or {}).get("model") or "opus"
    try:
        out = subprocess.run(
            [exe, "-p", "Reply with: ok", "--model", model, "--output-format", "json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return False
    return not jaro_step.usage_limit((out.stdout or "") + (out.stderr or ""))


def _limit_phase(root: Path, cfg: dict, state: dict, cur: dict, left: float) -> str:
    """'wait' (budget over, still paused), '' (resumed, go on) or a reason to end the run."""
    import control
    import jaro_step
    from notify import notify_event

    n = cur["issue"]
    target = float(cur.get("resume_at") or 0)
    ctl = control.check(control.load(root), datetime.fromtimestamp(target).astimezone())
    if not ctl.get("proceed"):
        return (
            ctl.get("reason") or "stop"
        ) + " (usage limit: the queue ends before the reset)"
    if _time() < target:
        _nap(root, min(target - _time(), max(0.0, left - 5)))
        if _time() < target:
            return "wait"
    if cur.get("probe") and not _probe_limit(cfg):
        cur["resume_at"] = _time() + LIMIT_POLL_S
        return "wait" if left < LIMIT_POLL_S else ""
    if _abandon_if_gone(root, state, cur, force=True):
        _step_pause(root, n, {}, close=True)
        return ""
    dirty = [
        ln
        for ln in run(
            ["git", "status", "--porcelain"], cwd=root, check=False
        ).splitlines()
        if ln[3:] and not ln[3:].startswith(".jaro/runs")
    ]
    if dirty:
        r = jaro_step.resume(root, cfg, n, LIMIT_RESUME_MSG)
    else:
        r = jaro_step.fresh_session(root, cfg, n, LIMIT_NOTE.format(n=n))
    _step_pause(root, n, {}, close=True)
    if not r.get("ok"):
        import queue_state

        queue_state.block(
            root, n, "error", f"Cannot resume after the usage limit: {r.get('error')}",
            wip=True, message=f"No pude retomar #{n} tras el límite de uso.",
        )  # fmt: skip
        state.setdefault("blocked", {})[str(n)] = _now()
        _event(state, n, "error", f"#{n} no se pudo retomar tras el límite")
        state["current"] = None
        return ""
    notify_event(root, "queue", n, f"Sigo con #{n} tras el límite de uso.")
    _event(state, n, "resume", f"#{n} retomado tras el límite de uso")
    cur["phase"] = "building"
    for k in ("resume_at", "probe"):
        cur.pop(k, None)
    return ""


OFFLINE_POLL_S = 60.0  # 1.6 (R-c): how often a queue without network looks for it again
OFFLINE_NOTE = """## Resumed after a network outage
The previous session lost its network connection. Committed plan steps are listed above; go on
from the next one (read `.jaro/runs/{n}/plan.md` and `.jaro/runs/{n}/handoff.md` if it exists)."""
OFFLINE_RESUME_MSG = (
    "The session lost its network connection and it is back. Continue the step where you were; "
    "re-run the last command if its output was cut."
)


def _outage(since: float) -> str:
    try:
        a = datetime.fromtimestamp(since).astimezone().strftime("%d/%m %H:%M")
        b = datetime.fromtimestamp(_time()).astimezone().strftime("%H:%M")
    except (OSError, OverflowError, ValueError):  # an odd clock never stops the queue
        return "sin conexión un tiempo"
    return f"sin conexión desde {a} hasta {b}"


def _offline_phase(root: Path, cfg: dict, state: dict, cur: dict, left: float) -> str:
    """1.6 (R-c): 'wait' while there is no network; otherwise the step resumes like after the
    usage limit (the same session with uncommitted work, else a new one from the hand-off)."""
    import jaro_step
    from jaro_lib import online
    from notify import notify_event

    n = cur["issue"]
    while not online():
        if left <= OFFLINE_POLL_S + NAP_S or _stop_requested(root):
            return "wait"
        _nap(root, OFFLINE_POLL_S)
        left -= OFFLINE_POLL_S
    if _abandon_if_gone(root, state, cur, force=True):
        return ""
    dirty = [
        ln
        for ln in run(
            ["git", "status", "--porcelain"], cwd=root, check=False
        ).splitlines()
        if ln[3:] and not ln[3:].startswith(".jaro/runs")
    ]
    if dirty:
        r = jaro_step.resume(root, cfg, n, OFFLINE_RESUME_MSG)
    else:
        r = jaro_step.fresh_session(root, cfg, n, OFFLINE_NOTE.format(n=n))
    since = float(cur.pop("offline_since", 0) or _time())
    if not r.get("ok"):
        cur["offline_since"] = since
        return "wait"  # the next look tries again
    notify_event(root, "queue", n, f"Sigo con #{n}: {_outage(since)}.")
    _event(state, n, "resume", f"#{n} retomado tras {_outage(since)}")
    cur["phase"] = "building"
    return ""


def drive(root: Path, cfg: dict, max_s: float = 540) -> dict:
    import control
    import jaro_step
    import long_run
    import queue_state
    from notify import notify_event

    state = _load(queue_path(root))
    if not state:
        return {"ok": False, "error": "no queue run: call `jaro_queue.py begin` first"}
    if state.get("ended"):
        return {"ok": True, "state": "ended", **state["ended"]}
    state.setdefault("blocked", {})
    deadline = _time() + max_s
    seen = len(state.get("log", []))

    def running(cur: dict | None, extra: dict) -> dict:
        _save(queue_path(root), state)
        return {
            "ok": True,
            "state": "running",
            "issue": (cur or {}).get("issue"),
            "phase": (cur or {}).get("phase") or extra.pop("phase", None),
            **extra,
            "events": [e["text"] for e in state.get("log", [])[seen:]],
        }

    while True:
        if _stop_requested(root):
            return running(state.get("current"), {"stopping": True})
        watch_ci(root, state)
        cur = state.get("current")
        left = deadline - _time()
        if cur and cur.get("phase") == "building":
            if _abandon_if_gone(root, state, cur):
                _save(queue_path(root), state)
                continue
            w = jaro_step.wait(root, cur["issue"], max(1.0, left))
            if w.get("state") == "running":
                return running(
                    cur,
                    {
                        "elapsed_s": w.get("elapsed_s"),
                        "progress": w.get("progress", ""),
                    },
                )
            reason = _handle_result(root, cfg, state, cur)
            _save(queue_path(root), state)
            if reason:
                return _end(root, cfg, state, reason)
            continue
        if cur and cur.get("phase") == "ci":
            import ci_check

            st = ci_check.wait(
                root, cfg, cur["pr_number"], cur.get("ci_since"), max(1.0, left)
            )
            if st.get("state") == "pending":
                return running(cur, {"ci": "pending"})
            _after_ci(root, cfg, state, cur, st)
            _save(queue_path(root), state)
            continue
        if cur and cur.get("phase") == "long_run":
            lr = long_run.wait(
                root, cur["issue"], cur.get("long_run", ""), max(1.0, left)
            )
            if lr.get("state") == "running":
                return running(cur, {"long_run": cur.get("long_run")})
            if _abandon_if_gone(root, state, cur, force=True):
                _save(queue_path(root), state)
                continue
            r = jaro_step.resume(root, cfg, cur["issue"], "")
            if not r.get("ok"):
                queue_state.block(
                    root, cur["issue"], "error", f"Cannot resume the builder: {r.get('error')}",
                    wip=True, message=f"No pude retomar #{cur['issue']}; revisa la sesión.",
                )  # fmt: skip
                state.setdefault("blocked", {})[str(cur["issue"])] = _now()
                _event(
                    state, cur["issue"], "error", f"#{cur['issue']} no se pudo retomar"
                )
                state["current"] = None
            else:
                cur["phase"] = "building"
            _save(queue_path(root), state)
            continue
        if cur and cur.get("phase") == "offline":
            r = _offline_phase(root, cfg, state, cur, left)
            _save(queue_path(root), state)
            if r == "wait":
                return running(cur, {"offline_since": cur.get("offline_since")})
            continue
        if cur and cur.get("phase") == "limit":
            r = _limit_phase(root, cfg, state, cur, left)
            _save(queue_path(root), state)
            if r == "wait":
                return running(cur, {"resume_at": cur.get("resume_at")})
            if r:
                return _end(root, cfg, state, r)
            continue
        # No step running: start the next one, if any.
        ctl = control.check(
            control.load(root), datetime.fromtimestamp(_time()).astimezone()
        )
        if not ctl.get("proceed"):
            return _end(root, cfg, state, ctl.get("reason") or "stop")
        if left < MIN_START_S:
            return running(None, {"phase": "between-steps"})
        nxt = _next_step(root, cfg, state)
        if not nxt:
            waiting = _awaiting_answer(state)
            if not waiting:
                return _end(root, cfg, state, "nothing_processable")
            # 1.1 (A2): a block does not end the run; it waits for Ángel's answer (0 tokens).
            if state.get("waiting_answer") != waiting:
                state["waiting_answer"] = waiting
                note = _remaining_note(root, cfg, state)
                ids = ", ".join(f"#{n}" for n in waiting)
                notify_event(
                    root, "queue", None,
                    (f"Cola en espera de tu respuesta en {ids}" + (f". Quedan: {note}" if note else ""))[:400],
                )  # fmt: skip
                _save(queue_path(root), state)
            while deadline - _time() > ANSWER_POLL_S + NAP_S and not _stop_requested(
                root
            ):
                _nap(root, ANSWER_POLL_S)
                if _reentries(state):
                    break
            if not _reentries(state):
                return running(None, {"phase": "waiting-answer", "waiting": waiting})
            state.pop("waiting_answer", None)
            continue
        n = nxt["number"]
        try:
            import gh_rest as gh

            why = over_budget(root, state, n, gh.issue_view(n).get("body", ""))
        except Exception:  # noqa: BLE001 - no estimate: the budget check uses what was spent
            why = over_budget(root, state, n)
        if why:
            return _end(root, cfg, state, why)
        if n not in state.setdefault("processed", []):
            state["processed"].append(n)
        extra = {}
        try:  # 1.5 (A7): a queue run is one linear branch when the blockers allow it
            run_prs = [e["issue"] for e in state.get("log", []) if e["kind"] == "pr"]
            qo = queue_state.queue_order_base(root, cfg, nxt, run_prs)
        except Exception:  # noqa: BLE001 - the base of stacked_base stands
            qo = None
        if qo:
            nxt = {**nxt, "base": qo["base"], "stacked_on": qo["stacked_on"]}
            if qo.get("queue_order"):
                extra["queue_prev"] = qo["stacked_on"]
        red = set(state.get("ci_red", [])) & {nxt.get("stacked_on")}
        if red:
            st = jaro_step.start(
                root, cfg, n, nxt.get("base") or "main", inherit_red=red.pop(), **extra
            )
        else:
            st = jaro_step.start(root, cfg, n, nxt.get("base") or "main", **extra)
        if st.get("status") == "blocked":
            state.setdefault("blocked", {})[str(n)] = _now()
            _event(state, n, "blocked", f"#{n} bloqueado ({st.get('kind', '?')})",
                   block_kind=st.get("kind", ""))  # fmt: skip
        elif st.get("error") == "slots_full":
            _save(queue_path(root), state)
            return _end(root, cfg, state, "slots_full")
        elif not st.get("ok"):
            queue_state.block(
                root, n, "error", str(st.get("error") or "start failed"),
                message=f"Error al arrancar #{n}",
            )  # fmt: skip
            state.setdefault("blocked", {})[str(n)] = _now()
            _event(
                state, n, "error", f"#{n} error al arrancar: {st.get('error')}"[:200]
            )
        else:
            state["current"] = {
                "issue": n,
                "phase": "building",
                "base": st.get("base") or nxt.get("base") or "main",
                "started_at": st.get("started_at") or _now(),
            }
            stacked = (
                " (apilado)"
                if nxt["status"] == "stacked" or nxt.get("stacked_on")
                else ""
            )
            _event(state, n, "start", f"#{n} arrancado{stacked}")
        _save(queue_path(root), state)


# --------------------------------------------------------------------------- the daemon (1.1, A3)
DAEMON_PID = "daemon.pid"
DAEMON_LOG = "daemon.log"
DAEMON_STOP = "daemon.stop"
DAEMON_BEAT = "daemon.heartbeat"  # 1.3 (W2): {pid, time, env}, every DAEMON_BEAT_S
DAEMON_BEAT_S = 30.0
DAEMON_BEAT_STALE_S = 120.0
DAEMON_MAX_ERRORS = (
    5  # consecutive failures of a drive call (e.g. GitHub down) before giving up
)
DAEMON_ERROR_WAIT_S = 60.0  # times the number of consecutive failures


def _daemon_alive(root: Path) -> int:
    import jaro_step

    f = runs_dir(root) / DAEMON_PID
    pid = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    return int(pid) if pid and jaro_step._alive(pid) else 0


def env_tag() -> str:
    """Where this process runs: windows, wsl, linux or darwin (1.3: a WSL repo seen from Windows
    has a pid that Windows cannot see, and the other way round)."""
    if os.name == "nt":
        return "windows"
    if os.environ.get("WSL_DISTRO_NAME"):
        return "wsl"
    return sys.platform if sys.platform == "darwin" else "linux"


def _beat(root: Path) -> None:
    _save(runs_dir(root) / DAEMON_BEAT,
          {"pid": os.getpid(), "time": time.time(), "at": _now(), "env": env_tag()})  # fmt: skip


def _heartbeat(root: Path) -> dict:
    """The last heartbeat with its age in seconds ({} if none)."""
    hb = _load(runs_dir(root) / DAEMON_BEAT)
    if hb.get("time"):
        hb["age_s"] = round(time.time() - float(hb["time"]))
    return hb


def _beat_forever(root: Path) -> None:
    last_power = 0.0
    while True:
        try:
            _beat(root)
        except OSError:
            pass
        try:  # 1.6 (V2, V3): progress pulses and the no-activity warning
            import pulse

            pulse.tick(root)
        except Exception:  # noqa: BLE001, S110 - a pulse never stops the queue
            pass
        if time.time() - last_power >= POWER_CHECK_S:  # 1.4 (V2): battery warnings
            last_power = time.time()
            try:
                import power

                cur = (_load(queue_path(root)).get("current") or {}).get("issue")
                power.check(root, f"#{cur} en curso" if cur else "")
            except Exception:  # noqa: BLE001, S110 - a reading never stops the queue
                pass
        time.sleep(DAEMON_BEAT_S)


POWER_CHECK_S = 120.0


def _previous_death(root: Path) -> dict:
    """1.4 (V1): a heartbeat left by a daemon of this environment that is no longer alive. A clean
    stop removes the heartbeat, so one left behind means the daemon died without one: power cut,
    sleep, WSL shut down (17/12: the laptop ran out of battery in the middle of a queue)."""
    import jaro_step

    hb = _heartbeat(root)
    if not hb or hb.get("env") != env_tag() or int(hb.get("pid") or 0) == os.getpid():
        return {}
    if jaro_step._alive(str(hb.get("pid") or "")):
        return {}
    return hb


def _revived(root: Path, hb: dict, outcome: str) -> None:
    """Phone, log and metrics for a daemon that came back after dying without a clean stop."""
    from notify import notify_event

    state = _load(queue_path(root)) or {}
    cur = state.get("current") or {}
    n = cur.get("issue")
    down_min = round(float(hb.get("age_s") or 0) / 60)
    since = str(hb.get("at") or "")[11:16] or "?"
    plan = ""
    if n:
        try:
            import queue_state

            base = cur.get("base") or "main"
            subjects = run(["git", "log", "--format=%s", f"origin/{base}..HEAD"],
                           cwd=root, check=False).splitlines()  # fmt: skip
            done = queue_state.done_from_subjects(subjects, n)["done_steps"]
            plan = f" en P{(max(done) if done else 0) + 1}"
        except Exception:  # noqa: BLE001 - the plan step is a nicety
            plan = ""
    if n and outcome == "resumed":
        how = "Reanudo el step"
        what = f"#{n} a medias{plan}"
    elif n:
        how = "Sigo la cola"
        what = f"#{n} en curso ({cur.get('phase') or '?'})"
    else:
        how, what = "Sigo con la cola", "ningún step a medias"
    text = f"Cola caída desde las {since} (último latido), parada {down_min} min. {what}. {how}."
    _event(state, n or 0, "revived", text)
    _save(queue_path(root), state)
    if n:
        _step_pause(
            root, n, {"kind": "daemon-down", "from": hb.get("at"), "to": _now()}
        )
    print(json.dumps({"time": _now(), "state": "revived", "since": hb.get("at"),
                      "down_min": down_min, "issue": n}), flush=True)  # fmt: skip
    notify_event(root, "revived", n, text)


def _elsewhere(root: Path) -> dict:
    """A fresh heartbeat from a daemon of the other environment (its pid is invisible here)."""
    hb = _heartbeat(root)
    if hb and hb.get("env") != env_tag() and hb.get("age_s", 1e9) < DAEMON_BEAT_STALE_S:
        return hb
    return {}


def daemon_start(root: Path) -> dict:
    """Run the queue loop as its own process: the queue goes on whatever the session does
    (1.1, A3). In 1.0.x the loop lived in the session's turns, and a message to Ángel, his answer
    or a crash ended the turn and stopped the queue (pilot 2; commonroad-planner #17 → #18)."""
    if not _load(queue_path(root)):
        return {"ok": False, "error": "no queue run: call `jaro_queue.py begin` first"}
    pid = _daemon_alive(root)
    if pid:
        return {
            "ok": False,
            "error": f"the queue is already running (pid {pid})",
            "pid": pid,
        }
    other = _elsewhere(root)
    if other:
        return {
            "ok": False,
            "error": f"the queue is running in {other.get('env')} (pid {other.get('pid')}, "
            f"heartbeat {other.get('age_s')} s ago): start or stop it from there",
        }
    (runs_dir(root) / DAEMON_STOP).unlink(missing_ok=True)
    pid = _spawn_daemon(root)
    return {"ok": True, "pid": pid, "log": str(runs_dir(root) / DAEMON_LOG)}


def _spawn_daemon(root: Path) -> int:
    from jaro_lib import py_env, spawn_detached

    log = open(runs_dir(root) / DAEMON_LOG, "ab")  # noqa: SIM115 - handed to the child
    proc = spawn_detached(
        [sys.executable, str(Path(__file__).resolve()), "daemon", "run"],
        cwd=root, stdout=log, stderr=log, env=py_env(),
    )  # fmt: skip
    (runs_dir(root) / DAEMON_PID).write_text(str(proc.pid), encoding="utf-8")
    return proc.pid


def _wsl_keepalive(cfg: dict) -> int:
    """1.2 (F1): inside WSL, keep the distro running while this daemon lives. WSL can stop a
    distro when no Windows process is attached to it (`instanceIdleTimeout`), and with it the daemon
    and the builder. A Windows-side `wsl.exe` (started through interop) running a loop that ends
    with this process keeps it attached. In Ángel's WSL the daemon survived without it (15/12);
    this is a guard against that behaviour changing. `wsl_keepalive: false` turns it off."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    if (
        not distro
        or cfg.get("wsl_keepalive", True) is False
        or os.name == "nt"
        or "PYTEST_CURRENT_TEST" in os.environ
    ):
        return 0
    loop = f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 60; done"
    try:
        proc = subprocess.Popen(
            ["wsl.exe", "-d", distro, "--exec", "sh", "-c", loop],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )  # fmt: skip
    except OSError:
        return 0  # no interop: nothing to do
    return proc.pid


def _recover_interrupted(root: Path, cfg: dict, quiet: bool = False) -> str:
    """1.2 (F2): a new daemon that finds the current step's builder dead without a result.json was
    not there when it died: the computer went down, WSL stopped or the old daemon crashed (Windows
    `tasklist` decoding, 1.1.1). In 1.1 that ended as an `error` block until Ángel stepped in. Now
    the step resumes like after the usage limit: `--resume` with uncommitted work, a new session
    on a clean tree."""
    import jaro_step
    from notify import notify_event

    state = _load(queue_path(root))
    cur = (state or {}).get("current") or {}
    if cur.get("phase") != "building":
        return ""
    n = cur["issue"]
    d = jaro_step.run_dir(root, n)
    pid = (
        (d / "builder.pid").read_text().strip() if (d / "builder.pid").exists() else ""
    )
    if (d / "result.json").exists() or jaro_step._alive(pid):
        return ""
    if _abandon_if_gone(root, state, cur, force=True):
        _save(queue_path(root), state)
        return "gone"
    dirty = [
        ln
        for ln in run(
            ["git", "status", "--porcelain"], cwd=root, check=False
        ).splitlines()
        if ln[3:] and not ln[3:].startswith(".jaro/runs")
    ]
    if dirty:
        r = jaro_step.resume(root, cfg, n, INTERRUPTED_RESUME_MSG)
    else:
        r = jaro_step.fresh_session(root, cfg, n, INTERRUPTED_NOTE.format(n=n))
    if not r.get("ok"):
        return ""  # the normal path reports it (builder ended without result.json)
    _event(state, n, "resume", f"#{n} retomado tras una interrupción")
    _save(queue_path(root), state)
    if (
        not quiet
    ):  # 1.4 (V1): after a death the "revived" warning says it, with the times
        notify_event(root, "queue", n, f"Sigo con #{n} tras una interrupción.")
    return "resumed"


def _code_version(root: Path) -> tuple:
    """The version of the Jaro copy on disk (.jaro/plugin-version)."""
    try:
        from self_update import local_version, version_tuple

        return version_tuple(local_version(root) or "0")
    except Exception:  # noqa: BLE001 - unknown means "do not restart"
        return ()


def _signals() -> None:
    """1.3 (W2): out of the terminal's reach (POSIX: SIGHUP ignored, as a daemon does), and a
    termination that can be caught becomes an exception that daemon_run reports."""
    import signal

    def _term(signum, _frame):
        raise SystemExit(f"signal {signum}")

    for name, handler in (
        ("SIGHUP", signal.SIG_IGN),
        ("SIGTERM", _term),
        ("SIGBREAK", _term),
    ):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (OSError, ValueError):
                pass


def _died(root: Path, exc: BaseException) -> None:
    """1.3 (X1, W2): a daemon never dies in silence. In 1.2 it died on Windows writing «→» to
    its log, the pid file went away and nobody knew why or when."""
    import traceback

    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        print(
            json.dumps({"time": _now(), "state": "died", "error": text[-3000:]}),
            flush=True,
        )
    except Exception:  # noqa: BLE001, S110 - the notification below still says it
        pass
    try:
        from notify import notify_event

        notify_event(root, "blocker", None,
                     f"La cola de {root.name} se ha caído: {type(exc).__name__}: {exc}"[:300])  # fmt: skip
    except Exception:  # noqa: BLE001, S110
        pass


def _log_line(res: dict) -> None:
    keys = ("state", "issue", "phase", "reason", "events")
    try:
        print(json.dumps({"time": _now(), **{k: res.get(k) for k in keys}}, ensure_ascii=False),
              flush=True)  # fmt: skip
    except (OSError, ValueError):  # the log must never stop the queue (1.3, X1)
        pass


WATCH_AFTER_END_S = 4 * 3600.0


def _watch_after_end(root: Path) -> None:
    """1.6 (T6): an unfinished CI of this run is still followed after the last step (up to 4 h), so
    its end reaches the phone without anyone asking."""
    start = _time()
    while _time() - start < WATCH_AFTER_END_S and not _stop_requested(root):
        st = _load(queue_path(root))
        if not (st or {}).get("ci_watch"):
            return
        try:
            watch_ci(root, st, force=True)
        except Exception:  # noqa: BLE001, S110 - offline: look again
            pass
        _save(queue_path(root), st)
        if st.get("ci_watch"):
            _nap(root, CI_WATCH_S)


def _wait_online(root: Path) -> None:
    """1.6 (R-c): the daemon waits for the network without counting errors (in 1.5 five failed
    calls, ~10 minutes, stopped it), its heartbeat going on; the outbox goes out when it is back."""
    from jaro_lib import online
    from notify import flush_outbox, notify_event

    since = _time()
    st = _load(queue_path(root))
    if st:
        st["offline_since"] = since
        _save(queue_path(root), st)
    while not online() and not _stop_requested(root):
        _nap(root, OFFLINE_POLL_S)
    st = _load(queue_path(root))
    if st:
        st.pop("offline_since", None)
        _save(queue_path(root), st)
    if _time() - since >= OFFLINE_POLL_S:
        notify_event(root, "queue", None, f"Cola de vuelta: {_outage(since)}.")
    flush_outbox(root)


def daemon_run(root: Path, cfg: dict) -> dict:
    """The loop of the detached process: drive until the run ends or a stop is requested."""
    try:
        return _daemon_loop(root, cfg)
    except BaseException as exc:
        _died(root, exc)
        raise


def _daemon_loop(root: Path, cfg: dict) -> dict:
    import threading

    (runs_dir(root) / DAEMON_PID).write_text(str(os.getpid()), encoding="utf-8")
    _signals()
    died = _previous_death(root)  # before the first beat overwrites the old one
    _beat(root)
    threading.Thread(target=_beat_forever, args=(root,), daemon=True).start()
    res: dict = {}
    errors = 0
    loaded = _code_version(root)
    restart = False
    _wsl_keepalive(cfg)
    outcome = _recover_interrupted(root, cfg, quiet=bool(died))
    if died:
        try:
            _revived(root, died, outcome)
        except Exception:  # noqa: BLE001, S110 - the warning never stops the queue
            pass
    try:
        while True:
            # 1.2 (G8): the copy of Jaro can be updated during the run (the first step's branch
            # syncs it). In S3 G2 the 1.1.1 merge reached commonroad-planner that way while the
            # daemon kept running 1.1.0 from memory: no chain report, no stale warning. A newer copy
            # on disk → start again from queue.json with the new code.
            now = _code_version(root)
            if loaded and now and now > loaded:
                print(
                    json.dumps({"time": _now(), "restart": ".".join(map(str, now))}),
                    flush=True,
                )
                restart = True
                break
            st = _load(queue_path(root))
            if st and any(e.get("metrics") is False for e in st.get("log", [])):
                _retry_metrics(root, st)
                _save(queue_path(root), st)
            try:
                res = drive(root, load_config(root), 540)
                errors = 0
            except Exception as exc:  # noqa: BLE001 - a network glitch must not kill the queue
                import traceback

                from jaro_lib import online

                print(traceback.format_exc(), flush=True)
                if not online():  # 1.6 (R-c): no network is a wait, never an error
                    _wait_online(root)
                    continue
                errors += 1
                if errors >= DAEMON_MAX_ERRORS:
                    from notify import notify_event

                    notify_event(
                        root, "blocker", None,
                        f"La cola se ha parado tras {errors} errores seguidos: {exc}"[:300],
                    )  # fmt: skip
                    res = {"ok": False, "state": "error", "error": str(exc)[:300]}
                    break
                _nap(root, DAEMON_ERROR_WAIT_S * errors)
                continue
            _log_line(res)
            if res.get("state") == "ended":
                _watch_after_end(
                    root
                )  # 1.6 (T6): still the queue's process, pid and heartbeat
                break
            if not res.get("ok", True):
                break
            if _stop_requested(root):
                res = {"ok": True, "state": "stopped"}
                break
    finally:
        if not restart:
            (runs_dir(root) / DAEMON_STOP).unlink(missing_ok=True)
            (runs_dir(root) / DAEMON_PID).unlink(missing_ok=True)
            (runs_dir(root) / DAEMON_BEAT).unlink(missing_ok=True)
    if not restart and res.get("state") == "ended":
        _remove_worktree_later(root)
    if restart:  # a planned restart is no death: the new daemon must not report one
        (runs_dir(root) / DAEMON_BEAT).unlink(missing_ok=True)
        return {"ok": True, "state": "restarted", "pid": _spawn_daemon(root)}
    if res.get("state") == "ended":
        _chain_next(root)
    return res


def daemon_status(root: Path) -> dict:
    state = _load(queue_path(root))
    cur = state.get("current") or {}
    pid = _daemon_alive(root)
    hb = _heartbeat(root)
    other = _elsewhere(root)
    if pid:
        verdict = "running"
    elif other:
        verdict = f"running in {other.get('env')} (pid {other.get('pid')})"
    elif hb:
        verdict = (
            f"dead since about {hb.get('at')} (no heartbeat for {hb.get('age_s')} s)"
        )
    else:
        verdict = "not running"
    return {
        "ok": True,
        "running": bool(pid or other),
        "verdict": verdict,
        "pid": pid or other.get("pid") or None,
        "ended": state.get("ended"),
        "current": {k: cur.get(k) for k in ("issue", "phase", "resume_at")}
        if cur
        else None,
        "waiting_answer": state.get("waiting_answer") or [],
        "last_death": next(
            (
                e["text"]
                for e in reversed(state.get("log", []))
                if e["kind"] == "revived"
            ),
            None,
        ),
        "last_events": [e["text"] for e in state.get("log", [])[-5:]],
        **_now_fields(root, state),
    }


def _now_fields(root: Path, state: dict) -> dict:
    """1.6 (V4): what the running step does now and when it last did anything, and whether its
    issue is still open, so that "¿cómo va?" never answers "building" for a step with nothing to do."""
    try:
        import pulse
        import queue_state

        info = pulse.now(root, state)
        if not info:
            return {}
        out = {"now": info["line"], "last_activity_s": info.get("last_age_s")}
        s = pulse.settings(load_config(root))
        age = info.get("last_age_s")
        if (
            info["phase"] == "building"
            and not info["wait"]
            and age
            and age >= s["stall_s"]
        ):
            out["alert"] = f"sin actividad desde hace {age // 60} min"
        gone = queue_state.step_gone(info["issue"])
        if gone:
            out["alert"] = (
                f"#{info['issue']} está cerrado ({gone['why']}): la cola lo dejará"
            )
        from jaro_lib import online

        if not online():
            out["alert"] = "sin conexión: la cola espera a que vuelva"
        return out
    except Exception:  # noqa: BLE001 - the status itself still answers
        return {}


def daemon_stop(root: Path) -> dict:
    """Ask the daemon to stop at its next check (≤ 5 s while waiting; after the current call
    otherwise). The builder is not killed (`jaro_step.py stop` does that) and the run can be
    started again with `daemon start`: nothing is lost."""
    if not _daemon_alive(root):
        return {"ok": True, "stopped": False, "reason": "not running"}
    (runs_dir(root) / DAEMON_STOP).write_text(_now(), encoding="utf-8")
    return {"ok": True, "stopping": True}


def _chain_next(root: Path) -> dict:
    """1.1 (B): `jaro a b`: when this project's queue ends, start the next one's held run."""
    try:
        import projects
    except ImportError:
        return {}
    return projects.chain_advance(root)


# 1.6 (D5): what wakes the `jaro` session up, so that a question waits for Ángel where he already is
# (the terminal or the phone through Remote Control) instead of in an issue comment.
ASK_KINDS = ("decision", "gate", "zone")
WAIT_EVENT_POLL_S = 30.0


def next_event(root: Path, since: int) -> dict:
    """The first event after log entry `since` that needs Ángel ({} if none yet)."""
    state = _load(queue_path(root))
    log = state.get("log", [])
    for i, e in enumerate(log[since:], start=since):
        if e.get("kind") == "blocked" and e.get("block_kind") in ASK_KINDS:
            return {"event": "block", "kind": e["block_kind"], "issue": e["issue"],
                    "text": e["text"], "next": i + 1}  # fmt: skip
        if (
            e.get("kind") == "pr"
            and str(e.get("gate") or "").lower() == "needs decision"
        ):
            return {"event": "pr-decision", "issue": e["issue"], "pr": e.get("pr"),
                    "text": e["text"], "next": i + 1}  # fmt: skip
        if e.get("kind") == "ci-end" and e.get("ci") != "green":
            return {"event": "ci", "issue": e["issue"], "pr": e.get("pr"), "text": e["text"],
                    "next": i + 1}  # fmt: skip
    if state.get("ended"):
        return {"event": "ended", "next": len(log), **state["ended"]}
    if not _daemon_alive(root) and not _elsewhere(root):
        return {"event": "dead", "next": len(log),
                "text": "the queue process is not running (it ended without a clean stop)"}  # fmt: skip
    return {}


def wait_event(root: Path, since: int | None = None, max_s: float = 6 * 3600) -> dict:
    """Block, at 0 tokens, until an event needs Ángel, then print it and end; `next` is what to
    pass as `--since` on the next call. After max_s: {"event": "timeout"} (call it again)."""
    if since is None:
        since = len(_load(queue_path(root)).get("log", []))
    end = _time() + max_s
    while True:
        ev = next_event(root, since)
        if ev:
            return {"ok": True, **ev}
        if _time() >= end:
            return {"ok": True, "event": "timeout", "next": since}
        _sleep(WAIT_EVENT_POLL_S)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("begin")
    b.add_argument("--cloud", action="store_true")
    b.add_argument("--only", default="")
    b.add_argument("--budget", default="", help="cost units, e.g. 6M (1.5, B5)")
    p = sub.add_parser("preflighted")
    p.add_argument("--issue", type=int, required=True)
    d = sub.add_parser("drive")
    d.add_argument("--max", type=float, default=540)
    sub.add_parser("show")
    sub.add_parser("session")
    dm = sub.add_parser("daemon")
    dm.add_argument("action", choices=["start", "run", "status", "stop"])
    we = sub.add_parser("wait-event")
    we.add_argument("--since", type=int, default=None)
    we.add_argument("--max", type=float, default=6 * 3600)
    a = ap.parse_args(argv)
    root = repo_root()
    cfg = load_config(root)
    if a.cmd == "begin":
        import re

        from estimate import parse_units

        res = begin(
            root,
            a.cloud,
            [int(x) for x in re.findall(r"\d+", a.only)],
            parse_units(a.budget) if a.budget else 0,
        )
    elif a.cmd == "preflighted":
        import gh_rest as gh

        res = mark_preflighted(root, a.issue, gh.issue_view(a.issue).get("body", ""))
    elif a.cmd == "session":
        res = session_info(root)
    elif a.cmd == "wait-event":
        res = wait_event(root, a.since, a.max)
    elif a.cmd == "drive":
        res = drive(root, cfg, min(a.max, 570))
    elif a.cmd == "daemon":
        res = {
            "start": lambda: daemon_start(root),
            "run": lambda: daemon_run(root, cfg),
            "status": lambda: daemon_status(root),
            "stop": lambda: daemon_stop(root),
        }[a.action]()
    else:
        res = _load(queue_path(root)) or {"ok": False, "error": "no queue run"}
    emit(res)
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
