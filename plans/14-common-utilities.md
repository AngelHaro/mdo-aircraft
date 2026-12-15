# 14 — mdo.common: units, ISA to 20 km, constants and sourced YAML loader

Implementation: S2 · Issue: #14 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.common.atmosphere import isa; print(isa(10668.0))"`
Status: queued

## Goal
Every discipline needs the same units, atmosphere, physical constants and a safe way to read the
sourced reference data of `config/reference/`. This step creates `mdo.common` so that nobody
reinvents them. Consumers: #15 (reference YAMLs load through `load`), #16 (geometry), #18 (cycle
uses `isa` and the constants), and every later discipline.

## Done when
`.venv\Scripts\python -m pytest tests/common` passes: ISA matches the US76 values at 0, 11 and
20 km geopotential within 0.1 %, and the loader returns frozen dataclasses in SI and rejects a
number without source or without unit suffix.

## Context to read
- `SPECIFICATIONS.md` §2.1 *Common utilities* (contract and rules) and §4 *Module rules*
- `docs/primer/scripts/make_artifacts.py` lines 19–31 (`G0`, `R_AIR`, `GAMMA`, `FHV`, `isa_troposphere`: the prototype being replaced; do not edit the script)
- `config/reference/a320_airbus_ac.yaml` (the format of a sourced file; this step does not load it — it is made compliant by #15)
- `src/mdo/__init__.py` (package docstring style)

## Interfaces

```python
# src/mdo/common/__init__.py  — docstring only; re-exports nothing

# src/mdo/common/units.py — exact conversion factors to SI, used only at the edges
M_PER_FT: float = 0.3048            # international foot (1959), exact
M_PER_IN: float = 0.0254            # exact
M_PER_NM: float = 1852.0            # international nautical mile, exact
M_PER_FL: float = 30.48             # flight level = 100 ft
M2_PER_FT2: float = M_PER_FT**2
M3_PER_L: float = 1.0e-3
KG_PER_LB: float = 0.45359237       # international avoirdupois pound (1959), exact
KG_PER_T: float = 1000.0
N_PER_LBF: float = KG_PER_LB * 9.80665
N_PER_DAN: float = 10.0
N_PER_KN: float = 1000.0
MPS_PER_KT: float = 1852.0 / 3600.0
RAD_PER_DEG: float = math.pi / 180.0
S_PER_MIN: float = 60.0
S_PER_H: float = 3600.0

# src/mdo/common/constants.py — each with a source comment
G0_M_S2: float = 9.80665            # standard gravity (ISO 2533; US76)
R_AIR_J_KGK: float = 287.05287      # specific gas constant of dry air (ISO 2533)
GAMMA_AIR: float = 1.4              # ratio of specific heats (TUM Flight Propulsion, cycle assumptions)
CP_AIR_J_KGK: float = 1004.5        # constant cp of the TUM real-cycle assumptions (primer §3.4)
LHV_KEROSENE_J_KG: float = 43.0e6   # kerosene lower heating value (primer §2; TUM equation list)

# src/mdo/common/atmosphere.py
class IsaState(NamedTuple):
    temperature_K: float | numpy.ndarray
    pressure_Pa: float | numpy.ndarray
    density_kg_m3: float | numpy.ndarray
    speed_of_sound_m_s: float | numpy.ndarray

H_MAX_M: float = 20000.0
def isa(h_m: float | numpy.ndarray) -> IsaState:
    """ISA (US76 constants) for geopotential altitude 0 <= h <= 20 km. Float in, floats out;
    array in, arrays of the same shape out. Raises ValueError if any h is outside [0, 20000] m
    or not finite."""

# src/mdo/common/data.py
class ReferenceDataError(ValueError): ...           # malformed file, unknown unit suffix, name clash
class UnsourcedValueError(ReferenceDataError): ...  # numeric leaf without an effective source

Status = Literal["verified", "to_check", "estimate"]

@dataclass(frozen=True)
class Source:
    document: str
    read_on: datetime.date
    url: str | None = None
    locator: str | None = None     # section, table or figure inside the document
    status: Status = "verified"

def to_si(key: str, value: float | tuple[float, ...]) -> tuple[str, float | tuple[float, ...]]:
    """Convert one numeric leaf by its key suffix; return the SI key and value.
    Raises ReferenceDataError for a key without a recognised suffix."""

def load(path: str | os.PathLike[str]) -> Any:
    """Read a sourced YAML file and return a tree of frozen dataclass instances in SI."""
```

Unit suffixes (`to_si`). Match the **longest** suffix first; keys are lower case except `_K`.

| Suffix in YAML | Meaning | SI suffix after load | Factor |
|---|---|---|---|
| `_nd` | dimensionless | `_nd` | 1 |
| `_pct` | per cent | `_nd` | 0.01 |
| `_m`, `_m2`, `_m3`, `_kg`, `_s`, `_K`, `_n`, `_pa`, `_mps`, `_rad`, `_kg_m3`, `_kg_s`, `_kg_ns`, `_j_kg`, `_j_kgk` | SI already | unchanged | 1 |
| `_ft` / `_in` / `_nm` / `_km` / `_fl` | length | `_m` | `M_PER_FT` / `M_PER_IN` / `M_PER_NM` / 1000 / `M_PER_FL` |
| `_ft2` | area | `_m2` | `M2_PER_FT2` |
| `_l` | volume, litres | `_m3` | `M3_PER_L` |
| `_t` / `_lb` | mass | `_kg` | `KG_PER_T` / `KG_PER_LB` |
| `_lbf` / `_dan` / `_kn` | force (`_kn` = kilonewton) | `_n` | `N_PER_LBF` / `N_PER_DAN` / `N_PER_KN` |
| `_kt` | speed, knots | `_mps` | `MPS_PER_KT` |
| `_deg` | angle | `_rad` | `RAD_PER_DEG` |
| `_min` / `_h` | time | `_s` | `S_PER_MIN` / `S_PER_H` |
| `_lb_s` | mass flow | `_kg_s` | `KG_PER_LB` |
| `_g_kns` | TSFC, g/(kN s) | `_kg_ns` | 1e-6 |

Loader rules (`load`):
- `yaml.safe_load`; the top level is a mapping. Each mapping becomes an instance of a frozen
  dataclass made with `dataclasses.make_dataclass` (class name free), fields in file order, plus a
  field `source: Source | None` holding the mapping's **effective** source.
- Reserved keys in any mapping: `source` (a mapping with `document` and `read_on` required,
  `url` and `locator` optional), `status` (one of `Status`), `note` (free text, kept as a field).
  A `source` or `status` applies to its mapping and every descendant; the nearest one wins; a
  `status` without any `source` above it is an error.
- Numeric leaf = `int` or `float` (not `bool`), or a list of them (becomes a `tuple` of `float`).
  Each numeric leaf goes through `to_si`; its field is the SI key. A numeric leaf with no effective
  source, or whose effective source lacks `read_on`, raises `UnsourcedValueError` naming the YAML
  path (`payload_range.neo.mtow_73500.A.payload_t`).
- Strings, booleans and dates are kept as they are. Lists of mappings, keys that are not Python
  identifiers after renaming, and two keys that rename to the same field raise
  `ReferenceDataError` with the path.
- No network, no caching, no global state.
- Numeric scalars become `float` (an `int` such as `mlw_kg: 66000` loads as `66000.0`); `to_si` accepts `int` too.
- Suffix matching is case-sensitive and anchored on the underscore; only the suffix is checked, the stem is free (`tt4_K` is valid, `span_FT` is an unknown suffix).
- A field name is valid when `str.isidentifier()` is true and `keyword.iskeyword()` is false (`make_dataclass` raises `TypeError` on keywords); otherwise `ReferenceDataError`.
- PyYAML quirks handled: a `yaml.SafeLoader` subclass raises `ReferenceDataError` on a duplicate key (plain `safe_load` keeps the last one silently); a string leaf under a key with a recognised unit suffix raises `ReferenceDataError` (PyYAML reads `1e3` without a dot as a string); a non-finite numeric leaf (`.nan`, `.inf`) raises `ReferenceDataError`.
- `read_on` must be an unquoted ISO date (YAML gives `datetime.date`), otherwise `ReferenceDataError`; a `source` without `document` raises `UnsourcedValueError`; keys inside `source` other than `document`, `read_on`, `url`, `locator` raise `ReferenceDataError`; a `status` with no `source` in its mapping or above raises `ReferenceDataError`.
- A list of strings becomes a `tuple` of `str`; nested, mixed-type or empty lists and `null` values raise `ReferenceDataError`.

### Data contracts
None (the loader is tested on its own fixture files under `tests/common/data/`; real reference
files are #15).

### Run
None.

### Measurement
- Reference: the *Validation* values (design session, 15 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*, compared one by one.
- Conditions that must match: None. (deterministic algebra, no run)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation* · if not met: PR with the per-quantity breakdown, no tuning of data or constants to reach them.
- Generalisation: None.

## Files
- Create: `src/mdo/common/__init__.py`, `src/mdo/common/units.py`, `src/mdo/common/constants.py`, `src/mdo/common/atmosphere.py`, `src/mdo/common/data.py`
- Tests: `tests/common/__init__.py` (empty, only if pytest needs it to avoid basename clashes), `tests/common/test_units.py`, `tests/common/test_atmosphere.py`, `tests/common/test_data.py`, fixtures `tests/common/data/*.yaml`
- Must not change: `docs/primer/scripts/make_artifacts.py`, `config/reference/a320_airbus_ac.yaml` (#15)
- Modify: `pyproject.toml` — only `ignore = ["N803", "N806", "N815", "N816"]` under `[tool.ruff.lint]`

## Plan steps

### P1 — Units, constants and ISA (tracer bullet)
- **What:** `units.py` and `constants.py` with the values of *Interfaces*; `isa` with the two US76
  layers: troposphere `T = 288.15 - 0.0065 h`, `p = 101325 (T/288.15)**(g0/(0.0065 R))`; lower
  stratosphere `T = 216.65 K`, `p = p_11 exp(-g0 (h - 11000)/(R T))` with `p_11` from the
  troposphere formula at 11000 m (continuous); `rho = p/(R T)`, `a = sqrt(gamma R T)`. The layer constants (288.15 K, 101325 Pa, 0.0065 K/m, 11000 m, 216.65 K) are named module constants of `atmosphere.py` with a US76 source comment (SPECIFICATIONS §4). Exactly
  11000 m belongs to either layer with the same result. `h = -1`, `20000.001`, `nan` raise
  `ValueError`; an array with one bad element raises.
- **Acceptance criterion:** the US76 values of *Validation* within 0.1 %; float in gives float
  out (`isinstance(..., float)`), array in gives arrays of the same shape.
- **Tests:** `tests/common/test_units.py::test_exact_definitions` (`M_PER_NM == 1852.0`,
  `N_PER_LBF` = 4.4482216152605 within 1e-12), `tests/common/test_atmosphere.py::test_us76_reference_points`,
  `tests/common/test_atmosphere.py::test_continuity_at_tropopause`,
  `tests/common/test_atmosphere.py::test_array_and_scalar_types`,
  `tests/common/test_atmosphere.py::test_out_of_range_raises`
- **Still failing after this step (owned by later steps):** every test in `tests/common/test_data.py` (P2)

### P2 — Sourced YAML loader
- **What:** `Source`, `to_si`, `load` with the rules of *Interfaces*.
- **Acceptance criterion:** the fixture `tests/common/data/good.yaml` loads into frozen
  dataclasses in SI with renamed keys and inherited sources; each negative fixture raises the
  named error.
- **Tests:** `tests/common/test_data.py::test_to_si_conversions` (one case per row of the suffix
  table, e.g. `to_si("vapp_kt", 136.0) == ("vapp_mps", 136.0*1852/3600)`, `to_si("span_ft2", ...)`
  matches `_ft2` not `_ft`, `to_si("thrust_lbf", 1.0)` matches `_lbf` not `_lb`),
  `tests/common/test_data.py::test_load_converts_and_renames`,
  `tests/common/test_data.py::test_source_and_status_are_inherited`,
  `tests/common/test_data.py::test_nodes_are_frozen` (assigning a field raises
  `dataclasses.FrozenInstanceError`), `tests/common/test_data.py::test_lists_become_tuples`,
  `tests/common/test_data.py::test_negative_controls` (parametrised over the fixtures of
  *Validation*)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- `isa` takes **geopotential** altitude, because the US76 layers are defined on it and the
  difference to geometric altitude (19 m at 11 km) is far below every tolerance of the project;
  the docstring says so (AH).
- Unit conversion happens once, at load, and the key is **renamed** to its SI suffix, because a
  key must never lie about its content (`vapp_kt` holding m/s) (AH, design session 15 Dec 2026).
- Every numeric leaf must carry a recognised suffix, `_nd` for dimensionless, because a missing
  suffix would otherwise pass silently as dimensionless (AH).
- `status` is one of `verified`, `to_check` (primer "(a verificar)"), `estimate` (engineering
  estimate without a primary source, e.g. cruise OPR and T_t4), because SPECIFICATIONS §2.3 asks
  for `to_check` and the propulsion inputs need the third class (AH).
- Only `numpy`, `PyYAML` and the standard library are imported; `mdo.common` imports nothing from
  `mdo`, because it is the bottom of the dependency graph (SPECIFICATIONS §2.1) (AH).
- Free: class names of the generated dataclasses; private helper structure; fixture file names.
- Ruff's pep8-naming rules N803, N806, N815 and N816 are ignored project-wide, because unit suffixes such as `_K` and `_Pa` are part of the naming convention (`temperature_K` here, `tt4_K` in #15 and #18) and ruff flags them as mixedCase (checked in preflight). (AH, preflight)

## Out of scope
- Writing or editing any file in `config/reference/` — #15.
- Making `docs/primer/scripts/make_artifacts.py` use `mdo.common` — not planned.
- Unit algebra or a units library — rejected in #8 (exact strings).
- Atmosphere above 20 km, non-standard days (ISA + ΔT) — not needed by any question.

## Validation
US76 (NOAA/NASA/USAF, *U.S. Standard Atmosphere 1976*, Table I, geopotential altitude); tolerance
0.1 % (Done when; the prototype constants differ by less than 1e-5):

| h (m, geopotential) | T (K) | p (Pa) | rho (kg/m³) | a (m/s) |
|---|---|---|---|---|
| 0 | 288.15 | 101325 | 1.2250 | 340.29 |
| 11000 | 216.65 | 22632.1 | 0.36392 | 295.07 |
| 20000 | 216.65 | 5474.89 | 0.088035 | 295.07 |

Negative controls of the loader (each fixture under `tests/common/data/`, expected error):
- numeric leaf in a file with no `source` anywhere → `UnsourcedValueError`, message contains the path;
- `source` without `read_on` → `UnsourcedValueError`;
- key `span_furlong: 1.0` (unknown suffix) and key `span: 33.9` (no suffix) → `ReferenceDataError`;
- keys `span_m` and `span_ft` in one mapping (rename clash) → `ReferenceDataError`;
- `status: maybe` → `ReferenceDataError`;
- list of mappings → `ReferenceDataError`;
- the same key twice in one mapping → `ReferenceDataError`;
- `status: to_check` with no `source` anywhere above → `ReferenceDataError`;
- `span_m: 1e3` (PyYAML string) and `span_m: .nan` → `ReferenceDataError`;
- `read_on: "2026-12-14"` (quoted string) → `ReferenceDataError`; `source` without `document` → `UnsourcedValueError`;
- a mapping key `class:` (Python keyword) and a key `2nd_m: 1.0` → `ReferenceDataError`.

## Pre-approved
Pre-approved: packages: none (numpy, pyyaml arrive with #6); downloads: none; long runs: none

## Progress
- P1: done
- P2: done
