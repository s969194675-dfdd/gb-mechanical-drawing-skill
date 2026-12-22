"""Read-only assembly leader visibility replay on triangular meshes. All lengths in mm."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath

import numpy as np
from _common import pinned, read_json as _read_json, require
from mesh_visibility import MeshScene

VIEWS = ("FRONT", "LEFT", "TOP")
RADIUS = 0.5
DEPTH_TOL = 0.05


def _view_transform(view_inserts, view, prefix=""):
    key = f"{prefix}{view}"
    if key in view_inserts:
        return view_inserts[key]
    for k, v in view_inserts.items():
        if k.upper().endswith("_" + view.upper()) or k.upper() == view.upper():
            return v
    raise KeyError(f"missing view insert for {view!r}")


def camera(row, projection_manifest, view, u, v, *, view_prefix=""):
    """Invert nested assembly and sheet view transforms; retain signed view axes."""
    x, y, scale = _view_transform(row["view_inserts"], view, prefix=view_prefix)
    groups = projection_manifest["projection_groups"]
    mat = groups[VIEWS.index(view)]["views"][0]["assembly_to_view"]
    right, up, eye = np.array(mat[:9]).reshape(3, 3).T
    require(np.allclose(np.cross(right, up), eye), "inconsistent view axes")
    du, dv = ((np.array([u, v]) - [x, y]) / scale - np.array(mat[9:11]) * 1000) / mat[12]
    center = np.round(du * right + dv * up, 5)
    return center + eye * 4000, -eye, right, up


def shortlist(parts, origin, direction, radius=RADIUS):
    axes = np.flatnonzero(direction == 0)
    require(len(axes) == 2, "only principal views supported by this shortlist")
    for c in parts:
        b = c["bounds_mm"]
        if all(b[k] - radius <= origin[k] <= b[k + 3] + radius for k in axes):
            yield c


def load_scene(mesh_dir, parts, sources, receipt_name="assembly_meshes.json", cache_name="assembly_surface.npz",
               receipt_sha=None):
    mesh_dir = Path(mesh_dir).resolve()
    receipt = _read_json(pinned(mesh_dir, receipt_name, receipt_sha)) if receipt_sha else _read_json(mesh_dir / receipt_name)
    cache = pinned(mesh_dir, cache_name, receipt["mesh_sha256"])
    local, scene = {}, {}
    with np.load(cache, allow_pickle=False) as mesh:
        for r in receipt["documents"]:
            tris = mesh[r["key"]]
            require(
                r.get("readonly", True)
                and r["solid_bodies"] > 0
                and tris.shape == (r["triangles"], 3, 3)
                and hashlib.sha256(tris.tobytes()).hexdigest() == r["hash"],
                "bad mesh or incomplete extraction",
            )
            local[r["file"]] = r, tris.astype(float) * 1000
    worst_inset = 0.0
    for c in parts.values():
        file = PureWindowsPath(c["path"]).name
        require(file in local, "missing candidate mesh " + file)
        r, tris = local[file]
        if sources and file in sources:
            require(r["source_hash"] == sources[file] and r["config"] == c["configuration"], "model or config changed")
        m = np.array(c["transform"])
        world = tris @ m[:9].reshape(3, 3) * m[12] + m[9:12] * 1000
        b = c["bounds_mm"]
        inset = np.r_[world.min(axis=(0, 1)) - b[:3], b[3:] - world.max(axis=(0, 1))]
        require(inset.min() >= -0.01, "mesh escaped source bounds " + c["instance"])
        worst_inset = max(worst_inset, float(inset.max()))
        scene[c["instance"]] = world
    return scene, dict(
        version=receipt.get("revision"),
        distinct_files=len(local),
        triangles=sum(len(tris) for _, tris in local.values()),
        max_bounds_inset_mm=worst_inset,
    )


def assess(scene, meshes, parts, target, frame, *, radius=RADIUS, depth_tol=DEPTH_TOL):
    def matches(name):
        group = target.get("allowed_group")
        return bool(
            (group and name.startswith(group + "/"))
            or PureWindowsPath(parts[name]["path"]).stem in target["allowed_part_stems"]
        )

    subset = {name: m for name, m in meshes.items() if matches(name)}
    require(subset, "no registered intended target")
    center = MeshScene(subset).first_hit(*frame[:2], depth_tol=depth_tol)
    ray = scene.probe(*frame, radius=radius, depth_tol=depth_tol)
    status = ray["status"]
    first = ray["samples"][0]
    if status == "HIT":
        if matches(ray["owner"]):
            status = "MATCH"
        elif center["depth"] is not None and center["depth"] > first["depth"] + depth_tol:
            status = "OCCLUDED"
        else:
            status = "OTHER"
    gap = None
    if center["status"] == "MISS":
        origin, _, right, up = frame
        xy = (np.concatenate(list(subset.values())) - origin) @ np.stack((right, up), axis=1)
        delta = np.roll(xy, -1, axis=1) - xy
        den = np.sum(delta ** 2, axis=2)
        num = -np.sum(xy * delta, axis=2)
        t = np.clip(np.divide(num, den, out=np.zeros_like(num), where=den > 0), 0, 1)
        gap = float(np.min(np.linalg.norm(xy + t[..., None] * delta, axis=2)))
    return dict(
        status=status,
        first=first,
        target_only=center,
        model_gap_mm=gap,
        offsets=[dict(status=p["status"], owner=p["owner"]) for p in ray["samples"][1:]],
    )


def replay_scene(row, projection_manifest, pose, targets, meshes, parts_by_instance, *,
                 radius=RADIUS, depth_tol=DEPTH_TOL, view_prefix=""):
    """Evaluate leader targets directly against in-memory world-space triangle meshes."""
    leaders = row["leaders"]["rows"]
    scene = MeshScene(meshes)
    rows, proposals = [], []
    for info, t in zip(leaders, targets, strict=True):
        i, name, _, u, v, marker = info
        require(i == t["item"], "wrong target sequence")
        for original in ([True, False] if "proposal" in t else [True]):
            view, x, y = (t["view"], u, v) if original else t["proposal"]
            frame = camera(row, projection_manifest, view, x, y, view_prefix=view_prefix)
            record = dict(item=i, name=name, marker=marker, view=view, paper_mm=[x, y])
            record.update(assess(scene, meshes, parts_by_instance, t, frame, radius=radius, depth_tol=depth_tol))
            (rows if original else proposals).append(record)
    review = {str(rec["item"]): rec["status"] for rec in rows if rec["status"] != "MATCH"}
    return dict(
        status="REVIEW" if review else "SAMPLED_MATCH",
        review=review,
        count=len(rows),
        matched=len(rows) - len(review),
        offset_mm=radius,
        depth_tolerance_mm=depth_tol,
        rows=rows,
        proposed_only=proposals,
    )


def prepare(root, manifest_path, projection_manifest_path, pose_path, targets_path, sheet,
            *, verify_source_hashes=True):
    root = Path(root).resolve()
    spec = _read_json(manifest_path)
    row = next(r for r in spec["sheets"] if r["drawing_no"].upper() == sheet.upper())
    targets = _read_json(targets_path)
    pose_doc = _read_json(pose_path)
    pose = pose_doc["poses"][0] if "poses" in pose_doc else pose_doc
    pm = _read_json(projection_manifest_path)
    sources = {}
    if verify_source_hashes:
        for src in pm.get("source_integrity", {}).get("source_files", []):
            p = pinned(root, src["path"], src["expected_sha256"])
            require(p.name not in sources, "ambiguous model name")
            sources[p.name] = src["expected_sha256"]
    parts = [c for c in pose["components"] if c["suppression"] and not c["hidden"] and c["document_type"] == 1]
    require(
        len(parts) == pose.get("visible_solid_instances_measured", len(parts))
        and not pose.get("unmeasured_visible_parts")
        and not pose.get("unresolved_active_instances"),
        "incomplete pose",
    )
    return row, targets, pose, pm, sources, parts


def replay(root, manifest_path, projection_manifest_path, pose_path, targets_path, mesh_dir, sheet,
           *, receipt_name="assembly_meshes.json", cache_name="assembly_surface.npz", summary=False):
    row, targets, _, pm, sources, parts = prepare(
        root, manifest_path, projection_manifest_path, pose_path, targets_path, sheet
    )
    leaders = row["leaders"]["rows"]
    selected = {}
    for info, t in zip(leaders, targets, strict=True):
        i, _, _, u, v, _ = info
        require(i == t["item"], "wrong target sequence")
        for original in ([True, False] if "proposal" in t else [True]):
            view, x, y = (t["view"], u, v) if original else t["proposal"]
            frame = camera(row, pm, view, x, y)
            selected.update({c["instance"]: c for c in shortlist(parts, *frame[:2])})
    meshes, meta = load_scene(mesh_dir, selected, sources, receipt_name=receipt_name, cache_name=cache_name)
    data = replay_scene(row, pm, None, targets, meshes, selected)
    data.update(sources=len(sources), visible_instances=len(parts),
                candidates_including_proposals=len(meshes), mesh=meta)
    if summary:
        data.pop("rows")
        data["proposal_results"] = {r["item"]: r["status"] for r in data.pop("proposed_only")}
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path, help="Project root for resolving source model paths")
    ap.add_argument("--manifest", type=Path, required=True, help="Release manifest JSON")
    ap.add_argument("--projection-manifest", type=Path, required=True, help="3D projection manifest JSON")
    ap.add_argument("--pose", type=Path, required=True, help="Assembly pose readback JSON")
    ap.add_argument("--targets", type=Path, required=True, help="Leader target mapping JSON")
    ap.add_argument("--mesh-dir", type=Path, required=True, help="Directory containing mesh receipt & npz cache")
    ap.add_argument("--sheet", required=True, help="Assembly drawing number (e.g. GB-A01)")
    ap.add_argument("--receipt-name", default="assembly_meshes.json")
    ap.add_argument("--cache-name", default="assembly_surface.npz")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()
    try:
        data = replay(
            args.root, args.manifest, args.projection_manifest, args.pose,
            args.targets, args.mesh_dir, args.sheet,
            receipt_name=args.receipt_name, cache_name=args.cache_name, summary=args.summary,
        )
    except (ValueError, OSError, KeyError, TypeError, IndexError, StopIteration) as e:
        print(json.dumps(dict(status="UNVERIFIED", reason=str(e)), ensure_ascii=False))
        return 2
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    return int(bool(data["review"]))


if __name__ == "__main__":
    raise SystemExit(main())
