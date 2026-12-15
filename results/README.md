# Study results

Each study writes its outputs to its own folder, `results/<study>/`, where `<study>` is one of
the studies of SPECIFICATIONS §2.11: `q1_validation`, `q2_bpr`, `q3_remodelled` and `x_a321`
(questions 1–3 and the A321 cross-check; each has its script in `studies/<study>/`).

Inside each study folder:

- `summary.csv` or `summary.json` — the small summary of the study (under 1 MB). It records the
  git commit the study ran from and the hash of its configuration. **Committed.**
- `figures/` — the figures of the study. **Committed.**
- `raw/` — raw sweeps and intermediate data. **Ignored by git** (rule `results/*/raw/` in
  `.gitignore`); regenerate it by running the study again.

Each study creates its own folder; this README is the only file committed here until then.
