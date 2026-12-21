"""PreToolUse guard for Jaro.

Reads the hook event JSON on stdin and prints a PreToolUse decision.
It only acts inside projects that have .jaro/config.yml or .olympus/config.yml;
elsewhere it prints {} and Claude Code's normal permission flow applies.

Never allowed (any session in a Jaro project):
  * git push to main/master, force-push, push --tags/--mirror/--delete
  * destroying the working tree: git reset --hard, git clean -f, git checkout/restore of the
    whole tree, git stash drop/clear, git worktree remove --force, git branch -D
    (file-level forms such as `git checkout -- a.py` stay allowed)
  * the same commands behind git global options (-C, -c, --git-dir...) or nested in
    bash/sh -c "...", eval, env, $(...)
  * gh pr merge, branch-protection or repo-settings changes, repo deletion
  * reading or writing .env files / obvious secrets
  * editing AGENTS.md, TEAM.md, .github/, scripts/claim.sh
  * writes outside the repository (except Claude Code's own ~/.claude files)
While a step is running (.jaro/runs/current.json exists):
  * writes into the prohibited Touches zone
  * Edit/Write on the harness itself (HARNESS_DURING_RUN: scripts, config, run state, the checks
    evidence, the builder's settings, .claude/); the scripts write them from Python, outside the hook
  * downloads (curl/wget/Invoke-WebRequest...) not pre-approved in the plan
  * installing packages outside the approved stack / plan pre-approvals
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

from jaro_lib import current_run, is_jaro_project, load_config, repo_root
from touches import ALWAYS_PROHIBITED, classify, matches, norm

PROTECTED_BRANCHES = ("main", "master")
# Written only by the Jaro scripts during a step: a session editing them could fake the checks
# evidence (--require-green trusts checks.jsonl), widen its own gates or change its permissions.
HARNESS_DURING_RUN = (
    ".jaro/bin/",
    ".jaro/prompts/",
    ".jaro/templates/",
    ".jaro/method/",
    ".jaro/plugin-conventions/",
    ".jaro/config.yml",
    ".jaro/rules.hash",
    ".jaro/state/",
    ".jaro/runs/current.json",
    ".jaro/runs/control.json",
    ".jaro/runs/*/checks.jsonl",
    ".jaro/runs/*/builder-settings.json",
    ".jaro/runs/*/builder.pid",
    ".olympus/",
    ".claude/",
)
GATE = "Block the step: queue_state.py block --kind {kind} (see your rules)."


def decide(event: dict, root: Path | None = None) -> dict:
    root = root or Path(event.get("cwd") or ".").resolve()
    root = repo_root(root) if not (root / ".git").exists() else root
    if not is_jaro_project(root):
        return {}
    cfg = load_config(root)
    run_state = current_run(root)
    tool = event.get("tool_name", "")
    tin = event.get("tool_input") or {}

    if tool == "Bash":
        reason = check_bash(tin.get("command", ""), cfg, run_state) or check_foreground(
            tin, root, cfg, run_state
        )
    elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        reason = check_write(
            tin.get("file_path") or tin.get("notebook_path") or "", root, cfg, run_state
        )
    elif tool == "Read":
        reason = check_read(tin.get("file_path", ""))
    elif tool == "Grep":
        reason = check_read(tin.get("path", "") or "")
    else:
        reason = None
    if reason:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"[Jaro] {reason}",
            }
        }
    return {}


# --------------------------------------------------------------------------- #
# 1.6 (T4): nothing long in the foreground while a step runs. A wait longer than the 5-minute prompt
# cache makes the next turn write the whole context again, and a command past the Bash time limit is
# cut and tried again with the same result (62 % of a pilot step's builder cost was such waits).
WRAPPED = ("long_run.py", "checks.py", "review_bundle.py", "step_commit.py", "bg.py")
PYTEST_RE = re.compile(r"(?:^|[\s/\\])(?:py\.test|pytest)(?:\s|$)|-m\s+pytest\b")


def _whole_suite(command: str, cfg: dict) -> bool:
    """A pytest call that selects no test file, test id or marker: the project's whole suite."""
    if not PYTEST_RE.search(command):
        return False
    test_cmd = " ".join(str((cfg.get("commands") or {}).get("test") or "").split())
    if test_cmd and " ".join(command.split()) == test_cmd:
        return True
    after = re.split(r"pytest", command, maxsplit=1)[-1]
    words = [w for w in shlex.split(after, posix=True) if w] if after.strip() else []
    selecting = [
        w for w in words
        if not w.startswith("-") and (w.endswith(".py") or "::" in w or "/" in w or "\\" in w)
    ]  # fmt: skip
    return not selecting and "-m" not in words and "-k" not in words


def check_foreground(
    tin: dict, root: Path, cfg: dict, run_state: dict | None
) -> str | None:
    if not run_state or tin.get("run_in_background"):
        return None
    command = tin.get("command") or ""
    if any(w in command for w in WRAPPED):
        return None
    n = run_state.get("issue") or "<N>"
    limit_min = float((cfg.get("checks") or {}).get("background_min", 3.5))
    how = (
        f"run it detached: `PY .jaro/bin/long_run.py start --issue {n} --name <name> "
        f"--expected-min <minutes> -- <command>`, then `PY .jaro/bin/long_run.py wait --issue {n} "
        "--name <name>` (it returns every ≤ 4 min); the project's checks go through "
        "`PY .jaro/bin/checks.py` (targeted) or `--full`."
    )
    try:
        from activity import known

        seen = known(root, command)
    except Exception:  # noqa: BLE001 - no record: judged by its form only
        seen = {}
    if seen.get("timed_out"):
        return (
            "This exact command hit the Bash time limit before: a time-out is not a code failure "
            "and it would only be cut again. " + how
        )
    if float(seen.get("s") or 0) > 60 * limit_min:
        return f"This exact command took {seen['s'] / 60:.0f} min before, past the prompt cache: {how}"
    try:
        from checks import slow_registered

        slow = slow_registered(root)
    except Exception:  # noqa: BLE001
        slow = False
    if slow and _whole_suite(command, cfg):
        return (
            "The whole test suite in the foreground runs the `slow` tests too. "
            "Use `PY .jaro/bin/checks.py` (targeted) or `PY .jaro/bin/checks.py --full` (it leaves "
            "the slow tests to the CI when the CI runs them, reuses a green run of the same tree "
            "and goes to the background when long); a specific test file or id is fine here."
        )
    return None


SEPARATORS = {";", "&", "&&", "|", "||", "\n", "|&", ";;"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
WRAPPERS = {"env", "command", "exec", "nohup", "time", "sudo", "nice", "xargs"}


def _segments(command: str) -> list[list[str]]:
    """Split a shell line into simple commands (on ; & && || | and newlines), quote-aware."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:  # unbalanced quotes: fall back to a plain split
        tokens = []
        for part in re.split(r"\|\||&&|;|\||\n", command):
            try:
                tokens += shlex.split(part, posix=True) + [";"]
            except ValueError:
                tokens += part.split() + [";"]
    out, cur = [], []
    for tok in tokens + [";"]:
        if tok in SEPARATORS:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(tok)
    cleaned = []
    for toks in out:
        # drop leading env assignments (FOO=bar cmd ...)
        while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
            toks = toks[1:]
        if toks:
            cleaned.append(toks)
    return cleaned


def _unwrap(toks: list[str]) -> list[str]:
    """Drop wrappers (env, nohup, sudo...) and their options to reach the real command."""
    while toks and Path(toks[0]).name.lower() in WRAPPERS:
        toks = toks[1:]
        while toks and (
            toks[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0])
        ):
            takes_value = toks[0] in ("-u", "--unset", "-n", "-C", "--chdir")
            toks = toks[2:] if takes_value else toks[1:]
    return toks


def _nested(toks: list[str]) -> list[str]:
    """Command strings run by this command: bash -c "...", eval "..."."""
    exe = Path(toks[0]).name.lower()
    if exe in SHELLS:
        for i, a in enumerate(toks[1:], 1):
            if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
                return toks[i + 1 : i + 2]
        return []
    if exe == "eval":
        return [" ".join(toks[1:])]
    return []


HUMAN_ONLY = frozenset({"merge_chain.py", "redo.py"})


def check_bash(
    command: str, cfg: dict, run_state: dict | None, _depth: int = 0
) -> str | None:
    if re.search(
        r"(^|[\s/\"'])\.env(\.[\w.-]+)?(\s|$|[\"'])",
        re.sub(r"\.env\.example\b", "", command),
    ):
        return "Access to .env files is not allowed (spec §11)."
    if _depth < 4:
        for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", command):
            r = check_bash(inner[0] or inner[1], cfg, run_state, _depth + 1)
            if r:
                return r
    for toks in _segments(command):
        toks = _unwrap(toks)
        if not toks:
            continue
        if _depth < 4:
            for inner in _nested(toks):
                r = check_bash(inner, cfg, run_state, _depth + 1)
                if r:
                    return r
        exe = Path(toks[0]).name.lower()
        args = toks[1:]
        names = [Path(t).name.lower() for t in toks]
        human = HUMAN_ONLY.intersection(names[:3])
        launcher = "projects.py" in names[:3] and any(
            names[i : i + 2] in (["launch", "merge"], ["launch", "redo"])
            for i in range(len(names))
        )
        if (
            human
            or launcher
            or (exe == "jaro" and args[:1] and args[0] in ("merge", "redo"))
        ):
            # 1.5 (B2, B7): merging a chain and redoing a step are Ángel's commands
            return "Only Ángel runs `jaro merge` and `jaro redo` (P6)."
        if exe in ("git", "git.exe") and args:
            r = _check_git(_strip_git_globals(args))
            if r:
                return r
        if exe in ("gh", "gh.exe") and args:
            r = _check_gh(args)
            if r:
                return r
        if exe in ("rm", "rmdir", "del", "remove-item") and _dangerous_rm(args):
            return "Deleting outside the repository or with absolute/parent paths is not allowed."
        if run_state is not None:
            if exe in (
                "curl",
                "wget",
                "invoke-webrequest",
                "iwr",
                "invoke-restmethod",
                "irm",
            ):
                urls = [a for a in args if re.match(r"https?://", a)]
                allowed = run_state.get("pre_approved_downloads", []) or []
                if not urls or not all(
                    any(u.startswith(p) for p in allowed) for u in urls
                ):
                    return (
                        "GATE download: downloads not declared in the spec's 'Pre-approved' line "
                        "need Ángel's approval. " + GATE.format(kind="gate")
                    )
            r = _check_install(exe, args, cfg, run_state)
            if r:
                return r
    return None


GIT_GLOBALS_WITH_VALUE = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--exec-path",
    "--config-env",
    "--super-prefix",
}


def _strip_git_globals(args: list[str]) -> list[str]:
    """Remove git's global options (-C <path>, -c k=v, --git-dir=..., --no-pager...) before the subcommand."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_GLOBALS_WITH_VALUE else 1
    return args[i:]


WHOLE_TREE = {".", "./", "*", ":/", ":/.", ":(top)"}
DESTROY_MSG = (
    "Destroying uncommitted work ({what}) is never allowed. To undo your own change, restore "
    "the files one by one (`git checkout -- <file>` or `git restore <file>`)."
)


def _check_destructive(sub: str, rest: list[str]) -> str | None:
    flags = [a for a in rest if a.startswith("-")]
    paths = [a for a in rest if not a.startswith("-")]
    if sub == "reset" and "--hard" in flags:
        return DESTROY_MSG.format(what="git reset --hard")
    if sub == "clean" and any(
        f == "--force" or (not f.startswith("--") and "f" in f[1:]) for f in flags
    ):
        return DESTROY_MSG.format(what="git clean -f")
    if sub in ("checkout", "restore") and any(p in WHOLE_TREE for p in paths):
        staged_only = (
            sub == "restore"
            and any(f in ("--staged", "-S") for f in flags)
            and not any(f in ("--worktree", "-W") for f in flags)
        )
        if not staged_only:
            return DESTROY_MSG.format(what=f"git {sub} of the whole tree")
    if sub == "stash" and paths[:1] in (["drop"], ["clear"]):
        return DESTROY_MSG.format(what=f"git stash {paths[0]}")
    if (
        sub == "worktree"
        and paths[:1] == ["remove"]
        and any(f in ("--force", "-f") for f in flags)
    ):
        return DESTROY_MSG.format(what="git worktree remove --force")
    if sub == "branch" and (
        "-D" in flags
        or ("--delete" in flags and "--force" in flags)
        or any(re.fullmatch(r"-[a-zA-Z]*D[a-zA-Z]*", f) for f in flags)
    ):
        return DESTROY_MSG.format(what="git branch -D")
    return None


def _check_git(args: list[str]) -> str | None:
    if not args:
        return None
    sub = args[0]
    r = _check_destructive(sub, args[1:])
    if r:
        return r
    if sub == "push":
        flags = [a for a in args[1:] if a.startswith("-")]
        if any(
            f
            in (
                "-f",
                "--force",
                "--force-with-lease",
                "--force-if-includes",
                "--mirror",
                "--tags",
                "--delete",
                "-d",
                "--all",
                "--no-verify",
            )
            or f.startswith("--force")
            for f in flags
        ):
            return (
                "Force-push, --no-verify, --tags, --mirror, --all and --delete pushes are not "
                "allowed (P6)."
            )
        refs = [a for a in args[1:] if not a.startswith("-")]
        for ref in refs[1:] if len(refs) > 1 else []:
            target = ref.split(":")[-1].lstrip("+")
            if target.replace(
                "refs/heads/", ""
            ) in PROTECTED_BRANCHES or ref.startswith("+"):
                return "Pushing to main/master is never allowed (P6)."
    if (
        sub == "branch"
        and any(a in ("-D", "--delete", "-d") for a in args)
        and any(a in PROTECTED_BRANCHES for a in args)
    ):
        return "Deleting main/master is not allowed."
    return None


def _check_gh(args: list[str]) -> str | None:
    joined = " ".join(args)
    if args[:2] == ["pr", "merge"]:
        return "Agents never merge PRs (P6). Ángel (or a C2 in team mode) merges."
    if args[:2] in (
        ["repo", "delete"],
        ["repo", "edit"],
        ["repo", "rename"],
        ["repo", "archive"],
    ):
        return "Changing repository settings is not allowed."
    if args and args[0] == "api":
        if re.search(
            r"branches/[^ ]+/protection|/rulesets|/collaborators|/hooks", joined
        ):
            return "Changing branch protection, rulesets, collaborators or webhooks is not allowed."
        if re.search(r"(-X|--method)[\s=]*(DELETE)", joined, re.IGNORECASE):
            return "DELETE calls to the GitHub API are not allowed."
        if re.search(r"git/refs/heads/(main|master)", joined) and re.search(
            r"(-X|--method)[\s=]*(PATCH|PUT|POST)", joined, re.IGNORECASE
        ):
            return "Updating main/master through the API is not allowed (P6)."
    return None


def _dangerous_rm(args: list[str]) -> bool:
    targets = [a for a in args if not a.startswith("-")]
    for t in targets:
        tt = t.replace("\\", "/")
        if (
            tt.startswith(("/", "~"))
            or re.match(r"^[A-Za-z]:/", tt)
            or ".." in Path(tt).parts
            or tt in ("*", ".", "./")
        ):
            return True
    return False


def _check_install(exe: str, args: list[str], cfg: dict, run_state: dict) -> str | None:
    pkgs: list[str] = []
    if exe in ("pip", "pip3") or (
        exe.startswith("python") and args[:2] == ["-m", "pip"]
    ):
        a = args[2:] if exe.startswith("python") else args
        if a and a[0] == "install":
            rest = a[1:]
            if any(
                x in ("-r", "--requirement", "-e", "--editable") for x in rest
            ) or rest == ["."]:
                return None  # installs what the project already declares
            pkgs = [x for x in rest if not x.startswith("-")]
    elif exe == "uv" and args[:2] == ["pip", "install"]:
        return _check_install("pip", args[1:], cfg, run_state)
    elif (
        exe in ("uv", "poetry")
        and args[:1] == ["add"]
        or (
            (
                exe in ("npm", "pnpm", "yarn")
                and args
                and args[0] in ("install", "i", "add")
                and len(args) > 1
            )
            or exe in ("conda", "mamba")
            and args
            and args[0] == "install"
        )
    ):
        pkgs = [x for x in args[1:] if not x.startswith("-")]
    if not pkgs:
        return None
    approved = {p.lower() for p in (cfg.get("approved_packages") or [])}
    approved |= {p.lower() for p in (run_state.get("pre_approved_packages") or [])}
    bad = [p for p in pkgs if re.split(r"[<>=!~\[@ ]", p)[0].lower() not in approved]
    if bad:
        return (
            f"GATE package: {', '.join(bad)} not in the approved stack (approved_packages) "
            "nor pre-approved in the spec. " + GATE.format(kind="gate")
        )
    return None


def check_write(
    file_path: str, root: Path, cfg: dict, run_state: dict | None
) -> str | None:
    if not file_path:
        return None
    p = Path(file_path)
    p = (root / p) if not p.is_absolute() else p
    try:
        rel = p.resolve().relative_to(root.resolve())
    except ValueError:
        if (Path.home() / ".claude").resolve() in p.resolve().parents:
            return None  # Claude Code's own scratch/plan files
        return f"Writing outside the repository is not allowed: {file_path}"
    rel_s = norm(str(rel))
    if run_state is not None and any(matches(rel_s, h) for h in HARNESS_DURING_RUN):
        return (
            f"{rel_s} belongs to the Jaro harness and only its scripts write it during a "
            "step. " + GATE.format(kind="zone")
        )
    if re.search(r"(^|/)\.env(\.|$)", rel_s) and not rel_s.endswith(".env.example"):
        return "Writing .env files is not allowed (spec §11)."
    if run_state is None:
        # Outside a run: in team mode the protected files stay protected; in solo mode
        # they are Ángel's own files and he may edit them interactively.
        if cfg.get("mode") == "team" and any(
            matches(rel_s, x) for x in ALWAYS_PROHIBITED
        ):
            return f"{rel_s} is protected (human only)."
        return None
    zone = classify(
        rel_s,
        run_state.get("touches", []),
        cfg,
        run_state.get("issue"),
        run_state.get("other_touches", []),
        run_state.get("allow_spec_fix", False),
    )
    if zone == "prohibited":
        return (
            f"TOUCHES prohibited zone: {rel_s} belongs to another in-progress step, a contract, "
            "a spec or a protected file. " + GATE.format(kind="zone")
        )
    return None


def check_read(file_path: str) -> str | None:
    name = Path(file_path).name
    if re.fullmatch(r"\.env(\..+)?", name) and name != ".env.example":
        return "Reading .env files is not allowed (spec §11)."
    return None


def main() -> None:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        print("{}")
        return
    try:  # 1.6 (V1): what the step is doing now, for the pulses and `jaro status`
        from activity import record_pre

        record_pre(event)
    except Exception:  # noqa: BLE001, S110 - the record never stops the guard
        pass
    try:
        print(json.dumps(decide(event)))
    except Exception as exc:  # noqa: BLE001 - never break the session because of the guard itself
        print(json.dumps({"systemMessage": f"[Jaro] gates.py error: {exc}"}))


if __name__ == "__main__":
    main()
