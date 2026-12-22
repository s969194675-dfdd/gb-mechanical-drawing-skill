"""Check selected frozen design characteristics across source evidence, DXF and PDF."""
from _common import read_json as _read_json, require as _require
import argparse
import json
import math
import re
from decimal import Decimal
from pathlib import Path, PureWindowsPath

import fitz
from release_gate import (ANNOT_HIDDEN, INK_LIMIT, PRINT_DPI, audit, sha256)

EPS_MM = 1e-6        # Readback/cross-calculation only; not a fit or design allowance.
SOURCE_DECIMALS_MM = 9  # Normalize float extraction noise; interval arithmetic is decimal.
EPS_DIR = 1e-8       # Axis and dimension-scale float comparisons.
PDF_EPS_PT = 0.5     # Bounding-box reread precision, not a print or part tolerance.
STACK = re.compile(r"(%%c)?<>\{\\H\d+(?:\.\d+)?x;\\S([+-]?\d+(?:\.\d+)?)\^\s*([+-]?\d+(?:\.\d+)?);\}", re.I)


# Optional caller-supplied dict of {feature_id: locator_tuple} pins features independently of manifests.


class MissingEvidence(ValueError):
    pass


def near(a, b, tol=EPS_MM):
    return math.isclose(float(a), float(b), rel_tol=0, abs_tol=tol)


def require(ok,message):
    _require(ok,message,MissingEvidence)


def pinned_file(root, rel, digest):
    root_path = Path(root).resolve()
    path = (root_path / rel).resolve()
    require(path.is_relative_to(root_path) and not Path(rel).is_absolute(),
            "evidence must be relative and inside the project")
    require(path.is_file() and sha256(path) == digest,
            f"missing or changed fingerprint: {rel}")
    return path


def pick(rows, field, value):
    hits = [r for r in rows if r.get(field) == value]
    require(len(hits) == 1, f"expected one {field}={value!r}, found {len(hits)}")
    return hits[0]


def is_z(v):
    return len(v) == 3 and near(v[0], 0, EPS_DIR) and near(v[1], 0, EPS_DIR) and near(abs(v[2]), 1, EPS_DIR)


def verify_locator(row, pinned_locators=None):
    if pinned_locators is None:
        return
    s, d, p = row["source"], row["dxf"], row["pdf"]
    found = (row["drawing_no"], row["view"], s["kind"], tuple(s["faces"]),
             d["handle"], d["kind"], tuple(p["bbox_rotated_pt"]))
    require(s["body"] == 0 and row["id"] in pinned_locators
            and found == tuple(pinned_locators[row["id"]]),
            "feature locator is not the reviewed model/drawing/PDF mapping")


def extract_model(root, row):
    s = row["source"]
    evidence = pinned_file(root, s["evidence"], s["evidence_sha256"])
    part = pinned_file(root, s["part"], s["part_sha256"])
    j = _read_json(evidence)
    require(j["drawing_no"] == row["drawing_no"] and j["sha256"] == s["part_sha256"]
            and PureWindowsPath(j["source"]).name.casefold() == part.name.casefold(),
            "source geometry is not bound to the declared part")
    if s["kind"] == "parallel_planes_z_gap":
        require(len(set(s["faces"])) == 2 and len(s["faces"]) == 2, "need two distinct faces")
        faces = [p for p in j["planes"] if p["body"] == s["body"]]
        coords = []
        for fid in s["faces"]:
            face = pick(faces, "face", fid)
            origin_m = face["parameters"]
            z = float(origin_m[5]) * 1000
            require(is_z(origin_m[:3]) and near(z, face["box_mm"][2])
                    and near(z, face["box_mm"][5]), "face plane and Z bounds do not agree")
            coords.append(z)
        value = abs(coords[1] - coords[0])
        method = "distance between selected Z planes (parameters m, cross-check face boxes mm)"
    elif s["kind"] == "centered_z_cylinder_diameter":
        require(len(s["faces"]) == 1, "need one cylinder face")
        face = pick([p for p in j["cylinders"] if p["body"] == s["body"]], "face", s["faces"][0])
        cx, cy, _ = face["origin_mm"]
        value = 2 * face["radius_mm"]
        require(is_z(face["axis"]) and near(cx, 0) and near(cy, 0)
                and near(face["box_mm"][3] - face["box_mm"][0], value),
                "cylinder axis or transverse bounds do not match the center bore")
        method = "2× cylinder radius, cross-check transverse X span"
    else:
        raise MissingEvidence("unhandled source geometry selector")
    require(math.isfinite(value) and value > 0, "invalid model dimension")
    return {"nominal_mm": round(value, SOURCE_DECIMALS_MM), "method": method, "body": s["body"], "faces": s["faces"],
            "snapshot": s["evidence"], "snapshot_sha256": s["evidence_sha256"],
            "part": s["part"], "part_sha256": s["part_sha256"],
            "fresh_native_cad_reopen": "NOT_EVALUATED"}


def extract_dxf(root, row):
    d = row["dxf"]
    path = pinned_file(root, d["path"], d["sha256"])
    table, ents = audit.parse_dxf(path)
    matches = [e["tags"] for e in ents if e["kind"] == "DIMENSION"
               and audit.get_tag(e["tags"], 5, "").upper() == d["handle"].upper()]
    require(len(matches) == 1, "DXF feature handle missing or ambiguous")
    t = matches[0]
    kind = int(audit.get_tag(t, 70, "0")) & 15
    require(kind == 0, "only the selected rotated/linear dimension encoding is supported")
    require(all(near(audit.get_tag(t, n, 0), 0) for n in (210, 220, 33, 34))
            and near(audit.get_tag(t, 230, 1), 1), "unsupported extension geometry basis")
    ep = [float(audit.get_tag(t, c)) for c in (13, 23, 14, 24)]
    require(len(d["extension_points_mm"]) == 4 and
            all(near(x, y) for x, y in zip(ep, d["extension_points_mm"])),
            "extension-line origins no longer identify the declared feature")
    angle = float(audit.get_tag(t, 50, 0))
    require(near(angle, d["angle_deg"], EPS_DIR), "dimension direction changed")
    style = pick([{"name": audit.get_tag(e["tags"], 2), "tags": e["tags"]}
                  for e in table["DIMSTYLE"]], "name", audit.get_tag(t, 3))
    scales = [float(v2) for (c1, v1), (c2, v2) in zip(t, t[1:])
              if c1 == 1070 and v1.strip() == "144" and c2 == 1040]
    require(len(scales) <= 1, "ambiguous per-dimension scale overrides")
    factor = scales[0] if scales else float(audit.get_tag(style["tags"], 144, 1))
    require(factor > 0 and near(factor, d["model_per_paper"], EPS_DIR),
            "paper-to-model conversion changed")
    radians = math.radians(angle)
    nominal = abs((ep[2] - ep[0]) * math.cos(radians) + (ep[3] - ep[1]) * math.sin(radians)) * factor
    cached = float(audit.get_tag(t, 42))
    require(near(nominal, cached) and near(nominal, d["nominal_mm"]),
            "endpoint value, DXF cache or declared nominal disagree")
    override = audit.get_tag(t, 1, "").strip()
    m = STACK.fullmatch(override)
    require(m is not None, "expected a measured nominal with signed stacked deviations")
    require(d["kind"] in ("linear_gap", "linear_display_diameter") and
            bool(m[1]) == (d["kind"] == "linear_display_diameter"), "diameter semantics disagree")
    upper, lower = float(m[2]), float(m[3])
    require(lower <= upper and near(upper, d["upper_mm"]) and near(lower, d["lower_mm"]),
            "DXF deviations disagree with the declared tolerances")
    nominal_dec = Decimal(str(d["nominal_mm"]))
    bounds = [float(nominal_dec + Decimal(deviation)) for deviation in (m[3], m[2])]
    # AutoCAD's sealed SHX annotation concatenates the two rendered deviations.
    # Construct the complete token from DXF numeric fields, preserving their decimal
    # spelling. This applies to upper/lower stacked tolerance annotations.
    nominal_text = format(nominal_dec.normalize(), "f")
    shx_token = nominal_text + m[2] + m[3]
    return {"nominal_mm": float(nominal_dec), "endpoint_nominal_mm": nominal,
            "expected_shx_compact": shx_token,
            "lower_deviation_mm": lower, "upper_deviation_mm": upper, "interval_mm": bounds,
            "handle": d["handle"], "extension_points_paper_mm": ep, "model_per_paper": factor,
            "angle_deg": angle, "override": override, "artifact": d["path"], "sha256": d["sha256"]}


def extract_pdf(root, row, dxf_evidence):
    p = row["pdf"]
    path = pinned_file(root, p["path"], p["sha256"])
    with fitz.open(str(path)) as doc:
        require(len(doc) == 1, "expected one PDF page")
        page = doc[0]
        require(page.rotation == p["rotation_deg"] and len(p["page_size_pt"]) == 2 and
                all(near(a, b, PDF_EPS_PT) for a, b in zip((page.rect.width, page.rect.height),
                    p["page_size_pt"])), "PDF page identity or orientation changed")
        expected = p["bbox_rotated_pt"]
        require(len(expected) == 4 and not fitz.Rect(expected).is_empty and
                page.rect.contains(fitz.Rect(expected)), "invalid PDF evidence region")
        candidates = []
        for a in page.annots() or ():
            bbox = a.rect * page.rotation_matrix
            if (a.type[1] == "Square" and not a.flags & ANNOT_HIDDEN and
                    all(near(i, j, PDF_EPS_PT) for i, j in zip(bbox, expected))):
                candidates.append((a.xref, a.info.get("content", "")))
        require(len(candidates) == 1, "PDF target annotation missing or ambiguous")
        xref, raw = candidates[0]
        compact = re.sub(r"\s+", "", raw)
        nominal_prefix = re.match(r"\d+(?:\.\d+)?(?=[+-])", compact)
        require(compact == p["shx_compact"] == dxf_evidence["expected_shx_compact"]
                and nominal_prefix and
                Decimal(nominal_prefix[0]) == Decimal(str(row["dxf"]["nominal_mm"])),
                f"PDF target annotation differs from DXF nominal/deviation stack: {compact!r}")
        pix = page.get_pixmap(dpi=PRINT_DPI, colorspace=fitz.csGRAY, clip=fitz.Rect(expected), annots=False)
        ink = sum(v < INK_LIMIT for v in pix.samples)
        require(ink > 0, "PDF evidence region has no ink without annotations")
    return {"page": 1, "bbox_rotated_pt": expected, "annotation_xref": xref,
            "metadata_text": raw, "visible_ink_pixels": ink, "render_dpi": PRINT_DPI,
            "artifact": p["path"], "sha256": p["sha256"],
            "scope": "pinned SHX text plus visible ink, not independent glyph OCR"}


def compare_model(model, dxf):
    lo, hi = map(lambda x: Decimal(str(x)), dxf["interval_mm"])
    value, nominal = Decimal(str(model)), Decimal(str(dxf["nominal_mm"]))
    distance = max(lo - value, value - hi, Decimal(0))
    return ("FAIL" if distance > 0 else "PASS", float(value - nominal), float(distance))


def review(root, spec, *, pinned_locators=None):
    require(isinstance(spec, dict) and type(spec.get("schema")) is int and spec["schema"] == 1
            and isinstance(spec.get("checks"), list) and
            spec["checks"] and spec.get("requirements_source"), "missing critical-check declaration")
    ids = [x["id"] for x in spec["checks"]]
    require(len(ids) == len(set(ids)), "duplicate feature ID")
    if pinned_locators is not None:
        require(set(ids) == set(pinned_locators.keys()), "required feature list omitted or changed")
    rows = []
    for row in spec["checks"]:
        result = {k: row[k] for k in ("id", "drawing_no", "feature", "view")}
        result.update(rule_id="CRITICAL_MODEL_VS_DRAWING_INTERVAL", severity="blocking",
                      readback_epsilon_mm=EPS_MM, source_decimals_mm=SOURCE_DECIMALS_MM,
                      pdf_box_reread_tolerance_pt=PDF_EPS_PT,
                      requirement_source=spec["requirements_source"])
        try:
            verify_locator(row, pinned_locators=pinned_locators)
            result["model_evidence"] = extract_model(root, row)
            result["dxf_evidence"] = extract_dxf(root, row)
            result["pdf_evidence"] = extract_pdf(root, row, result["dxf_evidence"])
        except (OSError, KeyError, TypeError, ValueError, RuntimeError, IndexError) as exc:
            result.update(status="NOT_EVALUATED", reason=str(exc))
        else:
            value = result["model_evidence"]["nominal_mm"]
            dx = result["dxf_evidence"]
            status, delta, outside = compare_model(value, dx)
            result.update(status=status, model_minus_drawing_nominal_mm=delta,
                          distance_outside_drawing_interval_mm=outside,
                          threshold={"min_inclusive_mm": dx["interval_mm"][0],
                                     "max_inclusive_mm": dx["interval_mm"][1]},
                          result_scope="archived nominal model vs drawing interval; not part inspection")
        rows.append(result)
    states = {r["status"] for r in rows}
    status = "FAIL" if "FAIL" in states else "NOT_EVALUATED" if "NOT_EVALUATED" in states else "PASS"
    return {"release": spec.get("release"), "status": status, "checks": rows}


def _normalize_locators(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or not raw:
        raise ValueError("pinned locators JSON must be a non-empty object")
    out = {}
    for key, val in raw.items():
        if not isinstance(val, (list, tuple)) or len(val) != 7:
            raise ValueError(f"invalid locator tuple for {key!r}")
        out[key] = (val[0], val[1], val[2], tuple(val[3]), val[4], val[5], tuple(val[6]))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("--pinned-locators", type=Path, default=None,
                   help="Optional JSON mapping {feature_id: [drawing_no, view, kind, faces, handle, dxf_kind, bbox]}")
    args = p.parse_args()
    try:
        pins = _normalize_locators(_read_json(args.pinned_locators)) if args.pinned_locators else None
        report = review(args.root.resolve(strict=True), _read_json(args.manifest), pinned_locators=pins)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 1 if report["status"] == "FAIL" else 2


if __name__ == "__main__":
    raise SystemExit(main())
