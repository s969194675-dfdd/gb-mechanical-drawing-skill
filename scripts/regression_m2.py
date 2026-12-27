"""Offline M2 regressions: --profile auto, PARTIAL_AUTO_PROFILE, non-OCG PDF fallback, sheet_normalize."""
from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest

import fitz
from _synthetic_fixtures import (
    SheetBuilder,
    OUTLINE,
    HIDDEN,
    CENTER,
    HATCH,
    DIM,
    TEXT,
    GDT,
    SURF,
    FRAME_THICK,
    FRAME_THIN,
    _pair,
    _fmt,
)
import audit_gb_drawing as audit
import direct_diameter as dd
import drawing_profile as dp
import hole_projection as hp
import release_gate as gate
import sheet_normalize as sn
import sheet_scan as scan


def _strip_pdf_ocgs(src_pdf: Path, dst_pdf: Path) -> None:
    """Create a vector-identical flat PDF with ZERO OCG layers (simulates flat CAD PDF export)."""
    with fitz.open(src_pdf) as src, fitz.open() as dst:
        sp = src[0]
        dp_page = dst.new_page(width=sp.rect.width, height=sp.rect.height)
        for path in sp.get_drawings():
            ptype = path.get("type")
            col = path.get("color")
            fill = path.get("fill")
            width = path.get("width") or 0.7
            dashes = path.get("dashes")
            sh = dp_page.new_shape()
            for it in path["items"]:
                cmd = it[0]
                if cmd == "l":
                    sh.draw_line(it[1], it[2])
                elif cmd == "c":
                    sh.draw_bezier(it[1], it[2], it[3], it[4])
                elif cmd == "re":
                    sh.draw_rect(it[1])
                elif cmd == "qu":
                    sh.draw_quad(it[1])
            d_arg = dashes if (dashes and str(dashes).replace(" ", "") not in ("", "[]0")) else None
            if ptype == "s":
                sh.finish(color=col, fill=None, width=width, dashes=d_arg)
            elif ptype == "f":
                sh.finish(color=None, fill=fill)
            elif ptype == "fs":
                sh.finish(color=col, fill=fill, width=width, dashes=d_arg)
            sh.commit()
        for blk in sp.get_text("dict")["blocks"]:
            for ln in blk.get("lines", []):
                for spn in ln.get("spans", []):
                    if spn.get("text", "").strip():
                        orig = spn["origin"]
                        dp_page.insert_text(orig, spn["text"], fontsize=spn["size"], color=(0, 0, 0))
        dst.save(dst_pdf)


class AutoProfileTests(unittest.TestCase):
    def test_auto_profile_obfuscated_layer_names_pure_physics(self):
        """Rename EVERY layer to opaque LY_01..LY_11: --profile auto must infer all roles without layer names."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A3", "AUTO-01-X", title="自动推断样图", scale="1:1")
            s.add_rect(70, 190, 150, 250, OUTLINE)
            s.add_circle(110, 220, 10.0, OUTLINE)
            s.add_line((90, 190), (90, 250), HIDDEN, linetype="HIDDEN2")
            s.add_line((110, 185), (110, 255), CENTER, linetype="CENTER2")
            s.add_linear_dim((70, 190), (150, 190), (110, 178), 80.0)
            s._pdf_text(110, 180, "80", 3.5, center=True)
            s.add_mtext("主视图（+X向）", (110, 165), 3.5, layer=TEXT)
            # Inverted LINE-based roughness symbol + Ra text on SURF
            s.add_mtext("Ra 3.2", (138, 182), 2.5, layer=SURF)
            s.add_line((134.0, 190.0), (132.72, 187.78), SURF)
            s.add_line((134.0, 190.0), (136.80, 185.15), SURF)
            s.add_line((136.80, 185.15), (142.00, 185.15), SURF)
            # Standalone thick cutting-mark arrows on a separate thick layer (must NOT pollute contour!)
            s._emit_dxf("LINE", [(8, "LY_CUT"), (10, "62"), (20, "220"), (30, 0), (11, "68"), (21, "220"), (31, 0)])
            s._emit_dxf("SOLID", [(8, "LY_CUT"), (10, "62"), (20, "220"), (30, 0), (11, "65"), (21, "220.5"), (31, 0), (12, "65"), (22, "219.5"), (32, 0), (13, "65"), (23, "219.5"), (33, 0)])
            s._emit_dxf("SOLID", [(8, "LY_CUT"), (10, "68"), (20, "220"), (30, 0), (11, "65"), (21, "220.5"), (31, 0), (12, "65"), (22, "219.5"), (32, 0), (13, "65"), (23, "219.5"), (33, 0)])
            files = s.save(root / "obf", with_dwg=False)

            remap = {
                OUTLINE: "LY_01",
                HIDDEN: "LY_03",
                CENTER: "LY_04",
                HATCH: "LY_06",
                DIM: "LY_07",
                GDT: "LY_08",
                SURF: "LY_09",
                TEXT: "LY_10",
                FRAME_THICK: "LY_11",
                FRAME_THIN: "LY_12",
            }
            txt = files["dxf"].read_text(encoding="utf-8")
            for old, new in remap.items():
                txt = txt.replace(old, new)
            # Add LY_CUT layer record with lw=50
            txt = txt.replace(
                "0\nENDTAB\n0\nTABLE\n2\nSTYLE",
                "0\nLAYER\n2\nLY_CUT\n70\n0\n62\n7\n6\nContinuous\n370\n50\n0\nENDTAB\n0\nTABLE\n2\nSTYLE",
                1,
            )
            files["dxf"].write_text(txt, encoding="utf-8")

            res = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A3", profile="auto")
            self.assertEqual(res["profile_status"], "AUTO_INFERRED", res["profile"])
            self.assertGreaterEqual(res["profile"]["confidence"], 0.85, res["profile"])
            mapped = res["profile"]["mapped_roles"]
            self.assertEqual(mapped.get("contour"), ["LY_01"])
            self.assertEqual(mapped.get("hidden"), ["LY_03"])
            self.assertEqual(mapped.get("center"), ["LY_04"])
            self.assertEqual(mapped.get("dimension"), ["LY_07"])
            self.assertEqual(mapped.get("roughness"), ["LY_09"])
            self.assertEqual(mapped.get("text_notes"), ["LY_10"])
            self.assertEqual(mapped.get("frame_thick"), ["LY_11"])
            self.assertIn("LY_12", mapped.get("frame_thin", []))
            self.assertNotIn("LY_CUT", mapped.get("contour", []))
            self.assertTrue(any("主视图（+X向）" in i for i in res["issues"]), res["issues"])
            self.assertTrue(any("GB/T 131-2006 non-canonical" in i for i in res["issues"]), res["issues"])
            self.assertFalse(any("Inner-frame border overflow" in i for i in res["issues"]), res["issues"])

            sc = scan.inspect_sheet(files["dxf"], profile="auto")
            self.assertEqual(sc["drawing_no"], "AUTO-01-X", sc)
            self.assertNotEqual(sc["status"], "UNVERIFIED", sc)

    def test_auto_profile_single_layer_by_entity(self):
        """All entities on layer '0', distinguished purely by ByEntity lineweight/linetype/kind."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A4", "BYENT-01", title="单层实体测试", scale="1:1")
            s.ocgs[OUTLINE] = s.doc.add_ocg("0")
            s._pdf_rect(60, 90, 140, 150, OUTLINE, .5)
            # Emit thick contour (370=50), thin hidden (370=25, 6=HIDDEN2), thin center (370=25, 6=CENTER2)
            s._emit_dxf("LWPOLYLINE", [(8, "0"), (370, "50"), (6, "Continuous"), (90, 4), (70, 1),
                                       (10, "60"), (20, "90"), (10, "140"), (20, "90"), (10, "140"), (20, "150"), (10, "60"), (20, "150")])
            s._emit_dxf("LINE", [(8, "0"), (370, "25"), (6, "HIDDEN2"), (10, "90"), (20, "90"), (30, 0), (11, "90"), (21, "150"), (31, 0)])
            s._emit_dxf("LINE", [(8, "0"), (370, "25"), (6, "CENTER2"), (10, "100"), (20, "85"), (30, 0), (11, "100"), (21, "155"), (31, 0)])
            s.add_linear_dim((60, 90), (140, 90), (100, 78), 80.0)
            s._pdf_text(100, 80, "80", 2.5, center=True)
            files = s.save(root / "byent", with_dwg=False)

            # Collapse all entity layers to "0" while giving frame rects explicit lw
            tables, ents = audit.parse_dxf(files["dxf"])
            for e in ents:
                ly = audit.get_tag(e["tags"], 8, "0")
                lw_add = "50" if ly in (OUTLINE, FRAME_THICK) else "25"
                has_370 = any(k == 370 for k, _ in e["tags"])
                e["tags"] = [(k, "0" if k == 8 else v) for k, v in e["tags"]]
                if not has_370:
                    e["tags"].append((370, lw_add))
            prof = dp.bind_profile("auto", tables, ents)
            self.assertTrue(prof.summary().get("by_entity_mode"), prof.summary())
            self.assertEqual(prof.profile_status, "AUTO_INFERRED", prof.summary())
            res = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A4", parsed_dxf=(tables, ents), profile="auto")
            self.assertIsNone(res["registration"]["rule"], res["registration"])
            self.assertEqual(res["hidden_lines"], 1)
            self.assertEqual(res["center_lines"], 1)
            self.assertFalse(any("placed on layer 0" in i for i in res["issues"]), res["issues"])
            self.assertFalse(any("PARTIAL_AUTO_PROFILE" in i for i in res["issues"]), res["issues"])

    def test_by_entity_companion_ocgs(self):
        from importlib.util import find_spec
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A4", "MIX-01", title="混层", scale="1:1")
            for layer, lt, lw, x in (("MODEL", "Continuous", 50, 60), ("DASH", "HIDDEN2", 25, 90),
                                     ("0", "CENTER2", 25, 100), ("0", "Continuous", 50, 140)):
                s._emit_dxf("LINE", [(8, layer), (370, lw), (6, lt), (10, x), (20, 90), (11, x), (21, 150)])
            s.add_linear_dim((60, 90), (140, 90), (100, 78), 80.)
            files = s.save(root / "mixed", with_dwg=False)
            tables, ents = audit.parse_dxf(files["dxf"])
            for e in ents:
                tags = e["tags"]
                layer = audit.get_tag(tags, 8, "0")
                if layer not in ("MODEL", "DASH"):
                    e["tags"] = [(k, "0" if k == 8 else val) for k, val in tags]
                    if not any(k == 370 for k, _ in tags):
                        e["tags"].append((370, 50 if layer == FRAME_THICK else 25))
            prof = dp.bind_profile("auto", tables, ents)
            self.assertEqual(prof.profile_status, "AUTO_INFERRED")
            self.assertEqual(prof.mixed_layers, {"0"})
            mm = 72 / 25.4
            for case in ("MODEL", "UNRELATED", "FRAME_ONLY"):
                pdf = root / (case + ".pdf")
                with fitz.open() as doc:
                    pg = doc.new_page(width=297 * mm, height=210 * mm)
                    zero = doc.add_ocg("0")
                    pg.draw_rect((25*mm, 5*mm, 292*mm, 205*mm), width=.50*mm, oc=zero)
                    pg.draw_rect((112*mm, 173*mm, 292*mm, 205*mm), width=.50*mm, oc=zero)
                    if case != "FRAME_ONLY":
                        pg.draw_line((60*mm, 60*mm), (60*mm, 120*mm), width=.50*mm, oc=doc.add_ocg(case))
                        pg.draw_line((140*mm, 60*mm), (140*mm, 120*mm), width=.50*mm, oc=zero)
                        pg.draw_line((90*mm, 60*mm), (90*mm, 120*mm), width=.25*mm,
                                     dashes="[6 3] 0", oc=doc.add_ocg("DASH"))
                        pg.draw_rect((180*mm, 102*mm, 188*mm, 110*mm), width=.50*mm, fill=(0, 0, 0), oc=zero)
                    doc.save(pdf)
                report = audit.audit_pair(files["dxf"], pdf, expected_paper="A4",
                                          parsed_dxf=(tables, ents), profile="auto")
                reg = report["registration"]
                self.assertEqual(reg["rule"], None if case == "MODEL" else "PDF_REGISTRATION", reg)
                ev = gate.pdf_outline_evidence(pdf, "A4", profile=prof)
                self.assertEqual(ev["status"] == "PASS", case != "FRAME_ONLY", ev)
                if case == "MODEL":
                    self.assertEqual(reg["vector_hits"], 10)
                    with fitz.open(pdf) as doc:
                        if find_spec("OCP") is not None:
                            import visible_edges as ve
                            lines = ve.pdf_lines(doc[0], profile=prof)
                            self.assertTrue(any(abs(line.bounds[0] - 60) < .01 for line in lines))
                        paths, _, bands, _ = dp.pdf_vectors(doc[0], prof)
                        hidden = [p["layer"] for p in paths if dp.pdf_path_matches_role(
                            p, prof, "hidden", stroke_bands=bands)]
                        self.assertEqual(hidden, ["DASH"])

    def test_auto_profile_low_confidence_downgrades_to_partial_never_false_passes(self):
        """Ambiguous unweighted multi-layer sketch without frame must downgrade to PARTIAL_AUTO_PROFILE."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A4", "AMB-01", title="低置信度", scale="1:1")
            s._pdf_text(100, 100, "50", 2.5, center=True)
            files = s.save(root / "amb", with_dwg=False)
            # Construct ambiguous parsed entities: NO frame, 2 unweighted continuous layers L_A and L_B
            tables = {
                "LAYER": [
                    {"kind": "LAYER", "tags": [(2, "L_A"), (6, "Continuous"), (370, "-3"), (62, "7"), (70, "0"), (290, "1")]},
                    {"kind": "LAYER", "tags": [(2, "L_B"), (6, "Continuous"), (370, "-3"), (62, "7"), (70, "0"), (290, "1")]},
                ],
                "STYLE": [],
                "DIMSTYLE": [],
            }
            ents = [
                {"kind": "LINE", "tags": [(5, "1"), (8, "L_A"), (10, "50"), (20, "50"), (11, "110"), (21, "50")]},
                {"kind": "LINE", "tags": [(5, "2"), (8, "L_B"), (10, "50"), (20, "80"), (11, "110"), (21, "80")]},
            ]
            prof = dp.bind_profile("auto", tables, ents)
            self.assertTrue(prof.is_partial)
            self.assertEqual(prof.profile_status, "PARTIAL_AUTO_PROFILE")
            res = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A4", parsed_dxf=(tables, ents), profile="auto")
            self.assertEqual(res["profile_status"], "PARTIAL_AUTO_PROFILE")
            self.assertTrue(any("PARTIAL_AUTO_PROFILE" in i for i in res["issues"]), res["issues"])


class NonOcgPdfFallbackTests(unittest.TestCase):
    def test_release_gate_pdf_outline_fallback_and_frame_exclusion(self):
        """Flat non-OCG PDF: frame-only + thin lines must NOT pass; real thick interior contour passes with pdf_mode."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mm = 72.0 / 25.4
            # 1) Frame-only + thin interior line (0.25 mm) -> MUST NOT PASS!
            p_frame = root / "flat_frame_only.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=297 * mm, height=210 * mm)
                # Inner border (0.50 mm) + titleblock (0.50 mm) + thin interior line (0.25 mm)
                pg.draw_rect(fitz.Rect(25 * mm, 5 * mm, 292 * mm, 205 * mm), color=(0, 0, 0), width=0.50 * mm)
                pg.draw_rect(fitz.Rect(112 * mm, (210 - 37) * mm, 292 * mm, 205 * mm), color=(0, 0, 0), width=0.50 * mm)
                pg.draw_line(fitz.Point(60 * mm, 100 * mm), fitz.Point(160 * mm, 100 * mm), color=(0, 0, 0), width=0.25 * mm)
                pg.draw_line(fitz.Point(60 * mm, 110 * mm), fitz.Point(160 * mm, 110 * mm), color=(0, 0, 0), width=0.25 * mm)
                doc.save(p_frame)
            ev_frame = gate.pdf_outline_evidence(p_frame, "A4")
            self.assertEqual(ev_frame["pdf_mode"], "stroke_style_fallback")
            self.assertNotEqual(ev_frame["status"], "PASS", ev_frame)

            # 2) Add genuine thick (0.50 mm) interior part contour -> PASS with explicit stroke_style_fallback!
            p_ok = root / "flat_part_ok.pdf"
            with fitz.open(p_frame) as doc:
                pg = doc[0]
                pg.draw_line(fitz.Point(70 * mm, 80 * mm), fitz.Point(150 * mm, 80 * mm), color=(0, 0, 0), width=0.50 * mm)
                pg.draw_line(fitz.Point(70 * mm, 130 * mm), fitz.Point(150 * mm, 130 * mm), color=(0, 0, 0), width=0.50 * mm)
                doc.save(p_ok)
            ev_ok = gate.pdf_outline_evidence(p_ok, "A4")
            self.assertEqual(ev_ok["pdf_mode"], "stroke_style_fallback")
            self.assertEqual(ev_ok["status"], "PASS", ev_ok)

    def test_hole_projection_non_ocg_native_pdf_dash_array(self):
        """Non-OCG flat PDF with native PDF dash array '[6 3] 0' passes hole_projection & reports pdf_mode."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mm = 72.0 / 25.4
            pdf_ok = root / "flat_hole.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=297 * mm, height=210 * mm)
                # 0.50 mm thick end circle at (100, 150), r=5 mm
                cx, cy, r = 100.0, 150.0, 5.0
                pg.draw_circle(fitz.Point(cx * mm, (210 - cy) * mm), r * mm, color=(0, 0, 0), width=0.50 * mm)
                # 0.25 mm native PDF dashed hidden wall lines at x=95 and x=105, y=[80, 120]
                for wx in (95.0, 105.0):
                    sh = pg.new_shape()
                    sh.draw_line(fitz.Point(wx * mm, (210 - 80.0) * mm), fitz.Point(wx * mm, (210 - 120.0) * mm))
                    sh.finish(color=(0, 0, 0), width=0.25 * mm, dashes="[6 3] 0")
                    sh.commit()
                # Extra strokes to stabilize thick/thin histogram
                pg.draw_line(fitz.Point(40 * mm, 60 * mm), fitz.Point(140 * mm, 60 * mm), color=(0, 0, 0), width=0.50 * mm)
                doc.save(pdf_ok)

            tables = {
                "LAYER": [
                    {"kind": "LAYER", "tags": [(2, "VISIBLE"), (6, "CONTINUOUS"), (370, "50"), (62, "7"), (70, "0"), (290, "1")]},
                    {"kind": "LAYER", "tags": [(2, "HIDDEN"), (6, "DASHED"), (370, "25"), (62, "7"), (70, "0"), (290, "1")]},
                ]
            }
            ents = [
                {"kind": "CIRCLE", "tags": [(5, "C1"), (8, "VISIBLE"), (10, "100"), (20, "150"), (40, "5")]},
                {"kind": "LINE", "tags": [(5, "H1"), (8, "HIDDEN"), (10, "95"), (20, "80"), (11, "95"), (21, "120")]},
                {"kind": "LINE", "tags": [(5, "H2"), (8, "HIDDEN"), (10, "105"), (20, "80"), (11, "105"), (21, "120")]},
            ]
            holes = [{"id": "B1", "diameter_mm": 10, "end": {"center": [100, 150], "scale": 1},
                      "profiles": [{"view": "front", "axis": "y", "center": 100, "scale": 1, "spans": [[80, 120]]}]}]
            res = hp.review_holes((tables, ents), pdf_ok, holes, profile="autocad_iso")
            self.assertEqual(res[0]["status"], "PASS", res)
            self.assertEqual(res[0]["pdf_mode"], "stroke_style_fallback")

            # Negative control: cover right hidden wall with white patch -> MUST FAIL!
            pdf_cov = root / "flat_hole_cov.pdf"
            with fitz.open(pdf_ok) as doc:
                pg = doc[0]
                pg.draw_rect(fitz.Rect(103 * mm, (210 - 122) * mm, 107 * mm, (210 - 78) * mm), color=None, fill=(1, 1, 1))
                doc.save(pdf_cov)
            res_bad = hp.review_holes((tables, ents), pdf_cov, holes, profile="autocad_iso")
            self.assertEqual(res_bad[0]["status"], "FAIL", res_bad)

    def test_non_ocg_stroke_fallback_rejects_thin_and_dashed_as_contour(self):
        """In stroke_style_fallback mode, thin continuous and thick dashed paths must NEVER match contour."""
        with tempfile.TemporaryDirectory() as td:
            mm = 72.0 / 25.4
            p = Path(td) / "mix.pdf"
            with fitz.open() as doc:
                pg = doc.new_page(width=297 * mm, height=210 * mm)
                # 3 thick solid contour lines (0.50 mm)
                for y in (60, 70, 80):
                    pg.draw_line(fitz.Point(50 * mm, y * mm), fitz.Point(120 * mm, y * mm), color=(0, 0, 0), width=0.50 * mm)
                # 3 thin solid lines (0.25 mm)
                for y in (100, 110, 120):
                    pg.draw_line(fitz.Point(50 * mm, y * mm), fitz.Point(120 * mm, y * mm), color=(0, 0, 0), width=0.25 * mm)
                # 1 thick dashed line (0.50 mm, dashed)
                sh = pg.new_shape()
                sh.draw_line(fitz.Point(50 * mm, 140 * mm), fitz.Point(120 * mm, 140 * mm))
                sh.finish(color=(0, 0, 0), width=0.50 * mm, dashes="[4 2] 0")
                sh.commit()
                doc.save(p)
            prof = dp.resolve_profile("autocad_iso")
            with fitz.open(p) as doc:
                pg = doc[0]
                self.assertEqual(dp.pdf_inspect_mode(pg), "stroke_style_fallback")
                bands = dp.pdf_stroke_width_bands(pg, prof)
                contour_hits = [d for d in pg.get_drawings() if dp.pdf_path_matches_role(d, prof, "contour", has_ocg=False, stroke_bands=bands)]
                self.assertEqual(len(contour_hits), 3)


class SheetNormalizeTests(unittest.TestCase):
    def test_nested_insert_rotate_mirror_scale_basepoint_and_cycle_guard(self):
        """2-level nested INSERT with basepoint, 90-deg rotation, X-mirror (-1), 2x scale, layer-0 inheritance & cycle guard."""
        blocks = {
            "INNER": [
                {"kind": "LINE", "tags": [(5, "L1"), (8, "0"), (10, "10"), (20, "0"), (11, "20"), (21, "0")]},
                {"kind": "ARC", "tags": [(5, "A1"), (8, "0"), (10, "10"), (20, "0"), (40, "5"), (50, "0"), (51, "90")]},
            ],
            "OUTER": [
                # Insert INNER at (0,0) mirrored across Y-axis (sx=-1, sy=1)
                {"kind": "INSERT", "tags": [(5, "I_IN"), (8, "0"), (2, "INNER"), (10, "0"), (20, "0"), (41, "-1"), (42, "1"), (50, "0")]},
            ],
            "CYC_A": [{"kind": "INSERT", "tags": [(5, "CA"), (8, "VISIBLE"), (2, "CYC_B"), (10, "0"), (20, "0")]}],
            "CYC_B": [{"kind": "INSERT", "tags": [(5, "CB"), (8, "VISIBLE"), (2, "CYC_A"), (10, "0"), (20, "0")]}],
        }
        ents = [
            # Insert OUTER at (100, 50), rotated +90 deg, scaled 2x, on layer VISIBLE
            {"kind": "INSERT", "tags": [(5, "I_OUT"), (8, "VISIBLE"), (2, "OUTER"), (10, "100"), (20, "50"), (41, "2"), (42, "2"), (50, "90")]},
            {"kind": "INSERT", "tags": [(5, "I_CYC"), (8, "VISIBLE"), (2, "CYC_A"), (10, "0"), (20, "0")]},
        ]
        # INNER basepoint=(10, 0): L1 starts at (10,0)->local (0,0), ends at (20,0)->local (10,0)
        # Mirror sx=-1 -> (-10, 0); scale 2x -> (-20, 0); rot +90 -> (0, -20); translate (100,50) -> (100, 30)!
        norm = sn.normalize_parsed({"LAYER": []}, ents, blocks, block_bases={"INNER": (10.0, 0.0)}, expand_all_inserts=True)
        self.assertTrue(norm.normalized)
        self.assertEqual(norm.max_insert_depth, 2)
        lines = [e for e in norm.entities if e["kind"] == "LINE"]
        arcs = [e for e in norm.entities if e["kind"] == "ARC"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(arcs), 1)
        lt = lines[0]["tags"]
        # Layer 0 inherited VISIBLE!
        self.assertEqual(audit.get_tag(lt, 8), "VISIBLE")
        self.assertAlmostEqual(float(audit.get_tag(lt, 10)), 100.0, places=4)
        self.assertAlmostEqual(float(audit.get_tag(lt, 20)), 50.0, places=4)
        self.assertAlmostEqual(float(audit.get_tag(lt, 11)), 100.0, places=4)
        self.assertAlmostEqual(float(audit.get_tag(lt, 21)), 30.0, places=4)
        # ARC: local (0..90 deg) mirrored sx=-1 -> (90..180 deg) -> rot +90 deg -> (180..270 deg) CCW, r=10!
        at = arcs[0]["tags"]
        self.assertAlmostEqual(float(audit.get_tag(at, 40)), 10.0, places=4)
        self.assertAlmostEqual(float(audit.get_tag(at, 50)), 180.0, places=2)
        self.assertAlmostEqual(float(audit.get_tag(at, 51)), 270.0, places=2)

    def test_paperspace_dual_viewports_and_clipping_end_to_end(self):
        """Paper Space (67=1) frame/title + 2 VIEWPORTs projecting Model Space (67=0) views at 1:2 into A3."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Start with a valid A3 PDF + DXF template, then move frame/title to Paper Space (67=1) and views to Model Space (67=0)
            s = SheetBuilder("A3", "PS-VP-01", title="纸空间视口测试", scale="1:2")
            # Draw expected paper-space PDF vectors (Front [80..140, 190..240] and Top [80..140, 100..150])
            s._pdf_line((80, 190), (140, 190), OUTLINE, 0.50)
            s._pdf_line((140, 190), (140, 240), OUTLINE, 0.50)
            s._pdf_line((140, 240), (80, 240), OUTLINE, 0.50)
            s._pdf_line((80, 240), (80, 190), OUTLINE, 0.50)
            s._pdf_line((80, 100), (140, 100), OUTLINE, 0.50)
            s._pdf_line((140, 100), (140, 150), OUTLINE, 0.50)
            s._pdf_line((140, 150), (80, 150), OUTLINE, 0.50)
            s._pdf_line((80, 150), (80, 100), OUTLINE, 0.50)
            s.add_linear_dim((80, 190), (140, 190), (110, 178), 120.0)
            s._pdf_text(110, 180, "120", 3.5, center=True)
            files = s.save(root / "ps_vp", with_dwg=False)

            tables, orig_ents = audit.parse_dxf(files["dxf"])
            # Mark all template frame/title/dim entities as Paper Space (67=1)
            ps_ents = []
            for e in orig_ents:
                tags = [(k, v) for k, v in e["tags"] if k != 67] + [(67, "1")]
                ps_ents.append({"kind": e["kind"], "tags": tags})
            # Add two Paper Space VIEWPORTs (scale k = 0.5: ph=80, mh=160)
            # VP 2: paper center (110, 215), size 100x80 -> model center (0, 0), mh=160 (scale 0.5)
            ps_ents.append({"kind": "VIEWPORT", "tags": [
                (5, "VP2"), (67, "1"), (69, "2"), (68, "1"),
                (10, "110"), (20, "215"), (40, "100"), (41, "80"),
                (12, "0"), (22, "0"), (45, "160"), (51, "0"),
            ]})
            # VP 3: paper center (110, 125), size 100x80 -> model center (0, -300), mh=160 (scale 0.5)
            ps_ents.append({"kind": "VIEWPORT", "tags": [
                (5, "VP3"), (67, "1"), (69, "3"), (68, "1"),
                (10, "110"), (20, "125"), (40, "100"), (41, "80"),
                (12, "0"), (22, "-300"), (45, "160"), (51, "0"),
            ]})
            # Model Space (67=0): Front 120x100 centered at (0,0) -> projects to [80..140, 190..240]
            #                     Top   120x100 centered at (0,-300) -> projects to [80..140, 100..150]
            #                     Far stray box at (5000, 5000) -> MUST be clipped out!
            ms_ents = [
                {"kind": "LINE", "tags": [(5, "M1"), (8, OUTLINE), (67, "0"), (10, "-60"), (20, "-50"), (11, "60"), (21, "-50")]},
                {"kind": "LINE", "tags": [(5, "M2"), (8, OUTLINE), (67, "0"), (10, "60"), (20, "-50"), (11, "60"), (21, "50")]},
                {"kind": "LINE", "tags": [(5, "M3"), (8, OUTLINE), (67, "0"), (10, "60"), (20, "50"), (11, "-60"), (21, "50")]},
                {"kind": "LINE", "tags": [(5, "M4"), (8, OUTLINE), (67, "0"), (10, "-60"), (20, "50"), (11, "-60"), (21, "-50")]},
                {"kind": "LINE", "tags": [(5, "T1"), (8, OUTLINE), (67, "0"), (10, "-60"), (20, "-350"), (11, "60"), (21, "-350")]},
                {"kind": "LINE", "tags": [(5, "T2"), (8, OUTLINE), (67, "0"), (10, "60"), (20, "-350"), (11, "60"), (21, "-250")]},
                {"kind": "LINE", "tags": [(5, "T3"), (8, OUTLINE), (67, "0"), (10, "60"), (20, "-250"), (11, "-60"), (21, "-250")]},
                {"kind": "LINE", "tags": [(5, "T4"), (8, OUTLINE), (67, "0"), (10, "-60"), (20, "-250"), (11, "-60"), (21, "-350")]},
                {"kind": "LINE", "tags": [(5, "FAR"), (8, OUTLINE), (67, "0"), (10, "5000"), (20, "5000"), (11, "5100"), (21, "5000")]},
            ]
            combined = ps_ents + ms_ents
            norm = sn.normalize_parsed(tables, combined, {})
            self.assertTrue(norm.normalized)
            self.assertEqual(norm.space_mode, "paper_space_viewports")
            self.assertEqual(len(norm.viewports), 2)
            # Far stray line clipped out!
            self.assertFalse(any("FAR" in str(audit.get_tag(e["tags"], 5, "")) for e in norm.entities))

            # Full audit_pair on the Paper Space DXF succeeds with exact 长对正 alignment!
            res = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A3", parsed_dxf=(tables, combined), profile="auto")
            self.assertEqual(res["normalization"]["space_mode"], "paper_space_viewports")
            self.assertEqual(len(res["view_clusters"]), 2, res["view_clusters"])
            self.assertTrue(any("长对正" in c["pair"] and c["dx_left"] == 0.0 for c in res["projection_checks"]), res["projection_checks"])

    def test_enlarged_2x_a3_frame_normalized_and_real_1to1_a1_not_confused(self):
        """2x enlarged A3 frame (840x594) normalizes to A3 1:1; real 1:1 A1 (841x594) stays untouched!"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1) Build a 1:1 A3 sheet, then scale all DXF coordinates by k=2 and shift by (+100, +50)
            s = SheetBuilder("A3", "SCALED-02", title="放大图框测试", scale="1:2")
            s.add_rect(80, 180, 160, 240, OUTLINE)
            s.add_linear_dim((80, 180), (160, 180), (120, 168), 160.0)
            s._pdf_text(120, 170, "160", 3.5, center=True)
            files = s.save(root / "scaled_a3", with_dwg=False)

            tables, ents = audit.parse_dxf(files["dxf"])
            blocks = audit.parse_blocks(files["dxf"])
            m_enlarge = sn.mat_mul(sn.mat_translate(100.0, 50.0), sn.mat_scale(2.0, 2.0))
            big_blocks: dict = {}
            big_ents = [
                te for e in ents
                if (te := sn.transform_entity(e, m_enlarge, blocks_src=blocks, blocks_dst=big_blocks)) is not None
            ]
            norm = sn.normalize_parsed(tables, big_ents, big_blocks)
            self.assertTrue(norm.normalized)
            self.assertEqual(norm.space_mode, "model_scaled_frame")
            self.assertEqual(norm.detected_paper, "A3")
            self.assertAlmostEqual(norm.frame_scale, 2.0, places=4)
            self.assertAlmostEqual(norm.coord_offset[0], 100.0, places=3)
            self.assertAlmostEqual(norm.coord_offset[1], 50.0, places=3)

            # Audit & scan seamlessly pass on the 2x-enlarged DXF + 1:1 A3 PDF!
            res = audit.audit_pair(
                files["dxf"], files["pdf"], expected_paper="A3",
                parsed_dxf=(tables, big_ents), dxf_blocks=big_blocks, profile="auto",
            )
            self.assertEqual(res["normalization"]["frame_scale"], 2.0)
            self.assertFalse(any("Inner-frame border overflow" in i for i in res["issues"]), res["issues"])
            sc = scan.inspect_sheet(files["dxf"], parsed_blocks=((tables, big_ents), big_blocks), profile="auto")
            self.assertEqual(sc["drawing_no"], "SCALED-02", sc)
            self.assertEqual(sc["paper"], "A3")
            self.assertEqual(sc["normalization"]["space_mode"], "model_scaled_frame")

            # 2) Negative control: Real 1:1 A1 sheet (841x594, margins 25/10, TB 180x56) MUST NOT be treated as 2x A3!
            s_a1 = SheetBuilder("A1", "REAL-A1-01", title="真实A1图幅", scale="1:1")
            s_a1.add_rect(100, 200, 300, 400, OUTLINE)
            f_a1 = s_a1.save(root / "real_a1", with_dwg=False)
            t_a1, e_a1 = audit.parse_dxf(f_a1["dxf"])
            norm_a1 = sn.normalize_parsed(t_a1, e_a1, {})
            self.assertFalse(norm_a1.normalized, norm_a1.summary())
            self.assertEqual(norm_a1.frame_scale, 1.0)

    def test_section_review_non_ocg_pdf_fallback_and_cli_subprocesses(self):
        """Non-OCG flat PDF section_review fallback + real CLI subprocesses (--profile auto, sheet_normalize)."""
        import subprocess
        import sys
        from _synthetic_fixtures import build_release_package
        import section_review as sr

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pkg = build_release_package(root / "pkg")
            row = next(r for r in pkg["manifest"]["sheets"] if r["drawing_no"] == "GB-P02")
            p02_base = pkg["drawings"] / row["stem"]
            plan = sr.prepare(pkg["p02_extra"]["snapshot"], pkg["p02_extra"]["registration"])
            parsed = audit.parse_dxf(p02_base.with_suffix(".dxf"))

            # 1) Strip all OCG layers from P02 PDF -> section_review passes in explicit stroke_style_fallback mode!
            flat_pdf = root / "p02_flat.pdf"
            _strip_pdf_ocgs(p02_base.with_suffix(".pdf"), flat_pdf)
            sec_res = sr.review_section(parsed[1], plan, flat_pdf)
            self.assertEqual(sec_res["status"], "PASS_SCOPED")
            self.assertEqual(sec_res["pdf_mode"], "stroke_style_fallback")
            self.assertTrue(all(sec_res["pdf_strokes_per_land"]))

            # 2) CLI smoke: sheet_normalize.py, audit_gb_drawing.py --profile auto, sheet_scan.py --profile auto
            import os
            here = Path(__file__).resolve().parent
            utf8_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            p_norm = subprocess.run(
                [sys.executable, "-B", str(here / "sheet_normalize.py"), str(p02_base.with_suffix(".dxf"))],
                capture_output=True, text=True, encoding="utf-8", env=utf8_env,
            )
            self.assertEqual(p_norm.returncode, 0, p_norm.stderr)
            norm_out = json.loads(p_norm.stdout)
            self.assertEqual(norm_out["status"], "OK")
            self.assertEqual(norm_out["space_mode"], "model_1to1")

            p_aud = subprocess.run(
                [sys.executable, "-B", str(here / "audit_gb_drawing.py"), str(p02_base.with_suffix(".dxf")),
                 "--profile", "auto", "--no-write"],
                capture_output=True, text=True, encoding="utf-8", env=utf8_env,
            )
            self.assertEqual(p_aud.returncode, 0, p_aud.stderr)
            self.assertIn("AUTO_INFERRED", p_aud.stdout)

            p_sc = subprocess.run(
                [sys.executable, "-B", str(here / "sheet_scan.py"), str(p02_base.with_suffix(".dxf")),
                 "--profile", "auto", "--summary"],
                capture_output=True, text=True, encoding="utf-8", env=utf8_env,
            )
            self.assertIn(p_sc.returncode, (0, 1), p_sc.stderr)
            sc_out = json.loads(p_sc.stdout)
            self.assertEqual(sc_out["profile"], "auto")
            self.assertNotEqual(sc_out["status"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
