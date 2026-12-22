"""Synthetic BRep and drawing controls. No COM calls or changes to submitted files."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from shapely.geometry import LineString
from shapely.ops import unary_union

from edge_coverage import compare
from form_solids import sleeve
import offset_plate as p
import offset_review as a
import helical_sample as sample
from helical_review import probe


def matches(expected, actual):
    return compare(expected, actual, tolerance=.035, min_gap=.08)


class MultiPlane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = p.solid(p.fixture())
        cls.data = p.analyze(cls.body)
        cls.plan = p.route(cls.data)
        cls.lines, cls.fill, _ = a.step_geometry(cls.body, cls.data, cls.plan)

    def test_recovered_stock(self):
        self.assertEqual(self.data, p.fixture())
        self.assertEqual(self.plan["depths"], [16, 40, 16, 40])
        self.assertEqual(self.plan["breaks"], [39, 71, 108.5])

    def test_material_and_edges(self):
        strokes, lands = p.analytic(self.data, self.data["holes"])
        self.assertAlmostEqual(self.fill.area, 2610)
        self.assertLess(self.fill.symmetric_difference(lands).area, .001)
        self.assertTrue(matches(self.lines, [LineString(g) for g in strokes])["ok"])
        self.assertAlmostEqual(unary_union(self.lines).length, 620)

    def test_false_jog(self):
        wrong = self.lines + [LineString([(39, 0), (39, 28)])]
        self.assertAlmostEqual(matches(self.lines, wrong)["extra"][0]["length_mm"], 27.93)

    def test_missing_rear_projection(self):
        only_cut = list(self.fill.boundary.geoms)
        self.assertTrue(matches(self.lines, only_cut)["missing"])

    def test_wrong_depth_or_break(self):
        for bad in [dict(depths=[16]*4), dict(breaks=[20, 71, 108.5])]:
            with self.assertRaises(ValueError):
                a.step_geometry(self.body, self.data, dict(self.plan, **bad))

    def test_corridor(self):
        data = p.fixture()
        data["holes"][1][0] = 39
        with self.assertRaises(ValueError):
            p.route(data)

    def test_coplanar_rejected(self):
        data = p.fixture()
        for h in data["holes"]:
            h[1] = 20
        with self.assertRaises(ValueError):
            p.route(data)

    def test_local_material(self):
        plan = p.local_plan(self.data)
        lines, fill, (waves, hidden) = a.local_geometry(self.body, self.data, plan)
        self.assertAlmostEqual(fill.area, 496)
        self.assertAlmostEqual(unary_union(lines).length, 434)
        self.assertTrue(all(g.difference(fill.buffer(.001)).is_empty for g in waves))
        self.assertTrue(hidden and all(not fill.intersects(g) for g in hidden))

    def test_partial_hidden_and_waves(self):
        draw = MagicMock()
        p.emit(draw, self.data, p.local_plan(self.data), "N37")
        # The HLR has two overlapping ledge edges. Count the single full-width stroke once.
        drawn = [LineString(c.args) for c in draw.hidden_line.call_args_list]
        self.assertEqual(len(drawn), 10)
        self.assertAlmostEqual(sum(line.length for line in drawn), 186)
        self.assertAlmostEqual(unary_union(drawn).length, 186)
        self.assertEqual(draw.hatch_polygon.call_count, 2)
        self.assertEqual(sum(len(c.args[0]) == 49 for c in draw.poly.call_args_list), 2)

    def test_invalid_wave(self):
        plan = p.local_plan(self.data)
        for fault in [dict(limits=[90,105]), dict(depth=40), dict(index=-1)]:
            with self.assertRaises(ValueError):
                p.waves(self.data, dict(plan, **fault))

    def test_neighbor(self):
        data = p.fixture()
        data["holes"][1][0] = 69
        with self.assertRaises(ValueError):
            p.local_plan(data)


class ReviewBoundaries(unittest.TestCase):
    def test_offset_mark_and_title(self):
        draw = MagicMock()
        data = p.fixture()
        p.emit(draw, data, p.route(data), "N36")
        draw.section_cut.assert_called_once_with(
            (72, 73), (228, 97), (0, 1), "A", tangent=(1, 0))
        draw.draw_view_title.assert_called_once_with("A—A", (150, 188), height=5.0)
        draw._arrow.assert_not_called()

    def test_caption_checks(self):
        def check(text="A—A", height=5, end=2.5, issues=None, caption=True):
            labels = [(text, height), ("A", end), ("A", end)]
            ents = [dict(kind="MTEXT", tags=[(1, t), (8, "10_文字与技术要求"), (40, str(h))])
                    for t, h in labels]
            with patch("audit_gb_drawing.audit_pair", return_value={"issues": issues or []}):
                return a.section_gate(Path("part.dxf"), ({}, ents), caption=caption, paper="A4")

        self.assertTrue(check()["ok"])
        self.assertTrue(check(height=3.5, end=3.5)["ok"])
        self.assertFalse(check("A-A")["ok"])
        self.assertFalse(check(height=4.5)["ok"])
        self.assertFalse(check(end=3)["ok"])
        self.assertFalse(check(issues=["strict failure"], caption=False)["ok"])

    def test_coarse_label_keeps_fine_pitch(self):
        from standard_forms import _printed_thread

        self.assertEqual(_printed_thread("M16×2"), "M16")
        self.assertEqual(_printed_thread("M18×2.5"), "M18")
        self.assertEqual(_printed_thread("M16×1.5"), "M16×1.5")
        self.assertEqual(_printed_thread("M18×2"), "M18×2")

    def test_unsupported_local_entities(self):
        for kind, tags in [("SOLID", []), ("MTEXT", []), ("LWPOLYLINE", [(42, "1")]),
                           ("LINE", [(10, "1"), (20, "1"), (11, "1"), (21, "1")])]:
            for layer in ("02_细实线_一般", "03_细虚线_不可见"):
                with self.subTest(kind=kind, layer=layer):
                    entity = {"kind": kind, "tags": [(8, layer), *tags]}
                    with self.assertRaisesRegex(ValueError, "unsupported thin entity: " + kind):
                        a._thin_curves([entity], layer)

    def test_hidden_or_paper_entities_excluded(self):
        layer = "02_细实线_一般"
        ents = [dict(kind="SOLID", tags=[(8, layer), (k, "1")]) for k in (60, 67)]
        self.assertEqual(a._thin_curves(ents, layer), [])

    def test_radial_order_and_seams(self):
        from helical_review import _inner_radius

        ray = MagicMock()
        for hits in [(16, 8), (8, 16), (16, 8.0001, 8, 16)]:
            ray.NbPnt.return_value = len(hits)
            ray.WParameter.side_effect = hits
            self.assertEqual(_inner_radius(ray, 16), 8)
        for hits in [(8,), (8, 17), (8, 9, 16), (16, 16), (float("nan"), 16)]:
            ray.NbPnt.return_value = len(hits)
            ray.WParameter.side_effect = hits
            with self.assertRaises(ValueError):
                _inner_radius(ray, 16)


class Helix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"thread.step"
            p.write_step(sample.fixture(), path)
            cls.body = p.sv.shape(path)

    def test_true_sweep(self):
        m = probe(self.body, 16, 2)
        self.assertEqual(m["quarter_shifts"], [.5]*4)
        self.assertAlmostEqual(m["pitch"], 2)
        self.assertAlmostEqual(m["minor"], 13.834936, places=5)
        self.assertAlmostEqual(m["flank_deg"], 60, places=3)
        self.assertLess(m["delta_mm3"], .01)

    def test_reversed_intersections_including_auxiliary(self):
        import helical_review as hr

        class Reversed:
            def __init__(self):
                self.core = original()

            def __getattr__(self, name):
                return getattr(self.core, name)

            def WParameter(self, index):
                return self.core.WParameter(self.core.NbPnt() + 1 - index)

        original = hr.IntCurvesFace_ShapeIntersector
        with patch.object(hr, "IntCurvesFace_ShapeIntersector", Reversed):
            result = hr.probe(self.body, 16, 2)
        self.assertEqual(result["quarter_shifts"], [.5]*4)
        self.assertEqual(result["pitch"], 2)

    def test_smooth_decoy(self):
        with self.assertRaisesRegex(ValueError, "depth"):
            probe(sleeve(24, 16, 13.835/2), 16, 2)

    def test_mirror(self):
        left = sample.fixture(hand=-1)
        self.assertAlmostEqual(p.volume(left), p.volume(self.body), places=4)
        with self.assertRaisesRegex(ValueError, "right-handed"):
            probe(left, 16, 2)

    def test_incorrect_pitch(self):
        with self.assertRaisesRegex(ValueError, "pitch"):
            probe(self.body, 16, 1.5)

    def test_fine_thread(self):
        m = probe(sample.fixture(21, 16, 18, 1.5), 18, 1.5)
        self.assertEqual(m["quarter_shifts"], [.375]*4)
        self.assertAlmostEqual(m["minor"], 16.376202, places=5)


if __name__ == "__main__":
    unittest.main()
