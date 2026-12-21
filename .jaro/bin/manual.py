"""The manual of the commands Ángel runs by hand (1.6, M1). 0 tokens.

  jaro help [command]          the commands in English, in the order they are used
  python scripts/manual.py --write   regenerate docs/MANUAL.md (English, then Spanish)

One source: COMMANDS. `docs/MANUAL.md` and `jaro help` are generated from it, and a test fails when
a `jaro` subcommand or a live-control phrase of the queue is missing here, or when the file is not
regenerated. A new or changed command is added here in the same change.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

GROUPS = [
    (
        "prepare",
        "Prepare a repository and its steps",
        "Preparar un repositorio y sus steps",
    ),
    ("launch", "Launch the queue", "Lanzar la cola"),
    ("running", "While the queue runs", "Mientras la cola corre"),
    ("waiting", "When something waits for you", "Cuando algo te espera"),
    (
        "merge",
        "After the queue: merge and learn",
        "Después de la cola: fusionar y aprender",
    ),
    ("care", "Maintenance and help", "Mantenimiento y ayuda"),
]

# cmd: what you type (terminal) or say (to the queue session, in the terminal or by Remote Control).
COMMANDS: list[dict] = [
    # prepare
    {"g": "prepare", "cmd": "/jaro:init",
     "en": ("Sets Jaro up in a new repository.", "Once per repository."),
     "es": ("Instala Jaro en un repositorio nuevo.", "Una vez por repositorio.")},
    {"g": "prepare", "cmd": "/jaro:sync",
     "en": ("Brings this repository's copy of Jaro to the installed version, in its own PR.",
            "After a new Jaro version (the queue also proposes it)."),
     "es": ("Pone la copia de Jaro del repositorio en la versión instalada, en su propio PR.",
            "Tras una versión nueva de Jaro (la cola también lo propone).")},
    {"g": "prepare", "cmd": "/jaro:design",
     "en": ("Design session: an idea becomes a complete step spec. Also «vamos a diseñar el step de …».",
            "Before a step exists."),
     "es": ("Sesión de diseño: una idea pasa a ser la spec completa de un step. También «vamos a diseñar el step de …».",
            "Antes de que exista el step.")},
    {"g": "prepare", "cmd": "/jaro:new-step",
     "en": ("Turns the approved spec into a GitHub issue in the queue. Also «crea el step».",
            "When you approve a design."),
     "es": ("Convierte la spec aprobada en un issue de GitHub en la cola. También «crea el step».",
            "Al aprobar un diseño.")},
    # launch
    {"g": "launch", "cmd": "jaro",
     "en": (("Preflight (your questions) and queue of this repository. Before, by itself: starts the "
            "hub, shows what waits for you, cleans up and shows the doctor's red lines."),
            "To start a queue, inside the repository."),
     "es": (("Preflight (tus preguntas) y cola de este repositorio. Antes, por sí solo: arranca el hub, "
            "te enseña lo que te espera, limpia y muestra lo que el doctor ve en rojo."),
            "Para arrancar una cola, dentro del repositorio.")},
    {"g": "launch", "cmd": "jaro <text>",
     "en": ("The same with an instruction: «solo el 12», «hasta las 18:00», «presupuesto 6M».",
            "To run only some steps, stop at a time or cap the cost."),
     "es": ("Lo mismo con una instrucción: «solo el 12», «hasta las 18:00», «presupuesto 6M».",
            "Para correr solo algunos steps, parar a una hora o limitar el coste.")},
    {"g": "launch", "cmd": "jaro <project>",
     "en": ("The queue of a registered project, from any folder.", "When you are not in its folder."),
     "es": ("La cola de un proyecto registrado, desde cualquier carpeta.", "Cuando no estás en su carpeta.")},
    {"g": "launch", "cmd": "jaro <p1> <p2>",
     "en": ("Every preflight first, then the queues one after the other (add --parallel to run them at once).",
            "Before leaving with work for several projects."),
     "es": ("Primero todos los preflights y después las colas una tras otra (con --parallel, a la vez).",
            "Antes de irte con trabajo para varios proyectos.")},
    {"g": "launch", "cmd": "jaro <p2> --after <p1>",
     "en": ("The preflight of p2 now; its queue starts by itself when p1's ends.",
            "When another queue is already running."),
     "es": ("El preflight de p2 ahora; su cola arranca sola cuando acaba la de p1.",
            "Cuando ya hay otra cola corriendo.")},
    # running
    {"g": "running", "cmd": "jaro status",
     "en": ("Every project at a glance: queue, running step and what it is doing now.",
            "To look without asking anyone."),
     "es": ("Todos los proyectos de un vistazo: cola, step en marcha y qué está haciendo ahora.",
            "Para mirar sin preguntar a nadie.")},
    {"g": "running", "cmd": "«¿cómo va?»",
     "en": ("Said to the queue session: what the step is doing, its last action and any alert.",
            "When a pulse is late or something looks odd."),
     "es": ("A la sesión de la cola: qué hace el step, su última acción y cualquier alerta.",
            "Si un pulso se retrasa o algo parece raro.")},
    {"g": "running", "cmd": "«acaba este y para»",
     "en": ("The running step finishes; no new step starts.", "When you need the computer soon."),
     "es": ("El step en curso termina; no arranca otro.", "Cuando vas a necesitar el ordenador pronto.")},
    {"g": "running", "cmd": "«para ya»",
     "en": ("The builder stops after the current plan step's commit; nothing is lost.",
            "When you need the computer now."),
     "es": ("El builder para tras el commit del plan step en curso; no se pierde nada.",
            "Cuando necesitas el ordenador ya.")},
    {"g": "running", "cmd": "«hasta las 18:00»",
     "en": ("No new step starts after that time («quita el límite» removes it).", "When you have a deadline."),
     "es": ("No arranca ningún step después de esa hora («quita el límite» lo quita).", "Cuando tienes una hora límite.")},
    {"g": "running", "cmd": "«para la cola»",
     "en": ("Stops the queue process, nothing lost; «sigue» starts it again.", "To pause the whole queue."),
     "es": ("Para el proceso de la cola sin perder nada; «sigue» lo vuelve a arrancar.", "Para pausar la cola entera.")},
    {"g": "running", "cmd": "«para en seco»",
     "en": ("Kills a builder that does not answer; the step is blocked with its work kept.",
            "After a no-activity warning that does not clear."),
     "es": ("Mata un builder que no responde; el step queda bloqueado con su trabajo guardado.",
            "Tras un aviso de «sin actividad» que no se resuelve.")},
    # waiting
    {"g": "waiting", "cmd": "answer the form",
     "en": (("A block's questions appear in the `jaro` session (also by Remote Control); your answer goes "
            "into the spec and the step resumes. «1a 2a» in words, or in the issue, works too."),
            "When the phone says a step is blocked."),
     "es": (("Las preguntas de un bloqueo salen en la sesión de `jaro` (también por Remote Control); tu "
            "respuesta va a la spec y el step sigue. Vale también «1a 2a» en palabras, o en el issue."),
            "Cuando el móvil dice que un step está bloqueado.")},
    {"g": "waiting", "cmd": "jaro inbox [project]",
     "en": ("What needs you now in every project (decisions, blocks, PRs to merge, red CI), each with its action.",
            "When you come back."),
     "es": ("Lo que te necesita ahora en todos los proyectos (decisiones, bloqueos, PRs para fusionar, CI en rojo), cada uno con su acción.",
            "Al volver.")},
    {"g": "waiting", "cmd": "/jaro:takeover <N>",
     "en": ("Takes a step out of the queue to finish it by hand, then gives it back with its PR. Also «termino yo el step N».",
            "When fixing it yourself is faster than answering."),
     "es": ("Saca un step de la cola para terminarlo a mano y luego lo devuelve con su PR. También «termino yo el step N».",
            "Cuando arreglarlo tú es más rápido que contestar.")},
    {"g": "waiting", "cmd": 'jaro redo <N> "<note>"',
     "en": ("Closes a step's PR (its branch kept), adds your note to its decisions and queues it again.",
            "When a PR is wrong and the step must be redone."),
     "es": ("Cierra el PR de un step (guarda su rama), añade tu nota a sus decisiones y lo vuelve a encolar.",
            "Cuando un PR está mal y hay que rehacer el step.")},
    # merge
    {"g": "merge", "cmd": "jaro merge <PR>",
     "en": ("Merges a stack of PRs in order, waiting for each CI; stops at a CI that is not green, a conflict or a PR that needs your decision.",
            "When you have reviewed the queue's PRs."),
     "es": ("Fusiona una pila de PRs en orden, esperando cada CI; para ante una CI que no esté en verde, un conflicto o un PR que necesita tu decisión.",
            "Cuando has revisado los PRs de la cola.")},
    {"g": "merge", "cmd": "/jaro:learn-from-pr <N>",
     "en": ("Turns your corrections on a merged PR into rules for the repository.", "After merging a PR you corrected."),
     "es": ("Convierte tus correcciones en un PR fusionado en reglas del repositorio.", "Tras fusionar un PR que corregiste.")},
    # care
    {"g": "care", "cmd": "jaro doctor [--fix]",
     "en": ("Health of this environment and of each project (also a CI close to its time limit); --fix repairs after asking.",
            "When something fails to start, or once a week."),
     "es": ("Salud del entorno y de cada proyecto (también una CI cerca de su límite de tiempo); --fix arregla tras preguntar.",
            "Cuando algo no arranca, o una vez por semana.")},
    {"g": "care", "cmd": "jaro hub start|status|stop",
     "en": ("Remote Control servers to launch queues from the phone. `jaro` keeps them on once started here.",
            "The first time, after running `claude remote-control` once by hand."),
     "es": ("Servidores de Remote Control para lanzar colas desde el móvil. `jaro` los mantiene encendidos una vez arrancados aquí.",
            "La primera vez, tras ejecutar `claude remote-control` una vez a mano.")},
    {"g": "care", "cmd": "/jaro:status",
     "en": ("This repository in detail: queue, blocks with their reasons, open PRs, version.",
            "Inside a Claude session."),
     "es": ("Este repositorio en detalle: cola, bloqueos con su motivo, PRs abiertos, versión.",
            "Dentro de una sesión de Claude.")},
    {"g": "care", "cmd": "jaro help [command]",
     "en": ("This list, or one command.", "When in doubt."),
     "es": ("Esta lista, o un comando.", "Cuando dudes.")},
]  # fmt: skip

# The `jaro` subcommands of projects.plan() and the live-control phrases of the queue skill: each
# must have its entry above (checked by a test).
SUBCOMMANDS = ("status", "inbox", "merge", "redo", "doctor", "hub", "help")
LIVE_PHRASES = ("¿cómo va?", "acaba este y para", "para ya", "hasta las 18:00", "para la cola",
                "para en seco")  # fmt: skip


def help_text(command: str = "") -> str:
    rows = COMMANDS
    if command:
        key = command.strip().lower()
        rows = [c for c in COMMANDS if key in c["cmd"].lower()]
        if not rows:
            return f"jaro help: no command matches {command!r}. `jaro help` lists them all."
    out = []
    for g, title, _ in GROUPS:
        group = [c for c in rows if c["g"] == g]
        if not group:
            continue
        out.append(title)
        for c in group:
            what, when = c["en"]
            out.append(f"  {c['cmd']}\n      {what}\n      ({when})")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def markdown() -> str:
    lines = [
        "# Jaro — manual / manual",
        "",
        "<!-- Generated by `python scripts/manual.py --write` from scripts/manual.py; edit it there. -->",
        "",
        (
            "Commands you type in a terminal (`jaro …`), slash commands in a Claude Code session "
            "(`/jaro:…`) and phrases you say to the queue session, in the terminal or by Remote Control "
            "(«…»). In the terminal: `jaro help`."
        ),
        "",
        (
            "Comandos que escribes en una terminal (`jaro …`), comandos de barra en una sesión de Claude "
            "Code (`/jaro:…`) y frases que le dices a la sesión de la cola, en la terminal o por Remote "
            "Control («…»). En la terminal: `jaro help` (en inglés)."
        ),
        "",
    ]
    for lang, head, col in (("en", "English", ("Command", "What it does", "When")),
                            ("es", "Español", ("Comando", "Qué hace", "Cuándo"))):  # fmt: skip
        lines += [f"## {head}", ""]
        for g, en_title, es_title in GROUPS:
            lines += [f"### {en_title if lang == 'en' else es_title}", "",
                      f"| {col[0]} | {col[1]} | {col[2]} |", "|---|---|---|"]  # fmt: skip
            for c in (x for x in COMMANDS if x["g"] == g):
                what, when = c[lang]
                cmd = c["cmd"].replace("|", "\\|")
                lines.append(f"| `{cmd}` | {what} | {when} |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


MANUAL = Path(__file__).resolve().parent.parent / "docs" / "MANUAL.md"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="*")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.write:
        MANUAL.write_text(markdown(), encoding="utf-8")
        print(f"written {MANUAL}")
        return 0
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass
    sys.stdout.write(help_text(" ".join(a.command)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
