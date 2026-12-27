"""Leader, pattern, view-insert, and assembly visibility regressions. Self-contained synthetic fixtures."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
import numpy as np
from _synthetic_fixtures import build_release_package
import assembly_visibility as vis
import release_gate as gate
from leader_check import review_leaders
from pattern_projection import review_pattern


def tag(e, k):
    return gate.audit.get_tag(e["tags"], k, "")


def change(e, key, value):
    assert any(c == key for c, _ in e["tags"])
    e["tags"] = [(c, str(value) if c == key else v) for c, v in e["tags"]]


def circle(entities, x):
    return next(e for e in entities if e["kind"] == "CIRCLE" and abs(float(tag(e, 10)) - x) < 1e-6)


def swap_labels(es):
    targets = [e for e in es if e["kind"] == "MTEXT" and tag(e, 8).startswith("13_")
               and tag(e, 1) in ("1", "2")]
    assert len(targets) == 2
    for e in targets:
        change(e, 1, 3 - int(tag(e, 1)))


class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.pkg = build_release_package(Path(cls._tmp.name))
        cls.directory = cls.pkg["drawings"]
        cls.spec = cls.pkg["manifest"]
        cls.rows = {r["drawing_no"].split("-")[-1]: r for r in gate.check_spec(cls.spec)}
        cls.files = {k: cls.directory / r["stem"] for k, r in cls.rows.items() if k in ("A01", "P02")}
        cls.parsed = {k: gate.audit.parse_dxf(p.with_suffix(".dxf")) for k, p in cls.files.items()}
        cls.leaders = cls.rows["A01"]["leaders"]

    def test_no_hash_escape(self):
        for code, edit, prefix in [
            ("A01", swap_labels, "LEADER:"),
            ("P02", lambda es: change(circle(es, 100.0), 40, 4.0), "CIRCLE_PATTERN"),
        ]:
            with self.subTest(code=code):
                p = self.files[code]
                parsed = copy.deepcopy(self.parsed[code])
                edit(parsed[1])
                with patch.object(gate, "read_sheet", return_value=(parsed, *gate.read_sheet(p.with_suffix(".dxf"))[1:])):
                    result = gate.check_sheet(p.with_suffix(".dxf"), p.with_suffix(".pdf"), self.rows[code])
                self.assertTrue(any(v.startswith(prefix) for v in result["findings"]), result)
                self.assertFalse(any("FINGERPRINT" in v for v in result["findings"]))

    def test_reorder_and_reverse(self):
        es = copy.deepcopy(self.parsed["A01"][1])[::-1]
        for e in es:
            if e["kind"] == "LINE" and tag(e, 8).startswith("13_"):
                e["tags"] = [({10: 11, 11: 10, 20: 21, 21: 20}.get(c, c), v) for c, v in e["tags"]]
        self.assertEqual(review_leaders(es, self.leaders)["findings"], [])

    def test_bom_name_quantity_or_marker(self):
        for kind, x, y, field, replacement in [
            ("MTEXT", 295.0, 75.0, 1, "压板"),
            ("MTEXT", 335.0, 83.5, 1, "9"),
            ("SOLID", 165.0, 180.0, 20, "170"),
            ("LINE", 110.0, 180.0, 20, "170"),
            ("LINE", 100.0, 240.0, 11, "130"),
        ]:
            with self.subTest(case=(kind, x, y)):
                es = copy.deepcopy(self.parsed["A01"][1])
                obj = next(e for e in es if e["kind"] == kind and abs(float(tag(e, 10)) - x) < 1e-5
                           and abs(float(tag(e, 20)) - y) < 1e-5)
                change(obj, field, replacement)
                self.assertTrue(review_leaders(es, self.leaders)["findings"])

    def test_shift_whole_view(self):
        es = copy.deepcopy(self.parsed["A01"][1])
        view = next(e for e in es if e["kind"] == "INSERT")
        change(view, 10, float(tag(view, 10)) + 2)
        self.assertTrue(gate.check_inserts(es, self.rows["A01"]["view_inserts"]))

    def test_pattern_mutations(self):
        p = self.rows["P02"]["patterns"][0]
        for edit in ("duplicate", "missing", "wrong_layer", "shift"):
            with self.subTest(edit=edit):
                es = copy.deepcopy(self.parsed["P02"][1])
                e = circle(es, 100.0)
                if edit == "duplicate":
                    es.append(copy.deepcopy(e))
                elif edit == "missing":
                    es.remove(e)
                elif edit == "wrong_layer":
                    change(e, 8, "03_细虚线_不可见")
                else:
                    change(e, 20, float(tag(e, 20)) + 0.01)
                self.assertTrue(review_pattern(es, p)["findings"])

    def test_overlay_on_real_print(self):
        p = self.files["P02"].with_suffix(".pdf")
        patterns = self.rows["P02"]["patterns"]
        with tempfile.TemporaryDirectory() as td, fitz.open(p) as pdf:
            dest = Path(td) / "covered.pdf"
            page = pdf[0]
            x, y, mm = 100.0, 125.0, 72 / 25.4
            rect = fitz.Rect((x - 4.0) * mm, page.rect.height - (y + 4.0) * mm,
                             (x + 4.0) * mm, page.rect.height - (y - 4.0) * mm)
            page.draw_rect(rect * page.derotation_matrix, color=None, fill=(1, 1, 1), overlay=True)
            pdf.save(dest)
            result = gate.hole_projection.review_printed_circles(dest, patterns)
        self.assertTrue(result["P02-face"]["findings"])

    def test_marker_geometry(self):
        es = copy.deepcopy(self.parsed["A01"][1])
        marker = next(e for e in es if e["kind"] == "SOLID" and abs(float(tag(e, 10)) - 165.0) < 1e-5)
        change(marker, 11, 175.0)
        r = review_leaders(es, self.leaders)
        self.assertTrue(any("item 2: malformed" in v for v in r["findings"]))

    def test_off_or_invisible(self):
        tables, es = copy.deepcopy(self.parsed["P02"])
        layer = next(e for e in tables["LAYER"] if tag(e, 2) == gate.OUTLINE_LAYER)
        change(layer, 62, -7)
        self.assertTrue(gate.layer_issues(tables, {gate.OUTLINE_LAYER}))
        circle(es, 100.0)["tags"].append((60, "1"))
        self.assertTrue(review_pattern(es, self.rows["P02"]["patterns"][0])["findings"])

    def test_bad_patterns_and_layout(self):
        spec = copy.deepcopy(self.spec)
        spec["release"] = "unsealed trial"
        p = next(r for r in spec["sheets"] if r.get("patterns"))["patterns"][0]
        for key, bad in [("region", [1, 1, 1, 1]), ("origin", [10, float("nan")]), ("scale", True),
                         ("circles", [[0, 0, 1]] * 2), ("circles", [[0, 0, -1]]), ("id", " ")]:
            old = p[key]
            p[key] = bad
            with self.assertRaises(ValueError):
                gate.check_spec(spec)
            p[key] = old
        gate.check_spec(spec)
        spec["sheets"][0]["leaders"]["rows"][0][2] = True
        with self.assertRaises(ValueError):
            gate.check_spec(spec)

    def test_assembly_visibility_replay_scene(self):
        # Two stacked plates along Z: FrontPlate covers BackPlate at (0, 0)
        front_tris = np.array([
            [[-10, -10, 5], [10, -10, 5], [10, 10, 5]],
            [[-10, -10, 5], [10, 10, 5], [-10, 10, 5]],
        ], dtype=float)
        back_tris = np.array([
            [[-20, -20, 0], [20, -20, 0], [20, 20, 0]],
            [[-20, -20, 0], [20, 20, 0], [-20, 20, 0]],
        ], dtype=float)
        row = {
            "view_inserts": {"FRONT": [100.0, 100.0, 1.0]},
            "leaders": {"rows": [
                [1, "Front", 1, 100.0, 100.0, "dot"],
                [2, "Back", 1, 100.0, 100.0, "dot"],
            ]},
        }
        pm = {"projection_groups": [{"views": [{"assembly_to_view": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1]}]}]}
        targets = [
            {"item": 1, "view": "FRONT", "allowed_part_stems": ["FrontPlate"]},
            {"item": 2, "view": "FRONT", "allowed_part_stems": ["BackPlate"]},
        ]
        parts = {
            "Front-1": {"path": "FrontPlate.step"},
            "Back-1": {"path": "BackPlate.step"},
        }
        meshes = {"Front-1": front_tris, "Back-1": back_tris}
        res = vis.replay_scene(row, pm, None, targets, meshes, parts)
        self.assertEqual(res["status"], "REVIEW")
        self.assertEqual(res["rows"][0]["status"], "MATCH")
        self.assertEqual(res["rows"][1]["status"], "OCCLUDED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
