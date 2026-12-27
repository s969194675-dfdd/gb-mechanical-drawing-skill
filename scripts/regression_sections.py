"""Axial reconstruction, section review, and dimension layout regressions. Self-contained."""
import copy
import math
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import Mock, patch

import fitz
from _synthetic_fixtures import build_release_package
import audit_gb_drawing as audit
import dimension_layout as layout
import gb_cad_engine as engine
import release_gate as gate
import section_review as sr
from axial_sections import axial_sections
from recognize_bores import recognize

REFS = Path(__file__).resolve().parents[1] / "references"


def cylinder(face, r, low, high, cx=0, cy=0):
    return dict(face=face, body=0, origin_mm=[cx, cy, 99], axis=[0, 0, -1], radius_mm=r,
                box_mm=[cx - r, cy - r, low, cx + r, cy + r, high])


def drilled(stages):
    planes = []
    for z in sorted({0, 20, *(v for _, a, b in stages for v in (a, b))}):
        base = 900 if z == 0 else (-900 if z == 20 else 0)
        area = abs(base + sum(r * r * ((z == b) - (z == a)) for r, a, b in stages)) * math.pi
        planes.append(dict(body=0, parameters=[0, 0, 1, 0, 0, z / 1000], area_mm2=area, box_mm=[-30, -30, z, 30, 30, z]))
    return {"bodies": 1, "planes": planes, "cylinders": [cylinder(0, 30, 0, 20)] + [
            cylinder(i, r, a, b, 14) for i, (r, a, b) in enumerate(stages, 1)]}


class Axial(unittest.TestCase):
    def test_blind_from_either_end(self):
        for a, b, kind in [(0, 8, "blind_from_bottom"), (7, 20, "blind_from_top"), (0, 20, "through")]:
            f = recognize(drilled([(3, a, b)]), 0)["features"][0]
            self.assertEqual(f["type"], kind)
            self.assertEqual(f["stages"][0]["z"], [a, b])

    def test_stepped_through(self):
        r = recognize(drilled([(3, 0, 14), (6, 14, 20)]), 0)
        self.assertEqual([slab["material"] for slab in r["slabs"]],
                         [[[-30, 11], [17, 30]], [[-30, 8], [20, 30]]])
        self.assertEqual(len(r["features"][0]["stages"]), 2)

    def test_independent_offaxis_membership(self):
        rng = random.Random(197)
        cs = [cylinder(0, 30, 0, 20), cylinder(1, 6, 5, 20, 14, 1), cylinder(2, 4, 0, 20, -8, -5)]
        for _ in range(180):
            x, y, z = rng.uniform(-30, 30), rng.uniform(-11, 11), rng.uniform(0, 20)
            truth = x * x + y * y < 900 and (z < 5 or (x - 14) ** 2 + (y - 1) ** 2 > 36) and (x + 8) ** 2 + (y + 5) ** 2 > 16
            slab = next(q for q in axial_sections(cs, y) if q["z"][0] < z < q["z"][1])
            self.assertEqual(any(a < x < b for a, b in slab["material"]), truth)

    def test_invalid_or_ambiguous_source(self):
        for key, value in [("axis", [0, 1, 0]), ("body", True), ("radius_mm", float("nan")),
                           ("box_mm", [10, -2, 0, 18, 4, 20])]:
            data = drilled([(4, 0, 20)])
            data["cylinders"][1][key] = value
            with self.assertRaises(ValueError):
                recognize(data, 0)
        data = drilled([(4, 0, 20)])
        with self.assertRaisesRegex(ValueError, "tangent"):
            recognize(data, 4)
        data["planes"][0]["area_mm2"] -= 0.01
        with self.assertRaisesRegex(ValueError, "area"):
            recognize(data, 0)

    def test_counterbore_cut_vs_rear_projection(self):
        for top, bottom in ((0, 20), (20, 0)):
            for show in (True, False):
                draw = Mock()
                engine.GBDrawing.draw_counterbore_section(draw, lambda x, z: (x, z), 3, 6, top, 4, bottom,
                                                          show_rear_edge=show)
                lines = [call.args[:2] for call in draw.line.call_args_list]
                z = 4 if top == 0 else 16
                self.assertIn(((-6, z), (-3, z)), lines)
                self.assertIn(((3, z), (6, z)), lines)
                self.assertEqual(((-3, z), (3, z)) in lines, show)
                self.assertNotIn(((-6, z), (6, z)), lines)
        draw = Mock()
        with self.assertRaises(ValueError):
            engine.GBDrawing.draw_counterbore_section(draw, lambda x, z: (x, z), 3, 6, 20, 23, 0)
        draw.line.assert_not_called()


class SyntheticSheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.pkg = build_release_package(Path(cls._tmp.name))
        cls.row = next(r for r in cls.pkg["manifest"]["sheets"] if r["drawing_no"] == "GB-P02")
        cls.path = cls.pkg["drawings"] / cls.row["stem"]
        cls.plan = sr.prepare(cls.pkg["p02_extra"]["snapshot"], cls.pkg["p02_extra"]["registration"])
        cls.parsed = audit.parse_dxf(cls.path.with_suffix(".dxf"))

    def test_source_to_print(self):
        result = sr.review_section(self.parsed[1], self.plan, self.path.with_suffix(".pdf"))
        self.assertEqual(result["paper_material_mm2"], 880.0)
        self.assertTrue(all(result["pdf_strokes_per_land"]))
        self.assertEqual(sum(g["count"] for g in result["off_axis_groups"]), 2)

    def test_displaced_hatch(self):
        es = copy.deepcopy(self.parsed[1])
        fill = [e for e in es if e["kind"] == "HATCH"][1]
        fill["tags"] = [(c, str(float(v) + 0.15) if c in (10, 11) and float(v) > 0 else v)
                        for c, v in fill["tags"]]
        with self.assertRaisesRegex(ValueError, "hatch/material"):
            sr.review_section(es, self.plan, self.path.with_suffix(".pdf"))

    def test_gate_detects_missing_outline_without_hash(self):
        es = [e for e in self.parsed[1] if not (e["kind"] == "LWPOLYLINE"
              and audit.get_tag(e["tags"], 8) == sr.EDGE and float(audit.get_tag(e["tags"], 10)) == 180.0)]
        with patch.object(gate, "read_sheet", return_value=((self.parsed[0], es), *gate.read_sheet(self.path.with_suffix(".dxf"))[1:])):
            r = gate.check_sheet(self.path.with_suffix(".dxf"), self.path.with_suffix(".pdf"),
                                 self.row, section=self.plan)
        self.assertTrue(any("AXIAL_SECTION" in x and "missing" in x for x in r["findings"]))

    def test_extra_wall_or_lost_rim(self):
        e = next(e for e in self.parsed[1] if e["kind"] == "LINE" and audit.get_tag(e["tags"], 8) == sr.EDGE
                 and float(audit.get_tag(e["tags"], 10)) == 196.0)
        es = [q for q in self.parsed[1] if q is not e]
        with self.assertRaisesRegex(ValueError, "missing"):
            sr.review_section(es, self.plan, self.path.with_suffix(".pdf"))
        extra = dict(kind="LINE", tags=[(8, sr.EDGE), (10, "196"), (20, "110"), (11, "204"), (21, "110")])
        with self.assertRaisesRegex(ValueError, "unexpected"):
            sr.review_section([*self.parsed[1], extra], self.plan, self.path.with_suffix(".pdf"))

    def test_whited_out_hatch(self):
        with tempfile.TemporaryDirectory() as td, fitz.open(self.path.with_suffix(".pdf")) as doc:
            page = doc[0]
            mm = 72 / 25.4
            rect = fitz.Rect(180.5 * mm, page.rect.height - 119.5 * mm, 195.5 * mm, page.rect.height - 100.5 * mm)
            page.draw_rect(rect * page.derotation_matrix, color=None, fill=(1, 1, 1), overlay=True)
            tmp = Path(td) / "blank.pdf"
            doc.save(tmp)
            with self.assertRaisesRegex(ValueError, "covered PDF hatch"):
                sr.review_section(self.parsed[1], self.plan, tmp)

    def test_readback_of_two_real_dimensions(self):
        cfg = {
            "requests": [
                {"id": "w", "a": [180, 100], "b": [240, 100], "vertical": False, "rails": [88, 80], "text_size": [12, 3.5]},
                {"id": "h", "a": [180, 100], "b": [180, 120], "vertical": True, "rails": [170, 160], "text_size": [10, 3.5]},
            ],
            "frame": [25, 5, 292, 205],
            "obstacles": [],
        }
        plan = layout.plan_dimensions(**cfg)
        self.assertEqual([p["rank"] for p in plan["placements"]], [0, 0])
        for p, h in zip(plan["placements"], ("330", "3C0"), strict=True):
            p["handle"] = h
        self.assertEqual(layout.check_readback(self.parsed[1], cfg["requests"], plan, 1.0), [])
        plan["placements"][0]["loc"][1] -= 1
        self.assertTrue(layout.check_readback(self.parsed[1], cfg["requests"], plan, 1.0))


class Layout(unittest.TestCase):
    def setUp(self):
        self.cfg = gate.load_manifest(REFS / "dimension_example.json")

    def test_budget_and_no_partial_writes(self):
        self.assertEqual(layout.plan_dimensions(**self.cfg, budget=1)["status"], "BUDGET")
        draw = object.__new__(engine.GBDrawing)
        draw.dim_txt, draw.dim_asz, draw.dim_exe, draw.dim_gap = 2.5, 2.5, 2.0, 0.8
        draw.dim_linear = Mock()
        self.cfg["obstacles"].append([40, 170, 145, 195])
        r = draw.place_linear_dimensions(**self.cfg, scale_denom=10)
        self.assertEqual((r["status"], r["placements"]), ("NO_LAYOUT", []))
        draw.dim_linear.assert_not_called()

    def test_template_settings_and_dispatch(self):
        draw = object.__new__(engine.GBDrawing)
        draw.dim_txt, draw.dim_asz, draw.dim_exe, draw.dim_gap = 3.5, 3.0, 2.5, 1.0
        draw.dim_linear = Mock(side_effect=[Mock(Handle="1"), Mock(Handle="2")])
        r = draw.place_linear_dimensions(**self.cfg, scale_denom=10)
        self.assertEqual([p["handle"] for p in r["placements"]], ["1", "2"])
        self.assertEqual(r["placements"][0]["segments"][1][-1], 186.5)
        self.assertEqual(r["placements"][0]["text_box"][1], 185.0)
        self.assertTrue(draw.dim_linear.call_args_list[1].kwargs["vertical"])

    def test_cut_arrow_reserves_label_before_layout(self):
        draw = object.__new__(engine.GBDrawing)
        draw.a4_compact = True
        draw._section_keepouts = []
        draw.dim_txt, draw.dim_asz, draw.dim_exe, draw.dim_gap = 2.5, 2.5, 2.0, 0.8
        draw.mtext, draw.line, draw._arrow = Mock(), Mock(), Mock()
        request = [dict(id="depth", a=[150, 52], b=[150, 104], rails=[157, 174],
                        vertical=True, text_size=[9, 3.5])]

        def rail():
            return draw.plan_linear_dimensions(request, self.cfg["frame"], [])["placements"][0]["loc"][0]

        self.assertEqual(rail(), 157)
        draw.section_cut((54, 78), (154, 78), (0, 1), "A")
        self.assertEqual(len(draw._section_keepouts), 2)
        self.assertEqual(rail(), 174)
        request[0]["rails"] = [157]
        result = draw.plan_linear_dimensions(request, self.cfg["frame"], [])
        self.assertEqual(result["status"], "NO_LAYOUT")

    def test_bad_inputs(self):
        for key, value in [("frame", [0, 0, -1, 2]), ("budget", True), ("arrow", 0), ("gap", float("nan"))]:
            with self.assertRaises(ValueError):
                layout.plan_dimensions(**dict(self.cfg, **{key: value}))

    def test_backtrack(self):
        cfg = dict(requests=[dict(id=str(n), a=[x, 10], b=[100 - x, 10], text_size=[15, 4],
                    rails=rails, vertical=False) for n, (x, rails) in enumerate([
                    (10, [50, 64]), (20, [50, 42]), (30, [42, 50])])], frame=[0, 0, 100, 80], obstacles=[])
        r = layout.plan_dimensions(**cfg)
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["placements"][0]["rank"], 1)
        self.assertGreater(r["explored"], 3)

    def test_engine_import_without_pywin32(self):
        import importlib.util
        import sys

        spec = importlib.util.spec_from_file_location(
            "gb_cad_engine_no_com", Path(__file__).with_name("gb_cad_engine.py")
        )
        mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"pythoncom": None, "win32com": None, "win32com.client": None}):
            spec.loader.exec_module(mod)
        self.assertEqual(mod.sanitize_gb_text("Ø16"), "%%c16")
        with self.assertRaisesRegex(RuntimeError, "pywin32"):
            mod.P(0, 0)
        with self.assertRaisesRegex(RuntimeError, "pywin32"):
            mod.connect_autocad()


if __name__ == "__main__":
    unittest.main(verbosity=2)
