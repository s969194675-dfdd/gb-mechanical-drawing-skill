"""Find visible contact candidates on projected lines and 3D triangle meshes. Read only."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path, PureWindowsPath

import numpy as np
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree
from _common import pinned
import assembly_visibility as vis
import audit_gb_drawing as audit
from mesh_visibility import MeshScene


def contacts(lines, center, reach, *, dot=False):
    """Yield nearest distinct dot interiors or line contacts plus their inward normals."""
    if not lines or not (0 < reach <= 100):
        raise ValueError("expected projected lines and a bounded search radius")
    c = Point(center)
    tree = STRtree(lines)
    if dot:
        steps = int(reach / 0.25)
        offsets = [
            (x, y)
            for x in range(-steps, steps + 1)
            for y in range(-steps, steps + 1)
            if x * x + y * y <= steps * steps
        ]
        for x, y in sorted(offsets, key=lambda p: (p[0] ** 2 + p[1] ** 2, abs(p[0]), -p[1])):
            pt = Point(c.x + x * 0.25, c.y + y * 0.25)
            if pt.distance(lines[tree.nearest(pt)]) >= 0.95:
                yield np.array(pt.coords[0]), None
        return
    found = {}
    for idx in tree.query(c, predicate="dwithin", distance=reach):
        line = lines[idx]
        if line.length < 1.2 or len(line.coords) != 2:
            continue
        a, b = np.array(line.coords)
        tangent = (b - a) / line.length
        normal = np.array([-tangent[1], tangent[0]])
        for ds in (0, 1, -1, 2, -2, 4, -4):
            d = line.project(c) + ds
            if not 0.5 <= d <= line.length - 0.5:
                continue
            p = a + d * tangent
            if math.dist(p, center) <= reach:
                for n in (normal, -normal):
                    found[tuple(np.round(np.r_[p, n], 6))] = (p, n)
    for _, pair in sorted(found.items(), key=lambda v: (round(math.dist(v[1][0], center), 5), v[0])):
        yield pair


def view_lines(root, row, pm, view):
    group = pm["projection_groups"][vis.VIEWS.index(view)]
    path = pinned(root, group["dxf"], group["dxf_sha256"])
    x, y, k = vis._view_transform(row["view_inserts"], view)
    result = []
    for e in audit.parse_dxf(path)[1]:
        if e["kind"] != "LINE":
            continue
        pts = [
            (x + k * float(audit.get_tag(e["tags"], j)), y + k * float(audit.get_tag(e["tags"], j + 10)))
            for j in (10, 11)
        ]
        if math.dist(*pts) > 1e-6:
            result.append(LineString(pts))
    return result


def samples(p, inward):
    if inward is None:
        return [p] + [
            p + r * np.array([math.cos(t * math.pi / 8), math.sin(t * math.pi / 8)])
            for r in (0.45, 0.9)
            for t in range(16)
        ]
    along = np.array([-inward[1], inward[0]])
    return [p + u * inward + v * along for u in (0.002, 0.08, 0.20, 0.32) for v in (0, -0.12, 0.12)]


def find_one(mesh_dir, row, pm, sources, parts, target, view, center, reach, dot, lines, *,
             receipt_name="assembly_meshes.json", cache_name="assembly_surface.npz", budget=60):
    tried, reasons, scenes = 0, Counter(), {}

    def matches(c):
        return bool(
            (target.get("allowed_group") and c["instance"].startswith(target["allowed_group"] + "/"))
            or PureWindowsPath(c["path"]).stem in target["allowed_part_stems"]
        )

    def camera(p):
        return vis.camera(row, pm, view, *p)

    _, direction, _, _ = camera(center)
    boxes = np.array([c["bounds_mm"] for c in parts])
    axes = np.flatnonzero(direction == 0)
    low, high = boxes[:, axes], boxes[:, axes + 3]
    receipt_path = Path(mesh_dir).resolve() / receipt_name
    docs = json.loads(receipt_path.read_text("utf-8-sig"))["documents"]
    available = {r["file"] for r in docs}
    for point, inward in contacts(lines, center, reach, dot=dot):
        if tried >= budget:
            return dict(status="LIMIT", tried=tried, rejected=dict(reasons))
        tried += 1
        offsets = samples(point, inward)
        if not dot:
            offsets.append(point - 0.002 * inward)
        origins = np.array([camera(p)[0] for p in offsets])
        xy = origins[:, axes]
        mask = np.all((low <= xy.max(axis=0) + 0.01) & (high >= xy.min(axis=0) - 0.01), axis=1)
        key = tuple(np.flatnonzero(mask))
        subset = {parts[i]["instance"]: parts[i] for i in key}
        if not any(matches(c) for c in subset.values()):
            reasons["outside_target"] += 1
            continue
        if any(PureWindowsPath(c["path"]).name not in available for c in subset.values()):
            reasons["missing_mesh"] += 1
            continue
        if key not in scenes:
            meshes, _ = vis.load_scene(
                mesh_dir, subset, sources, receipt_name=receipt_name, cache_name=cache_name
            )
            scenes[key] = MeshScene(meshes)
        scene = scenes[key]
        owner = None
        for origin in (origins if dot else origins[:-1]):
            hit = scene.first_hit(origin, direction)
            if hit["status"] != "HIT" or not matches(subset[hit["owner"]]) or (owner and hit["owner"] != owner):
                reasons["occluded_or_unstable"] += 1
                break
            owner = hit["owner"]
        else:
            if not dot:
                outside = scene.first_hit(origins[-1], direction)
                if outside["status"] == "AMBIGUOUS" or outside["owner"] == owner:
                    reasons["not_an_edge"] += 1
                    continue
            return dict(
                status="CANDIDATE",
                view=view,
                paper_mm=point.tolist(),
                instance=owner,
                inward=None if dot else inward.tolist(),
                samples=len(origins),
                tried=tried,
                rejected=dict(reasons),
                marker="dot" if dot else "arrow",
            )
    return dict(status="NO_VERIFIED_POINT", tried=tried, rejected=dict(reasons))


def search_items(root, manifest_path, projection_manifest_path, pose_path, targets_path, mesh_dir, sheet,
                 items=None, reach=2.5, receipt_name="assembly_meshes.json", cache_name="assembly_surface.npz"):
    root = Path(root).resolve()
    row, targets, _, pm, sources, parts = vis.prepare(
        root, manifest_path, projection_manifest_path, pose_path, targets_path, sheet
    )
    selected_items = set(items) if items else {t["item"] for t in targets}
    views_needed = {t["view"] for t in targets if t["item"] in selected_items}
    lines = {v: view_lines(root, row, pm, v) for v in views_needed}
    result = []
    for t in targets:
        i = t["item"]
        if i not in selected_items:
            continue
        _, name, _, x, y, mark = row["leaders"]["rows"][i - 1]
        v = t["view"]
        attempts = [
            find_one(
                mesh_dir, row, pm, sources, parts, t, v, (x, y), reach, mark == "dot", lines[v],
                receipt_name=receipt_name, cache_name=cache_name,
            )
        ]
        result.append(dict(item=i, name=name, original_mm=[x, y], attempts=attempts))
    status = "CANDIDATES_ONLY" if result and all(r["attempts"][-1]["status"] == "CANDIDATE" for r in result) else "REVIEW"
    return dict(status=status, rows=result)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--projection-manifest", type=Path, required=True)
    ap.add_argument("--pose", type=Path, required=True)
    ap.add_argument("--targets", type=Path, required=True)
    ap.add_argument("--mesh-dir", type=Path, required=True)
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--items", type=int, nargs="*", default=None)
    ap.add_argument("--reach", type=float, default=2.5)
    ap.add_argument("--receipt-name", default="assembly_meshes.json")
    ap.add_argument("--cache-name", default="assembly_surface.npz")
    args = ap.parse_args()
    try:
        result = search_items(
            args.root, args.manifest, args.projection_manifest, args.pose,
            args.targets, args.mesh_dir, args.sheet,
            items=args.items, reach=args.reach,
            receipt_name=args.receipt_name, cache_name=args.cache_name,
        )
    except (ValueError, OSError, KeyError, TypeError, IndexError, StopIteration) as exc:
        print(json.dumps(dict(status="UNVERIFIED", reason=str(exc)), ensure_ascii=False))
        raise SystemExit(2)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    raise SystemExit(int(result["status"] != "CANDIDATES_ONLY"))
