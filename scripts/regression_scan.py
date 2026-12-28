"""Offline automatic discovery, geometry checks, synthetic fixtures and blind-scoring controls."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest

from shapely.geometry import box, LineString
from _synthetic_fixtures import build_scan_package
import blind_review as blind
from collision_index import conflicts
import sheet_scan as scan

FRAME = [0, 0, 100, 100]


def item(name, kind, points, owner=None):
    geom = box(*points) if kind in ("text", "zone") else LineString(points)
    return dict(id=name, kind=kind, geom=geom, owner=owner)


class CollisionTests(unittest.TestCase):
    def test_crossing(self):
        rows = [item("q", "leader", [(1, 2), (10, 9)]), item("p", "rail", [(4, 2), (4, 11)])]
        self.assertEqual(conflicts(rows, FRAME), [dict(rule="CROSS", a="p", b="q")])
        for r in rows:
            r["owner"] = "D1"
        self.assertEqual(conflicts(rows, FRAME), [])

    def test_boundary(self):
        rows = [item("t", "text", [5, 5, 12, 14]), item("l", "leader", [(1, 5), (15, 5)])]
        self.assertEqual(conflicts(rows, FRAME), [])
        rows.append(item("m", "rail", [(15, 5), (24, 7)]))
        self.assertEqual(conflicts(rows, FRAME), [])

    def test_inset_corner_tangencies(self):
        # Each segment touches exactly one corner of the 0.15 mm inset.
        for kind, bounds, ends in [
            ("zone", [54, 45, 68, 59], [(4, 50), (89, 65)]),
            ("text", [45, 43, 67, 57], [(12, 39), (77, 74)]),
            ("text", [30, 19, 44, 34], [(29, 16), (95, 30)]),
        ]:
            for points in (ends, ends[::-1]):
                with self.subTest(kind=kind, points=points):
                    self.assertEqual(conflicts([item("a", kind, bounds),
                                                item("b", "rail", points)], FRAME), [])

    def test_inset_corner_near_misses_and_penetrations(self):
        for kind, rule in [("zone", "ZONE"), ("text", "TEXT_LINE")]:
            rect = item("a", kind, [54, 45, 68, 59])
            for dy in (1e-9, -1e-9):
                line = item("b", "leader", [(4, 50 + dy), (89, 65 + dy)])
                expected = [dict(rule=rule, a="a", b="b")] if dy < 0 else []
                self.assertEqual(conflicts([rect, line], FRAME), expected)

    def test_overlaps(self):
        rows = [item("q", "rail", [(2, 2), (14, 14)]), item("p", "rail", [(8, 8), (16, 16)])]
        self.assertEqual(conflicts(rows, FRAME), [dict(rule="OVERLAP", a="p", b="q")])

    def test_text_owner(self):
        rows = [item("box", "text", [25, 25, 50, 50], "shared"),
                item("q", "outline", [(24, 26), (33, 27)], "shared")]
        self.assertEqual(conflicts(rows, FRAME)[0]["rule"], "TEXT_LINE")

    def test_zones_and_frame(self):
        rows = [item("m", "text", [-2, 5, 6, 12]), item("z", "zone", [1, 2, 10, 10])]
        self.assertEqual({f["rule"] for f in conflicts(rows, FRAME)}, {"FRAME", "ZONE"})

    def test_bad_inputs(self):
        a = item("a", "text", [2, 4, 6, 12])
        for values in ([a, a], [dict(a, id="")], [dict(a, kind="unknown")], [dict(a, geom=None)]):
            with self.assertRaises(ValueError):
                conflicts(values, FRAME)
        for margin in [float("inf"), True, -1]:
            with self.assertRaises(ValueError):
                conflicts([a], FRAME, inset=margin)

    def test_stacked_text(self):
        t = [(1, r"8{\H0.714x;\S0^ -0.10;}"), (10, "206.5626"), (20, "92"), (40, "2.5"),
             (11, "0"), (21, "1"), (71, "5")]
        b = scan.envelope(t)
        self.assertTrue(b.bounds[1] > 88 and b.bounds[3] < 96)
        self.assertEqual(scan.label([(1, r"60\U+00B0")]), "60°")

    def test_nested_envelopes(self):
        views = scan.merge_views([(1, 1, 20, 20), (9, 9, 11, 11), (3, 30, 27, 42)])
        self.assertEqual(views, [[1, 1, 20, 20], [3, 30, 27, 42]])


class BlindTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name) / "test"
        blind.create(self.base)
        self.ans = self.base / "answer.json"
        self.key = blind.read(self.base / "private/truth.json")

    def test_clean_omission_is_wrong(self):
        del self.key[next(k for k, v in self.key.items() if not v)]
        blind.save(self.ans, self.key)
        res = blind.grade(self.base, self.ans)
        self.assertEqual((res["correct"], res["status"]), (31, "INCOMPLETE"))

    def test_event_omission(self):
        self.key[next(k for k, v in self.key.items() if v)].pop()
        blind.save(self.ans, self.key)
        res = blind.grade(self.base, self.ans)
        self.assertEqual((res["correct"], res["fn"]), (31, 1))

    def test_repeated_keys(self):
        self.ans.write_text('{"x":[],"x":[]}', encoding="utf8")
        with self.assertRaises(ValueError):
            blind.grade(self.base, self.ans)

    def test_duplicate_pair(self):
        rec = next(v for v in self.key.values() if v)
        rec.append(rec[0])
        blind.save(self.ans, self.key)
        with self.assertRaises(ValueError):
            blind.grade(self.base, self.ans)

    def test_tamper(self):
        with (self.base / "private/truth.json").open("a") as f:
            f.write(" ")
        blind.save(self.ans, self.key)
        with self.assertRaises(ValueError):
            blind.grade(self.base, self.ans)

    def test_dense_oracle(self):
        pack = self.base.parent / "dense"
        blind.create(pack, dense=True)
        blind.save(self.ans, blind.predict(pack / "public/cases.json"))
        self.assertEqual(blind.grade(pack, self.ans)["correct"], 14)


class SyntheticSheetScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        pkg = build_scan_package(Path(cls._tmp.name))
        cls.root = pkg["root"]
        cls.clean = pkg["clean"]
        cls.bad = pkg["bad"]
        cls.data = pkg["receipt"]

    def test_clean(self):
        r = scan.inspect_sheet(self.clean, layout=True)
        self.assertEqual((r["status"], r["drawing_no"], r["paper"]), ("CLEAR_SCOPED", "GB-N06", "A4"))
        self.assertEqual(r["layout_hint"]["views"], [[64, 58, 176, 76], [64, 107, 176, 159]])
        self.assertEqual(r["counts"]["dimensions"], 3)

    def test_faults(self):
        for receipt in (None, self.data):
            r = scan.inspect_sheet(self.bad, native=receipt)
            self.assertEqual(len(r["findings"]), 6, r["findings"])
            self.assertEqual({f["rule"] for f in r["findings"]}, set(blind.RULES))
            expected_labels = len(self.data["sheets"][1]["labels"]) if receipt else 0
            self.assertEqual(r["native_labels"], expected_labels)

    def test_stale(self):
        r = copy.deepcopy(self.data)
        r["sheets"][0]["sha256"][self.clean.name] = "0" * 64
        with self.assertRaises(ValueError):
            scan.inspect_sheet(self.clean, native=r)

    def test_missing_text_bounds(self):
        r = copy.deepcopy(self.data)
        r["sheets"][0]["labels"].popitem()
        with self.assertRaises(ValueError):
            scan.inspect_sheet(self.clean, native=r)

    def test_missing_source(self):
        self.assertEqual(scan.run(self.root / "missing.dxf")["status"], "UNVERIFIED")

    def test_wrong_pdf(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "renamed.dxf"
            shutil.copyfile(self.clean, f)
            shutil.copyfile(self.bad.with_suffix(".pdf"), f.with_suffix(".pdf"))
            self.assertEqual(scan.run(f)["status"], "UNVERIFIED")

    def test_reuse_parsed_blocks(self):
        from unittest.mock import patch

        cached = scan.with_blocks(self.clean)
        direct = scan.inspect_sheet(self.clean)
        with patch.object(scan, "with_blocks", side_effect=AssertionError("unexpected reparse")):
            reused = scan.inspect_sheet(self.clean, parsed_blocks=cached)
        self.assertEqual(reused, direct)

    def test_render_inspection_findings_overlay(self):
        import json
        from PIL import Image
        import render_inspection

        report = scan.inspect_sheet(self.bad)
        self.assertEqual(len(report["findings"]), 6, report["findings"])
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fjson = td_path / "findings.json"
            fjson.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            outs = render_inspection.render_pdf(
                self.bad.with_suffix(".pdf"),
                out_dir=td_path / "png",
                dpi=150,
                crop_dpi=220,
                auto_crops=False,
                findings=fjson,
            )
            self.assertIn("findings_full", outs)
            for idx in range(1, 7):
                key = f"finding_{idx:02d}"
                self.assertIn(key, outs, outs)
                p = Path(outs[key])
                self.assertTrue(p.is_file() and p.stat().st_size > 0, p)
                with Image.open(p) as im:
                    rgb = im.convert("RGB")
                    has_red = any(r > 180 and g < 80 and b < 80 for r, g, b in rgb.getdata())
                    self.assertTrue(has_red, f"missing red highlight in {p.name}")
            full_p = Path(outs["findings_full"])
            self.assertTrue(full_p.is_file() and full_p.stat().st_size > 0)
            with Image.open(full_p) as im:
                rgb = im.convert("RGB")
                self.assertTrue(any(r > 180 and g < 80 and b < 80 for r, g, b in rgb.getdata()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
