"""Install the `jaro` shortcut. Run once per environment (Windows and WSL each need it).

  python install_alias.py            bash (~/.bashrc) on Linux/WSL/macOS; PowerShell profile on Windows
  python install_alias.py --print    only print what would be written
  python install_alias.py --no-remote-control   leave ~/.claude/settings.json untouched
  python install_alias.py --check    JSON: where `jaro` is installed and whether it is this version's

It also turns on Remote Control for every interactive Claude Code session of this environment:
`remoteControlAtStartup: true` in the user settings (~/.claude/settings.json, or
$CLAUDE_CONFIG_DIR/settings.json), so the queue can be followed, answered and controlled from the
Claude app on the phone. `jaro` names its sessions "jaro-<repo>-..." in the app's session list.

`jaro [proyecto…] [texto]`:
  1. updates the installed plugin (marketplace `angel` + plugin `jaro`),
  2. runs ~/.jaro/bin/projects.py launch (copied there by this script), which opens Claude Code on
     Sonnet (the queue session only runs the preflight and starts the queue process) in the
     default mode with the queue skill's tools allowed (1.2: Ángel is present and answers with
     AskUserQuestion; the builder keeps don't-ask), with Claude Code's built-in git instructions
     off; 1.3: if the installed plugin is newer than ~/.jaro/bin, it first refreshes itself; runs
     /jaro:queue with the optional text: `jaro`, `jaro solo el 12`, `jaro cloud` in a repository;
     `jaro <proyecto>` from anywhere; `jaro <p1> <p2>` in a chain (`--parallel`: at once, 1.2); `jaro status` (1.1).
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
from pathlib import Path

# 1.3 (X1): UTF-8 output on every console and redirect (Windows writes cp1252 otherwise).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

START, END = "# >>> Jaro >>>", "# <<< Jaro <<<"

SCRIPTS = Path(__file__).resolve().parent


def jaro_home() -> Path:
    return Path(os.environ.get("JARO_HOME") or Path.home() / ".jaro")


def bash_block(py: str, bin_dir: Path) -> str:
    return f"""{START}
jaro() {{
  claude plugin marketplace update angel >/dev/null 2>&1
  claude plugin update jaro@angel >/dev/null 2>&1
  "{py}" "{bin_dir.as_posix()}/projects.py" launch "$@"
}}
{END}
"""


def powershell_block(py: str, bin_dir: Path) -> str:
    return f"""{START}
function jaro {{
  claude plugin marketplace update angel *> $null
  claude plugin update jaro@angel *> $null
  & "{py}" "{bin_dir}\\projects.py" launch @args
}}
{END}
"""


def copy_scripts(bin_dir: Path) -> Path:
    """1.1 (B): `jaro` works from any folder, so it runs the scripts from ~/.jaro/bin, not from a
    repository. Refreshed by every install and by /jaro:sync."""
    import shutil

    bin_dir.mkdir(parents=True, exist_ok=True)
    for f in SCRIPTS.glob("*.py"):
        shutil.copy2(f, bin_dir / f.name)
    return bin_dir


def targets() -> list[tuple[Path, str]]:
    bin_dir = jaro_home() / "bin"
    py = sys.executable
    if platform.system() == "Windows":
        docs = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Documents"
        block = powershell_block(py, bin_dir)
        return [
            (docs / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1", block),
            (docs / "PowerShell" / "Microsoft.PowerShell_profile.ps1", block),
        ]
    return [(Path.home() / ".bashrc", bash_block(py, bin_dir))]


def user_settings_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(base) / "settings.json"


def enable_remote_control(path: Path) -> str:
    """Set remoteControlAtStartup: true in the user settings, keeping everything else."""
    import json

    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            return f"{path}: not valid JSON, left untouched (set remoteControlAtStartup yourself)"
    if data.get("remoteControlAtStartup") is True:
        return f"{path}: Remote Control already on for all sessions"
    data["remoteControlAtStartup"] = True
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return f"{path}: Remote Control on for all sessions"


def install(path: Path, block: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if START in text:
        head, rest = text.split(START, 1)
        tail = rest.split(END, 1)[1] if END in rest else ""
        text = head + block.rstrip("\n") + tail
    else:
        text = text.rstrip("\n") + ("\n\n" if text else "") + block
    path.write_text(text, encoding="utf-8")
    return str(path)


def check() -> dict:
    """Where the `jaro` block is installed in this environment and whether it is this version's
    (1.0.5: the queue ran on Opus in commonroad-planner #14–#16 and nothing said whether `jaro`
    existed in the shell that launched it)."""
    out = []
    for path, block in targets():
        text = (
            path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        )
        if START in text:
            out.append({"file": str(path), "current": block.strip() in text})
    return {
        "installed": bool(out),
        "files": out,
        "current": bool(out) and all(f["current"] for f in out),
        "fix": ""
        if out and all(f["current"] for f in out)
        else "python .jaro/bin/install_alias.py, then open a new terminal",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true")
    ap.add_argument("--no-remote-control", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        import json

        print(json.dumps(check(), indent=2))
        return
    if not a.print and not a.no_remote_control:
        print(enable_remote_control(user_settings_path()))
    if not a.print:
        print(f"scripts copied to {copy_scripts(jaro_home() / 'bin')}")
    for path, block in targets():
        if a.print:
            print(f"--- {path}\n{block}")
        else:
            print(f"jaro installed in {install(path, block)}")
    if not a.print:
        print("Open a new terminal (bash: `exec bash`) to use it.")


if __name__ == "__main__":
    main()
