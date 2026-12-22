"""Functional and mutation tests for projection, routing, readback and sealed grade. Self-contained."""
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest

from _synthetic_fixtures import build_exercise_package
from auto_routes import expand, from_draft
from blank_sheet import prepare, load_answer, unique
from paired_views import compare, traces, audit, get
from sheet_layout import plan
from score_exercise import grade, grade_sheet, keys, read


class Proof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        pkg, cls.seal = build_exercise_package(Path(cls._tmp.name))
        cls.root = pkg["root"]
        cls.draft = pkg["draft"]
        cls.key = keys(cls.root, cls.seal)[2]
        cls.native = read(cls.root / "replay/native/native_readback.json")
        cls.dxf = next((cls.root / "replay/native").glob("*N10*.dxf"))
        cls.parsed = audit.parse_dxf(cls.dxf)
        cls.data = traces(cls.parsed)
        cls.answer = load_answer(cls.root / "answers/N10.txt")
        cls.cfg = prepare(cls.answer)

    def test_matched(self):
        r = compare(self.data, self.key)
        self.assertFalse(r["issues"], r["issues"])
        self.assertEqual([h["depth_mm"] for h in r["links"]], [12, 8.5])

    def test_reverse(self):
        d = copy.deepcopy(self.data)
        d["walls"] = [(h, p[2:] + p[:2]) for h, p in reversed(d["walls"])]
        self.assertFalse(compare(d, self.key)["issues"])

    def test_remove(self):
        for kind in ["walls", "axes", "circles", "boxes"]:
            for i in range(len(self.data[kind])):
                with self.subTest(kind=kind, index=i):
                    d = copy.deepcopy(self.data)
                    d[kind].pop(i)
                    self.assertTrue(compare(d, self.key)["issues"])

    def test_duplicate(self):
        d = copy.deepcopy(self.data)
        d["walls"].append(d["walls"][0])
        self.assertTrue(compare(d, self.key)["issues"])

    def test_through_instead_of_blind(self):
        d = copy.deepcopy(self.data)
        d["walls"] = [(h, (x, y, u, 86 if v == 76 else v)) for h, (x, y, u, v) in d["walls"] if y != 76]
        self.assertTrue(compare(d, self.key)["issues"])

    def test_moved_projection(self):
        d = copy.deepcopy(self.data)
        d["walls"] = [(h, (x + 0.1, y, u + 0.1, v)) for h, (x, y, u, v) in d["walls"]]
        self.assertTrue(compare(d, self.key)["issues"])

    def test_coherent_but_wrong(self):
        d = copy.deepcopy(self.data)
        d["walls"] = [(h, (x + 1, y, u + 1, v)) for h, (x, y, u, v) in d["walls"]]
        d["circles"] = [(h, (x + 1, y, r)) for h, (x, y, r) in d["circles"]]
        self.assertTrue(compare(d, self.key)["issues"])

    def test_wrong_line_type(self):
        p = copy.deepcopy(self.parsed)
        next(t["tags"] for t in p[1] if get(t["tags"], 8).startswith("03")).append((6, "Continuous"))
        self.assertTrue(compare(traces(p), self.key)["issues"])

    def test_wrong_side_view(self):
        k = copy.deepcopy(self.key)
        k["views"][1][0] += 3
        with self.assertRaises(ValueError):
            compare(self.data, k)

    def test_bad_key(self):
        with self.assertRaises(ValueError):
            keys(self.root, "0" * 64)

    def test_duplicate_json(self):
        with self.assertRaises(ValueError):
            json.loads('{"v":0,"v":1}', object_pairs_hook=unique)

    def test_blocked(self):
        c = copy.deepcopy(self.cfg)
        c["obstacles"].append(c["frame"])
        out = plan(**c)
        self.assertEqual([out["status"], out["placements"], out["callouts"]], ["NO_LAYOUT", [], []])

    def test_limit(self):
        res = plan(**self.cfg, budget=1)
        self.assertEqual((res["status"], res["placements"], res["callouts"]), ("LIMIT", [], []))

    def test_avoid_text(self):
        c = copy.deepcopy(self.cfg)
        free_res = plan(**c)
        self.assertEqual(free_res["status"], "OK")
        x1_box = next(p["text_box"] for p in free_res["placements"] if p["id"] == "X1")
        c["obstacles"].append(x1_box)
        blocked_res = plan(**c)
        self.assertEqual(blocked_res["status"], "OK")
        self.assertNotEqual(blocked_res["placements"], free_res["placements"])

    def test_avoid_leader(self):
        c = copy.deepcopy(self.cfg)
        p = plan(**c)["callouts"][0]
        l, b, r, t = p["text_box"]
        c["obstacles"].append([l, b, r, t])
        other = plan(**c)
        self.assertEqual(other["status"], "OK")
        q = other["callouts"][0]
        self.assertNotEqual(q["bend"], p["bend"])
        self.assertAlmostEqual(math.dist(q["tip"], [106, 142]), 7)

    def test_avoid_view(self):
        req = dict(id="A", view=0, a=[0, 0], b=[30, 0], vertical=False, text_size=[9, 3.5], side=-1)
        with self.assertRaises(ValueError):
            expand([[0, 0, 30, 20], [-1, -15, 31, -5]], [req], [])

    def test_bad_number(self):
        for x in [True, math.nan, math.inf]:
            with self.assertRaises(ValueError):
                expand([[0, 0, 30, x]], [], [])

    def test_fixed_draft(self):
        req = dict(id="spacing", view=1, vertical=False, side=1, text_size=[9, 3.5], a=[90, 144], b=[150, 146])
        _, res = from_draft(self.draft, [req], [])
        self.assertEqual(res["placements"][0]["loc"], [120, 168])

    def test_not_a_circle(self):
        h = dict(id="fake", view=1, center=[91, 133], radius=8, text="D", text_width=10, side=-1)
        with self.assertRaises(ValueError):
            from_draft(self.draft, [], [h])

    def test_native_scale_or_override(self):
        n = copy.deepcopy(self.native)
        record = next(r for r in n["sheets"] if r["code"] == "N10")
        record["dims"][0][3] = 1.5
        record["dims"][1][4] = "12"
        row = grade_sheet(self.root, self.root / "replay/native", self.key, n, {})
        self.assertEqual(len(row["issues"]["C"]), 2)

    def test_changed_label_or_tip(self):
        n = copy.deepcopy(self.native)
        row = next(r for r in n["sheets"] if r["code"] == "N10")
        row["layout"]["callouts"][0]["text"] = "%%c8 通孔"
        row["layout"]["callouts"][1]["tip"][0] += 1
        r = grade_sheet(self.root, self.root / "replay/native", self.key, n, {})
        self.assertTrue(r["issues"]["D"])

    def test_mismatch_receipt(self):
        n = copy.deepcopy(self.native)
        n["sheets"][2]["answer_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            grade_sheet(self.root, self.root / "replay/native", self.key, n, {})

    def test_no_manual_signoff(self):
        r = grade_sheet(self.root, self.root / "replay/native", self.key, self.native, {})
        self.assertTrue(r["issues"]["F"])
        self.assertFalse(r["passed"])

    def test_first_print(self):
        r = grade(self.root, self.root / "native", self.seal)
        self.assertEqual(r["passed"], 0)
        self.assertGreaterEqual(sum(not h["long_cross"] for row in r["sheets"] for h in row["printed_crosses"]), 1)

    def test_reprint(self):
        r = grade(self.root, self.root / "replay/native", self.seal)
        self.assertEqual(r["passed"], 3, r)

    def test_missing_batch(self):
        r = grade(self.root, self.root / "absent", self.seal)
        self.assertEqual((r["passed"], r["total"]), (0, 3))


if __name__ == "__main__":
    unittest.main(verbosity=2)
