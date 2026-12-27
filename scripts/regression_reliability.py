"""Standalone boundary probes for normalized sheet and session contracts."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz
from _synthetic_fixtures import build_release_package
import audit_gb_drawing as audit
import release_gate as gate
import leader_check as leaders
import drawing_profile as dp
import gb_cad_engine as engine
import hole_projection as holes
import pattern_projection as patterns
import sheet_normalize as sn

OUTLINE = holes.VISIBLE_LAYER


def entity(kind, tags):
    return {"kind": kind, "tags": [(k, str(v)) for k, v in {5: "F1", 8: OUTLINE, **tags}.items()]}


def insert(cols=1, rows=1):
    return entity("INSERT", {2: "B", 10: 20, 20: 20, 70: cols, 71: rows, 44: 5, 45: 9})


def viewport(name="Sheet1", **extra):
    tags = {67: 1, 410: name, 69: 2, 10: 50, 20: 50, 40: 100, 41: 100, 45: 100}
    return entity("VIEWPORT", {**tags, **{int(k): v for k, v in extra.items()}})


def values(e, *codes):
    return tuple(float(sn.get_tag(e["tags"], c)) for c in codes)


class Reliability(unittest.TestCase):
    def setUp(self):
        self.blocks = {"B": [entity("LINE", {8: "0", 10: 10, 20: 0, 11: 12, 21: 0})]}

    def test_array_exact_limit_and_overflow(self):
        self.assertEqual(len(sn.normalize_parsed({}, [insert(16, 16)], self.blocks).entities), 256)
        with self.assertRaisesRegex(ValueError, "ARRAY_LIMIT.*272"):
            sn.normalize_parsed({}, [insert(17, 16)], self.blocks)

    def test_recursive_budget_shared_by_siblings(self):
        with patch.object(sn, "_MAX_EXPANDED_ENTITIES", 3):
            with self.assertRaisesRegex(ValueError, "ENTITY_LIMIT"):
                sn.normalize_parsed({}, [insert(2), insert(2)], self.blocks)

    def test_recursive_depth(self):
        self.blocks["C"] = [insert()]
        with patch.object(sn, "_MAX_INSERT_DEPTH", 1):
            with self.assertRaisesRegex(ValueError, "DEPTH_LIMIT"):
                sn.normalize_parsed({}, [entity("INSERT", {2: "C"})], self.blocks)

    def test_base_without_rotation(self):
        n = sn.normalize_parsed({}, [insert()], self.blocks, block_bases={"B": (10., 0.)})
        self.assertEqual(values(n.entities[0], 10, 20, 11, 21), (20, 20, 22, 20))

    def test_hole_in_block(self):
        model = [insert()] + [entity("LINE", {5: x, 8: holes.HIDDEN_LAYER, 10: x, 20: 30, 11: x, 21: 40})
                              for x in (17, 23)]
        definition = {"B": [entity("CIRCLE", {8: "0", 10: 0, 20: 0, 40: 3})]}
        spec = [dict(id="H", diameter_mm=6, end=dict(center=[20, 20], scale=1),
                     profiles=[dict(axis="y", view="front", center=20, spans=[[30, 40]], scale=1)])]
        with patch.object(sn, "read_sheet", return_value=(({}, model), definition, {})):
            norm = sn.prepare_dxf("example.dxf")
        self.assertEqual(holes.check_holes(norm.entities, spec)[0]["findings"], [])

    def test_auto_partial_not_silent(self):
        circle = entity("CIRCLE", {10: 10, 20: 10, 40: 3, 370: 50})
        spec = dict(id="P", origin=[0, 0], region=[0, 0, 20, 20], scale=1, circles=[[10, 10, 6]])
        row = patterns.review_pattern([circle], spec, profile="auto")
        self.assertEqual(row["matched"], 1)
        self.assertEqual(row["profile_status"], "PARTIAL_AUTO_PROFILE")
        self.assertTrue(row["findings"])

    def test_layout_selection(self):
        note = entity("TEXT", {67: 1, 410: "Sheet2", 10: 20, 20: 20, 1: "Other", 40: 3})
        items = [viewport(), note, entity("CIRCLE", {10: 0, 20: 0, 40: 3})]
        with self.assertRaisesRegex(ValueError, "AMBIGUOUS_LAYOUT"):
            sn.normalize_parsed({}, items)
        n = sn.normalize_parsed({}, items, layout_name="sheet1")
        self.assertEqual([e["kind"] for e in n.entities], ["CIRCLE"])
        with self.assertRaisesRegex(ValueError, "UNKNOWN_LAYOUT"):
            sn.normalize_parsed({}, items, layout_name="missing")

    def test_cycle_guard_blocks_consumers(self):
        n = sn.normalize_parsed({}, [insert()], {"B": [insert()]})
        with self.assertRaisesRegex(sn.NormalizationError, "CYCLIC_INSERT"):
            n.checked()

    def test_viewport_wrap_and_outside(self):
        arc = entity("ARC", {10: -48, 20: 0, 40: 5, 50: 210, 51: 150})
        outside = entity("CIRCLE", {10: 53, 20: 53, 40: 4})
        pieces = sn.normalize_parsed({}, [viewport(), arc, outside]).entities
        self.assertEqual(len(pieces), 1)
        a, b = values(pieces[0], 50, 51)
        self.assertGreater(a, 210)
        self.assertLess(b, 150)

    def test_polyline_clips_each_segment(self):
        poly = entity("LWPOLYLINE", {90: 3, 10: -70, 20: 0})
        poly["tags"].extend([(10, "0"), (20, "0"), (10, "70"), (20, "0")])
        pieces = sn.normalize_parsed({}, [viewport(), poly]).entities
        self.assertEqual([values(e, 10, 11) for e in pieces], [(0, 50), (50, 100)])

    def test_layout_isolation_for_paper_notes(self):
        notes = [entity("TEXT", {67: 1, 410: name, 10: 20, 20: 20, 1: name, 40: 3})
                 for name in ("A", "B")]
        n = sn.normalize_parsed({}, notes, layout_name="B")
        self.assertEqual([sn.get_tag(e["tags"], 1) for e in n.entities], ["B"])

    def test_partial_propagates_to_holes_and_leaders(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = build_release_package(Path(tmp))
            a, p = pkg["manifest"]["sheets"][:2]
            profile = dp.bind_profile("auto", {}, [])
            r = leaders.review_leaders([], a["leaders"], profile=profile)
            h = holes.check_holes([], p["through_holes"], profile=profile)
            for item in [r, *h]:
                self.assertEqual(item["profile_status"], "PARTIAL_AUTO_PROFILE")
                self.assertTrue(item["unaudited_roles"])
                self.assertTrue(any("PARTIAL_AUTO_PROFILE" in f for f in item["findings"]))

    def test_hole_cli_and_gate_agree_on_rotated_nonzero_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = build_release_package(root)
            p = pkg["manifest"]["sheets"][1]
            x = pkg["drawings"] / (p["stem"] + ".dxf")
            spec = root / "holes.json"
            spec.write_text(json.dumps(p["through_holes"]), encoding="utf-8")
            src = x.read_text(encoding="utf-8")
            start = src.index("0\nCIRCLE\n", src.index("ENTITIES"))
            end = src.index("0\nLINE\n", start)
            insert_text = f"0\nINSERT\n5\nFFFF\n8\n{OUTLINE}\n2\nBORE\n10\n250\n20\n74\n50\n180\n"
            block = ("0\nBLOCK\n2\nBORE\n10\n7\n20\n4\n0\nCIRCLE\n5\nFFFE\n8\n0\n"
                     "10\n7\n20\n4\n40\n5.5\n0\nENDBLK\n")
            src = (src[:start]+insert_text+src[end:]).replace("BLOCKS\n", "BLOCKS\n"+block)
            x.write_text(src, encoding="utf-8")
            cmd = [sys.executable, "-B", str(Path(holes.__file__)), str(x), str(spec)]
            cli = subprocess.run(cmd, capture_output=True)
            self.assertEqual(cli.returncode, 0, cli.stdout+cli.stderr)
            checked = gate.check_sheet(x, x.with_suffix(".pdf"), p)
            self.assertEqual(checked["through_holes"], json.loads(cli.stdout))
            self.assertTrue(all(row["status"] == "PASS" for row in checked["through_holes"]))
            x.write_text(src.replace(insert_text, insert_text+"70\n17\n71\n16\n"), encoding="utf-8")
            cli = subprocess.run(cmd, capture_output=True)
            self.assertEqual(cli.returncode, 2, cli.stderr)
            self.assertEqual(json.loads(cli.stdout)["status"], "UNVERIFIED")
            self.assertIn("ARRAY_LIMIT", json.loads(cli.stdout)["reason"])

    def test_unresolved_block(self):
        with self.assertRaisesRegex(sn.NormalizationError, "UNRESOLVED_INSERT"):
            sn.normalize_parsed({}, [insert()], {})

    def test_pdfshx_write_failure(self):
        g = engine.GBDrawing.__new__(engine.GBDrawing)
        g.doc = object()
        g._closed = g._pdfshx_restored = False
        with patch.object(g, "_read_pdfshx", return_value=0), patch.object(g, "_write_pdfshx", side_effect=[False, True]):
            with self.assertRaisesRegex(RuntimeError, "PDFSHX"):
                g._begin_pdfshx()
            self.assertEqual(g.restore_pdfshx(), 0)

    def test_viewport_circle_clipped_to_arc(self):
        circ = entity("CIRCLE", {10: 48, 20: 0, 40: 5})
        n = sn.normalize_parsed({}, [viewport(), circ])
        self.assertEqual([e["kind"] for e in n.entities], ["ARC"])
        x, y, r, lo, hi = values(n.entities[0], 10, 20, 40, 50, 51)
        self.assertTrue(lo < 180 < hi)
        for angle in (lo, hi):
            self.assertAlmostEqual(x + r*math.cos(math.radians(angle)), 100, places=5)

    def test_unsupported_viewport(self):
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_VIEWPORT"):
            sn.normalize_parsed({}, [viewport(**{"340": "F3"})])

    def test_zero_page_pdf_is_reported_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = build_release_package(Path(tmp))
            part = pkg["manifest"]["sheets"][1]
            dxf = pkg["drawings"] / (part["stem"] + ".dxf")
            with audit.open_pdf(dxf.with_suffix(".pdf")) as empty:
                empty.delete_page(0)
                self.assertEqual(len(empty), 0)
                for paper in ("auto", part["paper"]):
                    with self.subTest(paper=paper):
                        result = audit.audit_pair(dxf, dxf.with_suffix(".pdf"),
                                                  expected_paper=paper, pdf_document=empty)
                        self.assertIn("PDF has 0 pages; expected a single-page sheet!", result["issues"])
                        self.assertGreater(result["issues_count"], 0)
                        self.assertEqual(result["pdf_mode"], "no_page")
                        self.assertEqual(result["unclassified_strokes"], 0)

    def test_pdf_mixed(self):
        with fitz.open() as doc:
            page = doc.new_page()
            page.draw_line((50, 50), (130, 50), width=.5*72/25.4)
            for layer, y in ((OUTLINE, 100), ("NOTES", 150)):
                page.draw_line((50, y), (130, y), width=.5*72/25.4, oc=doc.add_ocg(layer))
            profile = dp.resolve_profile()
            paths, mode, bands, unknown = dp.pdf_vectors(page, profile)
            self.assertEqual(unknown, 1)
            lines = [p for p in paths if dp.pdf_path_matches_role(p, profile, "contour", stroke_bands=bands)]
            self.assertEqual(mode, "mixed_ocg")
            self.assertEqual(len(lines), 2)

    def test_unknown_pdfshx_is_not_overwritten(self):
        g = engine.GBDrawing.__new__(engine.GBDrawing)
        g.doc = object()
        with patch.object(g, "_read_pdfshx", return_value=None), patch.object(g, "_write_pdfshx") as put:
            with self.assertRaisesRegex(RuntimeError, "PDFSHX"):
                g._begin_pdfshx()
            put.assert_not_called()

    def test_restore_failure_does_not_claim_success(self):
        g = engine.GBDrawing.__new__(engine.GBDrawing)
        g._closed = g._pdfshx_restored = False
        g.doc, g._pdfshx_orig = object(), 1
        with patch.object(g, "_write_pdfshx", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "PDFSHX"):
                g.restore_pdfshx()
            self.assertFalse(g._pdfshx_restored)


if __name__ == "__main__":
    unittest.main()
