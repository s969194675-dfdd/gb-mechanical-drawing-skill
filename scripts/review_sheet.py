"""One DXF + sibling PDF, explicit optional evidence. Never a release verdict."""
import argparse
from drawing_fonts import parse_profile
from contextlib import ExitStack
from pathlib import Path
import sys

from _common import print_json, finite, strict_json, require
from sheet_snapshot import SheetSnapshot
import audit_gb_drawing as audit
import direct_diameter
from drawing_io import open_pdf
import drawing_profile as dp
import hole_projection
import leader_check
import pattern_projection
from profile_setup import draft, encode, save_new
from release_gate import pdf_outline_evidence
import sheet_normalize as sn
import sheet_scan

HINT = {
    "strict": "按原始审核信息复核图框、标题栏、图层、尺寸及文字。",
    "print": "核对打印样式、轮廓线宽及实际落墨，重新导出单页矢量 PDF。",
    "layout": "检查标注与图线间距、图框和禁入区，调整后重新出图。",
    "diameters": "核对圆心、直径、原生标注及两端箭头。",
    "projection": "核对视向、纸面原点、比例及缺失或多余的轮廓。",
    "model": "检查 STEP、OCP 运行环境和实体数量。",
    "patterns": "复核孔组基准、圆心、直径和打印圆。",
    "through_holes": "复核孔口与孔壁投影及虚实线。",
    "leaders": "核对引线端点、箭头及目标轮廓。",
}


def validate_checks(cfg):
    require(isinstance(cfg, dict) and cfg, "non-empty checks object required")
    allowed = {"lettering", "views", "diameters", "scale", "patterns", "through_holes", "leaders",
               "plate_linear", "plate_complete", "round_dimensions", "rotation_z"}
    if "lettering" in cfg:
        from lettering_check import request
        request(cfg["lettering"])
    if "rotation_z" in cfg:
        require(cfg.get("round_dimensions") is True and "views" in cfg
                and not ({"plate_linear","plate_complete"} & cfg.keys())
                and 0 < abs(finite(cfg["rotation_z"])) <= 180,"invalid round orientation")
    if "round_dimensions" in cfg:
        require(cfg["round_dimensions"] is True, "round_dimensions must be true")
    require(not set(cfg) - allowed, "unknown checks keys")
    if "scale" in cfg:
        require("diameters" in cfg and finite(cfg["scale"]) > 0, "positive diameter scale required")
    for key in ("plate_linear", "plate_complete"):
        if key not in cfg:
            continue
        plate = cfg[key]
        if isinstance(plate,dict) and "pattern" in plate:
            require(key=="plate_complete" and plate.get("bind_view")=="top" and
                    plate["pattern"] in ("mixed","sparse","matrix","matrix_mixed"),"invalid plate pattern")
        require(isinstance(plate, dict) and set(plate) <= {"origin","scale_denom","bind_view","pattern"},
                "expected plate origin and optional scale_denom, bind_view")
        from plate_intent import _xy
        _xy(plate.get("origin"))
        if key == "plate_complete":
            require("bind_view" in plate, "plate_complete requires bind_view")
        if "bind_view" in plate:
            require(plate["bind_view"] in ("top","front"), "invalid plate binding")
        require(finite(plate.get("scale_denom",1)) > 0, "positive scale denominator required")
    for key in cfg.keys() - {"lettering","scale","plate_linear","plate_complete","round_dimensions","rotation_z"}:
        require(cfg[key] and isinstance(cfg[key], dict if key == "leaders" else list), key)
    for view in cfg.get("views", []):
        require(isinstance(view, dict) and not set(view) - {"view", "offset", "scale", "margin", "cut_at"},
                "invalid view fields")
        require(view.get("view") in ("front", "top", "left", "right"), "invalid orientation")
        xy = view.get("offset")
        require(isinstance(xy, list) and len(xy) == 2, "offset [x,y] required")
        for value in xy:
            finite(value, "offset")
        require(finite(view.get("scale")) > 0 and finite(view.get("margin", 1)) > 0, "scale/margin")
        if view.get("cut_at") is not None:
            finite(view["cut_at"], "cut_at")
    for item in cfg.get("diameters", []):
        direct_diameter._parse_target(item)
    if "leaders" in cfg:
        leader_check.validate_leaders(cfg["leaders"])
    if "through_holes" in cfg:
        hole_projection.validate_holes(cfg["through_holes"])
    for pattern in cfg.get("patterns", []):
        pattern_projection.validate_pattern(pattern)
    for key in ("patterns", "through_holes"):
        ids = [item["id"] for item in cfg.get(key, [])]
        require(len(set(ids)) == len(ids), "duplicate " + key + " id")
    return cfg


class Report:
    def __init__(self, path):
        self.findings = []
        self.checks = {k: dict(status="NOT_TESTED") for k in HINT}
        self.data = dict(schema=1, drawing=path.name, scope="SINGLE_SHEET_ONLY",
                         checks=self.checks, findings=self.findings)

    def flag(self, source, rule, message, severity="error", **detail):
        fallback = ("核对用户字体要求、文字样式、尺寸绑定与行内字体。" if source == "lettering"
                    else "核对盘件外径、中心孔、节圆、孔组、厚度及双视图证据。" if source == "round_dimensions"
                    else "分视图核对板面定位、孔组直径、厚度及打印证据。" if source == "plate_complete"
                    else "核对孔面与投影视图绑定、尺寸归属和引出路径。" if source == "plate_binding"
                    else "核对单视图矩形板的外形、孔心、尺寸端点及显示值。")
        self.findings.append(dict(source=source, rule=rule, severity=severity, message=str(message),
                                  suggestion=HINT.get(source, fallback), **detail))

    def run(self, key, probe):
        start = len(self.findings)
        try:
            result = probe()
            levels = {f["severity"] for f in self.findings[start:]}
            status = "REVIEW" if "error" in levels else "PARTIAL" if "warning" in levels else "CLEAR_SCOPED"
            self.checks[key] = dict(status=status, result=result)
            return result
        except Exception as exc:
            # Keep independent evidence even if one adapter fails (e.g. missing OCP).
            self.flag(key, "UNVERIFIED", f"{type(exc).__name__}: {exc}", "warning")
            has_error = any(row["severity"] == "error" for row in self.findings[start:])
            self.checks[key] = dict(status="REVIEW" if has_error else "UNVERIFIED")
            return None

    def finish(self):
        states = {x["status"] for x in self.checks.values()}
        errors = any(row["severity"] == "error" for row in self.findings)
        self.data["status"] = ("REVIEW" if errors or "REVIEW" in states else
                               "PARTIAL" if states & {"PARTIAL", "UNVERIFIED"} else "CLEAR_SCOPED")
        return self.data


def review(path, *, step=None, profile="auto", mapping=None, layout=None, checks=None, html=False, native_receipt=None,
           font_profile=None, caxa_compat=False):
    path = Path(path)
    require(path.suffix.lower() == ".dxf", "expected a DXF file")
    if step is not None:
        require(Path(step).is_file(), "STEP file not found")
    pdf = path.with_suffix(".pdf")
    files = dict(dxf=path, pdf=pdf, step=step, checks=checks, mapping=mapping)
    if native_receipt is not None:
        files.update(native_receipt=Path(native_receipt), dwg=path.with_suffix(".dwg"))
    snapshot = SheetSnapshot.capture(files, profile, layout)
    cfg = validate_checks(strict_json(checks)) if checks is not None else {}
    if "rotation_z" in cfg:
        from dataclasses import replace
        snapshot = replace(snapshot,rotation_z=cfg["rotation_z"])
    if font_profile is not None:
        lettering = cfg.setdefault("lettering", {"font_profile": font_profile})
        require(lettering["font_profile"] == font_profile, "conflicting font requests")
        validate_checks(cfg)
    norm, prof, layer = snapshot.normalized, snapshot.profile, snapshot.layers
    parsed = norm.tables, norm.entities
    fingerprints = dict(snapshot.fingerprints)
    r = Report(path)
    if "rotation_z" in cfg:
        r.data["rotation_z"] = cfg["rotation_z"]
    if caxa_compat or font_profile is not None:
        r.data["audit_request"] = dict(caxa_compat=caxa_compat, lettering=cfg.get("lettering"))
    r.data["text_bounds"] = "UNVERIFIED" if native_receipt is not None else "ESTIMATED"
    r.data.update(fingerprints=fingerprints, normalization=norm.summary(),
                  profile=prof.summary(), profile_status=prof.profile_status,
                  unaudited_roles=prof.unaudited_roles(norm.entities, layer_table=layer))
    with ExitStack() as stack:
        doc = None
        try:
            opened = stack.enter_context(open_pdf(pdf))
            require(opened.is_pdf and len(opened) == 1 and not opened.needs_pass, "single readable PDF required")
            doc = opened
            doc._drawing_paths = {}
            if (cfg.get("round_dimensions") or cfg.get("plate_complete")) and prof.is_default_gb_skill:
                from round_print import confirm_layer, LAYER
                mode = cfg.get("plate_complete",{}).get("pattern","plate_complete" in cfg)
                indices = confirm_layer(doc,norm,plate=mode)
                if indices:
                    # Only this review's private path list. Record every verified
                    # association and leave other paths and the PDF untouched.
                    r.data["dimension_ocg_verified"] = indices
                    paths = list(doc._drawing_paths[0])
                    for idx in indices:
                        paths[idx] = dict(paths[idx],layer=LAYER)
                    doc._drawing_paths[0] = paths
        except Exception as exc:
            r.flag("print", "PDF_UNAVAILABLE", exc, "warning")
            for key in ["print", "strict", "layout", *[k for k in cfg if k in HINT and k != "leaders"]]:
                r.checks[key]["status"] = "UNVERIFIED"
        shared = dict(profile=prof, normalized=norm, pdf_document=doc)

        def strict():
            result = audit.audit_pair(path, pdf, parsed_dxf=parsed, dxf_blocks=norm.blocks,
                                      caxa_compat=caxa_compat, **shared)
            r.data["unaudited_roles"] = result["unaudited_roles"]
            for msg in result["issues"]:
                if not (prof.is_partial and msg.startswith("PARTIAL_AUTO_PROFILE:")):
                    r.flag("strict", "BASE_AUDIT", msg)
            if prof.is_partial:
                r.flag("strict", prof.profile_status, "自动映射证据不足，请核对图层角色。", "warning")
            if result["unaudited_roles"]:
                r.flag("strict", "UNAUDITED_ROLES", ", ".join(result["unaudited_roles"]), "info")
            if not result["native_dims"] and result["mode"] == "part":
                r.flag("strict", "NO_NATIVE_DIMENSIONS", "未核实原生尺寸。", "warning")
            return result

        def printed():
            paper = audit.detect_paper(doc[0].rect.width*25.4/72, doc[0].rect.height*25.4/72)
            require(paper is not None, "unsupported PDF paper size")
            result = pdf_outline_evidence(pdf, paper, pdf_document=doc, profile=prof, normalized=norm)
            if result["status"] != "PASS":
                r.flag("print", result["rule_id"], result["reason"])
            if result.get("unclassified_strokes"):
                r.flag("print", "UNCLASSIFIED", result["unclassified_strokes"], "warning")
            return result

        def scan():
            native = None
            if native_receipt is not None:
                native = sheet_scan.load_native_receipt(native_receipt)
            result = sheet_scan.inspect_sheet(path, native=native, **shared)
            if native is not None:
                require(result["native_labels"] > 0, "no verified MTEXT bounds")
                r.data["text_bounds"] = "NATIVE_MTEXT"
            for hit in result["findings"]:
                handles = [hit[k] for k in ("a", "b") if hit[k]]
                r.flag("layout", hit["rule"], " / ".join(handles), handles=handles, xy_mm=hit["xy_mm"])
            if result["unhandled"] or prof.is_partial:
                r.flag("layout", "INCOMPLETE", result["unhandled"] or prof.profile_status, "warning")
            return result

        def diameters():
            result = direct_diameter.check(path, cfg["diameters"], scale=cfg.get("scale", 1), **shared)
            for row in result["checks"]:
                if row["errors"]:
                    r.flag("diameters", "DIAMETER", ", ".join(row["errors"]), xy_mm=row["center"])
            if result["unmatched"]:
                r.flag("diameters", "UNMATCHED", result["unmatched"])
            if prof.is_partial:
                r.flag("diameters", prof.profile_status, prof.name, "warning")
            return result

        def features(key):
            config = cfg[key]
            kwargs = dict(profile=prof, layer_table=layer)
            if key == "leaders":
                rows = [leader_check.review_leaders(norm.entities, config, **kwargs)]
            elif key == "through_holes":
                rows = hole_projection.review_holes(parsed, pdf, config, profile=prof, pdf_document=doc)
            else:
                rows = [pattern_projection.review_pattern(norm.entities, p, **kwargs) for p in config]
                ink = hole_projection.review_printed_circles(pdf, config, profile=prof, pdf_document=doc)
                for row in rows:
                    circles = ink[row["id"]]
                    row["findings"].extend(circles.pop("findings"))
                    row.update(circles)
            require(rows, "no feature results")
            for row in rows:
                for msg in row["findings"]:
                    if not (prof.is_partial and msg.startswith("PARTIAL_AUTO_PROFILE:")):
                        r.flag(key, key.upper(), msg)
                if row.get("unaudited_roles"):
                    r.flag(key, "INCOMPLETE", row["unaudited_roles"], "warning")
            if prof.is_partial:
                r.flag(key, prof.profile_status, prof.name, "warning")
            return rows

        if doc is not None:
            r.run("strict", strict)
            r.run("print", printed)
            layout_result = r.run("layout", scan)
            if native_receipt is not None and layout_result is None:
                # The requested native check remains UNVERIFIED. Keep independent
                # estimated diagnostics without relabelling them as native evidence.
                try:
                    estimate = sheet_scan.inspect_sheet(path, **shared)
                except Exception as exc:
                    r.flag("layout", "ESTIMATE_UNAVAILABLE", str(exc), "warning")
                else:
                    r.data["estimated_layout"] = estimate
                    for hit in estimate["findings"]:
                        handles = [hit[k] for k in ("a", "b") if hit[k]]
                        r.flag("layout", hit["rule"], "估算框 · " + " / ".join(handles),
                               handles=handles, xy_mm=hit["xy_mm"], bounds="ESTIMATED")
            if "diameters" in cfg:
                r.run("diameters", diameters)
        for key in ("leaders", "patterns", "through_holes"):
            if key in cfg and (doc is not None or key == "leaders"):
                r.run(key, lambda: features(key))

        def model():
            from brep_summary import summarize
            summary = summarize(step, snapshot=snapshot)
            if summary.get("bore_review"):
                r.flag("model", "BORE_UNVERIFIED", summary["bore_review"], "warning")
            return summary

        def project():
            from visible_edges import inspect_projection
            rows = []
            for view in cfg["views"]:
                params = dict(view)
                orientation = params.pop("view")
                try:
                    row = inspect_projection(step, path, orientation, snapshot=snapshot, **params, **shared)
                except Exception as exc:
                    reason = f"{type(exc).__name__}: {exc}"
                    r.flag("projection", "UNVERIFIED", f"{orientation}: {reason}", "warning")
                    rows.append(dict(**view, status="UNVERIFIED", reason=reason))
                    continue
                if not row["result"]["ok"]:
                    r.flag("projection", "VISIBLE_EDGES", orientation, bbox_mm=row["result"]["window_mm"])
                rows.append(row)
            if prof.is_partial:
                r.flag("projection", prof.profile_status, prof.name, "warning")
            return rows

        if step:
            r.run("model", model)
        bound = cfg.get("plate_linear",{}).get("bind_view")
        intent = rows = None
        if "plate_linear" in cfg:
            def plate_linear():
                nonlocal intent
                from plate_intent import audit_plate
                require(step is not None, "plate_linear requires STEP")
                if bound:
                    from plate_intent import _audit_plate
                    params = dict(cfg["plate_linear"])
                    del params["bind_view"]
                    intent,plate = _audit_plate(step,path,snapshot=snapshot,**params)
                else:
                    plate = audit_plate(step,path,snapshot=snapshot,**cfg["plate_linear"])
                require(plate["status"] in ("CLEAR_SCOPED", "REVIEW"), "unknown plate result")
                start = len(r.findings)
                for key in ("geometry", "missing"):
                    for item in plate[key]:
                        r.flag("plate_linear", key.upper(), item)
                for item in plate["observations"]:
                    for issue in item["issues"]:
                        loc = {"xy_mm": item["xy_mm"]} if item.get("xy_mm") else {}
                        r.flag("plate_linear", issue, str(item["handle"]), **loc)
                if plate["network"]["status"]!="PASS":
                    r.flag("plate_linear","NETWORK",plate["network"])
                if plate["status"] == "REVIEW" and len(r.findings) == start:
                    r.flag("plate_linear", "REVIEW", "尺寸证据未通过。")
                return plate
            r.run("plate_linear",plate_linear)
        if step or "views" in cfg:
            if step and doc is not None and "views" in cfg:
                rows = r.run("projection", project)
                if rows and all(v["status"] == "UNVERIFIED" for v in rows):
                    r.checks["projection"]["status"] = "UNVERIFIED"
            else:
                r.checks["projection"]["status"] = "UNVERIFIED"
                r.flag("projection", "MISSING_EVIDENCE", "投影核验需要 STEP、单页 PDF 和 views。", "warning")
        if bound:
            def binding():
                require(intent is not None and rows and "result" in r.checks["plate_linear"],
                        "missing intent or projection evidence")
                from plate_binding import bind
                evidence = bind(snapshot, intent, r.checks["plate_linear"]["result"],
                                bound, cfg["views"], rows)
                points = {e["handle"]:e["points_mm"][0] for e in evidence["assignments"]
                          if e["points_mm"]}
                for issue in evidence["issues"]:
                    point = points.get(issue.partition(" ")[2])
                    loc = {"xy_mm":point} if point else {}
                    r.flag("plate_binding", "BINDING", issue, **loc)
                return evidence
            r.run("plate_binding",binding)
        if "plate_complete" in cfg:
            def complete():
                from plate_complete import inspect
                require(step is not None and doc is not None and rows,
                        "plate_complete requires STEP, single-page PDF and views")
                evidence = inspect(snapshot, cfg["plate_complete"], cfg["views"], rows, doc)
                require(evidence["status"] == ("REVIEW" if evidence["issues"] else "CLEAR_SCOPED"),
                        "inconsistent plate evidence")
                for issue in evidence["issues"]:
                    r.flag("plate_complete", issue["rule"], issue["detail"],
                           **issue["location"])
                return evidence
            r.run("plate_complete",complete)
        if "round_dimensions" in cfg:
            def round_check():
                require(step is not None and doc is not None and rows,
                        "round_dimensions requires STEP, single-page PDF and views")
                from round_dimensions import inspect
                result = inspect(snapshot, cfg["views"], rows, doc)
                for issue in result["issues"]:
                    r.flag("round_dimensions",issue["rule"],issue["detail"])
                return result
            r.run("round_dimensions",round_check)
        if "lettering" in cfg:
            def check_fonts():
                from lettering_check import inspect
                result = inspect(norm,cfg["lettering"],collect_missing=True)
                for rule,detail in result["issues"]:
                    r.flag("lettering",rule,detail)
                return result
            r.run("lettering",check_fonts)
        result = r.finish()
        result["coverage_gaps"] = [dict(check=k, status=val["status"])
                                   for k, val in r.checks.items()
                                   if val["status"] in ("UNVERIFIED", "PARTIAL")]
        result["coverage_gaps"].extend(dict(check=f["source"], rule=f["rule"])
                                       for f in r.findings if f["severity"] in ("warning", "info"))
        page_html = None
        if html:
            from review_html import render
            page_html = render(result, doc)
        snapshot.verify()
        return result, page_html


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dxf", nargs="?", type=Path)
    ap.add_argument("--init-profile", type=Path)
    ap.add_argument("--step", type=Path)
    ap.add_argument("--caxa-compat", action="store_true", help="static dual SHX only")
    ap.add_argument("--font-profile", help="profile name or custom JSON object")
    ap.add_argument("--checks", type=Path)
    ap.add_argument("--native-receipt", type=Path, help="trusted matched DWG/DXF/PDF MTEXT bounds")
    ap.add_argument("--html", type=Path)
    ap.add_argument("--out", type=Path)
    dp.add_profile_args(ap)
    ap.set_defaults(profile=None)
    args = ap.parse_args()
    try:
        require(bool(args.dxf) != bool(args.init_profile), "choose DXF or --init-profile DXF")
        for target, ext in ((args.out, ".json"), (args.html, ".html")):
            if target:
                require(target.suffix.lower() == ext and not target.exists(), f"new {ext} required: {target}")
        if args.init_profile:
            require(not any((args.step, args.html, args.native_receipt, args.profile, args.profile_map, args.checks,
                             args.font_profile is not None, args.caxa_compat)),
                    "draft accepts only --layout-name and --out")
            data, page = draft(args.init_profile, args.layout_name), None
        else:
            font = parse_profile(args.font_profile)
            data, page = review(args.dxf, font_profile=font, caxa_compat=args.caxa_compat, step=args.step, profile=args.profile or "auto",
                                mapping=args.profile_map, layout=args.layout_name,
                                checks=args.checks, html=bool(args.html), native_receipt=args.native_receipt)
        text = encode(data) if args.out else None
        if args.html:
            save_new(args.html, page)
        if args.out:
            save_new(args.out, text)
        else:
            print_json(data)
        return 0 if args.init_profile else int(data["status"] != "CLEAR_SCOPED")
    except Exception as exc:
        print_json(dict(status="ERROR", error=f"{type(exc).__name__}: {exc}"), stream=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
