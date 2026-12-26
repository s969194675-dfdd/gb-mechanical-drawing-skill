"""Create a draft and compare a proposed layer map against real DXF evidence."""
import argparse
from collections import Counter
from _common import sha as digest, strict_json
import json
from pathlib import Path
import sys

import drawing_profile as dp
import sheet_normalize as sn


def encode(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save_new(path, text):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def sample(path, layout=None):
    path = Path(path)
    if path.suffix.lower() != ".dxf":
        raise ValueError("expected a DXF sample")
    norm = sn.prepare_dxf(path, layout_name=layout)
    if not norm.entities:
        raise ValueError("no DXF entities")
    auto = dp.bind_profile("auto", norm.tables, norm.entities)
    return norm, auto


def coverage(norm, profile):
    sheet = dp.normalize_sheet(norm.entities, profile, layer_table=dp.parse_layer_table(norm.tables))
    return dict(counts=sheet.role_counts, unaudited_roles=sheet.unaudited_roles,
                visible=sheet.visible_count)


def draft(path, layout=None):
    norm, auto = sample(path, layout)
    layers = auto.raw_layers
    spec = dict(schema=1, name="custom", case_sensitive=auto.case_sensitive, layers=layers,
                titleblock=auto.titleblock, paper_edge_layers=sorted(auto.paper_edge_matcher.exact),
                exempt_layers=sorted(auto.exempt_matcher.exact),
                allowed_lineweights=sorted(auto.allowed_lineweights),
                dxf_contour_lineweights=sorted(auto.dxf_contour_lineweights),
                pdf_contour_width_mm=auto.pdf_contour_width_mm)
    return dict(schema=1, approval="DRAFT", map=spec,
                guidance="核对各角色、标题栏及线宽。混合图层请保留 auto。确认后用 profile_setup.py export。",
                evidence=dict(sha256=digest(path), inference=auto.summary(),
                              entity_types=dict(Counter(e["kind"] for e in norm.entities)),
                              coverage=coverage(norm, auto), normalization=norm.summary()))


def compare(path, mapping, layout=None):
    norm, auto = sample(path, layout)
    raw = strict_json(mapping)
    wrapped = isinstance(raw, dict) and "approval" in raw
    if wrapped and (set(raw) != {"schema", "approval", "map", "guidance", "evidence"}
                    or type(raw["schema"]) is not int or raw["schema"] != 1
                    or raw["approval"] != "DRAFT" or not isinstance(raw["evidence"], dict)
                    or set(raw["evidence"]) != {"sha256", "inference", "entity_types", "coverage", "normalization"}):
        raise ValueError("invalid profile draft")
    spec = raw["map"] if wrapped else raw
    profile = dp.profile_from_spec(spec)
    if wrapped:
        if set(spec.get("layers", {})) != set(dp.ROLES):
            raise ValueError("retain all role keys in the draft")
        if any(not isinstance(v, (str, list)) for v in spec["layers"].values()):
            raise ValueError("layer names must be strings or lists")
    before = coverage(norm, auto)
    after = coverage(norm, profile)
    lost = sorted(k for k, count in before["counts"].items() if after["counts"].get(k, 0) < count)
    blockers = []
    if auto.entity_role_rules or (wrapped and raw["evidence"]["inference"]["by_entity_mode"]):
        blockers.append("BY_ENTITY_USE_AUTO")
    if auto.is_partial or (wrapped and raw["evidence"]["inference"]["partial_profile"]):
        blockers.append("PARTIAL_AUTO_PROFILE")
    if not after["counts"].get("contour"):
        blockers.append("NO_CONTOUR")
    if lost:
        blockers.append("LOST_ROLES")
    ltab = dp.parse_layer_table(norm.tables)
    names = set(ltab) | {str(dp.get_tag(e["tags"], 8, "0") or "0") for e in norm.entities}
    conflicts = sorted(name for name in names if sum(
        profile.layer_has_role(name, role) for role in dp.ROLES) > 1)
    if conflicts:
        blockers.append("AMBIGUOUS_LAYERS")
    return spec, dict(status="REVIEW" if blockers else "COMPARED", draft=wrapped,
                      auto=before, proposed=after, conflicts=conflicts, lost=lost,
                      blockers=blockers, sample_sha256=digest(path))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["validate", "compare", "export"])
    ap.add_argument("mapping", type=Path)
    ap.add_argument("--sample", type=Path, required=True)
    ap.add_argument("--layout-name")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--confirm-reviewed", action="store_true")
    args = ap.parse_args()
    try:
        spec, result = compare(args.sample, args.mapping, args.layout_name)
        if args.action == "export":
            if args.out and args.out.suffix.lower() != ".json":
                raise ValueError("profile export expects .json")
            if not (args.confirm_reviewed and args.out and result["draft"]):
                raise ValueError("export requires a DRAFT, --out and --confirm-reviewed")
            # Comparison across samples is useful. Export requires the original
            # layout and independently reconstructed evidence, ignoring map edits.
            source = strict_json(args.mapping)
            original = draft(args.sample, args.layout_name)
            if (source["map"] != spec or json.dumps(source["evidence"], sort_keys=True) !=
                    json.dumps(original["evidence"], sort_keys=True)):
                raise ValueError("draft evidence differs from original sample or layout")
            if not result["blockers"]:
                save_new(args.out, encode(spec))
                result["status"] = "EXPORTED"
        elif args.out or args.confirm_reviewed:
            raise ValueError("use export to write a reviewed profile")
        elif args.action == "validate":
            result.pop("auto")
        print(encode(result), end="")
        return int(bool(result["blockers"]))
    except Exception as exc:
        print(encode(dict(status="ERROR", error=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
