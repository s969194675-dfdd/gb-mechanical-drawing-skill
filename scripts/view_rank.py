"""Deterministic combinatorial ranking and selection of drawing views."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
import math
from typing import Any

_VALID_KINDS: frozenset[str] = frozenset({"main", "plain", "full", "offset"})
_CANDIDATE_KEYS: frozenset[str] = frozenset(
    {"id", "kind", "slot", "covers", "area", "penalty", "requires"}
)
_MAX_ALTERNATIVES: int = 3


@dataclass(frozen=True, slots=True)
class _Candidate:
    """Validated internal representation of a candidate view."""

    id: str
    kind: str
    bit: int
    slot_bit: int
    cover_mask: int
    req_mask: int
    area: float
    penalty: float


def _require_nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _require_int(
    value: Any,
    name: str,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer (not bool)")
    if value < min_value or (max_value is not None and value > max_value):
        bounds = (
            f"{min_value}..{max_value}"
            if max_value is not None
            else f">= {min_value}"
        )
        raise ValueError(f"{name} must be in range {bounds}")
    return value


def _require_float(value: Any, name: str, *, allow_zero: bool) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number (not bool)")
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    if allow_zero:
        if num < 0.0:
            raise ValueError(f"{name} must be nonnegative")
        return 0.0 if num == 0.0 else num
    if num <= 0.0:
        raise ValueError(f"{name} must be positive")
    return num


def _validate_required(required: Any) -> tuple[list[str], dict[str, int]]:
    if not isinstance(required, list) or not required:
        raise ValueError("required must be a nonempty list of unique strings")
    feat_to_bit: dict[str, int] = {}
    for idx, feat in enumerate(required):
        _require_nonempty_str(feat, "required feature")
        if feat in feat_to_bit:
            raise ValueError(f"duplicate required feature: {feat!r}")
        feat_to_bit[feat] = 1 << idx
    return list(required), feat_to_bit


def _validate_candidates(
    candidates: Any,
    feat_to_bit: dict[str, int],
) -> tuple[list[_Candidate], int]:
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list of dicts")

    parsed: list[tuple[str, str, str, int, float, float, list[str]]] = []
    seen_ids: set[str] = set()
    slot_to_bit: dict[str, int] = {}
    all_covered_mask = 0

    for raw in candidates:
        if not isinstance(raw, dict):
            raise ValueError("each candidate must be a dict")
        keys = set(raw.keys())
        unknown = keys - _CANDIDATE_KEYS
        if unknown:
            raise ValueError(
                f"unknown candidate keys: {sorted(repr(k) for k in unknown)}"
            )
        missing = _CANDIDATE_KEYS - keys
        if missing:
            raise ValueError(f"missing candidate keys: {sorted(missing)}")

        cid = _require_nonempty_str(raw["id"], "candidate id")
        if cid in seen_ids:
            raise ValueError(f"duplicate candidate id: {cid!r}")
        seen_ids.add(cid)

        kind = raw["kind"]
        if not isinstance(kind, str) or kind not in _VALID_KINDS:
            raise ValueError(f"invalid candidate kind for {cid!r}: {kind!r}")

        slot = _require_nonempty_str(raw["slot"], f"candidate {cid!r} slot")
        if slot not in slot_to_bit:
            slot_to_bit[slot] = 1 << len(slot_to_bit)

        covers = raw["covers"]
        if not isinstance(covers, list):
            raise ValueError(f"candidate {cid!r} covers must be a list")
        cover_mask = 0
        seen_covers: set[str] = set()
        for feat in covers:
            if not isinstance(feat, str) or feat not in feat_to_bit:
                raise ValueError(
                    f"candidate {cid!r} covers unknown feature: {feat!r}"
                )
            if feat in seen_covers:
                raise ValueError(
                    f"duplicate feature in candidate {cid!r} covers: {feat!r}"
                )
            seen_covers.add(feat)
            cover_mask |= feat_to_bit[feat]
        all_covered_mask |= cover_mask

        area = _require_float(
            raw["area"], f"candidate {cid!r} area", allow_zero=False
        )
        penalty = _require_float(
            raw["penalty"], f"candidate {cid!r} penalty", allow_zero=True
        )

        requires = raw["requires"]
        if not isinstance(requires, list):
            raise ValueError(f"candidate {cid!r} requires must be a list")
        seen_reqs: set[str] = set()
        for dep in requires:
            _require_nonempty_str(dep, f"candidate {cid!r} dependency")
            if dep == cid:
                raise ValueError(f"candidate {cid!r} cannot require itself")
            if dep in seen_reqs:
                raise ValueError(
                    f"duplicate dependency in candidate {cid!r} requires: {dep!r}"
                )
            seen_reqs.add(dep)

        parsed.append((cid, kind, slot, cover_mask, area, penalty, list(requires)))

    # Sort by id for deterministic bit assignment and combination order.
    parsed.sort(key=lambda item: item[0])
    id_to_bit: dict[str, int] = {
        item[0]: 1 << idx for idx, item in enumerate(parsed)
    }

    validated: list[_Candidate] = []
    for cid, kind, slot, cover_mask, area, penalty, requires in parsed:
        req_mask = 0
        for dep in requires:
            if dep not in id_to_bit:
                raise ValueError(
                    f"candidate {cid!r} requires unknown id: {dep!r}"
                )
            req_mask |= id_to_bit[dep]
        validated.append(
            _Candidate(
                id=cid,
                kind=kind,
                bit=id_to_bit[cid],
                slot_bit=slot_to_bit[slot],
                cover_mask=cover_mask,
                req_mask=req_mask,
                area=area,
                penalty=penalty,
            )
        )

    return validated, all_covered_mask


def _record_solution(
    top: list[tuple[tuple[int, float, float, tuple[str, ...]], dict[str, Any]]],
    rank_key: tuple[int, float, float, tuple[str, ...]],
    ids: list[str],
    penalty: float,
    area: float,
) -> None:
    if len(top) == _MAX_ALTERNATIVES and rank_key >= top[-1][0]:
        return
    top.append((rank_key, {"ids": ids, "penalty": penalty, "area": area}))
    top.sort(key=lambda item: item[0])
    if len(top) > _MAX_ALTERNATIVES:
        del top[_MAX_ALTERNATIVES:]


def _result(
    status: str,
    chosen: list[str],
    examined: int,
    alternatives: list[dict[str, Any]],
    uncovered: list[str],
) -> dict[str, Any]:
    return {
        "status": status,
        "chosen": chosen,
        "examined": examined,
        "alternatives": alternatives,
        "uncovered": uncovered,
    }


def select_views(
    required: list[str],
    candidates: list[dict[str, Any]],
    *,
    max_views: int = 3,
    max_area: float = 50000,
    budget: int = 100000,
) -> dict[str, Any]:
    """Select an optimal valid combination of views covering all required features.

    Enumerates combinations of sizes ``1..max_views`` deterministically, stopping
    after completing the smallest size that yields at least one valid solution.
    A combination is valid iff it contains exactly one ``main`` view, uses no
    duplicate slots, satisfies all ``requires`` dependencies, has total area
    ``<= max_area``, and covers every feature in ``required``.

    Valid solutions are ranked lexicographically by
    ``(view_count, total_penalty, total_area, tuple(sorted(ids)))``.

    Args:
        required: Nonempty list of unique nonempty feature identifiers.
        candidates: List of candidate view dicts with keys ``id``, ``kind``,
            ``slot``, ``covers``, ``area``, ``penalty``, and ``requires``.
        max_views: Maximum number of views allowed in a plan (``1..6``).
        max_area: Maximum total view area allowed (finite positive float).
        budget: Maximum number of combinations attempted before failing closed
            with ``status='LIMIT'`` (positive int).

    Returns:
        JSON-ready dict with keys ``status`` (``'OK'``, ``'NO_PLAN'``, or
        ``'LIMIT'``), ``chosen`` (list of IDs with the ``main`` view first),
        ``examined`` (count of attempted combinations), ``alternatives`` (up to
        three best complete solutions including ``chosen``), and ``uncovered``
        (required features absent from all candidates).

    Raises:
        ValueError: If any input argument or candidate definition is malformed.
    """
    req_list, feat_to_bit = _validate_required(required)
    max_views_i = _require_int(max_views, "max_views", min_value=1, max_value=6)
    max_area_f = _require_float(max_area, "max_area", allow_zero=False)
    budget_i = _require_int(budget, "budget", min_value=1)
    validated, all_covered_mask = _validate_candidates(candidates, feat_to_bit)

    full_cover_mask = (1 << len(req_list)) - 1
    uncovered = [
        feat for feat in req_list if not (all_covered_mask & feat_to_bit[feat])
    ]
    if uncovered:
        return _result("NO_PLAN", [], 0, [], uncovered)

    mains = [c for c in validated if c.kind == "main"]
    if not mains:
        return _result("NO_PLAN", [], 0, [], [])
    non_mains = [c for c in validated if c.kind != "main"]

    examined = 0
    max_k = min(max_views_i, 1 + len(non_mains))
    top: list[
        tuple[tuple[int, float, float, tuple[str, ...]], dict[str, Any]]
    ] = []

    for k in range(1, max_k + 1):
        for main in mains:
            if k == 1:
                if examined >= budget_i:
                    return _result("LIMIT", [], examined, [], [])
                examined += 1
                if (
                    main.cover_mask == full_cover_mask
                    and main.req_mask == 0
                    and main.area <= max_area_f
                ):
                    _record_solution(
                        top,
                        (1, main.penalty, main.area, (main.id,)),
                        [main.id],
                        main.penalty,
                        main.area,
                    )
                continue

            for rest in combinations(non_mains, k - 1):
                if examined >= budget_i:
                    return _result("LIMIT", [], examined, [], [])
                examined += 1

                cover_mask = main.cover_mask
                sel_mask = main.bit
                req_mask = main.req_mask
                slot_mask = main.slot_bit
                slot_conflict = False
                for cand in rest:
                    if slot_mask & cand.slot_bit:
                        slot_conflict = True
                        break
                    slot_mask |= cand.slot_bit
                    cover_mask |= cand.cover_mask
                    sel_mask |= cand.bit
                    req_mask |= cand.req_mask

                if (
                    slot_conflict
                    or cover_mask != full_cover_mask
                    or (req_mask & ~sel_mask)
                ):
                    continue

                total_area = math.fsum((main.area, *(c.area for c in rest)))
                if total_area > max_area_f:
                    continue

                total_penalty = math.fsum(
                    (main.penalty, *(c.penalty for c in rest))
                )
                ids_main_first = [main.id, *(c.id for c in rest)]
                rank_key = (
                    k,
                    total_penalty,
                    total_area,
                    tuple(sorted(ids_main_first)),
                )
                _record_solution(
                    top, rank_key, ids_main_first, total_penalty, total_area
                )

        if top:
            alternatives = [entry for _, entry in top]
            return _result(
                "OK", list(alternatives[0]["ids"]), examined, alternatives, []
            )

    return _result("NO_PLAN", [], examined, [], [])
