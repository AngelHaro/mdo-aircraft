# Session 20261221-0215 — Faster tests and studies: repeated model work kept in memory

| Time | Who | What | Ref |
|---|---|---|---|
| 01:35 | AH | Asks which tests make CI slow and whether any can go without losing coverage | — |
| 02:10 | AH-agent | Finding: no test is redundant; the time goes to parsing the same YAML files, repeated `design_point` searches (7 107 of 7 275 in one start of #105) and `isa` at one altitude | PR |
| 02:12 | AH | Approves a PR with the three caches and a test that they return the direct computation | — |
| 02:25 | AH-agent | Caches in `data.load` (by file content), `design_point` and `isa`; the 13 JSON files of the four studies are byte-identical apart from `commit` | PR |
