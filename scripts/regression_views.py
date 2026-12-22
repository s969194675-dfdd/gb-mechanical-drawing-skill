"""Regression tests for view choice, two-arrow dimensions and scoped repair. Self-contained."""
import copy
import math
from pathlib import Path
import tempfile
import unittest

from _synthetic_fixtures import build_views_package
from direct_diameter import check, heads, spans
from panel_loop import propose, replay, run
from panel_review import inspect, read, sha, expected_fill
from panel_drawing import scheme
from projection_choice import choose, decode
from solid_views import rank_solid
from view_rank import select_views

BASE = Path(__file__).resolve().parents[1]
CASES = read(BASE / "references/fixtures/view_trials.json")


class Plan(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(choose(CASES[0])["chosen"], ["+Y", "top-plain"])

    def test_full(self):
        self.assertEqual(choose(CASES[1])["chosen"], ["+Z", "top-full-30"])

    def test_offset(self):
        self.assertEqual(choose(CASES[2])["cuts"]["top-offset"]["jogs"][0][0], 55)

    def test_remove_blind(self):
        p = copy.deepcopy(CASES[2])
        p["holes"][0]["depth"] = 24
        self.assertEqual(choose(p)["chosen"][1], "top-plain")

    def test_partial_plane(self):
        p = copy.deepcopy(CASES[2])
        p["holes"][0]["entry"][1] = 35
        self.assertFalse(any("top-full" in c["id"] for c in choose(p)["candidates"]))

    def test_exchange(self):
        p = copy.deepcopy(CASES[2])
        p["holes"].reverse()
        self.assertEqual(choose(p), choose(CASES[2]))

    def test_mirrored(self):
        p = copy.deepcopy(CASES[0])
        p["holes"][0].update(axis="-Y", entry=[64, 22, 28])
        self.assertEqual(decode(p)[-1][0]["x"], 44)
        self.assertEqual(choose(p)["chosen"][0], "-Y")

    def test_overlap(self):
        p = copy.deepcopy(CASES[2])
        p["holes"][1]["entry"] = [0, 24, 32]
        with self.assertRaises(ValueError):
            choose(p)

    def test_incomplete_inputs(self):
        for bad in (0, math.inf, True, math.nan, -1):
            p = copy.deepcopy(CASES[1])
            p["holes"][0]["depth"] = bad
            with self.assertRaises(ValueError):
                choose(p)

    def test_too_deep(self):
        p = copy.deepcopy(CASES[1])
        p["holes"][0]["seat"] = [28, 28]
        with self.assertRaises(ValueError):
            choose(p)

    def test_unsupported_layout(self):
        p = copy.deepcopy(CASES[2])
        p["holes"][0]["entry"] = [0, 15, 44]
        p["holes"][1]["entry"] = [0, 48, 44]
        self.assertTrue(choose(p)["chosen"][1].startswith("side-"))
        with self.assertRaises(ValueError):
            scheme(p)

    def test_area(self):
        self.assertEqual(choose(CASES[1], max_area=10)["status"], "NO_PLAN")

    def test_budget(self):
        result = choose(CASES[1], budget=8)
        self.assertEqual([result["status"], result["chosen"]], ["LIMIT", []])

    def test_dependency(self):
        c = choose(CASES[0])["candidates"]
        c[-1]["requires"] = ["missing"]
        with self.assertRaises(ValueError):
            select_views(choose(CASES[0])["required"], c)

    def test_slots(self):
        p = choose(CASES[1])
        for c in p["candidates"]:
            c["slot"] = "same"
        self.assertEqual(select_views(p["required"], p["candidates"])["chosen"], [])

    def test_priority(self):
        p = choose(CASES[1])
        self.assertEqual(select_views(p["required"], list(reversed(p["candidates"])))["chosen"], p["chosen"])

    def test_no_cover(self):
        p = choose(CASES[0])
        self.assertEqual(select_views(p["required"] + ["extra"], p["candidates"])["uncovered"], ["extra"])


class Draw(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        pkg = build_views_package(Path(cls._tmp.name), BASE)
        cls.project = pkg["root"]
        cls.cuts = pkg["cuts"]

    def test_span(self):
        self.assertTrue(spans([((10, 0), (0, 0))], (0, 0), (10, 0), 0.01))
        for u, v in [((1, 0), (10, 0)), ((0, 0), (9, 0)), ((0, 1), (10, 1))]:
            self.assertFalse(spans([(u, v)], (0, 0), (10, 0), 0.01))

    def test_arrow(self):
        tri = [(0, 0), (-2.5, -0.4), (-2.5, 0.4)]
        self.assertEqual(heads([tri], (0, 0), (10, 0), 0.01), [1, 0])
        self.assertEqual(heads([tri, tri], (0, 0), (10, 0), 0.01), [2, 0])

    def test_invalid_arrow(self):
        self.assertEqual(heads([[(0, 0), (-2, -0.4), (-3, 0.4)]], (0, 0), (10, 0), 0.01), [0, 0])

    def test_single_versus_double(self):
        for folder, num in [("pass0", 1), ("pass1", 2)]:
            p = next((self.project / folder).glob("*N13*.dxf"))
            result = check(p, [[120, 144, 24]])["checks"][0]
            self.assertEqual(sum(result["block_arrows"]), num)
            self.assertEqual(sum(result["printed_arrows"]), num)

    def test_missing_target(self):
        p = next((self.project / "pass1").glob("*N13*.dxf"))
        result = check(p, [[120, 144, 25]])
        self.assertEqual(result["status"], "REVIEW")
        self.assertTrue(result["unmatched"])

    def test_depth_mismatch(self):
        p = next((self.project / "pass1").glob("*N15*.dxf"))
        k = read(self.project / "checks.json")[2]
        k["removed"][0][-1] -= 1
        result = inspect(p, k, read(p.parent / "native_readback.json"), sha(self.project / "parts.json"))
        self.assertIn("BAD_KEY", result["issues"])
        self.assertIsNone(propose(result["issues"], {}))

    def test_hatch(self):
        areas = [expected_fill(k).area for k in read(self.project / "checks.json")[1:]]
        self.assertEqual(areas, [2056, 1792])

    def test_never_change_geometry(self):
        for issue in ["VALUE", "HIDDEN_WALL", "BORE_SOURCE", "CUT_WALL", "PLAN", "BAD_KEY", "WRONG_FILL", "LAYOUT"]:
            self.assertIsNone(propose(["FILL", issue], {"omit_fill": True}))

    def test_repair_once(self):
        self.assertEqual(propose(["PDF_ARROWS"], {"drag": True}), {})
        self.assertIsNone(propose(["PDF_ARROWS"], {"angle_shift": 10}))

    def test_replay(self):
        self.assertEqual(replay(self.project), "PASS_SCOPED")

    def test_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            run(self.project)

    def test_oblique(self):
        part = read(BASE / "references/fixtures/n05_solid.json")
        result = rank_solid(part, self.cuts, 48)
        self.assertEqual(result["views"]["status"], "OK")
        self.assertIn("cut/Y0", result["views"]["chosen"])
        self.assertIn("cut/Y-15", result["views"]["chosen"])

    def test_no_sphere_plane(self):
        part = read(BASE / "references/fixtures/n05_solid.json")
        cuts = [c for c in self.cuts if c["label"] != "Y-15"]
        result = rank_solid(part, cuts, 48)
        self.assertEqual(result["views"]["uncovered"], ["5-sphere-axial"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
