"""Offline regressions for drawing_profile, ISS-001/002/003/004/006/007/008/009/012/015."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from _synthetic_fixtures import (
    SheetBuilder,
    OUTLINE,
    HIDDEN,
    CENTER,
    DIM,
    TEXT,
    GDT,
    SURF,
    FRAME_THICK,
    FRAME_THIN,
    BALLOON,
    _pair,
    _fmt,
)
import audit_gb_drawing as audit
import dimension_layout as dlay
import direct_diameter as dd
import drawing_profile as dp
import gb_cad_engine as eng
import hole_projection as hp
import leader_check as lc
import pattern_projection as pp
import release_gate as gate
import render_inspection as ri
import sheet_scan as scan


class ProfileConfigTests(unittest.TestCase):
    def test_builtin_presets_and_multi_segment_drawing_no(self):
        for name in ("gb_skill", "solidworks", "caxa", "autocad_iso"):
            p = dp.resolve_profile(name)
            self.assertEqual(p.name, name)
            self.assertEqual(p.mode, "preset")
            self.assertEqual(p.match_drawing_no("GB-P01"), "GB-P01")
            self.assertEqual(p.match_drawing_no("AB-C-01"), "AB-C-01")
            self.assertEqual(p.match_drawing_no("X100-02-003"), "X100-02-003")
            self.assertIsNone(p.match_drawing_no("NOT-A-CODE"))
        caxa = dp.resolve_profile("caxa")
        self.assertTrue(caxa.layer_has_role("粗实线层", "contour"))
        self.assertEqual(caxa.match_drawing_no("图号: AB-C-01"), "AB-C-01")

    def test_custom_map_validation_and_multi_role_layer(self):
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / "custom.json"
            mp.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "name": "third_party",
                        "extends": "autocad_iso",
                        "layers": {
                            "contour": ["VISIBLE"],
                            "gdt_datum": ["GDT"],
                            "roughness": ["GDT"],
                            "paper_edge": ["FRAME_OUTER"],
                        },
                    }
                ),
                encoding="utf-8",
            )
            p = dp.resolve_profile(map_path=mp)
            self.assertEqual(p.mode, "custom_map")
            self.assertTrue(p.layer_has_role("GDT", "gdt_datum"))
            self.assertTrue(p.layer_has_role("GDT", "roughness"))
            self.assertIn("gdt_datum", p.roles_of("GDT"))
            self.assertIn("roughness", p.roles_of("GDT"))
            self.assertTrue(p.is_paper_edge_layer("FRAME_OUTER"))

            bad = Path(td) / "bad.json"
            bad.write_text(json.dumps({"schema": 1, "layers": {"nonexistent_role": ["X"]}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                dp.resolve_profile(map_path=bad)


class FalsePassAndAlignmentTests(unittest.TestCase):
    def _build_diametric_sheet(self, tmp: Path, *, text_xy: tuple[float, float], text_str: str = "∅40",
                               arc_hit: bool = False, circle_hit: bool = False, hidden_hit: bool = False,
                               code: str = "XY-B-01") -> dict[str, Path]:
        s = SheetBuilder("A3", code, title="直径复核样张", scale="1:1")
        cx, cy, r = 150.0, 180.0, 20.0
        s.add_circle(cx, cy, r, OUTLINE)
        # Optional outer arc / second hole circle / hidden wall
        if arc_hit:
            # Outer R30 arc centered at (150,180) spanning 180..270 deg (passes right through (125.4,162.8))
            s._emit_dxf(
                "ARC",
                [(8, OUTLINE), (10, _fmt(cx)), (20, _fmt(cy)), (30, 0), (40, "30"), (50, "180"), (51, "270")],
            )
        if circle_hit:
            s.add_circle(text_xy[0] + 1.2, text_xy[1], 1.65, OUTLINE)
        if hidden_hit:
            s.add_line((text_xy[0], text_xy[1] - 15.0), (text_xy[0], text_xy[1] + 15.0), HIDDEN, linetype="HIDDEN2")

        # Add native diametric DIMENSION (type 70=3) with block arrows, spanning stroke, and rotated MTEXT
        # Intentionally omit PDF text span for the rotated SHX dim text to simulate AutoCAD PDF export!
        ang = math.radians(35.0)
        ux, uy = math.cos(ang), math.sin(ang)
        p1 = (cx + r * ux, cy + r * uy)
        p2 = (cx - r * ux, cy - r * uy)
        bname = "*D99"

        def arrow_tri(tip, toward):
            dx, dy = toward[0] - tip[0], toward[1] - tip[1]
            L = math.hypot(dx, dy)
            ex, ey = dx / L, dy / L
            nx, ny = -ey, ex
            b_pt = (tip[0] + 3.0 * ex, tip[1] + 3.0 * ey)
            return [tip, (b_pt[0] + 0.5 * nx, b_pt[1] + 0.5 * ny), (b_pt[0] - 0.5 * nx, b_pt[1] - 0.5 * ny)]

        tri1 = arrow_tri(p1, p2)
        tri2 = arrow_tri(p2, p1)
        b_ents = [
            _pair(0, "LINE") + _pair(5, s._h()) + _pair(8, DIM)
            + _pair(10, _fmt(p1[0])) + _pair(20, _fmt(p1[1])) + _pair(30, 0)
            + _pair(11, _fmt(p2[0])) + _pair(21, _fmt(p2[1])) + _pair(31, 0),
        ]
        for tri in (tri1, tri2):
            b_ents.append(
                _pair(0, "SOLID") + _pair(5, s._h()) + _pair(8, DIM)
                + _pair(10, _fmt(tri[0][0])) + _pair(20, _fmt(tri[0][1])) + _pair(30, 0)
                + _pair(11, _fmt(tri[1][0])) + _pair(21, _fmt(tri[1][1])) + _pair(31, 0)
                + _pair(12, _fmt(tri[2][0])) + _pair(22, _fmt(tri[2][1])) + _pair(32, 0)
                + _pair(13, _fmt(tri[2][0])) + _pair(23, _fmt(tri[2][1])) + _pair(33, 0)
            )
        b_ents.append(
            _pair(0, "MTEXT") + _pair(5, s._h()) + _pair(8, DIM) + _pair(7, "GB_FS")
            + _pair(10, _fmt(text_xy[0])) + _pair(20, _fmt(text_xy[1])) + _pair(30, 0)
            + _pair(40, "3.5") + _pair(71, 5) + _pair(11, _fmt(ux)) + _pair(21, _fmt(uy)) + _pair(31, 0)
            + _pair(1, text_str)
        )
        s.add_block(bname, b_ents)
        s._emit_dxf(
            "DIMENSION",
            [
                (8, DIM), (2, bname), (3, "GB_DIM"), (70, 3),
                (10, _fmt(p1[0])), (20, _fmt(p1[1])), (30, 0),
                (15, _fmt(p2[0])), (25, _fmt(p2[1])), (35, 0),
                (11, _fmt(text_xy[0])), (21, _fmt(text_xy[1])), (31, 0),
                (42, "40"), (1, ""),
            ],
        )
        # Plot PDF line & arrows for direct_diameter PDF check
        s._pdf_line(p1, p2, DIM, 0.25)
        for tri in (tri1, tri2):
            s.page.draw_polyline([s._pt(*p) for p in tri] + [s._pt(*tri[0])],
                                 color=(0, 0, 0), fill=(0, 0, 0), width=0.1, oc=s.ocgs[DIM])
        # One clean linear dim with PDF text so audit zero-blindness guard sees PDF_TXT > 0
        s.add_linear_dim((60, 140), (110, 140), (85, 130), 50.0)
        s._pdf_text(85, 132, "50", 3.5, center=True)
        return s.save(tmp / code, with_dwg=False)

    def test_iss001_text_over_arc_circle_hidden_caught_by_both_audit_and_direct_diameter(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Clean placement in open space -> PASS_DIRECT & 0 DXF text collisions
            clean = self._build_diametric_sheet(root / "clean", text_xy=(188.0, 206.0))
            res_clean_dd = dd.check(clean["dxf"], [[150, 180, 40]])
            self.assertEqual(res_clean_dd["status"], "PASS_DIRECT", res_clean_dd)
            res_clean_aud = audit.audit_pair(clean["dxf"], clean["pdf"], expected_paper="A3")
            self.assertEqual(res_clean_aud["dxf_text_collisions"], [])

            # 1) Over thick ARC (simulates T1-B pass1 Ø40.4 on R30)
            bad_arc = self._build_diametric_sheet(root / "arc", text_xy=(125.4, 162.8), arc_hit=True)
            res_arc_dd = dd.check(bad_arc["dxf"], [[150, 180, 40]])
            self.assertEqual(res_arc_dd["status"], "REVIEW")
            self.assertIn("TEXT_COLLISION", res_arc_dd["checks"][0]["errors"])
            res_arc_aud = audit.audit_pair(bad_arc["dxf"], bad_arc["pdf"], expected_paper="A3")
            self.assertTrue(any("Text-geometry occlusion" in i and "ARC" in i for i in res_arc_aud["issues"]), res_arc_aud["issues"])

            # 2) Over thick CIRCLE (simulates T3 pass2 4xØ6.6 on hole circle)
            bad_cir = self._build_diametric_sheet(root / "cir", text_xy=(185.0, 204.0), circle_hit=True)
            res_cir_dd = dd.check(bad_cir["dxf"], [[150, 180, 40]])
            self.assertEqual(res_cir_dd["status"], "REVIEW")
            self.assertIn("TEXT_COLLISION", res_cir_dd["checks"][0]["errors"])
            res_cir_aud = audit.audit_pair(bad_cir["dxf"], bad_cir["pdf"], expected_paper="A3")
            self.assertTrue(any("Text-geometry occlusion" in i and "CIRCLE" in i for i in res_cir_aud["issues"]), res_cir_aud["issues"])

            # 3) Over HIDDEN line (simulates T3 pass2 4xØ11 on dashed wall)
            bad_hid = self._build_diametric_sheet(root / "hid", text_xy=(185.0, 204.0), hidden_hit=True)
            res_hid_dd = dd.check(bad_hid["dxf"], [[150, 180, 40]])
            self.assertEqual(res_hid_dd["status"], "REVIEW")
            self.assertIn("TEXT_COLLISION", res_hid_dd["checks"][0]["errors"])
            res_hid_aud = audit.audit_pair(bad_hid["dxf"], bad_hid["pdf"], expected_paper="A3")
            self.assertTrue(any("Text-geometry occlusion" in i and "hidden" in i for i in res_hid_aud["issues"]), res_hid_aud["issues"])

            # 4) Multi-segment drawing number XY-B-01 accepted by sheet_scan under default gb_skill
            sc_res = scan.inspect_sheet(clean["dxf"])
            self.assertEqual(sc_res["drawing_no"], "XY-B-01")
            self.assertNotEqual(sc_res["status"], "UNVERIFIED")

            # 5) PDF SHX annotation vs cubic-Bezier circle contour (must catch true curve crossing
            #    without polluting SHX ink-bbox estimation on PyMuPDF 1.x or 2.x)
            s_hit = SheetBuilder("A4", "XY-B-02", title="曲线压字测试", scale="1:1")
            s_hit.add_circle(100.0, 130.0, 3.0, OUTLINE)
            s_hit.add_linear_dim((108.0, 122.0), (108.0, 138.0), (96.0, 133.0), 16.0,
                                 angle_deg=90.0, shx_annot_text="16.00")
            f_hit = s_hit.save(root / "shx_curve_hit", with_dwg=False)
            r_hit = audit.audit_pair(f_hit["dxf"], f_hit["pdf"], expected_paper="A4")
            self.assertTrue(any("Digit occlusion" in i and "16.00" in i for i in r_hit["issues"]), r_hit["issues"])

            s_ok = SheetBuilder("A4", "XY-B-03", title="曲线清净测试", scale="1:1")
            s_ok.add_circle(100.0, 130.0, 3.0, OUTLINE)
            s_ok.add_linear_dim((108.0, 122.0), (108.0, 138.0), (80.0, 133.0), 16.0,
                                angle_deg=90.0, shx_annot_text="16.00")
            f_ok = s_ok.save(root / "shx_curve_ok", with_dwg=False)
            r_ok = audit.audit_pair(f_ok["dxf"], f_ok["pdf"], expected_paper="A4")
            self.assertFalse(any("Digit occlusion" in i for i in r_ok["issues"]), r_ok["issues"])

    def test_iss002_short_wall_and_detached_section_island_alignment(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Front: [70, 196]..[134, 262] (W=64, H=66)
            # Top:   [70, 62]..[134, 154] (W=64, D=92)
            # Left:  main body [242, 196]..[317, 262] + detached island [225, 215]..[230, 220] (5x5mm lip across 12mm cut gap!)
            # Total Left width = 317 - 225 = 92 mm == Top depth 92 mm!
            s = SheetBuilder("A3", "GB-S02", title="剖面聚类测试", scale="1:1")
            s.add_rect(70, 196, 134, 262, OUTLINE)
            s.add_rect(70, 62, 134, 154, OUTLINE)
            s.add_rect(242, 196, 317, 262, OUTLINE)
            # Draw the 5x5 mm detached cut lip using individual short LINEs (<= 6.5 mm!)
            s.add_line((225, 215), (230, 215), OUTLINE)
            s.add_line((230, 215), (230, 220), OUTLINE)
            s.add_line((230, 220), (225, 220), OUTLINE)
            s.add_line((225, 220), (225, 215), OUTLINE)
            # Add an isolated 5 mm section cut mark outside Front — must NOT distort view bounds
            s.add_line((62, 229), (67, 229), OUTLINE)
            s.add_linear_dim((70, 196), (134, 196), (102, 185), 64.0)
            s._pdf_text(102, 187, "64", 3.5, center=True)
            files = s.save(root / "ok_sec", with_dwg=False)
            res = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A3")
            self.assertFalse(any("宽相等" in i for i in res["issues"]), res["issues"])
            w_check = [c for c in res["projection_checks"] if "宽相等" in c["pair"]]
            self.assertEqual(len(w_check), 1)
            self.assertAlmostEqual(w_check[0]["left_depth"], 92.0, places=2)
            self.assertAlmostEqual(w_check[0]["diff"], 0.0, places=2)

            # Negative control: real 2.0 mm alignment error must still be caught!
            s2 = SheetBuilder("A3", "GB-S03", title="剖面错位负控", scale="1:1")
            s2.add_rect(70, 196, 134, 262, OUTLINE)
            s2.add_rect(70, 62, 134, 154, OUTLINE)
            s2.add_rect(227, 196, 317, 262, OUTLINE)  # width 90 vs 92 -> 2.0 mm error
            s2.add_linear_dim((70, 196), (134, 196), (102, 185), 64.0)
            s2._pdf_text(102, 187, "64", 3.5, center=True)
            files2 = s2.save(root / "bad_sec", with_dwg=False)
            res2 = audit.audit_pair(files2["dxf"], files2["pdf"], expected_paper="A3")
            self.assertTrue(any("宽相等" in i for i in res2["issues"]), res2["issues"])


class CustomProfileAuditAndScanTests(unittest.TestCase):
    def test_third_party_layers_with_map_and_honest_unaudited_roles(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Build a synthetic A3 drawing on non-skill custom layers
            s = SheetBuilder("A3", "CUST-01-A", title="自定义层样图", scale="1:1")
            s.add_rect(70, 190, 150, 250, OUTLINE)
            s.add_circle(110, 220, 10.0, OUTLINE)
            s.add_line((90, 190), (90, 250), HIDDEN, linetype="HIDDEN2")
            s.add_line((110, 185), (110, 255), CENTER, linetype="CENTER2")
            s.add_linear_dim((70, 190), (150, 190), (110, 178), 80.0)
            s._pdf_text(110, 180, "80", 3.5, center=True)
            # Add banned view caption with full-width parentheses
            s.add_mtext("主视图（+X向）", (110, 165), 3.5, layer=TEXT)
            # Add inverted LINE-based 60-deg roughness V-hook on SURF layer (short=2.56, long=5.6, pointing down)
            s.add_line((134.0, 190.0), (132.72, 187.78), SURF)
            s.add_line((134.0, 190.0), (136.80, 185.15), SURF)
            s.add_line((136.80, 185.15), (142.00, 185.15), SURF)
            files = s.save(root / "custom", with_dwg=False)

            # Rewrite layer names & style in DXF + PDF OCG? Keep PDF text + remap DXF layers to custom schema
            remap = {
                OUTLINE: "VISIBLE",
                HIDDEN: "HIDDEN",
                CENTER: "CENTER",
                DIM: "DIM",
                TEXT: "TEXT",
                GDT: "GDT",
                SURF: "GDT",
                FRAME_THICK: "FRAME_THICK",
                FRAME_THIN: "FRAME_OUTER",
            }
            dxf_txt = files["dxf"].read_text(encoding="utf-8")
            for old, new in remap.items():
                dxf_txt = dxf_txt.replace(old, new)
            # Also change 3 MTEXT styles to CUSTOM_TXT and prefix title drawing no with "图号: "
            dxf_txt = dxf_txt.replace("CUST-01-A", "图号: CUST-01-A", 1)
            files["dxf"].write_text(dxf_txt, encoding="utf-8")

            # 1) Under default gb_skill: must NOT silently pass; must report contour in unaudited_roles!
            r_def = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A3")
            self.assertIn("contour", r_def["unaudited_roles"])
            self.assertTrue(any("matched 0 visible contour entities" in i for i in r_def["issues"]), r_def["issues"])

            # 2) Under custom --map: audits all mapped roles, catches view caption & inverted Ra, no FRAME_OUTER overflow!
            mp = root / "map.json"
            mp.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "name": "third_party_test",
                        "layers": {
                            "contour": ["VISIBLE"],
                            "hidden": ["HIDDEN"],
                            "center": ["CENTER"],
                            "dimension": ["DIM"],
                            "gdt_datum": ["GDT"],
                            "roughness": ["GDT"],
                            "text_notes": ["TEXT"],
                            "frame_thick": ["FRAME_THICK"],
                            "frame_thin": ["FRAME_OUTER"],
                            "paper_edge": ["FRAME_OUTER"],
                        },
                        "drawing_no_prefix_strip": "^图号\\s*[:：]?\\s*",
                        "allowed_text_styles": ["GB_FS"],
                        "strict_gb_style": True,
                        "strict_2to1_lineweight": True,
                        "paper_edge_exempt": True,
                        "titleblock": {"mode": "geom", "width_mm": 180, "height_mm": 56, "drawing_no_box": "any_in_titleblock"},
                    }
                ),
                encoding="utf-8",
            )
            prof = dp.resolve_profile(map_path=mp)
            r_map = audit.audit_pair(files["dxf"], files["pdf"], expected_paper="A3", profile=prof)
            self.assertEqual(r_map["hidden_lines"], 1)
            self.assertEqual(r_map["center_lines"], 1)
            self.assertFalse(any("Inner-frame border overflow" in i for i in r_map["issues"]), r_map["issues"])
            self.assertTrue(any("主视图（+X向）" in i for i in r_map["issues"]), r_map["issues"])
            self.assertTrue(any("GB/T 131-2006 non-canonical" in i for i in r_map["issues"]), r_map["issues"])

            # 3) sheet_scan with custom profile recognizes CUST-01-A (even with "图号: " prefix!)
            sc_map = scan.inspect_sheet(files["dxf"], profile=prof)
            self.assertEqual(sc_map["drawing_no"], "CUST-01-A")
            self.assertNotEqual(sc_map["status"], "UNVERIFIED")

            # 4) pattern_projection & hole_projection & leader_check accept custom profile
            tables, ents = audit.parse_dxf(files["dxf"])
            pat = pp.review_pattern(
                ents,
                {"id": "P1", "origin": [0, 0], "scale": 1, "region": [60, 180, 160, 260], "circles": [[110, 220, 20]]},
                profile=prof,
            )
            self.assertEqual(pat["matched"], 1)
            self.assertEqual(pat["findings"], [])

            # Hole check on custom layers
            hole_ents = [
                {"kind": "CIRCLE", "tags": [(5, "A1"), (8, "VISIBLE"), (10, "110"), (20, "220"), (40, "5")]},
                {"kind": "LINE", "tags": [(5, "A2"), (8, "HIDDEN"), (10, "105"), (20, "100"), (11, "105"), (21, "120")]},
                {"kind": "LINE", "tags": [(5, "A3"), (8, "HIDDEN"), (10, "115"), (20, "100"), (11, "115"), (21, "120")]},
            ]
            hres = hp.check_holes(
                hole_ents,
                [{"id": "H1", "diameter_mm": 10, "end": {"center": [110, 220], "scale": 1},
                  "profiles": [{"view": "front", "axis": "y", "center": 110, "scale": 1, "spans": [[100, 120]]}]}],
                profile=prof,
            )
            self.assertEqual(hres[0]["status"], "PASS", hres)

            # Leader check on custom balloon/text layers
            prof_asm = dp.resolve_profile(
                map_path=None,
                profile=dp._build_profile(
                    dp._merge_profile_spec(
                        dp.PRESETS["autocad_iso"],
                        {"layers": {"balloon": ["ITEM_NO"], "text_notes": ["TEXT"]}},
                    ),
                    mode="custom_map",
                    preset_base="autocad_iso",
                ),
            )
            l_ents = [
                {"kind": "MTEXT", "tags": [(8, "ITEM_NO"), (10, "100"), (20, "150"), (1, "1")]},
                {"kind": "LINE", "tags": [(8, "ITEM_NO"), (10, "92.5"), (20, "145.24"), (11, "107.5"), (21, "145.24")]},
                {"kind": "LINE", "tags": [(8, "ITEM_NO"), (10, "92.5"), (20, "145.24"), (11, "80"), (21, "130")]},
                {"kind": "CIRCLE", "tags": [(8, "ITEM_NO"), (10, "80"), (20, "130"), (40, "0.75")]},
            ]
            for i in range(4):
                pts = [(80 + 0.75 * math.cos((i + k) * math.pi / 2), 130 + 0.75 * math.sin((i + k) * math.pi / 2)) for k in (0, 1, 0.5)]
                l_ents.append({"kind": "SOLID", "tags": [(8, "ITEM_NO"), (10, "80"), (20, "130"), (11, str(pts[0][0])), (21, str(pts[0][1])), (12, str(pts[1][0])), (22, str(pts[1][1])), (13, str(pts[2][0])), (23, str(pts[2][1]))]})
            l_ents.extend([
                {"kind": "MTEXT", "tags": [(8, "TEXT"), (10, "240"), (20, "70"), (1, "1")]},
                {"kind": "MTEXT", "tags": [(8, "TEXT"), (10, "290"), (20, "70"), (1, "支架")]},
                {"kind": "MTEXT", "tags": [(8, "TEXT"), (10, "340"), (20, "70"), (1, "1")]},
            ])
            lres = lc.review_leaders(l_ents, {"rows": [[1, "支架", 1, 80, 130, "dot"]], "bom": [240, 290, 340, 70, 8]}, profile=prof_asm)
            self.assertEqual(lres["matched"], 1, lres)
            self.assertEqual(lres["findings"], [])


class EngineLayoutAndRenderTests(unittest.TestCase):
    def test_iss003_unified_roughness_never_overflows_any_paper(self):
        for paper in ("A4", "A4V", "A3", "A2", "A1", "A0"):
            for val in ("Ra 6.3", "Ra 12.5", "Ra 0.025", "Rz 25"):
                lay = eng.compute_unified_roughness_layout(paper, paper in ("A4", "A4V"), val)
                self.assertGreaterEqual(lay["right_clearance_mm"], 3.5, (paper, val, lay))
                self.assertLess(lay["x_lbl"], lay["x_tip"], (paper, val, lay))

    def test_iss009_diametric_chord_points_direction(self):
        for ang in (30.0, 145.0, 210.0, 325.0):
            p1, p2 = eng.diametric_chord_points((100.0, 100.0), 10.0, ang)
            # p1 (ChordPoint) MUST be in +angle_deg direction from center!
            got = math.degrees(math.atan2(p1[1] - 100.0, p1[0] - 100.0)) % 360.0
            self.assertAlmostEqual(got, ang % 360.0, places=5)
            self.assertAlmostEqual(math.dist(p1, p2), 20.0, places=5)

    def test_iss004_iss012_pdfshx_restore_str_paths_and_arg_guards(self):
        # Mock AutoCAD app/doc to test PDFSHX capture/restore + str paths offline (zero CAD needed)
        vars_store = {"PDFSHX": 1, "BACKGROUNDPLOT": 1}
        doc = MagicMock()
        doc.GetVariable.side_effect = lambda k: vars_store.get(k, 0)

        def _set_var(k, v):
            vars_store[k] = v.value if hasattr(v, "value") else v

        doc.SetVariable.side_effect = _set_var
        doc.ModelSpace.Layout.GetCanonicalMediaNames.return_value = [eng.PAPER_SPECS["A3"]["media"]]
        doc.Plot.PlotToFile.side_effect = lambda p, _: (Path(p).write_bytes(b"%PDF-1.4\n"), True)[1]
        doc.SaveAs.side_effect = lambda p, _: Path(p).write_bytes(b"AC1032dummy")
        app = MagicMock()
        app.Documents.Add.return_value = doc
        app.GetAcadState.return_value.IsQuiescent = True

        with tempfile.TemporaryDirectory() as td, patch.object(eng, "P2", side_effect=lambda pts: pts):
            d = eng.GBDrawing(app, paper="A3")
            self.assertEqual(vars_store["PDFSHX"], 2)
            # Argument type guards (ISS-012)
            with self.assertRaises(TypeError):
                d.dim_linear((0, 0), (10, 0), 20.0, 1.0)
            with self.assertRaises(TypeError):
                d.gdt((0, 0), (0, 1), 5.0, (1, 0), 5.0, "flat", "0.02")
            # save_and_plot accepts plain str paths and restores PDFSHX=1 before closing!
            dwg_s = str(Path(td) / "out.dwg")
            pdf_s = str(Path(td) / "out.pdf")
            dxf_s = str(Path(td) / "out.dxf")
            d.save_and_plot(dwg_s, pdf_s, dxf_s)
            self.assertEqual(vars_store["PDFSHX"], 1)
            self.assertTrue(Path(dwg_s).is_file() and Path(pdf_s).is_file() and Path(dxf_s).is_file())

            # Context manager restores PDFSHX and closes doc even on unhandled exception
            vars_store["PDFSHX"] = 1
            doc.Close.reset_mock()
            with self.assertRaises(RuntimeError):
                with eng.GBDrawing(app, paper="A3") as d2:
                    self.assertEqual(vars_store["PDFSHX"], 2)
                    raise RuntimeError("boom")
            self.assertEqual(vars_store["PDFSHX"], 1)
            doc.Close.assert_called_once_with(False)

    def test_pdfshx2_invisible_span_does_not_self_collide_with_own_shx_strokes(self):
        import fitz

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A4", "GB-P99", title="SHX测试", scale="1:1")
            s.add_rect(60, 90, 120, 140, OUTLINE)
            s.add_linear_dim((60, 90), (120, 90), (90, 78), 60.0)
            files = s.save(root / "shx2", with_dwg=False)
            # Inject a PDFSHX=2 style invisible text span (render_mode=3 -> alpha=0)
            # with short SHX glyph vector strokes inside its bbox — must NOT self-flag!
            with fitz.open(files["pdf"]) as doc:
                p = doc[0]
                mm = 72.0 / 25.4
                p.insert_text(fitz.Point(87 * mm, (210 - 80) * mm), "60", fontsize=10, render_mode=3)
                # Internal glyph stroke strictly inside bbox
                p.draw_line(fitz.Point(88 * mm, (210 - 81) * mm), fitz.Point(89 * mm, (210 - 82) * mm), color=(0, 0, 0), width=0.7)
                p2 = root / "shx2_clean.pdf"
                doc.save(p2)
            r_clean = audit.audit_pair(files["dxf"], p2, expected_paper="A4")
            self.assertFalse(any("Digit occlusion" in i for i in r_clean["issues"]), r_clean["issues"])
            # Now add a real long external line crossing through '60' — MUST be caught!
            with fitz.open(p2) as doc:
                p = doc[0]
                mm = 72.0 / 25.4
                p.draw_line(fitz.Point(70 * mm, (210 - 81.5) * mm), fitz.Point(110 * mm, (210 - 81.5) * mm), color=(0, 0, 0), width=0.7)
                p3 = root / "shx2_hit.pdf"
                doc.save(p3)
            r_hit = audit.audit_pair(files["dxf"], p3, expected_paper="A4")
            self.assertTrue(any("Digit occlusion" in i and "'60'" in i for i in r_hit["issues"]), r_hit["issues"])

    def test_iss015_dimension_layout_no_layout_diagnostics(self):
        frame = [25.0, 5.0, 292.0, 205.0]
        # Case 1: obstacle collision + outside frame
        req = {
            "id": "D_BLOCKED",
            "a": [100.0, 100.0],
            "b": [150.0, 100.0],
            "vertical": False,
            "rails": [85.0, 210.0],
            "text_size": [10.0, 3.5],
        }
        res = dlay.plan_dimensions([req], frame, [[95.0, 80.0, 155.0, 92.0]])
        self.assertEqual(res["status"], "NO_LAYOUT")
        self.assertTrue(res.get("diagnostics"))
        reasons = {r["reason"] for r in res["diagnostics"][0]["rail_rejections"]}
        self.assertIn("obstacle_collision", reasons)
        self.assertIn("outside_frame", reasons)

        # Case 2: pairwise conflict between two dims sharing the only rail
        r1 = {"id": "D1", "a": [60.0, 100.0], "b": [110.0, 100.0], "vertical": False, "rails": [85.0], "text_size": [10.0, 3.5]}
        r2 = {"id": "D2", "a": [80.0, 100.0], "b": [130.0, 100.0], "vertical": False, "rails": [85.0], "text_size": [10.0, 3.5]}
        res2 = dlay.plan_dimensions([r1, r2], frame, [])
        self.assertEqual(res2["status"], "NO_LAYOUT")
        self.assertTrue(any(d["reason"] == "pairwise_rail_conflict" for d in res2.get("diagnostics", [])))

    def test_iss007_render_inspection_reads_utf8_bom_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A4", "GB-B07", title="BOM测试", scale="1:1")
            s.add_rect(50, 80, 120, 140, OUTLINE)
            files = s.save(root / "bom_case", with_dwg=False)
            bom_json = root / "scan_bom.json"
            payload = {"findings": [{"rule": "TEXT_LINE", "xy_mm": [85.0, 110.0]}]}
            bom_json.write_bytes(b"\xef\xbb\xbf" + json.dumps(payload).encode("utf-8"))
            outs = ri.render_pdf(files["pdf"], out_dir=root / "png", dpi=100, crop_dpi=140, auto_crops=False, findings=bom_json)
            self.assertIn("findings_full", outs)
            self.assertIn("finding_01", outs)
            self.assertTrue(Path(outs["finding_01"]).is_file())

    def test_m1_hardening_symbols_title_disambiguation_third_party_seams(self):
        # 1) clean_mtext_label preserves degree and plus-minus symbols instead of turning them into Ø
        self.assertEqual(dp.clean_mtext_label([(1, "%%c20 %%p0.05 90%%d")]), "Ø20 ±0.05 90°")

        # 2) text_envelope safely handles malformed tags and TEXT Aligned/Fit (halign=3)
        self.assertIsNone(dp.text_envelope([(1, "50"), (40, "bad"), (10, "10"), (20, "10")]))
        aligned_box = dp.text_envelope(
            [(1, "120"), (40, "3.5"), (72, "3"), (10, "10"), (20, "20"), (11, "30"), (21, "20")],
            kind="TEXT",
        )
        self.assertIsNotNone(aligned_box)
        self.assertAlmostEqual(aligned_box.bounds[0], 10.0, places=3)
        self.assertAlmostEqual(aligned_box.bounds[2], 30.0, places=3)

        # 3) extract_text_geometry_collisions detects text crossing SPLINE & INSERT contour geometry
        prof = dp.resolve_profile("gb_skill")
        spline_ent = {
            "kind": "SPLINE",
            "tags": [
                (5, "SP1"), (8, OUTLINE), (71, "2"),
                (40, "0"), (40, "0"), (40, "0"), (40, "1"), (40, "1"), (40, "1"),
                (10, "80"), (20, "100"), (10, "100"), (20, "102"), (10, "120"), (20, "100"),
            ],
        }
        txt_ent = {"kind": "MTEXT", "tags": [(5, "T1"), (8, TEXT), (10, "100"), (20, "101"), (40, "3.5"), (71, "5"), (1, "50")]}
        hits_sp = dp.extract_text_geometry_collisions([spline_ent, txt_ent], {}, prof)
        self.assertEqual(len(hits_sp), 1)
        self.assertEqual(hits_sp[0]["obstacle_kind"], "SPLINE")

        ins_ent = {"kind": "INSERT", "tags": [(5, "IN1"), (8, OUTLINE), (2, "VIEW1"), (10, "50"), (20, "50"), (41, "1"), (42, "1")]}
        defs = {"VIEW1": [{"kind": "LINE", "tags": [(5, "L1"), (8, "0"), (10, "30"), (20, "51"), (11, "70"), (21, "51")]}]}
        hits_ins = dp.extract_text_geometry_collisions([ins_ent, txt_ent], defs, prof)
        self.assertEqual(len(hits_ins), 1)
        self.assertEqual(hits_ins[0]["obstacle_handle"], "IN1/L1")

        # 4) Title-block drawing-no disambiguation: Q235-A / QT450-10 material cells must NOT shadow real drawing no,
        #    and third-party part drawing number BRACKET-A1 must NOT require assembly BOM!
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s = SheetBuilder("A3", "BRACKET-A1", title="支架零件", scale="1:1")
            s.add_rect(70, 190, 150, 250, OUTLINE)
            s.add_linear_dim((70, 190), (150, 190), (110, 178), 80.0)
            s._pdf_text(110, 180, "80", 3.5, center=True)
            # Material Q235-A inside title block (matches generic pattern if unfiltered!)
            s.add_mtext("Q235-A", (310, 35), 3.5, layer=TEXT)
            s._pdf_text(310, 35, "Q235-A", 3.5, center=True)
            files = s.save(root / "mat_case", with_dwg=False)
            iso = dp.resolve_profile("autocad_iso")
            # Remap layers to ISO names & test str path support on audit_pair + sheet_scan
            dxf_txt = files["dxf"].read_text(encoding="utf-8")
            for old, new in (
                (OUTLINE, "VISIBLE"), (TEXT, "TEXT"), (DIM, "DIM"),
                (FRAME_THICK, "FRAME_THICK"), (FRAME_THIN, "FRAME_THIN"),
            ):
                dxf_txt = dxf_txt.replace(old, new)
            files["dxf"].write_text(dxf_txt, encoding="utf-8")
            sc_iso = scan.inspect_sheet(files["dxf"], profile=iso)
            self.assertEqual(sc_iso["drawing_no"], "BRACKET-A1", sc_iso)
            self.assertNotEqual(sc_iso["status"], "UNVERIFIED", sc_iso)
            # audit_pair accepts plain str paths cleanly
            aud_str = audit.audit_pair(str(files["dxf"]), str(files["pdf"]), expected_paper="A3", profile=iso)
            self.assertEqual(aud_str["drawing"], "mat_case")
            # strict_2to1_lineweight=False and strict_gb_style=False do not emit false ByLayer/DIMTXSTY errors
            self.assertFalse(any("explicit non-ByLayer" in i for i in aud_str["issues"]), aud_str["issues"])
            self.assertFalse(any("Dimension font mismatch" in i for i in aud_str["issues"]), aud_str["issues"])

        # 5) GBDrawing.__init__ failure mid-_init_standards restores PDFSHX and closes temp doc
        vars_store = {"PDFSHX": 1}
        doc = MagicMock()
        doc.GetVariable.side_effect = lambda k: vars_store.get(k, 0)
        doc.SetVariable.side_effect = lambda k, v: vars_store.__setitem__(k, v.value if hasattr(v, "value") else v)
        doc.Layers.Add.side_effect = RuntimeError("forced init failure")
        doc.Layers.Item.side_effect = RuntimeError("layer missing")
        app = MagicMock()
        app.Documents.Add.return_value = doc
        app.GetAcadState.return_value.IsQuiescent = True
        with self.assertRaises(RuntimeError):
            eng.GBDrawing(app, paper="A3")
        self.assertEqual(vars_store["PDFSHX"], 1)
        doc.Close.assert_called_once_with(False)

        # 6) hole_projection accepts DASHED under autocad_iso while rejecting it under strict gb_skill
        h_ents_dash = [
            {"kind": "CIRCLE", "tags": [(5, "A1"), (8, "VISIBLE"), (10, "110"), (20, "220"), (40, "5")]},
            {"kind": "LINE", "tags": [(5, "A2"), (8, "HIDDEN"), (6, "DASHED"), (10, "105"), (20, "100"), (11, "105"), (21, "120")]},
            {"kind": "LINE", "tags": [(5, "A3"), (8, "HIDDEN"), (6, "DASHED"), (10, "115"), (20, "100"), (11, "115"), (21, "120")]},
        ]
        h_spec = [{"id": "H1", "diameter_mm": 10, "end": {"center": [110, 220], "scale": 1},
                   "profiles": [{"view": "front", "axis": "y", "center": 110, "scale": 1, "spans": [[100, 120]]}]}]
        self.assertEqual(hp.check_holes(h_ents_dash, h_spec, profile="autocad_iso")[0]["status"], "PASS")
        h_ents_gb_dash = [
            {"kind": "CIRCLE", "tags": [(5, "A1"), (8, OUTLINE), (10, "110"), (20, "220"), (40, "5")]},
            {"kind": "LINE", "tags": [(5, "A2"), (8, HIDDEN), (6, "DASHED"), (10, "105"), (20, "100"), (11, "105"), (21, "120")]},
            {"kind": "LINE", "tags": [(5, "A3"), (8, HIDDEN), (6, "DASHED"), (10, "115"), (20, "100"), (11, "115"), (21, "120")]},
        ]
        self.assertEqual(hp.check_holes(h_ents_gb_dash, h_spec, profile="gb_skill")[0]["status"], "FAIL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
