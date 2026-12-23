"""Synthetic controls for developed sections, free boundaries and the AutoCAD adapter."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from shapely import LineString, Point, box
from shapely.ops import unary_union

from _common import sha
from edge_coverage import compare
from gb_cad_engine import GBDrawing
import folded_sections as fs
from section_samples import sample
import section_sheet as sheet


class Developed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.disk, cls.job = sample("N39")
        cls.rot = fs.prepare(cls.disk, cls.job)
        cls.combi, cls.mixed = sample("N40")
        cls.step = fs.prepare(cls.combi, cls.mixed)

    def test_rotation_not_orthographic(self):
        self.assertEqual([x for x, _, _ in self.rot["centers"]], [17, 100])
        self.assertAlmostEqual(self.rot["fill"].area, 120*26 - 18*8 - 10*18 - 16*19)
        self.assertTrue(self.rot["fill"].covers(Point(90, 12)))
        self.assertFalse(self.rot["fill"].covers(Point(106, 12)))

    def test_combination_no_added_width(self):
        self.assertEqual(self.step["fill"].bounds, (0, 0, 120, 26))
        self.assertAlmostEqual(self.rot["fill"].area-self.step["fill"].area, 12*26)
        self.assertFalse(self.step["fill"].covers(Point(40, 6)))
        self.assertEqual(len(sheet.marks(self.step)), 7)

    def test_signed_bend(self):
        data = fs.identify(self.disk)
        data["holes"][1][1] *= -1
        model = fs.prepare(fs.disk(data), dict(self.job, angle=-self.job["angle"]))
        self.assertTrue(model["fill"].equals(self.rot["fill"]))

    def test_wrong_angle_misses_bore(self):
        with self.assertRaisesRegex(ValueError, "centered"):
            fs.prepare(self.disk, dict(self.job, angle=25))

    def test_missing_step(self):
        with self.assertRaises(ValueError):
            fs.prepare(self.combi, self.job)

    def test_plane_guards(self):
        for job in [dict(self.job, angle=x) for x in (0, 90, True, float("nan"))] + [
            dict(self.mixed, jogs=j) for j in ([], [[-6, -12, 15]], [[-50, -12, 42]],
                                               [[-30, -20, 0]], [[-32, -18, 12], [-19, -10, 11]])
        ]:
            with self.subTest(job=job), self.assertRaises(ValueError):
                fs.planes(self.rot["data"], job)

    def test_jog_intersects_bore(self):
        with self.assertRaises(ValueError):
            fs.prepare(self.combi, dict(self.mixed, jogs=[[-25, -10, 14]]))

    def test_spurious_jog_and_missing_rear(self):
        model = self.step
        for strokes in (model["strokes"]+[LineString([(29, 0), (29, 26)])],
                        fs.strokes(model["fill"].boundary)):
            self.assertFalse(compare(model["edges"], strokes, tolerance=.035, min_gap=.08)["ok"])

    def test_inconsistent_extra_feature(self):
        body, _ = sample("N42")
        with self.assertRaises(ValueError):
            fs.prepare(body, self.job)

    def test_arrow_normals(self):
        draw = MagicMock(a4_compact=False, dim_txt=3.5)
        GBDrawing.section_cut(draw, (-66, 0), (52.8, 39.6), (0, 1), "A",
                              tangent=(1, 0), end_tangent=(.8, .6))
        self.assertEqual(draw._arrow.call_args_list[0].args[1], (0, -1))
        self.assertEqual(draw._arrow.call_args_list[1].args[1], (.6, -.8))
        with self.assertRaises(ValueError):
            GBDrawing.section_cut(draw, (0, 0), (1, 1), (0, 1), "A",
                                  tangent=(1, 0), end_tangent=(0, 0))

    def test_missing_arrowhead(self):
        with self.assertRaises(ValueError):
            sheet.check_arrows([], self.job, sheet.layout(self.rot, self.job))

    def test_center_gap_in_print(self):
        page = MagicMock()
        page.rotation = 0
        page.rect.height = 300 * sheet.ve.PT
        center = (100, 100)
        def stroke(x, y, u, v):
            return ("l", Point(x*sheet.ve.PT, (300-y)*sheet.ve.PT),
                    Point(u*sheet.ve.PT, (300-v)*sheet.ve.PT))
        items = [stroke(97, 100, 103, 100), stroke(100, 97, 100, 99.5), stroke(100, 100.5, 100, 103)]
        page.get_drawings.return_value = [dict(layer="04_细点画线_中心", type="s",
                                              width=.25*sheet.ve.PT, stroke_opacity=1, color=(0,0,0), items=items)]
        def check():
            return sheet.printed_centers(page, {"centers": [(0, 0, [])]}, {"top": center})["ok"]
        self.assertFalse(check())
        items.append(stroke(100, 99.5, 100, 100.5))
        with patch.object(sheet.checks, "ink") as ink:
            self.assertTrue(check())
            ink.assert_called_once()

    def test_second_diameter_and_angle(self):
        disk = fs.disk(dict(size=[110, 110, 22],
                            holes=[[-36, 0, [[6, 0]]], [18, -24, [[7, 12], [4, 3]]]]))
        model = fs.prepare(disk, dict(kind="rotated", angle=-53.130102354156))
        self.assertAlmostEqual(model["fill"].area, 110*22-12*22-14*10-8*9)
        self.assertEqual(model["centers"][1][0], 85)

    def test_stale_source(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/"test.step"
            p.write_text("first", encoding="utf8")
            p.with_suffix(".json").write_text(json.dumps(dict(step_sha256=sha(p), section=self.job)), encoding="utf8")
            p.write_text("changed", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "identity"):
                sheet.load(p)


class FreeBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body, cls.job = sample("N41")
        cls.open = fs.prepare(cls.body, cls.job)
        cls.pocket, cls.other = sample("N42")
        cls.closed = fs.prepare(cls.pocket, cls.other)

    def test_open_mask(self):
        g, = self.open["limits"]
        self.assertFalse(g.is_ring)
        self.assertEqual(g.bounds[3], 28)
        self.assertFalse(self.open["fill"].covers(Point(55, 14)))
        self.assertTrue(self.open["fill"].covers(Point(55, 7)))
        self.assertTrue(unary_union(self.open["hidden"]).covers(Point(10, 23)))
        self.assertFalse(unary_union(self.open["hidden"]).covers(Point(48, 23)))

    def test_closed_mask_with_island(self):
        g, = self.closed["limits"]
        self.assertTrue(g.is_ring)
        self.assertEqual(len(self.closed["fill"].interiors), 1)
        self.assertAlmostEqual(self.closed["fill"].area, fs.Polygon(g).area-300)
        self.assertEqual(self.closed["hidden"], [])
        self.assertEqual(len(self.closed["data"]["top"]["hidden"]), 3)

    def test_concavity_and_reverse_order(self):
        points = [(36, 31), (38, 2), (58, 2), (66, 5), (72, 2), (73, 30)]
        a = fs.local(self.body, dict(self.job, boundary=points))
        b = fs.local(self.body, dict(self.job, boundary=points[::-1]))
        self.assertTrue(a["fill"].equals(b["fill"]))

    def test_two_open_limits(self):
        points = [(39, -2), (43, 30), (65, 30), (72, -2)]
        result = fs.local(self.body, dict(self.job, boundary=points))
        self.assertEqual(len(result["limits"]), 2)
        self.assertAlmostEqual(result["fill"].intersection(box(48, 8, 62, 28)).area, 0)

    def test_invalid_windows(self):
        for points in ([], [(0, 0), (2, 1), (0, 0)], [(0, 0), (6, 6), (6, 0), (0, 6)],
                       [(0, 0), (150, 0), (150, 32), (0, 32)], [(-2, 0), (-1, 2), (-3, 1)],
                       [(1, 2), (2, float("inf")), (1, 1)]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                fs.window([144, 56, 28], dict(self.job, boundary=points))

    def test_depth_outside(self):
        for depth in (0, 56, True, float("nan")):
            with self.assertRaises(ValueError):
                fs.window([144, 56, 28], dict(self.job, depth=depth))

    def test_break_crosses_air(self):
        with self.assertRaisesRegex(ValueError, "air"):
            fs.local(self.body, dict(self.job, boundary=[(42, 33), (55, 10), (70, 32)]))

    def test_native_hatch_loop(self):
        draw = MagicMock()
        sheet.emit(draw, self.closed, self.other, "N42")
        self.assertEqual(len(draw.hatch_polygon.call_args.kwargs["inner_loops"]), 1)
        self.assertEqual(draw.hidden_line.call_count, 3)


class ReviewControls(unittest.TestCase):
    def test_bad_job(self):
        for job in (None, {}, [], {"kind": "combined", "angle": 30, "jogs": [1]}):
            with self.assertRaises(ValueError):
                fs.planes({"size": [120, 120, 26]}, job)
        for job in (None, {}, "local"):
            with self.assertRaises(ValueError):
                fs.prepare(None, job)

    def test_bad_json(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"part.json"
            for text in ('{"step_sha256":"a","step_sha256":"b","section":{}}',
                         '{"step_sha256":"a","section":{"depth":1,"depth":2}}',
                         '{"step_sha256":"a","section":NaN}', '{"step_sha256":"a","section":Infinity}'):
                p.write_text(text, encoding="utf8")
                with self.assertRaises(ValueError):
                    sheet.read_spec(p.with_suffix(".step"))

    def test_boundary_conditions(self):
        for boundary in (None, [[0, 1], [1, 2], None], [[30, 0], [30+1e-12, 0], [60, 30], [29, 30]],
                         [[30, 0], [50, 0], [50, 30], [30, 30]]):
            with self.assertRaises(ValueError):
                fs.window((144, 56, 28), dict(kind="local", depth=40, boundary=boundary))

    def test_narrow_wall(self):
        body, job = sample("N41")
        with self.assertRaisesRegex(ValueError, "too close to feature"):
            fs.local(body, dict(job, boundary=[[47.85, 30], [47.85, 5], [70, 4], [71, 30]]))

    def test_blind_depth(self):
        model = fs.prepare(*sample("N41"))
        self.assertEqual(dict(sheet.elevation_axes(model)), {20: 0, 55: 8, 90: 0, 125: 0})

    def test_same_projected_axis(self):
        body = fs.plate.solid(dict(size=[120, 50, 26], holes=[[60, 15, [[6, 8]]], [60, 35, [[5, 4]]]]))
        job = dict(kind="local", depth=15, boundary=[[40, 30], [42, -2], [78, -2], [80, 30]])
        m = fs.local(body, job)
        self.assertEqual(len(m["centers"]), 2)
        self.assertEqual(list(sheet.elevation_axes(m)), [(60, 4)])

    def test_physical_jog_gap(self):
        body, job = sample("N40")
        data = fs.identify(body)
        old = fs.planes(data, dict(job, jogs=[[-31, -10, 14]]))
        with self.assertRaises(ValueError):
            fs.unfold(data, old)
        with self.assertRaises(ValueError):
            sheet.checks.check_clearance(sheet.marks({"bands": old, "data": data}), data["holes"], 60)
        new = fs.planes(data, job)
        gap = sheet.checks.check_clearance(sheet.marks({"bands": new, "data": data}), data["holes"], 60)
        self.assertAlmostEqual(gap, 1)

    def test_pivot_gap(self):
        data = dict(size=[100, 100, 22], holes=[[-26, 0, [[5, 0]]], [10, 7.5, [[7, 0]]]])
        _, job = sample("N39")
        with self.assertRaises(ValueError):
            fs.unfold(data, fs.planes(data, job))

    def test_shared_cut_plane(self):
        body, job = sample("N40")
        with patch.object(fs.sv, "BRepAlgoAPI_Section", wraps=fs.sv.BRepAlgoAPI_Section) as op:
            model = fs.prepare(body, job)
        self.assertEqual(op.call_count, 3)
        self.assertAlmostEqual(model["fill"].area, 2180)

    def test_dimension_envelope(self):
        title = box(235, 5, 415, 61)
        for w in range(90, 141):
            for angle in range(-80, 81, 2):
                if abs(angle) < 10:
                    continue
                job = dict(kind="rotated", angle=angle)
                layout = sheet.layout(dict(data=dict(size=[w, w, 38])), job)
                for *_, label in sheet.checks.arrow_targets(job, layout):
                    self.assertGreater(title.distance(Point(label)), 5)

    def test_native_restore(self):
        sheet.check_restore({"PDFSHX": [0, 0]})
        for bad in (None, [], [True, 1], [1, 0], [2], ["1", "1"]):
            with self.assertRaises(ValueError):
                sheet.check_restore({"PDFSHX": bad})

    def test_center_scale(self):
        draw = MagicMock()
        for r in (3, 6, 10, 14, 18, 20):
            sheet.cross_axis(draw, 3, 5, .8, .6, r)
            for call in draw.line.call_args_list[-2:]:
                self.assertEqual(call.args[0], (3, 5))
                self.assertTrue(.09 <= call.kwargs["ltscale"] <= .4)

    def test_extra_closed_outline(self):
        profile = [LineString(box(0, 0, 50, 50).exterior)]
        wrong = profile+[LineString(box(70, 10, 110, 40).exterior)]
        self.assertFalse(sheet.checks.check_outlines(profile, wrong, profile)["ok"])
        self.assertFalse(sheet.checks.check_outlines(profile, profile, wrong)["ok"])

    def test_center_override(self):
        for code, value in ((6, "CONTINUOUS"), (60, "1"), (62, "7"), (370, "50")):
            e = dict(kind="LINE", tags=[(8, sheet.checks.CENTER), (code, value)])
            with self.assertRaises(ValueError):
                list(sheet.checks.entities_on([e], sheet.checks.CENTER))

    def test_continuous_axis(self):
        axis = LineString([(0, 0), (30, 0)])
        with self.assertRaises(ValueError):
            sheet.checks.pattern_fraction(axis, axis)

    def test_caption_selection(self):
        labels = [dict(kind="MTEXT", tags=[(8, sheet.checks.TEXT), (1, t), (40, h)])
                  for t, h in [("A", "3.5"), ("A", "3.5"), ("A—A 展开", "5")]]
        with patch("audit_gb_drawing.audit_pair", return_value={"issues": []}):
            for kind in ("combined", "rotated"):
                r = sheet.section_gate(Path("test.dxf"), ({}, labels), caption=kind, paper="A3")
                self.assertEqual(r["ok"], kind == "combined")

    def test_extra_arrow_and_triangle(self):
        job = dict(kind="rotated", angle=36.86989764584402)
        setup = dict(top=(177, 120), dims=[26, 120])
        def entity(kind, pts):
            tags = [(8, sheet.checks.THIN)]
            for i, (x, y) in enumerate(pts):
                tags.extend([(10+i, str(x)), (20+i, str(y))])
            return dict(kind=kind, tags=tags)
        ents = []
        for tip, tail, a, b in [
            ((108.25,120), (108.25,114), (108.75,117), (107.75,117)),
            ((232,161.25), (235.6,156.45), (234.2,159.15), (233.4,158.55)),
        ]:
            ents.extend([entity("LINE", [tail, tip]), entity("SOLID", [tip, a, b, b])])
        self.assertTrue(sheet.check_arrows(ents, job, setup)["ok"])
        with self.assertRaises(ValueError):
            sheet.check_arrows(ents+[entity("LINE", [tip, tail])], job, setup)
        ents[-1]["tags"][-1] = (23, "0")
        with self.assertRaises(ValueError):
            sheet.check_arrows(ents, job, setup)


class SecondReview(unittest.TestCase):
    def test_notched_solid(self):
        axis = LineString([(0, 0), (0, 126)])
        paths = [LineString([(0, a), (0, b)]) for a, b in ((0, 65), (65, 115), (121, 126))]
        with self.assertRaisesRegex(ValueError, "solid run"):
            sheet.checks.pattern_fraction(axis, unary_union(paths))

    def test_plan_symmetry_and_extra_axes(self):
        model = fs.prepare(*sample("N39"))
        expected = list(sheet.checks.expected_axes(model, dict(front=(117,222), top=(177,120))))
        self.assertEqual(len(expected), 13)
        self.assertEqual(expected[0].bounds, (177, 57, 177, 183))
        self.assertEqual(expected[1].bounds, (177, 120, 240, 120))
        fake = LineString([(260, 160), (260, 200)])
        for altered in (expected[2:], expected+[fake], [fake]+expected[1:]):
            with self.assertRaises(ValueError):
                sheet.checks.verify_axes(expected, altered)

    def test_blind_extension(self):
        for low, target in [(0, -3), (.25,.25), (.5,.5), (1.5,.5), (2.9,.5), (3,.5), (8,5)]:
            self.assertEqual(sheet.axis_bottom(low), target)
            m = dict(data=dict(size=(120, 50, 26)), centers=[(60, 10, [(6, low)])])
            axes = list(sheet.checks.expected_axes(m, dict(front=(78,140), top=(78,57))))
            self.assertEqual(axes[-1].bounds, (138, 140+target, 138, 169))

    def test_near_coincident_elevation_bores(self):
        m = dict(centers=[[60.000001, 40, [[6, 4]]], [60, 10, [[6, 8]]], [60.01, 20, [[4, 1]]]])
        self.assertEqual(list(sheet.elevation_axes(m)), [(60, 4), (60.01, 1)])

    def test_tiny_radial_bore(self):
        job = dict(kind="rotated", angle=30)
        body = fs.disk(dict(size=[100,100,20], holes=[[-25,0,[[6,0]]],[6.581793,3.8,[[1,0]]]]))
        model = fs.prepare(body, job)
        draw = MagicMock()
        sheet.draw_disk(draw, model, sheet.layout(model, job))
        segments = [call for call in draw.line.call_args_list if "ltscale" in call.kwargs]
        self.assertEqual(len(segments), 8)
        for call in segments:
            self.assertTrue(.09 <= call.kwargs["ltscale"] <= .42)
            self.assertGreaterEqual(LineString(call.args[:2]).length, 3.99)

    def test_section_roundoff_and_hidden_overlap(self):
        blank = fs.sv.BRepPrimAPI_MakeBox(124, 50, 32).Shape()
        pocket = fs.sv.BRepPrimAPI_MakeBox(fs.sv.gp_Pnt(42, 22, 6), 40, 29, 20).Shape()
        island = fs.sv.BRepPrimAPI_MakeBox(fs.sv.gp_Pnt(61.6, 22, 15.4), 1.2, 28, 1.2).Shape()
        cut = fs.plate.BRepAlgoAPI_Cut
        body = cut(blank, cut(pocket, island).Shape()).Shape()
        job = dict(kind="local", depth=35, boundary=[(34,3),(90,2),(89,30),(33,29)])
        model = fs.local(body, job)
        self.assertAlmostEqual(min(g.area for g in model["fill"].geoms), 1.44)
        edges = [LineString(p) for p in model["data"]["top"]["hidden"]]
        self.assertAlmostEqual(sum(g.length for g in edges), unary_union(edges).length)

    def test_unprintable_island_before_cad(self):
        # At the translated section origin x-y is midway between ANSI31 lines.
        with TemporaryDirectory() as directory:
            step = Path(directory)/"tiny.step"
            step.write_bytes(b"source")
            spec = dict(step_sha256=sha(step), section=dict(kind="local"))
            model = dict(data=dict(size=(124,50,32)), fill=box(61,15,63,17))
            with patch.object(sheet, "read_spec", return_value=spec), patch.object(fs.sv, "shape"), \
                    patch.object(fs, "prepare", return_value=model), self.assertRaisesRegex(ValueError, "ANSI31"):
                sheet.load(step)

    def test_pseudo_rectangle_and_stock_clearance(self):
        for pts in ([(40.002,30),(40,4),(70,4),(70,30)],
                    [(40,30),(39,15),(42,.05),(68,.05),(71,15),(70,30)],
                    [(8,6),(20,4),(21,.02),(7,.03)]):
            with self.assertRaises(ValueError):
                fs.window([144,56,28], dict(kind="local", depth=40, boundary=pts))

    def test_internal_neck(self):
        body, job = sample("N42")
        pts = [(8,9),(20,8),(20,15.95),(28,15.95),(28,8),(40,9),
               (40,24),(28,24),(28,16.05),(20,16.05),(20,24),(8,24)]
        with self.assertRaisesRegex(ValueError, "neck"):
            fs.local(body, dict(job, boundary=pts))

    def test_crossing_and_overlapping_marks(self):
        for paths in ([[(57,0),(63,0)]], [[(10,0),(20,0)],[(17,0),(25,0)]]):
            with self.assertRaises(ValueError):
                sheet.checks.check_clearance([LineString(g) for g in paths], [], 60)

    def test_partial_letter_and_spoof(self):
        for pts in ([(-.6,-1.5),(.6,1),(-.6,1),(.6,-1.5)], [(-1,0),(1,0)]):
            with self.assertRaises(ValueError):
                sheet.checks.check_letter([LineString(pts)], 0, 0, 3.5)

    def test_dimension_defpoints(self):
        tags = [(8, sheet.checks.DIM), (1, "%%c<>"), (11, 177), (21, 209.75), (42, 120),
                (13, 117), (23, 222), (14, 197), (24, 222)]
        setup = dict(paper="A3", front=(117,222), dims=[26,120])
        with patch.object(sheet.checks, "check_labels", return_value=0), \
                patch.object(sheet.checks, "paths_on", return_value=[]), self.assertRaisesRegex(ValueError, "definition"):
            sheet.checks.check_annotations(None, [dict(kind="DIMENSION",tags=tags)], dict(kind="rotated"),
                                           setup, [120,120,26])

    def test_extra_label(self):
        tags = [(8, sheet.checks.TEXT), (1, "B—B"), (10, 77), (20, 80), (40, 5)]
        with self.assertRaisesRegex(ValueError, "sheet text"):
            sheet.checks.check_labels(None, [dict(kind="MTEXT", tags=tags)]*2, dict(kind="local"), {})


class PrintingLimits(unittest.TestCase):
    def test_partial_hidden_overlaps(self):
        lines = fs.hidden_segments([[(0, 0), (20, 0)], [(30, 0), (10, 0)],
                                    [(12, 0), (18, 0)], [(15, 0), (15, 4)]])
        self.assertEqual(len(lines), 2)
        self.assertEqual(sum(LineString(p).length for p in lines), 34)

    def test_oblique_step_round_trip(self):
        from math import sqrt
        disk = fs.disk(dict(size=[100, 100, 20], holes=[
            [-25, 0, [[6, 0]]], [9.001*sqrt(3)/2, 9.001/2, [[1, 0]]]]))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"oblique.step"
            fs.plate.write_step(disk, path)
            body = fs.sv.shape(path)
            self.assertEqual(fs.identify(body)["size"], [100, 100, 20])
            cut = fs.sv.BRepPrimAPI_MakeBox(fs.sv.gp_Pnt(0, 10, 19.9), .2, .2, 1).Shape()
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
            with self.assertRaisesRegex(ValueError, "unexplained"):
                fs.identify(BRepAlgoAPI_Cut(body, cut).Shape())

    def test_reference_dimensions_from_step(self):
        # Check the reference *before* Common, so a rounding regression fails
        # fast even on kernels that stall on near-coincident cylinders.
        width, height = 102.2469134, 22.6666666
        body = fs.disk(dict(size=[width, width, height], holes=[
            [-22.1234567, 0, [[2.742469, 0]]],
            [21.528004993026, 8.943624079716, [[3.511782001739, 0]]]]))
        build = fs.disk

        def checked(data):
            self.assertAlmostEqual(data["size"][0], width, places=9)
            self.assertAlmostEqual(data["size"][2], height, places=9)
            self.assertAlmostEqual(data["holes"][1][2][0][0], 3.511782001739, places=10)
            return build(data)

        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"fractional.step"
            fs.plate.write_step(body, path)
            with patch.object(fs, "disk", side_effect=checked) as ref:
                drawing = fs.identify(fs.sv.shape(path))
            ref.assert_called_once()
            self.assertEqual(drawing["size"], [102.246914, 102.246914, 22.666667])

    def test_precise_step_depth_and_legacy_bounds(self):
        body = fs.disk(dict(size=[120, 120, 26], holes=[
            [-35, 0, [[8.12345678, 16.21345678], [4.1, 0]]]]))
        legacy = fs.sv.cylinders(body)
        full = fs.sv.cylinders(body, precise_dimensions=True)
        for regular, raw in zip(legacy, fs.sv.cylinders(body, precise_origin=True), strict=True):
            self.assertEqual(regular, dict(raw, origin=[round(v, 6) for v in raw["origin"]]))
        self.assertEqual(sorted(c["r"] for c in legacy), [4.1, 8.123457, 60])
        shoulder = next(c for c in full if 8 < c["r"] < 9)
        self.assertAlmostEqual(shoulder["bounds"][2], 16.21345678, places=9)
        with patch.object(fs, "disk", wraps=fs.disk) as ref:
            data = fs.identify(body)
        self.assertAlmostEqual(ref.call_args.args[0]["holes"][0][2][0][1], 16.21345678, places=9)
        self.assertEqual(data["holes"][0][2][0], [8.123457, 16.213457])

    def test_radial_spacing_and_size(self):
        bands = [(-50, 0, 0, 1, 0), (0, 50, 0, 1, 0)]
        def layout(r, gap):
            return fs.unfold(dict(size=[100, 100, 20], holes=[
                [-25, 0, [[6, 0]]], [15, 0, [[r, 0]]], [15+gap, 0, [[r, 0]]]]), bands)
        with self.assertRaisesRegex(ValueError, "too small"):
            layout(.5, 4)
        with self.assertRaisesRegex(ValueError, "radial centers"):
            layout(.75, 3.5)
        self.assertEqual(len(layout(.8, 3.6)), 3)

    def test_center_sequence_and_scale(self):
        def line(a, b):
            return LineString([(a, 0), (b, 0)])
        axis = line(0, 12)
        gap = 3.175/3
        end = (12-3*gap)/2
        good = [line(0, end), line(end+gap, end+2*gap), line(12-end, 12)]
        sheet.checks.center_pattern(axis, good, .333)
        with self.assertRaisesRegex(ValueError, "scale"):
            sheet.checks.center_pattern(axis, good, .42)
        with self.assertRaisesRegex(ValueError, "dash"):
            sheet.checks.center_pattern(axis, [line(i, i+1.6) for i in (0, 2.6, 5.2, 7.8, 10.4)], .333)

    def test_stray_thin_line(self):
        model = dict(data=dict(top=dict(hidden=[])), limits=[LineString([(0, 0), (3, 4)])], hidden=[])
        t = [(8, sheet.checks.THIN), (10, 0), (20, 0), (11, 3), (21, 4)]
        with patch.object(sheet.checks, "paths_on", return_value=[
                ("s", model["limits"][0]), ("s", LineString([(50, 10), (70, 10)]))]):
            with self.assertRaisesRegex(ValueError, "unmatched thin"):
                sheet.checks.check_local_layers(None, [dict(kind="LINE", tags=t)], model,
                                                dict(front=(0, 0), top=(0, 0)))

    def test_slant_and_return_to_rim(self):
        def window(points):
            return fs.window([144, 56, 28], dict(kind="local", depth=40, boundary=points))
        points = [(33, 30), (51, 12), (58, 10), (76, 12), (78, 30)]
        self.assertEqual(window(points)[0], 40)
        with self.assertRaisesRegex(ValueError, "close to outer"):
            window(points[:2]+[(55, 27.8)]+points[2:])

    def test_thin_fin(self):
        body, job = sample("N42")
        points = [(8, 9), (26, 8), (26, 15.95), (36, 15.95), (36, 16.05),
                  (26, 16.05), (26, 24), (8, 24)]
        with self.assertRaisesRegex(ValueError, "fin"):
            fs.local(body, dict(job, boundary=points))

    def test_title_block_text(self):
        def text(x, y, value):
            return dict(kind="MTEXT", tags=[(8, sheet.checks.TEXT), (10, x), (20, y),
                                            (1, value), (40, 3.5)])
        with self.assertRaisesRegex(ValueError, "title block"):
            sheet.checks.check_labels(None, [text(35, 23, "训练样件   仅供复核"),
                                            text(150, 10, "wrong")], dict(kind="local"), {})

    def test_missing_diameter_strokes(self):
        with self.assertRaisesRegex(ValueError, "slash"):
            sheet.checks.check_diameter_strokes([LineString([(0, 0), (0, 2.5)])], 3.5)


class PrintedEvidence(unittest.TestCase):
    def setUp(self):
        import fitz
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=300, height=300)
        self.factor = sheet.ve.PT

    def plot(self, lines, layer, color=(0, 0, 0)):
        oc = self.doc.add_ocg(layer)
        for g in lines:
            pts = [(x*self.factor, 300-y*self.factor) for x, y in g.coords]
            self.page.draw_line(*pts, width=.25*self.factor, color=color, oc=oc)

    def test_masked_ink(self):
        import fitz
        for i, layer in enumerate([sheet.checks.CENTER, sheet.checks.TEXT, sheet.checks.DIM,
                                   sheet.checks.THIN, sheet.checks.HATCH]):
            y = 10+10*i
            lines = [LineString([(10, y), (30, y)])]
            self.plot(lines, layer)
            self.assertGreater(sheet.checks.ink(self.page, lines, layer), 0)
            self.page.draw_rect(fitz.Rect(32, 297-y*self.factor, 77, 303-y*self.factor),
                                color=None, fill=(1, 1, 1))
            with self.assertRaisesRegex(ValueError, "covered"):
                sheet.checks.ink(self.page, lines, layer)

    def test_white_stroke(self):
        self.plot([LineString([(5, 5), (8, 5)])], sheet.checks.CENTER, (1, 1, 1))
        with self.assertRaises(ValueError):
            list(sheet.checks.paths_on(self.page, sheet.checks.CENTER))

    def hatch(self):
        step = 3.175/2**.5
        return [dict(kind="HATCH", tags=[(8, sheet.checks.HATCH), (2, "ANSI31"), (52, 0),
                (41, 1), (77, 0), (78, 1), (53, 45), (43, 0), (44, 0), (45, -step), (46, step), (79, 0)])]

    def test_dxf_pitch(self):
        sheet.checks.hatch_pattern(self.hatch())
        for code, value in ((52, 90), (41, 25), (46, 0), (53, 60)):
            ent, = self.hatch()
            ent["tags"] = [(k, value if code == k else v) for k, v in ent["tags"]]
            with self.assertRaises(ValueError):
                sheet.checks.hatch_pattern([ent])

    def test_printed_hatch(self):
        material = box(5, 5, 90, 90).difference(box(40, 40, 70, 60))
        lines = []
        for i in range(-18, 19):
            shift = i*4.49012806
            clipped = LineString([(0,shift),(100,100+shift)]).intersection(material)
            lines.extend(getattr(clipped, "geoms", [clipped]))
        self.plot(lines, sheet.checks.HATCH)
        self.assertTrue(sheet.checks.check_hatching(self.page, material, self.hatch())["ok"])

    def test_sparse_hatch(self):
        material = box(5, 5, 90, 90)
        self.plot(sheet.checks.hatch_grid(material)[::20], sheet.checks.HATCH)
        with self.assertRaisesRegex(ValueError, "coverage"):
            sheet.checks.check_hatching(self.page, material, self.hatch())


if __name__ == "__main__":
    unittest.main()
