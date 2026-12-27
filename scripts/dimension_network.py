"""Audit observed drafting dimension networks against expected linear constraints.

Each axis is evaluated independently using weighted graph potentials where every
dimension value represents the signed difference ``potential[b] - potential[a]``.
"""

from __future__ import annotations

import math
import sys
from typing import Any

_EXPECTED_KEYS = frozenset({"id", "axis", "a", "b", "value"})
_OBSERVED_KEYS = frozenset({"id", "axis", "a", "b", "value", "reference"})
_FLOAT_SLACK = 8.0 * sys.float_info.epsilon


def _exceeds_tol(
    measured: float,
    reference: float,
    tol: float,
    scale: float = 0.0,
) -> bool:
    if not all(math.isfinite(v) for v in (measured, reference, scale)):
        raise ValueError("nonfinite graph potential")
    margin = _FLOAT_SLACK * max(abs(measured), abs(reference), tol, scale)
    return abs(measured - reference) > tol + margin


def _canonical_edge(a: str, b: str, value: float) -> tuple[tuple[str, str], float]:
    if a < b:
        return (a, b), value
    return (b, a), -value


class _PotentialGraph:
    """Weighted disjoint-set forest tracking node potentials per connected component."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}
        self._offset: dict[str, float] = {}  # potential[node] - potential[parent]
        self._size: dict[str, int] = {}
        self.rank: int = 0

    def _ensure(self, node: str) -> None:
        if node not in self._parent:
            self._parent[node] = node
            self._offset[node] = 0.0
            self._size[node] = 1

    def find(self, node: str) -> tuple[str, float]:
        """Return ``(root, potential[node] - potential[root])`` with path compression."""
        path: list[str] = []
        curr = node
        while self._parent[curr] != curr:
            path.append(curr)
            curr = self._parent[curr]
        root = curr
        acc = 0.0
        for item in reversed(path):
            acc += self._offset[item]
            self._parent[item] = root
            self._offset[item] = acc
        return root, self._offset[node]

    def difference(self, a: str, b: str) -> tuple[float, float] | None:
        """Return ``(potential[b] - potential[a], scale)`` if connected, else ``None``."""
        if a not in self._parent or b not in self._parent:
            return None
        root_a, off_a = self.find(a)
        root_b, off_b = self.find(b)
        if root_a != root_b:
            return None
        return off_b - off_a, max(abs(off_a), abs(off_b))

    def connected(self, a: str, b: str) -> bool:
        if a not in self._parent or b not in self._parent:
            return False
        return self.find(a)[0] == self.find(b)[0]

    def add_independent(self, a: str, b: str, value: float) -> bool:
        """Add ``potential[b] - potential[a] = value`` if endpoints are disconnected."""
        self._ensure(a)
        self._ensure(b)
        root_a, off_a = self.find(a)
        root_b, off_b = self.find(b)
        if root_a == root_b:
            return False
        if self._size[root_a] < self._size[root_b]:
            self._parent[root_a] = root_b
            self._offset[root_a] = off_b - off_a - value
            self._size[root_b] += self._size[root_a]
        else:
            self._parent[root_b] = root_a
            self._offset[root_b] = value + off_a - off_b
            self._size[root_a] += self._size[root_b]
        self.rank += 1
        return True


def _validate_name(val: Any, field: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{field!r} must be a non-empty, non-whitespace string")
    return val


def _validate_number(val: Any, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field!r} must be a finite real number (not bool)")
    try:
        num = float(val)
    except OverflowError as exc:
        raise ValueError(f"{field!r} must be a finite real number") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field!r} must be finite")
    return num


def _validate_tol(tol: Any) -> float:
    num = _validate_number(tol, "tol")
    if num <= 0.0:
        raise ValueError("'tol' must be strictly positive")
    return num


def _validate_rows(
    rows: Any,
    *,
    is_observed: bool,
    list_name: str,
) -> list[tuple[str, str, str, str, float, bool]]:
    if not isinstance(rows, list):
        raise ValueError(f"{list_name!r} must be a list of dicts")
    required_keys = _OBSERVED_KEYS if is_observed else _EXPECTED_KEYS
    seen_ids: set[str] = set()
    parsed: list[tuple[str, str, str, str, float, bool]] = []

    for idx, row in enumerate(rows):
        if not isinstance(row, dict) or row.keys() != required_keys:
            raise ValueError(f"{list_name}[{idx}] has invalid schema")
        row_id = _validate_name(row["id"], "id")
        if row_id in seen_ids:
            raise ValueError(f"Duplicate id {row_id!r} in {list_name}")
        seen_ids.add(row_id)

        axis = _validate_name(row["axis"], "axis")
        a = _validate_name(row["a"], "a")
        b = _validate_name(row["b"], "b")
        if a == b:
            raise ValueError(f"{list_name}[{idx}] has identical endpoints {a!r}")
        value = _validate_number(row["value"], "value")

        if is_observed:
            ref = row["reference"]
            if not isinstance(ref, bool):
                raise ValueError(f"{list_name}[{idx}] 'reference' must be a bool")
        else:
            ref = False

        parsed.append((row_id, axis, a, b, value, ref))

    return parsed


def audit(
    expected: list[dict[str, Any]],
    observed: list[dict[str, Any]],
    *,
    tol: float = 0.01,
) -> dict[str, Any]:
    """Audit observed dimensions against expected linear constraints per axis."""
    tol_val = _validate_tol(tol)
    exp_rows = _validate_rows(expected, is_observed=False, list_name="expected")
    if not exp_rows:
        raise ValueError("'expected' must be non-empty")
    obs_rows = _validate_rows(observed, is_observed=True, list_name="observed")

    # Build independent expected potential graphs per axis and verify cycle consistency.
    exp_graphs: dict[str, _PotentialGraph] = {}
    exp_pair_values: dict[str, dict[tuple[str, str], float]] = {}

    for row_id, axis, a, b, value, _ in exp_rows:
        graph = exp_graphs.setdefault(axis, _PotentialGraph())
        pair_map = exp_pair_values.setdefault(axis, {})
        pair_key, signed_val = _canonical_edge(a, b, value)

        implied = graph.difference(a, b)
        if implied is not None:
            exp_diff, scale = implied
            if _exceeds_tol(value, exp_diff, tol_val, scale):
                raise ValueError(
                    f"Inconsistent expected cycle at {row_id!r} on axis {axis!r}"
                )
        else:
            graph.add_independent(a, b, value)

        prior = pair_map.get(pair_key)
        if prior is not None and _exceeds_tol(signed_val, prior, tol_val):
            raise ValueError(
                f"Inconsistent expected parallel dimension at {row_id!r} on axis {axis!r}"
            )
        pair_map.setdefault(pair_key, signed_val)

    required_rank = sum(g.rank for g in exp_graphs.values())

    # Process observed rows in supplied order; each axis tracks its own valid graph.
    obs_graphs: dict[str, _PotentialGraph] = {}
    obs_seen_pairs: dict[str, dict[tuple[str, str], float]] = {}

    wrong: list[str] = []
    duplicates: list[str] = []
    redundant: list[str] = []
    unknown: list[str] = []
    references: list[str] = []

    for row_id, axis, a, b, value, is_ref in obs_rows:
        exp_graph = exp_graphs.get(axis)
        exp_rel = None if exp_graph is None else exp_graph.difference(a, b)
        if exp_rel is None:
            unknown.append(row_id)
            continue

        exp_diff, exp_scale = exp_rel
        if _exceeds_tol(value, exp_diff, tol_val, exp_scale):
            wrong.append(row_id)
            continue

        if is_ref:
            references.append(row_id)
            continue

        obs_graph = obs_graphs.setdefault(axis, _PotentialGraph())
        seen_pairs = obs_seen_pairs.setdefault(axis, {})
        pair_key, signed_val = _canonical_edge(a, b, value)

        obs_rel = obs_graph.difference(a, b)
        if obs_rel is not None:
            obs_diff, obs_scale = obs_rel
            prior_val = seen_pairs.get(pair_key)
            if _exceeds_tol(value, obs_diff, tol_val, obs_scale) or (
                prior_val is not None and _exceeds_tol(signed_val, prior_val, tol_val)
            ):
                wrong.append(row_id)
                continue
            if pair_key in seen_pairs:
                duplicates.append(row_id)
            else:
                redundant.append(row_id)
                seen_pairs[pair_key] = signed_val
        else:
            obs_graph.add_independent(a, b, value)
            seen_pairs[pair_key] = signed_val

    # A declared span (including a reference) must agree with the complete
    # observed path. Never invent a total constraint for an open chain.
    for row_id, axis, a, b, value, _ in exp_rows + obs_rows:
        graph = obs_graphs.get(axis)
        rel = graph.difference(a, b) if graph else None
        if rel and _exceeds_tol(value, rel[0], tol_val, rel[1]) and row_id not in wrong:
            wrong.append(row_id)
            if row_id in references:
                references.remove(row_id)

    rank = sum(g.rank for g in obs_graphs.values())
    missing = [
        row_id
        for row_id, axis, a, b, _, _ in exp_rows
        if axis not in obs_graphs or not obs_graphs[axis].connected(a, b)
    ]

    status = (
        "PASS"
        if not (missing or wrong or duplicates or redundant or unknown)
        else "REVIEW"
    )

    return {
        "status": status,
        "rank": rank,
        "required_rank": required_rank,
        "missing": missing,
        "wrong": wrong,
        "duplicates": duplicates,
        "redundant": redundant,
        "unknown": unknown,
        "references": references,
    }
