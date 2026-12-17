# Plain English for the top layer

The reader is an aerospace engineer who did not write this code and reads it on a phone.

## Rules
1. **Short sentences:** ≤ 20 words, subject first, active voice. One idea per sentence and per bullet.
2. **Concrete before abstract:** name the thing (the drone, the wing, the 457 scenarios), then what
   happened to it.
3. **Numbers:** unit, and what it is compared with (before/after, the target, the limit). Round to
   what matters (1.7 s, not 1.7342 s). Percent only next to the absolute values.
4. **Acronyms:** spelled out the first time («vortex lattice method (VLM)»), except SI units.
5. **Results in words first:** «target reached», «target missed», «no change within noise»,
   «better on most cases, worse on 4», then the number.
6. **Causes:** say what caused what only with the number or check that shows it; otherwise
   «probably», with what would confirm it.
7. **Limits stated plainly:** «only tested in straight-line wind», «the 30 hardest cases were not
   run».

## Internal terms, translated
| Internal term | In the top layer write |
|---|---|
| gate met / not met / met (within noise) | target reached / missed / reached, but by less than the run-to-run noise |
| premise violated | an assumption the work relied on turned out false: <which, numbers> |
| plan step, P2/3 | part 2 of 3 of this change (or leave it out) |
| Touches, Files | the files this change was planned to edit |
| dev-set / not generalised | the cases used while developing / the gain does not hold on the other cases |
| follow-up, debt | work left for later |
| `known_failing`, CI red | tests that already failed before this change |
| oracle | an independent check of the answer |

Code identifiers (function names, flags) appear in the top layer only in *What changed*, in
backticks, next to the plain words for what they do.

## Before and after
- Before: «Gate G5 not met (p95 1.94 s > 1.80 s); premise P2 violated on dev-set.»
  After: «Target missed: the slowest 5 % of scenarios take 1.94 s, over the 1.80 s limit. The
  development cases were easier than the rest, so the earlier estimate was too optimistic.»
- Before: «Refactored `solve_vlm` to use LU-factorised AIC with ground image.»
  After: «The lift solver now models the ground as a mirror image of the wing, so lift near the
  ground is no longer underestimated. It also solves the system once and reuses it per angle,
  `solve_vlm` in `vlm/solver.py`.»
