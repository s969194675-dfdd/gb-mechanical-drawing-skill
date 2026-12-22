"""Trace first-visible assembly geometry on triangular meshes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
import numpy as np

_EPS, _BARY_EPS, _ORTHO_EPS = 1e-12, 1e-9, 1e-6


def _vec3(value: Any, name: str) -> np.ndarray:
    if np.asarray(value).dtype.kind not in "iuf":
        raise ValueError(f"{name} must contain numbers")
    arr = np.asarray(value, dtype=np.float64)
    if arr.shape != (3,) or not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} must be a finite 3D vector")
    return arr


def _unit3(value: Any, name: str) -> np.ndarray:
    arr = _vec3(value, name)
    scale = float(np.max(np.abs(arr)))
    if scale <= _EPS:
        raise ValueError(f"{name} must be non-zero")
    scaled = arr / scale
    return scaled / float(np.linalg.norm(scaled))


def _scalar(value: Any, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"{name} must be a real number")
    val = float(value)
    if not np.isfinite(val) or (val <= 0.0 if positive else val < 0.0):
        raise ValueError(f"{name} out of valid range")
    return val


class MeshScene:
    def __init__(self, instances: Mapping[str, Any]) -> None:
        if not isinstance(instances, Mapping) or not instances:
            raise ValueError("instances must be a nonempty mapping")
        self._ids: list[str] = []
        self._meshes: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        self.aabbs: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        bmins, bmaxs = [], []
        for inst_id, raw_tris in instances.items():
            if not isinstance(inst_id, str) or not inst_id.strip():
                raise ValueError("instance ids must be nonempty strings")
            if np.asarray(raw_tris).dtype.kind not in "iuf":
                raise ValueError(f"{inst_id!r} requires numeric triangles")
            tris = np.asarray(raw_tris, dtype=np.float64)
            if tris.ndim != 3 or tris.shape[1:] != (3, 3) or tris.shape[0] == 0:
                raise ValueError(f"{inst_id!r} must have nonempty shape (N, 3, 3)")
            if not np.all(np.isfinite(tris)):
                raise ValueError(f"{inst_id!r} contains non-finite values")
            v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
            area2 = np.linalg.norm(np.cross(e1, e2), axis=1)
            keep = (area2 > 1e-15) & (
                area2 > _EPS * np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1)
            )
            if not np.any(keep):
                raise ValueError(f"{inst_id!r} has no usable facets")
            kept = tris[keep]
            bmin, bmax = kept.min(axis=(0, 1)), kept.max(axis=(0, 1))
            self._ids.append(inst_id)
            self._meshes.append((v0[keep], e1[keep], e2[keep], area2[keep]))
            self.aabbs[inst_id] = (bmin, bmax)
            bmins.append(bmin)
            bmaxs.append(bmax)
        self._bmin = np.asarray(bmins, dtype=np.float64).reshape(-1, 3)
        self._bmax = np.asarray(bmaxs, dtype=np.float64).reshape(-1, 3)

    def _cull_aabbs(
        self, origin: np.ndarray, direction: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        n = len(self._ids)
        if n == 0:
            return np.empty(0, dtype=np.intp), np.empty(0, dtype=np.float64)
        tmin, tmax = np.full(n, -np.inf), np.full(n, np.inf)
        hit = np.ones(n, dtype=bool)
        for ax in range(3):
            da, oa = float(direction[ax]), float(origin[ax])
            b0, b1 = self._bmin[:, ax], self._bmax[:, ax]
            if abs(da) <= 1e-15:
                hit &= (oa >= b0 - _EPS) & (oa <= b1 + _EPS)
            else:
                t0, t1 = (b0 - oa) / da, (b1 - oa) / da
                tmin = np.maximum(tmin, np.minimum(t0, t1))
                tmax = np.minimum(tmax, np.maximum(t0, t1))
        hit &= (tmax >= -_EPS) & (tmax >= tmin - _EPS)
        idxs = np.flatnonzero(hit)
        t_enter = np.maximum(tmin[idxs], 0.0)
        order = np.argsort(t_enter, kind="mergesort")
        return idxs[order], t_enter[order]

    def _intersect_instance(
        self, idx: int, origin: np.ndarray, direction: np.ndarray
    ) -> float | None:
        v0, e1, e2, area2 = self._meshes[idx]
        pvec = np.cross(direction, e2)
        det = np.einsum("ij,ij->i", e1, pvec)
        mask = np.abs(det) > (_EPS * area2)
        if not np.any(mask):
            return None
        inv_det, tvec = 1.0 / det[mask], origin - v0[mask]
        u = np.einsum("ij,ij->i", tvec, pvec[mask]) * inv_det
        u_ok = (u >= -_BARY_EPS) & (u <= 1.0 + _BARY_EPS)
        if not np.any(u_ok):
            return None
        inv_det, tvec, u = inv_det[u_ok], tvec[u_ok], u[u_ok]
        qvec = np.cross(tvec, e1[mask][u_ok])
        v = (qvec @ direction) * inv_det
        v_ok = (v >= -_BARY_EPS) & ((u + v) <= 1.0 + _BARY_EPS)
        if not np.any(v_ok):
            return None
        t = np.einsum("ij,ij->i", e2[mask][u_ok][v_ok], qvec[v_ok]) * inv_det[v_ok]
        t = t[t >= 0.0]
        return float(np.min(t)) if t.size else None

    def first_hit(self, origin: Any, direction: Any, *, depth_tol: float = 0.05) -> dict[str, Any]:
        orig, unit_dir = _vec3(origin, "origin"), _unit3(direction, "direction")
        tol = _scalar(depth_tol, "depth_tol")
        idxs, t_enter = self._cull_aabbs(orig, unit_dir)
        best_t, hits = np.inf, []
        for idx, te in zip(idxs, t_enter):
            if te > best_t + tol + _BARY_EPS:
                break
            t_hit = self._intersect_instance(int(idx), orig, unit_dir)
            if t_hit is not None:
                hits.append((t_hit, self._ids[int(idx)]))
                if t_hit < best_t:
                    best_t = t_hit
        if not hits:
            return {"status": "MISS", "owner": None, "candidates": [], "depth": None, "point": None}
        candidates = [iid for _, iid in sorted((t, iid) for t, iid in hits if t <= best_t + tol)]
        depth = 0.0 if best_t == 0.0 else float(best_t)
        pt = orig + depth * unit_dir
        unique = len(candidates) == 1
        return {
            "status": "HIT" if unique else "AMBIGUOUS",
            "owner": candidates[0] if unique else None,
            "candidates": candidates,
            "depth": depth,
            "point": [float(pt[0]), float(pt[1]), float(pt[2])],
        }

    def probe(
        self,
        origin: Any,
        direction: Any,
        right: Any,
        up: Any,
        *,
        radius: float = 0.2,
        depth_tol: float = 0.05,
    ) -> dict[str, Any]:
        orig = _vec3(origin, "origin")
        d, r, u = _unit3(direction, "direction"), _unit3(right, "right"), _unit3(up, "up")
        rad, tol = _scalar(radius, "radius", positive=True), _scalar(depth_tol, "depth_tol")
        if max(abs(float(d @ r)), abs(float(d @ u)), abs(float(r @ u))) > _ORTHO_EPS:
            raise ValueError("direction, right, and up must form an orthogonal frame")
        offsets = (orig, orig + rad * r, orig - rad * r, orig + rad * u, orig - rad * u)
        samples = [self.first_hit(pos, d, depth_tol=tol) for pos in offsets]
        statuses = [s["status"] for s in samples]
        if all(st == "HIT" for st in statuses) and len({s["owner"] for s in samples}) == 1:
            return {"status": "HIT", "owner": samples[0]["owner"], "samples": samples}
        if all(st == "MISS" for st in statuses):
            return {"status": "MISS", "owner": None, "samples": samples}
        return {"status": "AMBIGUOUS", "owner": None, "samples": samples}
