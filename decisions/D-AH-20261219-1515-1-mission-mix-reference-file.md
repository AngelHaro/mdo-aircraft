# D-AH-20261219-1515-1 — The stage-length file stays in `config/reference/`, with a flat layout

- **Decided by:** AH (answer to the block of #105, options 1a and 2a)
- **Step:** #105 · **Plan step:** 1
- **Problem:** the file `config/reference/stage_length_distribution.yaml` of
  `plans/105-q2-mission-mix.md` (a) changes the `config_hash` of questions 1 and 2, whose studies
  hash every file of that folder, and (b) does not load with `mdo.common.data.load` as the step spec
  writes it (nested list of bins; numbers of `groups` without a source).
- **Choice:** (1a) keep the file there and refresh only `commit` and `config_hash` in the 8 JSON
  files of `results/q1_validation/` and `results/q2_bpr/`; every other number and the figures stay.
  (2a) keep every number and change only the layout: `bins_nm` becomes `bin_lower_edges_nm` and
  `bin_upper_edges_nm`, and a top-level `source` covers the project's own choices (groups,
  sensitivities, coverage). Hornung stays the source of the distribution.
- **Why:** the path and the interface that #106 reads do not change, and the file keeps the source
  check of the common loader. Precedent of the refresh: 54a1f45.
- **Affects:** `config/reference/stage_length_distribution.yaml`; `results/q1_validation/*.json`,
  `results/q2_bpr/*.json`; #106.
