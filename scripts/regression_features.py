"""Read-only through-hole and analytic revolved-edge regressions. Self-contained synthetic fixtures."""
import copy
from pathlib import Path
import random
import shutil
import tempfile
import unittest
from unittest.mock import patch

from _synthetic_fixtures import build_release_package
import hole_projection as hp
from revolved_edges import revolved_edges
import release_gate as gate


def tag(e, code):
    return gate.audit.get_tag(e["tags"], code)


class Features(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.pkg = build_release_package(Path(cls._tmp.name))
        cls.drawings = cls.pkg["drawings"]
        cls.spec = cls.pkg["manifest"]
        cls.row = next(r for r in cls.spec["sheets"] if r["drawing_no"] == "GB-P01")
        cls.holes = cls.row["through_holes"]
        cls.dxf = cls.drawings / (cls.row["stem"] + ".dxf")
        cls.pdf = cls.dxf.with_suffix(".pdf")
        cls.tables, cls.entities = gate.audit.parse_dxf(cls.dxf)
        cls.wall_handles = list(cls.pkg["p01_extra"]["wall_handles"].values())

    def test_single_sheet_parse_count_and_scope(self):
        with patch.object(gate, "read_sheet", wraps=gate.read_sheet) as parser:
            result = gate.release(self.drawings, self.spec, True, sheet="gb-p01")
            self.assertEqual(parser.call_count, 1)
        summary = gate.summarize_release(result)
        self.assertEqual(summary["status"], "PARTIAL_2D_ONLY")
        self.assertEqual((summary["expected_sheets"], summary["checked_sheets"]), (3, 1))
        self.assertEqual(summary["through_holes_checked"], {"GB-P01": 1})
        self.assertEqual(len(result["sheets"][0]["through_holes"][0]["segments"]), 8)
        with self.assertRaises(ValueError):
            gate.release(self.drawings, self.spec, sheet="absent")
        bad = copy.deepcopy(self.spec)
        bad["sheets"][-1]["sha256_typo"] = bad["sheets"][-1].pop("sha256")
        with self.assertRaises(ValueError):
            gate.release(self.drawings, bad, sheet="GB-P01")

    def test_unsealed_dwg_and_duplicate_json(self):
        spec = dict(self.spec, release="unsealed P01 DWG header regression", sheets=[dict(self.row)])
        spec["sheets"][0].pop("sha256")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for f in self.dxf, self.pdf:
                shutil.copyfile(f, path / f.name)
            for invalid in (b"", b"AC1032", b"garbage!"):
                (path / self.dxf.with_suffix(".dwg").name).write_bytes(invalid)
                result = gate.release(path, spec)
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("DWG_HEADER_INVALID", str(result["findings"]))
            j = path / "spec.json"
            j.write_text('{"sheets":[{"sha256":1,"sha256":2}]}', "utf8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                gate.load_manifest(j)

    def test_each_wall_and_circle_required_without_hashes(self):
        circle_h = next(tag(e, 5) for e in self.entities if e["kind"] == "CIRCLE")
        for handle in [*self.wall_handles, circle_h]:
            altered = [e for e in self.entities if tag(e, 5) != handle]
            self.assertEqual(len(altered), len(self.entities) - 1)
            with self.subTest(handle=handle):
                self.assertEqual(hp.check_holes(altered, self.holes)[0]["status"], "FAIL")
        altered = [e for e in self.entities if tag(e, 5) != self.wall_handles[0]]
        with patch.object(gate, "read_sheet", return_value=((self.tables, altered), *gate.read_sheet(self.dxf)[1:])):
            result = gate.check_sheet(self.dxf, self.pdf, self.row)
        self.assertIn("HOLE_PROJECTION P01-CLAMP", str(result["findings"]))

    def test_excess_duplicate_override_and_shift(self):
        a = next(e for e in self.entities if tag(e, 5) == self.wall_handles[0])
        for changes in ({}, {20: "121", 21: "123"}, {8: hp.VISIBLE_LAYER}):
            other = dict(a, tags=[(c, changes.get(c, v)) for c, v in a["tags"]])
            self.assertEqual(hp.check_holes(self.entities + [other], self.holes)[0]["status"], "FAIL")
        for code, value in ((6, "Continuous"), (67, "1"), (60, "1"), (230, "-1"), (30, "1")):
            new = dict(a, tags=[(code, value)] + a["tags"])
            entries = [new if e is a else e for e in self.entities]
            self.assertEqual(hp.check_holes(entries, self.holes)[0]["status"], "FAIL")
        for override in ({"diameter_mm": 5.51}, {"end": {"center": [250, 74], "scale": 1}}):
            self.assertEqual(hp.check_holes(self.entities, [dict(self.holes[0], **override)])[0]["status"], "FAIL")

    def test_invalid_declarations(self):
        hole = self.holes[0]
        for raw in ([], [hole, hole], [dict(hole, diameter_mm=True)],
                    [dict(hole, profiles=[])], [dict(hole, diameter_mm=float("nan"))],
                    [dict(hole, profiles=[dict(hole["profiles"][0], spans=[[1, 3], [2, 5]])])]):
            with self.assertRaises(ValueError):
                hp.validate_holes(raw)

    def test_covered_print_but_vectors_still_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            for x, y, error in [(194.5, 127, "covered dash"), (250, 79.5, "end-circle")]:
                path = Path(tmp) / "test.pdf"
                with gate.fitz.open(self.pdf) as doc:
                    page = doc[0]
                    cx, cy = x * 72 / 25.4, page.rect.height - y * 72 / 25.4
                    page.draw_rect((cx - 3, cy - 9, cx + 3, cy + 9), fill=(1, 1, 1), color=None)
                    doc.save(path)
                z = hp.review_holes((self.tables, self.entities), path, self.holes)[0]
                self.assertIn(error, str(z["findings"]))

    def test_transfer_to_two_holes_layout(self):
        # Verify synthetic two-hole profile check handles independent pass/fail status
        from _synthetic_fixtures import SheetBuilder, HIDDEN, OUTLINE, _segmented_dashes

        with tempfile.TemporaryDirectory() as tmp:
            s = SheetBuilder("A4", "GB-N02", title="双孔板", scale="1:1")
            s.add_rect(45, 130, 133, 142, OUTLINE)
            s.add_rect(146, 130, 204, 142, OUTLINE)
            wall_to_drop = None
            for idx, (cx, cy) in enumerate(((16, 15), (72, 43))):
                s.add_circle(45 + cx, 52 + cy, 4.0, OUTLINE)
                for pcenter in (45 + cx, 234 - cy):
                    for x in (pcenter - 4.0, pcenter + 4.0):
                        h = s.add_line((x, 130), (x, 142), HIDDEN, linetype="HIDDEN2", draw_pdf=False)
                        if idx == 0 and wall_to_drop is None:
                            wall_to_drop = h
                        _segmented_dashes(s, x, 130.0, 142.0)
            s.add_linear_dim((45, 130), (133, 130), (89, 120), 88.0)
            s._pdf_text(89, 120, "88", 2.5, center=True)
            files = s.save(Path(tmp) / "GB-N02_Plate_A4", with_dwg=False)
            row = {
                "drawing_no": "GB-N02", "mode": "part", "paper": "A4",
                "through_holes": [
                    {"id": f"H{i}", "diameter_mm": 8, "end": {"center": [45 + x, 52 + y], "scale": 1},
                     "profiles": [{"view": v, "axis": "y", "center": c, "scale": 1, "spans": [[130, 142]]}
                                  for v, c in (("front", 45 + x), ("left", 234 - y))]}
                    for i, (x, y) in enumerate(((16, 15), (72, 43)))
                ],
            }
            self.assertFalse(gate.check_sheet(files["dxf"], files["pdf"], row)["findings"])
            original = gate.audit.parse_dxf(files["dxf"])[1]
            changed = [e for e in original if tag(e, 5) != wall_to_drop]
            self.assertEqual([r["status"] for r in hp.check_holes(changed, row["through_holes"])],
                             ["FAIL", "PASS"])


class Revolved(unittest.TestCase):
    def test_direction_and_buried_features(self):
        outer = (10, 0, 10, "outer")
        self.assertEqual(revolved_edges([outer, (5, 2, 6, "outer"), outer]), [(10, "outer", "visible")])
        self.assertEqual(revolved_edges([outer, (2, 0, 10, "bore"), (4, 0, 10, "bore")]),
                         [(10, "outer", "visible"), (4, "bore", "visible")])
        for side, expected in (("left", "hidden"), ("right", "visible")):
            self.assertEqual(revolved_edges([outer, (5, 6, 10, "bore")], side)[1][2], expected)
        with self.assertRaises(ValueError):
            revolved_edges([outer], "unknown")
        with self.assertRaises(ValueError):
            revolved_edges([outer, (12, 0, 10, "bore")])

    def test_independent_unit_cell_oracle(self):
        rng = random.Random(191219)
        for _ in range(120):
            features = [(8, 0, 12, "outer")]
            for _ in range(9):
                start = rng.randrange(12)
                features.append((rng.randint(1, 12), start, rng.randint(start + 1, 12),
                                 rng.choice(["outer", "bore"])))
            cells = {kind: {(x, r) for size, start, end, k in features if k == kind
                            for x in range(start, end) for r in range(size)}
                     for kind in ("outer", "bore")}
            material = cells["outer"] - cells["bore"]
            for side, nearest in (("left", min), ("right", max)):
                if not material:
                    with self.assertRaises(ValueError):
                        revolved_edges(features, side)
                    continue
                expected = {}
                for radius in range(1, 13):
                    a, b = [{x for x, r in material if r == k} for k in (radius - 1, radius)]
                    if a != b:
                        expected[radius] = "visible" if nearest(a, default=None) != nearest(b, default=None) else "hidden"
                actual = revolved_edges(features, side)
                self.assertEqual(len(actual), len(expected))
                self.assertEqual({r: state for r, _, state in actual}, expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
