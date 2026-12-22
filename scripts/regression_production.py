"""Standalone regression controls, with no CAD or project writes."""

import math
import json, unittest, tempfile, shutil
from pathlib import Path
from thread_evidence import validate
from form_solids import make_cases
import standard_forms as fm
import stage_review


class Standards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name) / "training"
        make_cases(cls.folder)
        cls.sample = cls.folder / "shaft.step"
        cls.shaft = fm.analyze(cls.sample)
        cls.bush = fm.analyze(cls.folder / "bush.step")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_basics(self):
        from thread_evidence import basic_bore

        self.assertEqual(basic_bore(16, 2), 13.835)
        self.assertEqual(basic_bore(18, 1.5), 16.376)
        with self.assertRaises(ValueError):
            basic_bore(18, 3.5)

    def test_former_bores_are_not_nominal_templates(self):
        from thread_evidence import metric_check

        for major, pitch, bore in [(16, 2, 14), (18, 1.5, 16)]:
            e = dict(self.bush["thread"], major=major, pitch=pitch, minor=bore)
            m = dict(self.bush["measured"], diameter=bore)
            self.assertEqual(metric_check(e, m)["issues"], ["BASIC_D1_REVIEW"])
            with self.assertRaisesRegex(ValueError, "BASIC_D1_REVIEW"):
                validate(e, m)

    def test_wrong_pitch(self):
        with self.assertRaisesRegex(ValueError, "UNVERIFIED_METRIC_PAIR"):
            validate(dict(self.bush["thread"], pitch=3.5), self.bush["measured"])

    def test_sleeve_rims_and_roots(self):
        from unittest.mock import MagicMock, call

        draw = MagicMock()
        fm.emit(draw, self.bush, "N31")
        lines = draw.line.call_args_list
        for x in (166, 230):
            self.assertEqual(lines.count(call((x, 86), (x, 150))), 1)
        for y in (102, 134):
            self.assertIn(call((166, y), (230, y), "02_细实线_一般"), lines)

    def test_match(self):
        self.assertEqual(self.shaft["label"], "M16×1.5")
        self.assertEqual(self.shaft["key"], [11, 27, 4, 8])
        self.assertEqual(self.bush["label"], "M16×2")
        self.assertLess(self.shaft["delta_mm3"], 0.003)

    def test_bad_intent(self):
        e, m = self.shaft["thread"], self.shaft["measured"]
        for delta in [
            dict(kind="internal"),
            dict(major=15),
            dict(source=" "),
            dict(pitch=0),
            dict(major=False),
            dict(end=100),
            dict(pitch=float("nan")),
            dict(minor=16),
            dict(foo=4),
            dict(start=76),
            dict(minor=-1),
            dict(kind=["internal"]),
        ]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                validate(dict(e, **delta), m)

    def test_bad_measurement(self):
        e, m = self.bush["thread"], self.bush["measured"]
        for delta in [
            dict(surface="shaft"),
            dict(diameter=16),
            dict(start=1),
            dict(end=30),
            dict(diameter=True),
            dict(end=float("inf")),
            dict(start=32),
            dict(unexpected=3),
        ]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                validate(e, dict(m, **delta))
        with self.assertRaises(ValueError):
            validate(e, m, tol=0)

    def test_binding(self):
        path = self.folder / "copy.step"
        shutil.copyfile(self.sample, path)
        with self.assertRaises(FileNotFoundError):
            fm.analyze(path)
        shutil.copyfile(self.folder / "bush.json", path.with_suffix(".json"))
        with self.assertRaises(ValueError):
            fm.analyze(path)

    def test_changed_spec(self):
        job = self.folder / "job.json"
        job.write_text(
            json.dumps(
                dict(
                    sources=dict(
                        N30=dict(
                            file="shaft.step",
                            family="standard",
                            sha256=fm.sha(self.sample),
                            evidence="wrong",
                        )
                    )
                )
            )
        )
        with self.assertRaises(ValueError):
            stage_review.preflight(job)

    def test_extra_cut(self):
        from form_solids import shaft, BRepAlgoAPI_Cut, BRepPrimAPI_MakeBox, P
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs

        path = self.folder / "negative.step"
        body = BRepAlgoAPI_Cut(
            shaft(), BRepPrimAPI_MakeBox(P(1, 11, -1), P(3, 15, 1)).Shape()
        ).Shape()
        writer = STEPControl_Writer()
        writer.Transfer(body, STEPControl_AsIs)
        writer.Write(str(path))
        path.with_suffix(".json").write_text(
            json.dumps(dict(step=fm.sha(path), thread=self.shaft["thread"]))
        )
        with self.assertRaisesRegex(ValueError, "unexplained geometry"):
            fm.analyze(path)



    def test_visible_shoulder_survives_fillet(self):
        import visible_edges as ve
        from shapely.geometry import LineString
        from shapely.ops import unary_union
        edges = ve.projection(ve.sv.shape(self.sample), (126,184), 2)
        line = LineString([(202,160), (202,208)])
        self.assertTrue(unary_union(edges).buffer(.003).covers(line))
        missing = [g for g in edges if not g.equals(line)]
        self.assertLess(len(missing), len(edges))
        defect = ve.compare(edges, missing, tolerance=.035, min_gap=.08)
        self.assertFalse(defect["ok"])
        # The nearby fillet arcs divide the uncovered rim into three fragments.
        self.assertAlmostEqual(defect["expected_mm"] - defect["actual_mm"], 48)
        self.assertEqual(len(defect["missing"]), 3)
        self.assertGreater(sum(part["length_mm"] for part in defect["missing"]), 46.8)

    def test_emitter_keeps_full_rim(self):
        from unittest.mock import MagicMock
        draw = MagicMock()
        fm.emit(draw, self.shaft, "N30")
        lines = [call.args[:2] for call in draw.line.call_args_list
                 if call.args[0][0] == call.args[1][0] == 202]
        self.assertEqual(lines, [((202, 160), (202, 208))])

    def test_section_plane_through_key(self):
        import visible_edges as ve
        from shapely.ops import unary_union
        body = ve.sv.shape(self.sample)
        section = ve.section(body, (19,0,0), (1,0,0), (2,1), 2, (164,74))
        self.assertAlmostEqual(unary_union(section).bounds[2], 164+math.sqrt(512), places=2)


class EdgeCoverage(unittest.TestCase):
    def setUp(self):
        from shapely.geometry import LineString
        self.line = LineString([(0,0), (0,48)])

    def compare(self, lines):
        from edge_coverage import compare
        return compare([self.line], lines, tolerance=.035, min_gap=.08)

    def test_split_and_reverse(self):
        from shapely.geometry import LineString
        segments = [LineString([(0,5),(0,0)]),LineString([(0,43),(0,48)])]
        defect = self.compare(segments)
        self.assertFalse(defect["ok"])
        self.assertAlmostEqual(defect["missing"][0]["length_mm"],37.93)
        segments.append(LineString([(0,43),(0,5)]))
        self.assertTrue(self.compare(segments)["ok"])

    def test_wrong_edge_with_correct_endpoints(self):
        from shapely.geometry import LineString
        report = self.compare([LineString([(0,0),(2,24),(0,48)])])
        self.assertTrue(report["missing"] and report["extra"])

    def test_extra_and_duplicate(self):
        from shapely.geometry import LineString
        self.assertEqual(self.compare([self.line,self.line])["actual_mm"],48)
        self.assertFalse(self.compare([self.line,LineString([(1,0),(1,48)])])["ok"])

    def test_empty_and_invalid(self):
        from edge_coverage import compare
        self.assertFalse(self.compare([])["ok"])
        for args in [([],[],.1),([self.line],[],True),([self.line],[],float("nan"))]:
            with self.assertRaises(ValueError):
                compare(*args[:2], tolerance=args[2], min_gap=.1)

    def test_center_and_hidden_cannot_substitute(self):
        import visible_edges as ve
        layer = dict(tags=[(2,ve.LAYER),(370,50),(6,"Continuous")])
        def line(name, mode):
            return dict(kind="LINE", tags=[(8,name),(60,mode),(10,0),(20,0),(11,0),(21,48)])
        entities = [line("04_细点画线_中心",0),line(ve.LAYER,1)]
        self.assertEqual(ve.dxf_lines({"LAYER":[layer]},entities),[])
        entities.append(line(ve.LAYER,0))
        self.assertTrue(self.compare(ve.dxf_lines({"LAYER":[layer]},entities))["ok"])

    def test_short_gap_in_long_shoulder(self):
        from shapely.geometry import LineString
        defect = self.compare([LineString([(0, 0), (0, 17)]), LineString([(0, 17.3), (0, 48)])])
        self.assertFalse(defect["ok"])
        self.assertAlmostEqual(defect["missing"][0]["length_mm"], .23)

    def test_wrong_lineweight(self):
        import visible_edges as ve
        layer = dict(tags=[(2,ve.LAYER),(370,50),(6,"Continuous")])
        entity = dict(kind="LINE", tags=[(8,ve.LAYER),(370,25),(10,0),(20,0),(11,0),(21,48)])
        with self.assertRaisesRegex(ValueError, "lineweight"):
            ve.dxf_lines({"LAYER":[layer]},[entity])

    def test_print_mask(self):
        import fitz
        import visible_edges as ve
        from shapely.geometry import LineString, box
        with fitz.open() as pdf:
            page = pdf.new_page(width=210*ve.PT, height=100*ve.PT)
            page.draw_line((20*ve.PT,50*ve.PT),(75*ve.PT,50*ve.PT),width=.5*ve.PT)
            edges = [LineString([(20,50),(75,50)])]
            window = box(19,49,76,51)
            self.assertEqual(ve.ink_check(page,edges,window)["missed"],0)
            page.draw_rect(fitz.Rect(34*ve.PT,48*ve.PT,40*ve.PT,52*ve.PT),
                           fill=(1,1,1), color=None, overlay=True)
            self.assertGreater(ve.ink_check(page,edges,window)["missed"],40)



class FullSection(unittest.TestCase):
    @staticmethod
    def holes(blind=False):
        import form_solids as f

        axis = f.gp_Ax2(f.P(0, 0, 0), f.D(1, 0, 0))
        blank = f.BRepPrimAPI_MakeCylinder(axis, 18, 38).Shape() if blind else f.sleeve(38, 18, 5)
        tool = f.BRepPrimAPI_MakeCylinder(axis, 9, 12).Shape()
        return f.BRepAlgoAPI_Cut(blank, tool).Shape()

    def check_rims(self, body, expected):
        from visible_edges import retained_section, section
        from edge_coverage import compare

        full = retained_section(body, (166, 118), 2)
        cut = section(body, (0, 0, 0), (0, 0, 1), (0, 1), 2, (166, 118))
        result = compare(full, cut, tolerance=0.035, min_gap=0.08)
        self.assertFalse(result["ok"])
        self.assertFalse(result["extra"])
        gaps = sorted(result["missing"], key=lambda item: item["bounds"][0])
        self.assertEqual(len(gaps), len(expected))
        for gap, (x, radius) in zip(gaps, expected):
            self.assertAlmostEqual(gap["bounds"][0], 166 + 2 * x)
            self.assertAlmostEqual(gap["bounds"][2], 166 + 2 * x)
            self.assertAlmostEqual(gap["length_mm"], 4 * radius - 0.07)

    def test_through_hole_rear_edges(self):
        from form_solids import sleeve

        for length, outer, radius in [(32, 16, 7), (38, 18, 8), (38, 18, 8.188)]:
            with self.subTest(radius=radius):
                self.check_rims(sleeve(length, outer, radius), [(0, radius), (length, radius)])

    def test_counterbore_includes_rear_step(self):
        self.check_rims(self.holes(), [(0, 9), (12, 5), (38, 5)])

    def test_blind_hole_has_no_exit_rim(self):
        self.check_rims(self.holes(True), [(0, 9)])

    def test_off_solid(self):
        from visible_edges import retained_section

        for z in (-50, 50):
            with self.subTest(z=z), self.assertRaises(ValueError):
                retained_section(self.holes(), (0, 0), 1, origin=(0, 0, z))

    def test_opposite_normals(self):
        from visible_edges import retained_section
        from edge_coverage import compare

        body = self.holes()
        a, b = [retained_section(body, (0, 0), 1, normal=(0, 0, n)) for n in (1, -1)]
        self.assertTrue(compare(a, b, tolerance=.035, min_gap=.08)["ok"])

class Layout(unittest.TestCase):
    def test_scale(self):
        from overview_fit import fit

        self.assertEqual(fit(1134, 273, 1134)["k"], 0.5)
        self.assertEqual(fit(860, 873, 1020)["k"], 0.4)
        self.assertEqual(fit(200, 100, 100)["paper"], "A1")

    def test_alignment(self):
        from overview_fit import fit

        for dims in [(500, 250, 130), (125, 70, 420), (810, 800, 1200)]:
            m = fit(*dims)
            views = m["views"]
            p = views["F"]
            if "L" in views:
                self.assertEqual(p[1], views["L"][1])
                self.assertAlmostEqual(views["L"][0] - p[2], 65)
            else:
                self.assertEqual(p[0], views["T"][0])
                self.assertAlmostEqual(p[1] - views["T"][3], 65)
            for x, y, X, Y in views.values():
                W, H = (1189, 841) if m["paper"] == "A0" else (841, 594)
                self.assertTrue(65 <= x < X <= W - 230 and 68 <= y < Y <= H - 55)

    def test_reject(self):
        from overview_fit import fit

        for val in (0, -10, True, 1e6, float("nan"), "x"):
            with self.assertRaises(ValueError):
                fit(150, val, 110)

    def test_subpixel(self):
        from large_layout import reduce_view
        from shapely.geometry import MultiLineString

        line = MultiLineString(
            [[(0, 0), (1, 0.001), (2, 0)], [(0, 3), (0.01, 3), (0.01, 3.01), (0, 3)]]
        )
        paths, stats = reduce_view(line, 0.5)
        self.assertEqual(len(paths), 2)
        self.assertLess(stats["after"], stats["before"])
        self.assertLessEqual(stats["max_mm"], 0.04)


if __name__ == "__main__":
    unittest.main()
