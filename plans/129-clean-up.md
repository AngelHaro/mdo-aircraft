# 129 — Clean-up before the final checks

Implementation: S8 · Issue: #129 · Branch: created by the queue
Type: code
Smoke: python -m mdo.aircraft.calibration
Status: queued

## Goal
Close the follow-ups gathered from #60, #78, #88 and #120 before the final checks (#44, #46) and the
report (#49): a recalibration command that does nothing, a wing-weight test without an independent value,
an unsourced centre of gravity of the wing, a primer behind the code and, from the review of #131 to #134,
three IDF starts that stop early in the two-equation example, two studies missing from SPECIFICATIONS and a
contract sentence that holds on Windows only. No aircraft result changes; the table of the pair does.

## Done when
`python -m mdo.aircraft.calibration` recalibrates and reports that the committed file is reproduced; the
tests below pass; the primer has the new text and builds; `git diff` shows no change in `config/`, nor in `results/` outside `results/q3_mdf_idf/`.

## Context to read
- `src/mdo/aircraft/calibration.py` (`calibrate`, `write_calibration`, `CalibrationResult`, `NEO_KNOBS`)
- `src/mdo/aircraft/question1.py` (`_main` and its `__main__` block: the pattern)
- `src/mdo/aircraft/weights.py` (`wing_weight_torenbeek_kg`), `src/mdo/aircraft/geometry.py` (`WingGeometry`, `wing`)
- `src/mdo/aircraft/balance.py` (`BalanceReference.from_reference`, `_aft_cg_m`), `config/question3/a320_balance.yaml`
- `src/mdo/aircraft/question3.py` (`question3_problem`, `optimise_q3`, `best_q3`, `default_settings`)
- `tests/aircraft/test_weights.py`, `tests/aircraft/test_calibration.py`, `tests/aircraft/test_balance.py`
- `docs/knowledge/spec/2.7-weights.md` §Validation; `docs/knowledge/spec/2.11-question3.md` §Open
- `studies/q3_mdf_idf/run.py` (`_solve`), `study.yaml`; `tests/studies/test_q3_mdf_idf_run.py`
- `docs/knowledge/spec/2.11-question3.md` §MDF against IDF (*Pair*), §Margin check (*Optimum at the tropopause*)
- `SPECIFICATIONS.md#studies` (the paragraph of question 3)
- `docs/primer/primer.tex#sec:pend` (and, by searching each old text, only the passages of *Primer edits*)

## Interfaces
```python
# src/mdo/aircraft/calibration.py
REPRODUCED_REL_TOL: float = 1e-9


def calibration_differences(
    result: CalibrationResult, path: str | os.PathLike[str] = "config/calibration/ceo.yaml"
) -> list[str]:
    """Names of the entries of the file that differ from ``result``: a knob by more than
    REPRODUCED_REL_TOL relative, or a missing or extra knob; ``gate_g2`` if it differs. Empty when the
    file is reproduced. ``source`` is not compared. FileNotFoundError: no such file."""


def _main(argv: Sequence[str] | None = None) -> int:
    """``python -m mdo.aircraft.calibration [--write] [--out PATH] [--reference DIR]``."""
```
Behaviour of the command:
- Without `--write`: runs `calibrate`, prints one line per knob (name, new value, committed value) and
  `Reproduced: <path>` (exit 0) or `Differs: <names>` (exit 1). Writes nothing.
- With `--write`: writes `--out` with `write_calibration` and the commit of `git_commit` (with `-dirty` if the
  tree is), and prints the path. Exit 0.
- `--out` is the file compared without `--write` and the file written with it.
- `--out` defaults to `config/calibration/ceo.yaml` and `--reference` to `config/reference`, both of the
  repository of the file, so it works from any folder. `if __name__ == "__main__": sys.exit(_main())`.

### Pair with a tighter tolerance (P4)
- `studies/q3_mdf_idf/study.yaml`: `ftol: 1.0e-10` in `aircraft` (the default, now written) and `ftol: 1.0e-12` in
  `pair`. `_solve` passes `section["ftol"]` to `DriverOptions`. Nothing else in the study changes.
- The whole study runs again, aircraft included, because `study.yaml` enters `config_hash`.

### Data contracts
None.

### Run
- Command: `PY studies/q3_mdf_idf/run.py`, on a clean tree after the commit of the code of P4
- Duration: expected 1 min, maximum 10 min
- Gate: `Gate: met`; the pair as in *Validation* · Fallback: PR with the values obtained; no tuning
- Committed: `results/q3_mdf_idf/comparison.json`, `coupling.png`

### Measurement
None.

### Primer edits
Verbatim, in Spanish (the primer's language). Each old text occurs exactly once in `docs/primer/primer.tex`;
the edited file was built in the design session: latexmk exit 0, no undefined reference, 27 pages.

E1 replace
```latex
Versión 0.8 · 15 de diciembre de 2026
```
with
```latex
Versión 0.9 · diciembre de 2026
```
E2 replace
```latex
las partes marcadas \pend{} se completarán con los apuntes de Aerorreactores (UPM) y de optimización multidisciplinar, y las marcadas \rev{} son datos de memoria o de fuentes secundarias que hay que contrastar antes de usarlos en el código.
```
with
```latex
las marcadas \rev{} son datos de memoria o de fuentes secundarias; la \cref{sec:pend} dice cuáles usa el código y por qué.
```
E3 replace
```latex
\newcommand{\pend}{\textcolor{orange!80!black}{\textbf{(pendiente)}}}
```
with nothing (delete the line)
E4 replace
```latex
con exponentes que dependen del tipo de motor. Este modelo es el que conecta el empuje de despegue (que dimensiona el motor por las restricciones de \cref{sec:restr}) con el empuje disponible en crucero.
```
with
```latex
con exponentes que dependen del tipo de motor. La lista no publica esos exponentes para un BPR de 11, así que el proyecto no usa esta ley: el empuje fuera del punto de diseño sale del gasto corregido y del ciclo (\cref{eq:lapse}), y eso es lo que conecta el empuje de despegue (que dimensiona el motor por las restricciones de \cref{sec:restr}) con el disponible en crucero.
```
E5 replace
```latex
Para despegue, segundo segmento y techo, el proyecto usará la ley de caída de empuje de la lista de la cátedra (\cref{sec:prop}) con sus exponentes calibrados para el BPR de cada motor, y el ciclo solo en el punto de diseño. Es el reparto habitual en diseño conceptual.
```
with
```latex
El proyecto usa la semejanza de Mach del mismo curso (capítulo 6): a régimen máximo, el fan trabaja siempre con el mismo gasto corregido, y el empuje específico es el del ciclo en cada condición, con su FPR óptimo:
\begin{equation}\label{eq:lapse}
  T(M,h)=\dot m_{0,\mathrm{TOC}}\,\frac{p_{t2}}{p_{t2,\mathrm{TOC}}}\sqrt{\frac{T_{t2,\mathrm{TOC}}}{T_{t2}}}\;\frac{F_N}{\dot m_0}(M,h),
\end{equation}
donde TOC es el final de subida (FL350, $M=0{,}80$), que dimensiona el fan. El régimen de despegue añade $\Delta T_{t4}=\SI{160.9}{K}$, el único parámetro calibrado: es el que hace que el CFM56-5B4 dé su cociente publicado entre el empuje de subida (5630~lbf) y el de despegue (12\,010~daN). Así el BPR cambia la caída de empuje a través del mismo ciclo que da la TSFC. Comprobada sin ajustar contra el mapa de empuje del capítulo 4 (diapositiva 4-25), la desviación máxima es de 2,9 puntos.
```
E6 replace
```latex
cuyos parámetros $\Delta M$ y $n$ hay que ajustar con datos \rev.
```
with
```latex
con $\Delta M=0{,}1$ y $n=4$ en el proyecto, que es la ley de cuarta potencia de Lock.
```
E7 replace
```latex
$V_{REF}\ge1{,}23\,V_{SR0}$ \rev; limita
```
with
```latex
$V_{REF}\ge1{,}23\,V_{SR0}$; limita
```
E8 replace
```latex
Para el proyecto, $K_{to}$ y $K_l$ se calibrarán con las longitudes de pista del documento de características de Airbus \cite{airbus_ac_a320} \pend.
```
with
```latex
En el proyecto, $K_{to}=\num{0.2060}$ y $K_l=\num{0.7567}$~m$^3$/N, calibradas con las longitudes de pista del A320ceo del documento de características de Airbus \cite{airbus_ac_2023}.
```
E9 replace
```latex
El A320 cruza típicamente a $M\approx0{,}78$ \rev.
```
with
```latex
El A320 cruza típicamente a $M\approx0{,}78$: es el Mach de la tabla de crucero del FCOM que reproduce Airbus \cite{airbus_gtg_perf} (figura F27).
```
E10 replace
```latex
conviene separar el efecto de los sharklets, que Airbus cifra en un 3,5\,\% en vuelos largos \rev.
```
with
```latex
conviene separar el efecto de los sharklets: en los gráficos de carga de pago--alcance de Airbus del A320ceo \cite{airbus_ac_2023}, el parámetro de alcance con sharklets es un 4,65\,\% mayor que con aletas (media de los de 73,5 y 78~t).
```
E11 replace the section `Lo que falta y lo que hay que verificar` (title and its whole `itemize`) with
```latex
\section{Lo que queda por verificar}\label{sec:pend}
De esta lista, el código usa los parámetros de ciclo del primer punto y, solo como cotas de las variables, los límites del último; lo demás no entra en los resultados del proyecto.
\begin{itemize}
  \item \rev{} OPR y $T_{t4}$ de crucero del CFM56-5B y del LEAP-1A (\cref{tab:ciclo}) y TSFC de crucero del CFM56-5B: estimaciones; no hay dato público de crucero. El código las usa, con el nivel de TSFC calibrado con los consumos del FCOM y el cociente entre motores con los planes de vuelo Lido.
  \item \rev{} Ecuaciones de Raymer citadas de memoria (TSFC y peso del motor, factores de forma): el código no las usa. La TSFC sale del ciclo, el peso del motor de la ley de Drela y los factores de forma de los apuntes de Aeronaves de Ala Fija.
  \item \rev{} Límite ECON de $M_{MO}-0{,}02$ y altitudes habituales de las aerolíneas: fuentes secundarias. El proyecto los usa solo como cotas declaradas de las variables.
\end{itemize}
```

## Files
- Modify: `src/mdo/aircraft/calibration.py` — the command
- Modify: `docs/knowledge/spec/2.7-weights.md` — *Validation*: the published table and its source
- Modify: `docs/knowledge/spec/2.11-question3.md` — *Open*: the CG of the wing gets its source, range and sensitivity
- Modify: `docs/knowledge/spec/2.10-calibration.md` — the command and its two modes
- Modify: `docs/primer/primer.tex` — *Primer edits*
- Create: `docs/primer/Conocimientos MDO aircraft v0.9.pdf` — the build; delete the v0.8 PDF
- Modify: `COMMANDS.md` — row of the recalibration; `STRATEGY.md` — row #129
- Modify: `studies/q3_mdf_idf/run.py`, `studies/q3_mdf_idf/study.yaml`, `results/q3_mdf_idf/` — P4
- Modify: `docs/knowledge/spec/2.11-question3.md` — also the pair and the tropopause (P4)
- Modify: `SPECIFICATIONS.md` — the studies of #41 and #42 (P4)
- Tests: `tests/aircraft/test_calibration.py`, `tests/aircraft/test_weights.py`, `tests/aircraft/test_balance.py`
  (new tests only), `tests/test_primer.py` (new), `tests/studies/test_q3_mdf_idf_run.py` (one new test)
- Must not change: `config/`, `results/` outside `results/q3_mdf_idf/`, `src/mdo/aircraft/question3_architectures.py`,
  `tests/aircraft/test_question3_architectures.py` (its pair keeps `ftol` 1e-10: at 1e-12 the calls of IDF from x = 3 are
  not the same at k 0.3 and 0.9), `docs/primer/generated/` — a comment in a hashed YAML already
  changes the configuration hash of the committed results

## Plan steps
### P1 — Recalibration command
- **What:** `calibration_differences`, `_main`, `COMMANDS.md`, `2.10-calibration.md`.
- **Acceptance criterion:** the command prints `Reproduced` and exits 0 on the committed file; with a knob
  changed in a copy it prints `Differs` with its name and exits 1; without `--write` no file changes.
- **Tests:** `test_calibration.py::test_command_reproduces`, `::test_command_reports_a_difference`,
  `::test_command_writes_only_on_request`
- **Still failing after this step (owned by later steps):** `test_weights.py::test_torenbeek_published` (P2),
  `test_balance.py::test_wing_cg_*` (P2), `tests/test_primer.py::test_marks` (P3),
  `test_q3_mdf_idf_run.py::test_pair_converged` (P4)

### P2 — Wing weight and centre of gravity of the wing
- **What:** the tests and the text of the two contracts.
- **Acceptance criterion:** the values of *Validation*.
- **Tests:** `test_weights.py::test_torenbeek_published`, `test_balance.py::test_wing_cg_from_spars`,
  `test_balance.py::test_wing_cg_does_not_move_the_optimum` (slow)
- **Still failing after this step (owned by later steps):** `tests/test_primer.py::test_marks` (P3),
  `test_q3_mdf_idf_run.py::test_pair_converged` (P4)

### P3 — Primer
- **What:** *Primer edits*, the build and the PDF. On the Windows laptop latexmk is in
  `%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64`, not on the PATH: add it for the build only; MiKTeX installs the missing
  packages (`siunitx` at least). If the build still fails for any reason, commit the `.tex`, keep the v0.8 PDF and say so
  at the top of the PR.
- **Acceptance criterion:** `\pend` is gone; `\rev` stays only in its definition, its explanation, the passages
  not edited here and the new list; the build has no undefined reference.
- **Tests:** `tests/test_primer.py::test_marks` (no `\pend`; 13 `\rev`; `eq:lapse` defined once and cited;
  version 0.9). The build log is quoted in the PR.
- **Still failing after this step (owned by later steps):** `test_q3_mdf_idf_run.py::test_pair_converged` (P4)

### P4 — Pair, tropopause and SPECIFICATIONS
- **What:** the code of *Pair with a tighter tolerance* in one commit, then the run and its results with these texts:
  - `2.11-question3.md`, *Pair*: the table from the new file; IDF converges in every start; what it says of the three
    early stops goes. Say that `ftol` is 1e-12 in the pair and 1e-10 in the aircraft, that with 1e-10 three IDF
    starts missed the KKT limit within 1e-6 of the exact x, and that IDF is dearer than Gauss-Seidel at k = 0.1 and
    cheaper from k = 0.3 on. From x = 3 IDF takes 108 calls up to k = 0.7 and 129 at 0.9 and 0.975: it hardly
    depends on k, so do not write that it does not. Date and duration of the run.
    In *Aircraft*, the wall-time row also comes from the new file; its other numbers must not change (*Validation*).
  - `2.11-question3.md`, *Optimum at the tropopause*: the route of `lhs_01` depends on the platform (*Validation*).
  - `SPECIFICATIONS.md`: `q3_mdf_idf/run.py` (#41) and `q3_pareto/run.py` (#42) with their options, module and files, as
    the entries beside them; the status line names both as built.
- **Acceptance criterion:** the gate of *Run*; `grep -c "q3_mdf_idf\|q3_pareto" SPECIFICATIONS.md` is at least 2.
- **Tests:** `test_q3_mdf_idf_run.py::test_pair_converged` — in the committed file IDF and Newton converge in the ten
  starts at every k, and Gauss-Seidel in all of them up to k = 0.7
- **Still failing after this step (owned by later steps):** None.

## Decisions
- The command compares by default and writes only with `--write` — because the calibration is frozen since G4 and
  must not be overwritten by accident. (AH)
- Published values of Torenbeek's equation as the oracle, no comparison with real wings — because it checks
  the code; the accuracy of the method is covered by the ±20 % of the margin check (#118). (AH)
- `wing_cg_chord_nd` stays 0.40, its source written in the contract and not in the YAML — because the optimum does
  not depend on it and an edit of the YAML changes the hash of the committed results. (AH)
- Primer: the thrust law corrected in both places, the settled marks closed with their source, the rest
  listed with the reason. (AH)
- The CG rule is computed in the test only, no new production function — because nothing in the model uses it.
- The pair is solved again with `ftol` 1e-12 in the three architectures — because three IDF starts stopped early at 1e-10,
  and the tolerance is tightened, not the limit loosened. The aircraft keeps 1e-10: its 30 starts converge. (AH)
- The two routes of `lhs_01` are described, with no change of code — because the fuel is the same and either is accepted
  since #126. (AH)
- Free: format of the printed lines, helpers of the tests.
- The build of the primer may download the missing LaTeX packages — because `siunitx` is not installed on the laptop
  and the PDF is part of the step. (AH, preflight)

## Out of scope
- Any change of a knob, of the balance data or of a committed result other than `results/q3_mdf_idf/`.
- One function for the two copies of the tropopause rule (follow-up of #41); the ceo curve of the cost index (#42).
- The zero-lift moment with flaps (#126); the A320 spar positions (no source found).
- Other passages of the primer; new marks.

## Validation
- **Wing weight, independent:** E. Fernandes, *Vergleich verschiedener Verfahren zur Masseprognose von
  Flugzeugbaugruppen im frühen Flugzeugentwurf*, FH Hamburg, 8 Jan 2000 (examiner D. Scholz), Tabelle 2.1, p. 11
  (https://www.fzt.haw-hamburg.de/pers/Scholz/arbeiten/TextFernandes.pdf). n_ult 3.75, b_s/t_r = 40:

| Aircraft | MZFW (kg) | S (m²) | b_s (m) | Published (kg) | Code (kg) |
|---|---|---|---|---|---|
| A340-300 | 180 000 | 361.6 | 67.71 | 32 133.33 | 32 133.19 |
| A320-200 | 61 000 | 122.5 | 36.79 | 7 243.31 | 7 243.86 |
| A320-100 | 57 000 | 122.5 | 36.59 | 6 881.79 | 6 883.29 |

  Tolerance 5e-4 relative (rounding of b_s). `WingGeometry` with span b_s, zero half-chord sweep, root chord 1 m
  and `root_thickness_ratio` = b_s/40. His percentages (Tab. 2.27) are against the mean of the methods, not a real
  wing: do not quote them as an error. Negative control: with MTOW 77 000 kg instead of the MZFW the A320-200
  misses the published value by more than 10 %.
- **CG of the wing, sources:** Torenbeek, in the UPM notes of Aeronaves de Ala Fija, tema 14 (component CG table):
  swept wing, 70 % of the distance between the front and rear spars, from the front one, at 35 % of the
  semi-span. NPTEL, *Airplane Design*, E. G. Tulapurkara, lecture 45, Table 8.1: 40 % MAC.
  With the reference trapezoid, x/MAC from the leading edge of the MAC =
  [(0.35 b/2 − y_MAC) tan Λ_LE + (x_f + 0.7 (x_r − x_f)) c(0.35)] / MAC, y_MAC = (b/6)(1 + 2λ)/(1 + λ):
  spars 0.15 / 0.65 → 0.416; 0.10 / 0.60 → 0.363; 0.20 / 0.70 → 0.468 (± 0.001). 0.40 is inside [0.363, 0.468].
- **Sensitivity:** in a temporary copy of `config/` with 0.25 and 0.50, the full optimum of question 3 (one start,
  `fd_step=1e-6`) equals the one at 0.40 within 1e-6 relative, while `static_margin_change_low` changes by more
  than 2e-4 in each (the control that the value reaches the model). Prototype before #126: 3 260.5697 kg in the
  three; margin change −0.00305, −0.00372, −0.00417; t/c fixed 3 282.4108 kg and worst corner −0.96593 % also unchanged.
- **Pair, prototype on Linux (22 Dec 2026, `main` at 93875e3):** median calls over ten starts:

| k | Gauss-Seidel | Newton | IDF |
|---|---|---|---|
| 0 | 35 | 35 | 106.5 |
| 0.1 | 89 | 35 | 105 |
| 0.3 | 133 | 35 | 105 |
| 0.5 | 205 | 35 | 105 |
| 0.7 | 373 | 35 | 106.5 |
| 0.9 | 1 135 (8 of 10) | 35 | 106.5 |
| 0.975 | 4 267 (1 of 10) | 35 | 106.5 |

  IDF: 10 of 10 at every k, KKT residual at most 2.0e-11, objective within 1.3e-12 relative of `coupled_pair_optimum`. The
  aircraft does not change: 3 843, 10 449 and 4 256 calls, 6 778.156 kg (1e-6 relative). Counts are reported, not
  compared across platforms.
- **`lhs_01`, both platforms:** Windows: the third start converges 1.1 mm below 11 000 m (KKT 8.3e-8) and each side stays at
  3.4e-6. Linux: none of the three starts converges, and the two-sided rule does, at 11 000 m (KKT 5.6e-10), with
  3 237.14929 kg, the same fuel within 1e-9 relative. The forward step of the altitude is 1.8 mm (1e-6 of 1 828.8 m), so
  from 1.1 mm below it crosses the kink.
- **Recalibration:** prototype on Linux against the committed file: knobs equal within 3e-13 relative, 2 s.
- **Windows check of the preflight (22 Dec 2026, throw-away scripts on `main` at 8ab3d29):** the nine knobs equal the
  committed ones exactly; the pair gives the medians and converged starts of the table above at every k, with an IDF KKT
  residual of at most 2.6e-11; the full optimum of question 3 is 3 260.5697 kg with the CG at 0.25, 0.40 and 0.50 (equal
  within 3e-13 relative) and the margin change −0.00305, −0.00372 and −0.00417, so the prototype holds after #126.

## Pre-approved
Pre-approved: packages: none; downloads: LaTeX packages missing for the primer, from the MiKTeX repository; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
