"""Loader of sourced reference data (YAML) into frozen dataclasses in SI.

Every numeric value of a reference file carries its unit in the key suffix (``span_m``,
``vapp_kt``, ``bpr_nd``) and inherits a ``source`` from its mapping or an enclosing one. The
loader converts each value to SI once, renames its key to the SI suffix (``vapp_kt`` becomes
``vapp_mps``) so that no name lies about its content, and refuses any number without a source.

A file looks like::

    source:
      document: Airbus A320 Aircraft Characteristics
      read_on: 2026-12-14
      locator: Table 2-1-1
    wing:
      span_m: 35.8
      area_ft2: 1317.5
      note: reference wing area
    approach:
      status: to_check
      vapp_kt: 136

and loads as ``tree.wing.area_m2``, ``tree.approach.vapp_mps`` and so on, every mapping carrying
its effective :class:`Source` in the field ``source``.
"""

import dataclasses
import datetime
import functools
import keyword
import math
import os
import re
from typing import Any, Literal, get_args

import yaml

from mdo.common.units import (
    KG_PER_LB,
    KG_PER_T,
    M2_PER_FT2,
    M3_PER_L,
    M_PER_FL,
    M_PER_FT,
    M_PER_IN,
    M_PER_NM,
    MPS_PER_KT,
    N_PER_DAN,
    N_PER_KN,
    N_PER_LBF,
    RAD_PER_DEG,
    S_PER_H,
    S_PER_MIN,
)


class ReferenceDataError(ValueError):
    """Malformed reference file: bad structure, unknown unit suffix or field name clash."""


class UnsourcedValueError(ReferenceDataError):
    """A numeric value without an effective source, or a source without document or date."""


Status = Literal["verified", "to_check", "estimate"]
_STATUSES: tuple[str, ...] = get_args(Status)


@dataclasses.dataclass(frozen=True)
class Source:
    """Where a value comes from.

    Parameters
    ----------
    document : str
        Title of the document.
    read_on : datetime.date
        Date the value was read.
    url : str or None
        Where the document is found.
    locator : str or None
        Section, table or figure inside the document.
    status : {"verified", "to_check", "estimate"}
        ``to_check`` marks a value still to verify; ``estimate`` an engineering estimate without
        a primary source.
    """

    document: str
    read_on: datetime.date
    url: str | None = None
    locator: str | None = None
    status: Status = "verified"


_M_PER_KM = 1000.0  # SI prefix kilo, exact
_KG_NS_PER_G_KNS = 1.0e-6  # g/(kN s) -> kg/(N s): 1e-3 (g -> kg) x 1e-3 (1/kN -> 1/N), exact

# Unit suffix -> (SI suffix, factor). Step spec #14, Interfaces, unit suffix table.
_SUFFIXES: dict[str, tuple[str, float]] = {
    "_nd": ("_nd", 1.0),
    "_pct": ("_nd", 0.01),
    **{
        suffix: (suffix, 1.0)
        for suffix in (
            "_m",
            "_m2",
            "_m3",
            "_kg",
            "_s",
            "_K",
            "_n",
            "_pa",
            "_mps",
            "_rad",
            "_kg_m3",
            "_kg_s",
            "_kg_ns",
            "_j_kg",
            "_j_kgk",
        )
    },
    "_ft": ("_m", M_PER_FT),
    "_in": ("_m", M_PER_IN),
    "_nm": ("_m", M_PER_NM),
    "_km": ("_m", _M_PER_KM),
    "_fl": ("_m", M_PER_FL),
    "_ft2": ("_m2", M2_PER_FT2),
    "_l": ("_m3", M3_PER_L),
    "_t": ("_kg", KG_PER_T),
    "_lb": ("_kg", KG_PER_LB),
    "_lbf": ("_n", N_PER_LBF),
    "_dan": ("_n", N_PER_DAN),
    "_kn": ("_n", N_PER_KN),
    "_kt": ("_mps", MPS_PER_KT),
    "_deg": ("_rad", RAD_PER_DEG),
    "_min": ("_s", S_PER_MIN),
    "_h": ("_s", S_PER_H),
    "_lb_s": ("_kg_s", KG_PER_LB),
    "_g_kns": ("_kg_ns", _KG_NS_PER_G_KNS),
}
_SUFFIXES_LONGEST_FIRST: tuple[str, ...] = tuple(sorted(_SUFFIXES, key=len, reverse=True))

_SOURCE_KEYS = frozenset({"document", "read_on", "url", "locator"})
_RESERVED_KEYS = frozenset({"source", "status", "note"})


def _unit_suffix(key: str) -> str | None:
    """Return the longest recognised unit suffix of ``key``, or None."""
    for suffix in _SUFFIXES_LONGEST_FIRST:
        if key.endswith(suffix):
            return suffix
    return None


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def to_si(key: str, value: float | tuple[float, ...]) -> tuple[str, float | tuple[float, ...]]:
    """Convert one numeric leaf to SI by its key suffix.

    Parameters
    ----------
    key : str
        Key ending in a recognised unit suffix; the longest matching suffix wins (``_lb_s``
        before ``_s``).
    value : float or tuple of float
        Value in the unit of the suffix; ints are accepted.

    Returns
    -------
    tuple
        The key with its SI suffix and the value in SI, as float or tuple of float.

    Raises
    ------
    ReferenceDataError
        If the key has no recognised suffix, or a value is not a finite number.

    Examples
    --------
    >>> to_si("mtow_t", 2)
    ('mtow_kg', 2000.0)
    """
    suffix = _unit_suffix(key)
    if suffix is None:
        raise ReferenceDataError(f"key {key!r} has no recognised unit suffix")
    si_suffix, factor = _SUFFIXES[suffix]
    items = value if isinstance(value, tuple) else (value,)
    for item in items:
        if not _is_number(item) or not math.isfinite(item):
            raise ReferenceDataError(f"key {key!r}: {item!r} is not a finite number")
    si_key = key[: -len(suffix)] + si_suffix
    if isinstance(value, tuple):
        return si_key, tuple(float(item) * factor for item in value)
    return si_key, float(value) * factor


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe loader that refuses a key repeated in one mapping."""


def _construct_unique_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict:
    loader.flatten_mapping(node)
    seen: set[object] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node)
        try:
            duplicate = key in seen
        except TypeError as error:
            raise ReferenceDataError(f"unhashable key {key_node.start_mark}") from error
        if duplicate:
            raise ReferenceDataError(f"duplicate key {key!r} {key_node.start_mark}")
        seen.add(key)
    return loader.construct_mapping(node)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)

# YAML 1.1 also reads 017 as octal 15, 0x1f as hex and 1:30 as base 60 (90): numbers a reference
# file never means. Only plain decimal forms are accepted; the rest would be misread silently.
_DECIMAL_INT = re.compile(r"[-+]?(0|[1-9][0-9_]*)")


def _construct_decimal_int(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> int:
    if not _DECIMAL_INT.fullmatch(node.value):
        raise ReferenceDataError(f"integer {node.value!r} is not plain decimal {node.start_mark}")
    return loader.construct_yaml_int(node)


def _construct_decimal_float(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> float:
    if ":" in node.value:
        raise ReferenceDataError(f"number {node.value!r} is base 60 {node.start_mark}")
    return loader.construct_yaml_float(node)


_UniqueKeyLoader.add_constructor("tag:yaml.org,2002:int", _construct_decimal_int)
_UniqueKeyLoader.add_constructor("tag:yaml.org,2002:float", _construct_decimal_float)


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _parse_source(raw: object, path: str) -> Source:
    """Build the :class:`Source` declared at ``path``; status is applied later."""
    if not isinstance(raw, dict):
        raise ReferenceDataError(f"{path}: source must be a mapping")
    unknown = set(raw) - _SOURCE_KEYS
    if unknown:
        raise ReferenceDataError(f"{path}: unknown keys in source: {sorted(map(str, unknown))}")
    if "document" not in raw:
        raise UnsourcedValueError(f"{path}: source has no document")
    if "read_on" not in raw:
        raise UnsourcedValueError(f"{path}: source has no read_on")
    document, read_on = raw["document"], raw["read_on"]
    if not isinstance(document, str) or not document:
        raise ReferenceDataError(f"{path}.document: must be non-empty text")
    if type(read_on) is not datetime.date:
        raise ReferenceDataError(f"{path}.read_on: must be an unquoted ISO date, got {read_on!r}")
    optional: dict[str, str] = {}
    for key in ("url", "locator"):
        if key in raw:
            if not isinstance(raw[key], str):
                raise ReferenceDataError(f"{path}.{key}: must be text, got {raw[key]!r}")
            optional[key] = raw[key]
    return Source(document=document, read_on=read_on, **optional)


def _check_field_name(name: str, path: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ReferenceDataError(f"{path}: {name!r} is not a valid field name")


def _class_name(key: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in key.split("_")) or "Node"


def _convert_list(key: str, items: list, path: str, source: Source | None) -> tuple:
    if not items:
        raise ReferenceDataError(f"{path}: empty list")
    if all(isinstance(item, dict) for item in items):
        raise ReferenceDataError(f"{path}: lists of mappings are not supported")
    if all(_is_number(item) for item in items):
        if source is None:
            raise UnsourcedValueError(f"{path}: numeric value without a source")
        return to_si(key, tuple(items))
    if all(isinstance(item, str) for item in items):
        if _unit_suffix(key) is not None:
            raise ReferenceDataError(
                f"{path}: text under a unit key (YAML 1.1 reads 1e3 or 1.0e6 as text: write 1.0e+3)"
            )
        return key, tuple(items)
    raise ReferenceDataError(f"{path}: nested or mixed-type list")


def _convert_leaf(key: str, value: object, path: str, source: Source | None) -> tuple[str, Any]:
    """Return the field name and value of one non-mapping entry."""
    if value is None:
        raise ReferenceDataError(f"{path}: null value")
    if isinstance(value, list):
        return _convert_list(key, value, path, source)
    if _is_number(value):
        if source is None:
            raise UnsourcedValueError(f"{path}: numeric value without a source")
        return to_si(key, value)
    if isinstance(value, str):
        if _unit_suffix(key) is not None:
            raise ReferenceDataError(
                f"{path}: text under a unit key (YAML 1.1 reads 1e3 or 1.0e6 as text: write 1.0e+3)"
            )
        return key, value
    if isinstance(value, bool | datetime.date):
        if _unit_suffix(key) is not None:
            # YAML 1.1 reads yes/no/on/off as booleans: `span_m: on` would load as True.
            raise ReferenceDataError(
                f"{path}: {type(value).__name__} under a unit key, expected a number"
            )
        return key, value
    raise ReferenceDataError(f"{path}: unsupported value {value!r}")


def _build(
    mapping: dict, path: str, name: str, source: Source | None, status: Status | None
) -> object:
    """Turn one mapping into a frozen dataclass instance, recursively."""
    for key in mapping:
        if not isinstance(key, str):
            raise ReferenceDataError(f"{path or '<top>'}: key {key!r} is not text")
    if "source" in mapping:
        source = _parse_source(mapping["source"], _join(path, "source"))
    if "status" in mapping:
        status = mapping["status"]
        if status not in _STATUSES:
            raise ReferenceDataError(f"{_join(path, 'status')}: {status!r} not in {_STATUSES}")
        if source is None:
            raise ReferenceDataError(f"{_join(path, 'status')}: status without any source")
    effective = None if source is None else dataclasses.replace(source, status=status or "verified")

    fields: dict[str, Any] = {}
    for key, value in mapping.items():
        child_path = _join(path, key)
        if key in ("source", "status"):
            continue
        if key == "note":
            if not isinstance(value, str):
                raise ReferenceDataError(f"{child_path}: note must be text")
            field, converted = key, value
        elif isinstance(value, dict):
            field = key
            _check_field_name(field, child_path)  # before it becomes a class name
            converted = _build(value, child_path, _class_name(key), source, status)
        else:
            field, converted = _convert_leaf(key, value, child_path, source)
        _check_field_name(field, child_path)
        if field in fields:
            raise ReferenceDataError(f"{child_path}: field {field!r} defined twice after renaming")
        fields[field] = converted

    cls = dataclasses.make_dataclass(
        name,
        [(field, Any) for field in fields] + [("source", Source | None)],
        frozen=True,
    )
    return cls(**fields, source=effective)


def load(path: str | os.PathLike[str]) -> Any:
    """Read a sourced YAML file into a tree of frozen dataclass instances in SI.

    Parameters
    ----------
    path : str or os.PathLike
        The YAML file.

    Returns
    -------
    Any
        A frozen dataclass instance per mapping: fields in file order with SI keys, nested
        mappings as nested instances, numeric lists as tuples of float, plus ``source`` (the
        effective :class:`Source`, or None).

    Raises
    ------
    UnsourcedValueError
        A numeric value without a source, or a source without ``document`` or ``read_on``.
    ReferenceDataError
        Any other malformed content; the message names the YAML path.

    Notes
    -----
    The file is read at every call, but the same content is parsed once: the tree is immutable,
    so every caller gets the same object. A changed file is always parsed again.
    """
    with open(path, encoding="utf-8") as stream:
        return _parse(os.fspath(path), stream.read())


@functools.lru_cache(maxsize=64)
def _parse(path: str, text: str) -> Any:
    """Return the tree of :func:`load` for the content ``text`` of the file ``path``."""
    try:
        # The loader only adds a duplicate-key check to yaml.SafeLoader.
        tree = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as error:
        raise ReferenceDataError(f"{path}: invalid YAML: {error}") from error
    if not isinstance(tree, dict):
        raise ReferenceDataError(f"{path}: the top level must be a mapping")
    return _build(tree, "", "Reference", None, None)
