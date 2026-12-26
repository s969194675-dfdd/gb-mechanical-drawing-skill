"""Read-only GB/T release preflight. Checks the declared 2D package, not manufacturing."""
from _common import read_json as _read_json, sha as sha256
import argparse
import collections
import json
import math
import re
from pathlib import Path

from drawing_io import open_pdf
import fitz
import audit_gb_drawing as audit
import drawing_profile as dp
import hole_projection
import leader_check
import pattern_projection
import sheet_normalize as sn

NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
SIGNED = rf"[+-]?{NUM}"
PREFIX = r"(?:%%c|R)?"
FORM = re.compile(rf"{PREFIX}<>(?:\s*(?:±{NUM}|\{{\\H{NUM}x;\\S{SIGNED}\^\s*{SIGNED};\}}))?", re.I)
LITERAL = re.compile(rf"{PREFIX}({NUM})", re.I)
THREAD = re.compile(rf"M({NUM})(?:[x×]{NUM})?-\d+[A-Za-z](?:\d+[A-Za-z])?", re.I)
DRAWING_NO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
SHA = re.compile(r"[a-f0-9]{64}")
DWG_SIGNATURE = re.compile(rb"AC10[0-9]{2}")
EXTENSIONS = (".dxf", ".pdf", ".dwg")
SHEET_FIELDS = frozenset({"stem", "drawing_no", "mode", "paper", "sha256", "opaque_disks", "through_holes",
                          "patterns", "leaders", "view_inserts"})
CHECKS_NOT_PERFORMED = (
    "independent revision identification",
    "DWG native reopen",
    "full feature coverage beyond declared probes",
    "complete model/design-to-drawing consistency",
    "all printed dimension values",
    "fabrication release",
    "physical printing and CAXA reopen",
)


# Plot-profile checks, not GB/T numerical limits.
OUTLINE_LAYER = "01_粗实线_轮廓"  # gb_cad_engine.py layer used for visible outlines
PRINT_DPI = 144
MAX_SAMPLE_PATHS = 24
MIN_PATH_EXTENT_MM = 2.0
INK_LIMIT = 200
INK_RADIUS_PT = 0.65
INK_LONGITUDINAL_STEP_PT = 1.5
TITLE_INSET_PT = 1.0
ANNOT_HIDDEN = fitz.PDF_ANNOT_IS_INVISIBLE | fitz.PDF_ANNOT_IS_HIDDEN | fitz.PDF_ANNOT_IS_NO_VIEW


def _ink_at(page, p_rot):
    """Detect dark printed pixels near a vector sample, excluding annotations."""
    r = fitz.Rect(p_rot.x - INK_RADIUS_PT, p_rot.y - INK_RADIUS_PT,
                  p_rot.x + INK_RADIUS_PT, p_rot.y + INK_RADIUS_PT) & page.rect
    if r.is_empty:
        return False
    pix = page.get_pixmap(dpi=PRINT_DPI, colorspace=fitz.csGRAY, clip=r, annots=False)
    return any(v < INK_LIMIT for v in pix.samples)


def _stroke_ink_at(page, point, unit):
    """Require printed ink at the point and on both sides along its local tangent."""
    return all(_ink_at(page, point + unit * step)
               for step in (-INK_LONGITUDINAL_STEP_PT, 0, INK_LONGITUDINAL_STEP_PT))


def _title_ink(page, bbox):
    """Reject metadata-only titles using the interior of their rotated glyph box."""
    r = fitz.Rect(bbox)
    r = fitz.Rect(r.x0 + TITLE_INSET_PT, r.y0 + TITLE_INSET_PT,
                  r.x1 - TITLE_INSET_PT, r.y1 - TITLE_INSET_PT) & page.rect
    if r.is_empty:
        return False
    pix = page.get_pixmap(dpi=PRINT_DPI, colorspace=fitz.csGRAY, clip=r, annots=False)
    return any(v < INK_LIMIT for v in pix.samples)


def _vector_segments(items):
    for item in items:
        if item[0] in ("l", "c"):
            yield tuple(item[1:])
        elif item[0] == "re":
            r = item[1]
            corners = [r.tl, r.tr, r.br, r.bl]
            yield from zip(corners, corners[1:] + corners[:1])
        elif item[0] == "qu":
            q = item[1]
            corners = [q.ul, q.ur, q.lr, q.ll]
            yield from zip(corners, corners[1:] + corners[:1])


def _point_at(points, t):
    while len(points) > 1:
        points = tuple(a * (1 - t) + b * t for a, b in zip(points, points[1:]))
    return points[0]


def pdf_outline_evidence(pdf_path, paper, *, pdf_document=None, profile=None):
    """Presence guard only: actual outline-layer vectors plus printed ink samples."""
    prof = dp.resolve_profile(profile)
    w, h, left, other = audit.PAPER_DIMS[paper]
    code = "PDF_PLOT_OUTLINE"
    settings = {
        "required_layer": OUTLINE_LAYER if prof.is_default_gb_skill else prof.raw_layers.get("contour", []),
        "profile": prof.name,
        "min_chord_mm": MIN_PATH_EXTENT_MM,
        "dpi": PRINT_DPI, "sample_radius_pt": INK_RADIUS_PT, "gray_less_than": INK_LIMIT,
        "longitudinal_probe_step_pt": INK_LONGITUDINAL_STEP_PT,
        "min_samples_on_one_segment": 2, "max_candidates": MAX_SAMPLE_PATHS,
        "source": "AutoCAD vector plot profile; local blank/export diagnostic, not a GB/T limit",
    }
    evidence = {"rule_id": code, "artifact": pdf_path.name, "severity": "blocking",
                "threshold": settings, "limitation": "presence only; not geometry equivalence"}
    with open_pdf(pdf_path,pdf_document) as doc:
        if len(doc) != 1:
            return dict(evidence, status="FAIL", reason="NOT_SINGLE_PAGE")
        page = doc[0]
        ctr = collections.Counter()
        paths, pdf_mode, bands, unclassified = dp.pdf_vectors(page, prof)
        tb_w = float(prof.titleblock.get("width_mm", 180.0))
        small = paper in ("A4", "A4V")
        tb_h = float(prof.titleblock.get("a4_height_mm", 32.0) if small else prof.titleblock.get("height_mm", 56.0))
        tb_x0_mm, tb_y1_mm = w - other - tb_w - 1.0, other + tb_h + 1.0
        evidence["unclassified_strokes"] = unclassified
        evidence["pdf_mode"] = pdf_mode
        candidates = []
        for p in paths:
            has_ocg = bool(p.get("layer"))
            border_pad = 0.0 if has_ocg else 1.5
            ctr["all_paths"] += 1
            if p.get("type") not in ("s", "fs") or not dp.pdf_path_matches_role(p, prof, "contour", has_ocg=has_ocg, stroke_bands=bands):
                continue
            ctr["outline_strokes"] += 1
            color = p.get("color")
            if not color or min(color) >= .95 or (p.get("stroke_opacity") or 0.0) <= 0:
                continue
            for points in _vector_segments(p["items"]):
                # Rotation is applied before paper conversion and rendered-ink testing.
                pts = tuple(q * page.rotation_matrix for q in points)
                chord = math.hypot((pts[-1].x - pts[0].x) * w / page.rect.width,
                                   (pts[-1].y - pts[0].y) * h / page.rect.height)
                if chord < MIN_PATH_EXTENT_MM:
                    continue
                hits = []
                for t in (.2, .5, .8):
                    q = _point_at(pts, t)
                    x, y = q.x * w / page.rect.width, q.y * h / page.rect.height
                    y_bl = h - y
                    if not (left + border_pad < x < w - other - border_pad and other + border_pad < y < h - other - border_pad):
                        continue
                    if not has_ocg and x >= tb_x0_mm and y_bl <= tb_y1_mm:
                        continue
                    v = _point_at(pts, t + .01) - _point_at(pts, t - .01)
                    norm = math.hypot(v.x, v.y)
                    if norm:
                        hits.append((q, v * (1 / norm)))
                if len(hits) >= 2:
                    candidates.append((chord, hits))
        evidence["observed"] = dict(ctr, candidates=len(candidates), sampled=0)
        if not ctr["all_paths"]:
            return dict(evidence, status="FAIL", reason="NO_VECTOR_PATHS")
        if not ctr["outline_strokes"]:
            return dict(evidence, status="NOT_EVALUATED", reason="NO_DECLARED_OUTLINE_LAYER")
        for _, points in sorted(candidates, key=lambda entry: entry[0], reverse=True)[:MAX_SAMPLE_PATHS]:
            evidence["observed"]["sampled"] += 1
            found = [[round(q.x, 2), round(q.y, 2)] for q, tangent in points
                     if _stroke_ink_at(page, q, tangent)]
            if len(found) >= 2:
                return dict(evidence, status="PASS", ink_points_rotated_pt=found)
        return dict(evidence, status="FAIL", reason="NO_PRINTED_OUTLINE_SAMPLES")


def override_problem(row):
    """Check the main nominal without interpreting tolerances as measurements."""
    measured = row["meas"]
    derived = row["linear_from_endpoints"]
    if measured is None or not math.isfinite(measured) or measured < 0:
        return "MEASUREMENT_UNAVAILABLE"
    if derived is not None and (not math.isfinite(derived) or
                                not math.isclose(measured, derived, abs_tol=1e-5, rel_tol=0)):
        return "DXF_MEASUREMENT_ENDPOINT_MISMATCH"
    text = row["ovr"]
    if text and not text.strip():
        return "DIMENSION_TEXT_SUPPRESSED"
    if not text or FORM.fullmatch(text.strip()):
        return None
    raw = text.strip()
    reference = raw.startswith("(") and raw.endswith(")")
    if reference:
        raw = raw[1:-1].strip()
    literal, thread = LITERAL.fullmatch(raw), THREAD.fullmatch(raw)
    if not (literal or thread):
        return "DIMENSION_OVERRIDE_REVIEW"
    token = (literal or thread).group(1)
    tolerance = 0.5 * 10 ** -len(token.partition(".")[2]) + 1e-8 if reference and not thread else 1e-6
    if not math.isclose(float(token), measured, abs_tol=tolerance, rel_tol=0):
        return "DIMENSION_OVERRIDE_VALUE_MISMATCH"
    return None


def title_slot(paper, *, profile=None):
    prof = dp.resolve_profile(profile)
    w, h, _, margin = audit.PAPER_DIMS[paper]
    tb_cfg = prof.titleblock
    tb_w = float(tb_cfg.get("width_mm", 180.0))
    small = paper in ("A4", "A4V")
    tb_h = float(tb_cfg.get("a4_height_mm", 32.0) if small else tb_cfg.get("height_mm", 56.0))
    x = w - margin - tb_w
    dn_box = tb_cfg.get("drawing_no_box")
    if dn_box == "any_in_titleblock":
        return w, h, (x, margin, x + tb_w, margin + tb_h)
    if isinstance(dn_box, (list, tuple)) and len(dn_box) == 4:
        dx0, dy0, dx1, dy1 = (float(v) for v in dn_box)
        return w, h, (x + dx0, margin + dy0, x + dx1, margin + dy1)
    return w, h, (x + 130, margin, x + 180, margin + (8 if small else 16))


def clean_text(s):
    s = re.sub(r"\\[A-Za-z][^;]*;", "", s)
    return re.sub(r"\s+", "", s.replace("{", "").replace("}", "")).upper()


def title_candidates(dxf, pdf, paper, *, parsed_dxf=None, pdf_document=None, profile=None):
    tables, ents = audit.parse_dxf(dxf) if parsed_dxf is None else parsed_dxf
    prof = dp.bind_profile(profile, tables, ents)
    w, h, (x0, y0, x1, y1) = title_slot(paper, profile=prof)
    any_in_tb = prof.titleblock.get("drawing_no_box") == "any_in_titleblock" or bool(prof.drawing_no_prefix_re)
    dn_col_x = x0 + (x1 - x0) * 0.65

    def inside(x, y):
        return x0 < x < x1 and y0 < y < y1

    def add_strict(target, raw):
        raw = clean_text(raw)
        if raw:
            target.add(raw)

    def add_smart(target_entries, raw, x_pos):
        in_col = x_pos >= dn_col_x
        for code, has_pref in dp.extract_drawing_no_matches(prof, raw, search=True):
            target_entries.append((code, has_pref, in_col))

    a_strict, b_strict = set(), set()
    a_entries, b_entries = [], []
    for ent in ents:
        if ent["kind"] in ("TEXT", "MTEXT"):
            t = ent["tags"]
            if int(audit.get_tag(t, 60, "0")) or int(audit.get_tag(t, 67, "0")):
                continue
            # TEXT with nondefault justification uses the alignment point (fallback to 10/20 if absent).
            align = ent["kind"] == "TEXT" and (
                int(audit.get_tag(t, 72, "0")) or int(audit.get_tag(t, 73, "0")))
            xy = [audit.get_tag(t, c) for c in ((11, 21) if align else (10, 20))]
            if None in xy and align:
                xy = [audit.get_tag(t, c) for c in (10, 20)]
            if None not in xy:
                px, py = float(xy[0]), float(xy[1])
                if inside(px, py):
                    raw_txt = "".join(v for c, v in t if c in (1, 3))
                    if any_in_tb:
                        add_smart(a_entries, raw_txt, px)
                    else:
                        add_strict(a_strict, raw_txt)
    with open_pdf(pdf,pdf_document) as doc:
        if len(doc) != 1:
            raise ValueError("sheet PDF must have exactly one page")
        page = doc[0]
        # PDF text and annotations use unrotated page coordinates. The PDF print area
        # is independently checked by the base auditor; normalize this title slot to it.
        def box_center_mm(bbox):
            r = fitz.Rect(bbox) * page.rotation_matrix
            x = ((r.x0 + r.x1) / 2 - page.rect.x0) * w / page.rect.width
            y = h - ((r.y0 + r.y1) / 2 - page.rect.y0) * h / page.rect.height
            return x, y

        def centers_in_slot(bbox):
            return inside(*box_center_mm(bbox))

        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                in_spans = [span for span in line["spans"] if centers_in_slot(span["bbox"])]
                if not in_spans:
                    continue
                if any_in_tb:
                    # Check individual spans first so side-by-side titleblock columns keep exact X position,
                    # and also check joined text in case a prefix ("图号:") and value sit in adjacent spans.
                    region = fitz.Rect()
                    for span in in_spans:
                        sb = fitz.Rect(span["bbox"])
                        region |= sb
                        if _title_ink(page, sb * page.rotation_matrix):
                            sx, _ = box_center_mm(sb)
                            add_smart(b_entries, span["text"], sx)
                    if _title_ink(page, region * page.rotation_matrix):
                        rx, _ = box_center_mm(region)
                        add_smart(b_entries, "".join(s["text"] for s in in_spans), rx)
                else:
                    region = fitz.Rect()
                    for span in in_spans:
                        region |= fitz.Rect(span["bbox"])
                    if _title_ink(page, region * page.rotation_matrix):
                        add_strict(b_strict, "".join(s["text"] for s in in_spans))
        for anno in page.annots() or ():
            if (anno.type[1] == "Square" and not anno.flags & ANNOT_HIDDEN
                    and centers_in_slot(anno.rect)
                    and _title_ink(page, anno.rect * page.rotation_matrix)):
                raw_a = anno.info.get("content", "") or ""
                if any_in_tb:
                    ax, _ = box_center_mm(anno.rect)
                    add_smart(b_entries, raw_a, ax)
                else:
                    add_strict(b_strict, raw_a)
    if any_in_tb:
        return dp.select_drawing_no_candidates(a_entries), dp.select_drawing_no_candidates(b_entries)
    return sorted(a_strict), sorted(b_strict)


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON object key: {key!r}")
        obj[key] = value
    return obj


def load_manifest(path):
    return _read_json(path, object_pairs_hook=_no_duplicate_keys)


def dwg_header_problem(path):
    """Verify only that a DWG is nonempty and starts with a 6-byte AC10xx signature."""
    with path.open("rb") as stream:
        header = stream.read(6)
    if not header:
        return (f"DWG_HEADER_INVALID: {path.name} is zero-length "
                "(6-byte AC10xx header check only; not native DWG validation)")
    if (not DWG_SIGNATURE.fullmatch(header) or path.stat().st_size <= 6):
        return (f"DWG_HEADER_INVALID: {path.name} has invalid 6-byte AC10xx signature {header!r} "
                "(header check only; not native DWG validation)")
    return None


def layer_issues(tables, layers, *, profile=None):
    prof = dp.resolve_profile(profile)
    issues = []
    for name in sorted(layers):
        if name in dp.ROLES:
            hits = [e["tags"] for e in tables["LAYER"] if prof.layer_has_role(audit.get_tag(e["tags"], 2, ""), name)]
            ok_count = (len(hits) == 1) if prof.is_default_gb_skill else (len(hits) >= 1)
        else:
            hits = [e["tags"] for e in tables["LAYER"] if audit.get_tag(e["tags"], 2) == name]
            ok_count = len(hits) == 1
        if (not ok_count or any(
                audit.get_tag(h, 6, "").upper() != "CONTINUOUS"
                or int(audit.get_tag(h, 70, 0)) & 1
                or int(audit.get_tag(h, 62, 0)) < 0
                or not int(audit.get_tag(h, 290, 1)) for h in hits)):
            issues.append(f"PROBE_LAYER: missing, hidden, nonprinting or unsupported {name}")
    return issues


def check_inserts(entities, views, *, profile=None):
    """Check the location of each declared unrotated, unit-normal view block."""
    prof = dp.resolve_profile(profile)
    issues = []
    for name, (x, y, scale) in views.items():
        tags = [e["tags"] for e in entities if e["kind"] == "INSERT"
                and int(audit.get_tag(e["tags"], 60, 0)) == int(audit.get_tag(e["tags"], 67, 0)) == 0
                and audit.get_tag(e["tags"], 2, "") == name]
        expected = {10: x, 20: y, 41: scale, 42: scale, 50: 0, 210: 0, 220: 0, 230: 1}
        if (len(tags) != 1 or not prof.layer_has_role(audit.get_tag(tags[0], 8, ""), "contour") or
            any(not math.isclose(float(audit.get_tag(tags[0], c, 1 if c in (41,42,230) else 0)),
                                 v, rel_tol=0, abs_tol=1e-6) for c, v in expected.items())):
            issues.append(f"VIEW_INSERT: missing, duplicate or displaced {name}")
    return issues


def check_spec(spec):
    if (not isinstance(spec, dict) or type(spec.get("schema")) is not int or spec["schema"] != 1 or
            not isinstance(spec.get("release"), str) or not spec["release"].strip() or
            not isinstance(spec.get("sheets"), list) or not spec["sheets"]):
        raise ValueError("release manifest must declare schema 1, release and nonempty sheets")
    stems, codes = set(), set()
    for row in spec["sheets"]:
        if not isinstance(row, dict):
            raise ValueError("sheet row must be an object")
        unexpected = sorted(set(row) - SHEET_FIELDS)
        if unexpected:
            raise ValueError(f"unexpected sheet fields: {unexpected!r}")
        stem, code = row.get("stem"), row.get("drawing_no")
        if (not isinstance(stem, str) or not stem or stem != stem.rstrip(" .") or
                stem in (".", "..") or re.search(r'[\\/:\x00-\x1f*?"<>|]', stem) or
                not isinstance(code, str) or not DRAWING_NO.fullmatch(code) or
                row.get("mode") not in ("part", "assembly") or
                not isinstance(row.get("paper"), str) or row["paper"] not in audit.PAPER_DIMS):
            raise ValueError(f"invalid sheet declaration: {row!r}")
        if stem.casefold() in stems or code.upper() in codes:
            raise ValueError(f"duplicate sheet stem or drawing number: {stem!r}")
        stems.add(stem.casefold())
        codes.add(code.upper())
        if "sha256" in row:
            hashes = row["sha256"]
            if (not isinstance(hashes, dict) or set(hashes) != set(EXTENSIONS) or
                not all(isinstance(v, str) and SHA.fullmatch(v) for v in hashes.values())):
                raise ValueError(f"{stem}: fingerprints must cover DXF, PDF and DWG")
        masks = row.get("opaque_disks", [])
        if (not isinstance(masks, list) or any(not isinstance(d, list) or len(d) != 3
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in d)
            or d[2] <= 0 for d in masks)):
            raise ValueError(f"{stem}: invalid opaque disks")
        if "through_holes" in row:
            hole_projection.validate_holes(row["through_holes"])
        if "patterns" in row:
            patterns = row["patterns"]
            if not isinstance(patterns, list) or not patterns or row["mode"] != "part":
                raise ValueError(f"{stem}: patterns require a nonempty part view list")
            for p in patterns:
                pattern_projection.validate_pattern(p)
            if len({p["id"] for p in patterns}) != len(patterns):
                raise ValueError(f"{stem}: duplicate pattern id")
        if "leaders" in row:
            if row["mode"] != "assembly":
                raise ValueError(f"{stem}: leaders require assembly mode")
            leader_check.validate_leaders(row["leaders"])
        if "view_inserts" in row:
            views = row["view_inserts"]
            if (not isinstance(views, dict) or not views or
                    any(not isinstance(k, str) or not k.strip() or not isinstance(v, list)
                        or len(v) != 3 or any(type(t) not in (int, float) or not math.isfinite(t)
                                             for t in v) or v[2] <= 0 for k, v in views.items())):
                raise ValueError(f"{stem}: invalid INSERT declarations")
    return spec["sheets"]


def check_sheet(dxf, pdf, row, caxa=False, *, section=None, profile=None, layout_name=None):
    findings = []
    number = row["drawing_no"].upper()
    parsed = audit.parse_dxf(dxf)
    dxf_blocks = None
    if Path(dxf).is_file():
        try:
            dxf_blocks = audit.parse_blocks(Path(dxf))
        except ValueError:
            dxf_blocks = {}
    bbases = sn.read_block_bases(dxf) if (Path(dxf).is_file() and dxf_blocks) else {}
    expand_all = profile not in (None, "gb_skill") and not (
        isinstance(profile, dp.DrawingProfile) and profile.is_default_gb_skill
    )
    original_entities = parsed[1]
    expand_all = expand_all or any(k in row for k in ("through_holes", "patterns"))
    norm_dxf = sn.normalize_parsed(
        parsed[0],
        parsed[1],
        dxf_blocks,
        block_bases=bbases,
        expand_all_inserts=expand_all,
        expected_paper=row["paper"], layout_name=layout_name,
    ).checked()
    if norm_dxf.normalized:
        parsed = (norm_dxf.tables, norm_dxf.entities)
        dxf_blocks = norm_dxf.blocks
    prof = dp.bind_profile(profile, *parsed)
    with open_pdf(pdf) as doc:
        dx, printed = title_candidates(dxf, pdf, row["paper"], parsed_dxf=parsed, pdf_document=doc, profile=prof)
        ink = pdf_outline_evidence(pdf, row["paper"], pdf_document=doc, profile=prof)
        if ink["status"] != "PASS":
            findings.append(f"{ink['rule_id']}: {ink['status']} {ink['reason']}")
        if dx != [number]:
            findings.append(f"DXF_TITLE_ID: expected {number}; got {dx!r}")
        if printed != [number]:
            findings.append(f"PDF_TITLE_ID: expected {number}; got {printed!r}")
        result = audit.audit_pair(dxf, pdf, expected_paper=row["paper"], mode=row["mode"],
                                  caxa_compat=caxa, opaque_disks=row.get("opaque_disks", ()),
                                  parsed_dxf=parsed, pdf_document=doc, profile=prof,
                                  dxf_blocks=dxf_blocks, normalized=norm_dxf)
    findings.extend("BASE_AUDIT: " + msg for msg in result["issues"])
    if row["mode"] == "assembly":
        bom = result["assembly_drc"]
        if not bom or not bom["balloon_items"] or not bom["bom_items"]:
            findings.append("ASSEMBLY_ITEMS_UNAVAILABLE: BOM and balloons must both be present")
    if not result["dim_measurements"]:
        findings.append("DIMENSIONS_UNAVAILABLE: no native dimensions to check")
    for index, dim in enumerate(result["dim_measurements"], 1):
        issue = override_problem(dim)
        if issue:
            findings.append(f"{issue}: dimension {index}, measured {dim['meas']}, override {dim['ovr']!r}")
    holes = []
    if "through_holes" in row:
        holes = hole_projection.review_holes(parsed, pdf, row["through_holes"], profile=prof)
        for hole in holes:
            findings.extend(f"HOLE_PROJECTION {hole['id']}: {msg}" for msg in hole["findings"])
    views = row.get("view_inserts", {})
    required = {"contour"} if views or "patterns" in row else set()
    if "leaders" in row:
        required.update(("balloon", "text_notes"))
    findings.extend(layer_issues(parsed[0], required, profile=prof))
    findings.extend(check_inserts(original_entities, views, profile=prof))
    leaders = None
    if "leaders" in row:
        # Keep top-level view references for the legacy drawing checks. Leader
        # geometry uses the same expanded representation as its standalone CLI.
        leader_entities = parsed[1]
        if any(e["kind"] == "INSERT" for e in leader_entities):
            leader_entities = sn.normalize_parsed(
                parsed[0], leader_entities, dxf_blocks, block_bases=bbases,
                expand_all_inserts=True, normalize_scaled_frame=False, normalize_paperspace=False,
            ).checked().entities
        leaders = leader_check.review_leaders(leader_entities, row["leaders"], profile=prof,
                                              layer_table=dp.parse_layer_table(parsed[0]))
        findings.extend("LEADER: " + msg for msg in leaders["findings"])
    patterns = []
    if "patterns" in row:
        printed_circles = hole_projection.review_printed_circles(pdf, row["patterns"], profile=prof)
        for pattern in row["patterns"]:
            obs = pattern_projection.review_pattern(parsed[1], pattern, profile=prof,
                                                    layer_table=dp.parse_layer_table(parsed[0]))
            ink_obs = printed_circles[pattern["id"]]
            obs["findings"].extend(ink_obs.pop("findings"))
            obs.update(ink_obs)
            patterns.append(obs)
            findings.extend(f"CIRCLE_PATTERN {pattern['id']}: {msg}" for msg in obs["findings"])
    cut = None
    if section is not None:
        from section_review import review_section
        try:
            if section["drawing_no"] != number:
                raise ValueError("cut profile belongs to another sheet")
            errors = layer_issues(parsed[0], {"hatch", "contour"}, profile=prof)
            if errors:
                raise ValueError(", ".join(errors))
            cut = review_section(parsed[1], section, pdf, profile=prof)
        except (ValueError, RuntimeError, IndexError, KeyError) as exc:
            cut = {"status": "FAIL", "reason": str(exc)}
            findings.append(f"AXIAL_SECTION {number}: {exc}")
    return {"drawing_no": number, "profile": prof.name, "profile_status": prof.profile_status,
            "pdf_mode": ink.get("pdf_mode", result.get("pdf_mode", "ocg_layers")),
            "unaudited_roles": result.get("unaudited_roles", []),
            "patterns": patterns, "leaders": leaders, "section": cut,
            "view_inserts_checked": len(views), "through_holes": holes, "mode": row["mode"], "paper": row["paper"],
            "dxf_title": dx, "pdf_title": printed, "pdf_outline": ink, "dimensions": result["native_dims"],
            "projection_pairs": len(result["projection_checks"]),
            "projection": "PARTIAL_GEOMETRIC_CHECK" if result["projection_checks"] else "NOT_TESTED",
            "findings": findings}





def summarize_release(result):
    summary = {
        "release_label": result["release_label"],
        "status": result["status"],
    }
    if "scope" in result:
        summary["scope"] = result["scope"]
    if "selected_sheet" in result:
        summary["selected_sheet"] = result["selected_sheet"]
    summary.update({
        "expected_sheets": result["expected_sheets"],
        "checked_sheets": result["checked_sheets"],
        "checks_not_performed": result["checks_not_performed"],
        "unreadable_or_missing": result.get("unreadable_or_missing", []),
        "through_holes_checked": {
            row["drawing_no"]: len(row["through_holes"])
            for row in result["sheets"] if row["through_holes"]
        },
        "circle_patterns": {
            row["drawing_no"]: [{k:v for k,v in obs.items() if k != "findings"} for obs in row["patterns"]]
            for row in result["sheets"] if row["patterns"]
        },
        "leader_chains": {
            row["drawing_no"]: {"matched": row["leaders"]["matched"], "expected": row["leaders"]["expected"],
                                "view_inserts_checked": row["view_inserts_checked"]}
            for row in result["sheets"] if row["leaders"]
        },
        "axial_sections": {row["drawing_no"]: row["section"] for row in result["sheets"]
                           if row.get("section") is not None},
        "projection_not_tested": [
            row["drawing_no"] for row in result["sheets"]
            if row.get("projection") != "PARTIAL_GEOMETRIC_CHECK"
        ],
        "fingerprints_unverified": [
            row["drawing_no"] for row in result["sheets"]
            if row.get("fingerprints") != "MATCH"
        ],
        "findings": result["findings"],
    })
    return summary


def release(directory, spec, caxa=False, sheet=None, sections=None, *, profile=None, layout_name=None):
    prof = profile if profile == "auto" else dp.resolve_profile(profile)
    rows = check_spec(spec)
    selected_no = None
    target_rows = rows
    if sheet is not None:
        if not isinstance(sheet, str) or not DRAWING_NO.fullmatch(sheet):
            raise ValueError(f"unknown drawing number: {sheet!r}")
        selected_no = sheet.upper()
        target_rows = [r for r in rows if r["drawing_no"].upper() == selected_no]
        if not target_rows:
            raise ValueError(f"unknown drawing number: {sheet!r}")
    if not directory.is_dir():
        raise ValueError("sheet directory missing")
    if selected_no is None:
        candidates = [p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS]
    else:
        wanted = {(target_rows[0]["stem"] + ext).casefold() for ext in EXTENSIONS}
        candidates = [p for p in directory.iterdir() if p.is_file() and p.name.casefold() in wanted]
    inventory = {p.name.casefold(): p for p in candidates}
    if len(candidates) != len(inventory):
        raise ValueError("case-insensitive duplicate drawing file names")
    findings = []
    if selected_no is None:
        expected = {(r["stem"] + ext).casefold() for r in rows for ext in EXTENSIONS}
        findings = [f"UNDECLARED_FILE: {name}" for name in sorted(inventory.keys() - expected)]
    sections = sections or {}
    results = []
    for row in target_rows:
        stem = row["stem"]
        files = {ext: inventory.get((stem + ext).casefold()) for ext in EXTENSIONS}
        absent = [ext for ext, path in files.items() if path is None]
        if absent:
            findings.append(f"MISSING_FILE: {stem} {', '.join(absent)}")
            continue
        try:
            dwg_issue = dwg_header_problem(files[".dwg"])
        except OSError as exc:
            dwg_issue = f"DWG_UNREADABLE: {files['.dwg'].name}: {exc}"
        hashes = row.get("sha256")
        fingerprint_status = "NOT_TESTED"
        if hashes is not None:
            fingerprint_status = "MATCH"
            for ext, path in files.items():
                try:
                    observed = sha256(path)
                except OSError as exc:
                    fingerprint_status = "UNREADABLE"
                    findings.append(f"FINGERPRINT_UNREADABLE: {path.name}: {exc}")
                    continue
                if observed != hashes[ext]:
                    fingerprint_status = "MISMATCH"
                    findings.append(f"FINGERPRINT_MISMATCH: {path.name}")
        try:
            checked = check_sheet(files[".dxf"], files[".pdf"], row, caxa,
                                  section=sections.get(row["drawing_no"]), profile=prof, layout_name=layout_name)
        except (OSError, ValueError, RuntimeError, KeyError, IndexError) as exc:
            if dwg_issue:
                findings.append(f"{stem}: {dwg_issue}")
            findings.append(f"SHEET_UNREADABLE: {stem}: {exc}")
            continue
        if dwg_issue:
            checked["findings"].append(dwg_issue)
        checked["fingerprints"] = fingerprint_status
        results.append(checked)
        findings.extend(f"{stem}: {msg}" for msg in checked["findings"])
    checks_not_performed = list(CHECKS_NOT_PERFORMED)
    finished = {r["drawing_no"] for r in results}
    report = {
        "release_label": spec["release"],
        "status": "FAIL" if findings else "PASS_2D_PREFLIGHT",
        "expected_sheets": len(rows),
        "checked_sheets": len(results),
        "unreadable_or_missing": [r["drawing_no"] for r in target_rows
                                  if r["drawing_no"].upper() not in finished],
        "checks_not_performed": checks_not_performed,
        "sheets": results,
        "findings": findings,
    }
    if selected_no is not None:
        checks_not_performed.append("full release batch (unselected sheets and undeclared directory files)")
        report.update(scope="single_sheet", selected_sheet=selected_no,
                      status="FAIL" if findings else "PARTIAL_2D_ONLY")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory containing only the release sheets")
    parser.add_argument("manifest", type=Path, help="independently reviewed JSON sheet manifest")
    parser.add_argument("--caxa-compat", action="store_true", help="font rules only, not a CAXA reopen")
    parser.add_argument("--sheet", metavar="DRAWING_NO",
                        help="check only one declared sheet (partial 2D check, never PASS_2D_PREFLIGHT)")
    parser.add_argument("--summary", action="store_true",
                        help="emit compact summary JSON without per-sheet verbose evidence")
    dp.add_profile_args(parser)
    args = parser.parse_args()
    try:
        prof = dp.profile_from_args(args)
        result = release(args.directory.resolve(), load_manifest(args.manifest),
                         args.caxa_compat, sheet=args.sheet, profile=prof, layout_name=args.layout_name)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    output = summarize_release(result) if args.summary else result
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return int(result["status"] == "FAIL")


if __name__ == "__main__":
    raise SystemExit(main())
