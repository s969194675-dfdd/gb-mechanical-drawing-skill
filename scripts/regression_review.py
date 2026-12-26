"""Offline scope, CLI, report and profile safety tests."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import fitz

from _common import sha
from _synthetic_fixtures import build_release_package
import cad_corpus
import drawing_profile as dp
import profile_setup as setup
import review_sheet as rs


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.pkg = build_release_package(cls.root)
        cls.part = next(cls.pkg["drawings"].glob("*P01*.dxf"))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.dxf = self.path / "sample.dxf"
        self.pdf = self.dxf.with_suffix(".pdf")
        shutil.copyfile(self.part, self.dxf)
        shutil.copyfile(self.part.with_suffix(".pdf"), self.pdf)
        self.cfg = self.path / "cfg.json"
        self.out = self.path / "out.json"

    def cli(self, tool, *args):
        with patch.object(sys, "argv", ["tool", *map(str, args)]), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return tool.main()

    def save(self, obj):
        self.cfg.write_text(setup.encode(obj), encoding="utf-8")

    def test_reuse(self):
        with patch.object(rs.sn, "prepare_dxf", wraps=rs.sn.prepare_dxf) as parse, \
                patch.object(fitz, "open", wraps=fitz.open) as opened:
            data, _ = rs.review(self.dxf, html=True)
            self.assertEqual((parse.call_count, opened.call_count), (1, 1))
        self.assertEqual(data["status"], "PARTIAL")
        self.assertEqual(data["checks"]["projection"]["status"], "NOT_TESTED")
        self.assertEqual(data["checks"]["layout"]["status"], "PARTIAL")
        self.assertTrue(data["unaudited_roles"])

    def test_declared_features(self):
        seen = set()
        for row in self.pkg["manifest"]["sheets"]:
            path = next(self.pkg["drawings"].glob("*" + row["drawing_no"] + "*.dxf"))
            cfg = {k: row[k] for k in ("patterns", "through_holes", "leaders") if k in row}
            self.save(cfg)
            data, _ = rs.review(path, checks=self.cfg, profile="gb_skill")
            for k in cfg:
                self.assertEqual(data["checks"][k]["status"], "CLEAR_SCOPED", data["checks"][k])
                seen.add(k)
        self.assertEqual(seen, {"through_holes", "patterns", "leaders"})

    def test_missing_pdf(self):
        self.pdf.unlink()
        data, html = rs.review(self.dxf, html=True)
        self.assertEqual(data["status"], "PARTIAL")
        self.assertEqual(data["checks"]["strict"]["status"], "UNVERIFIED")
        self.assertNotIn("data:image/png", html)

    def test_empty_and_blank_pdf(self):
        self.pdf.write_bytes(b"")
        self.assertEqual(rs.review(self.dxf)[0]["status"], "PARTIAL")
        with fitz.open() as doc:
            doc.new_page(width=595, height=842)
            doc.save(self.pdf)
        self.assertEqual(rs.review(self.dxf)[0]["checks"]["print"]["status"], "REVIEW")

    def test_missing_step(self):
        self.save({"views": [{"view": "top", "offset": [10, 20], "scale": 1}]})
        data, _ = rs.review(self.dxf, checks=self.cfg)
        self.assertEqual(data["checks"]["projection"]["status"], "UNVERIFIED")

    def test_missing_origins(self):
        with self.assertRaises(ValueError):
            rs.review(self.dxf, step=self.path / "missing.step")
        with patch.dict(sys.modules, {"brep_summary": None}):
            data, _ = rs.review(self.dxf, step=self.dxf)
        self.assertEqual(data["checks"]["model"]["status"], "UNVERIFIED")
        self.assertEqual(data["checks"]["projection"]["status"], "UNVERIFIED")

    def test_bad_requests(self):
        for cfg in ({}, {"sections": []}, {"views": []}, {"diameters": [], "scale": True},
                    {"views": [{"view": "top", "offset": [False, 2], "scale": 1}]},
                    {"views": [{"view": "top", "offset": [0, 2], "scale": -1}]}):
            with self.assertRaises(ValueError):
                rs.validate_checks(cfg)

    def test_nonexistent_diameter(self):
        self.save({"diameters": [[12, 25, 99]]})
        data, html = rs.review(self.dxf, checks=self.cfg, html=True)
        self.assertEqual(data["status"], "REVIEW")
        self.assertEqual(data["checks"]["diameters"]["status"], "REVIEW")
        self.assertIn("data-box=", html)

    def test_isolated_failure_and_escape(self):
        with patch.object(rs.sheet_scan, "inspect_sheet", side_effect=ValueError("</pre><script>bad()")):
            data, html = rs.review(self.dxf, html=True)
        self.assertEqual(data["checks"]["layout"]["status"], "UNVERIFIED")
        self.assertIn("result", data["checks"]["strict"])
        self.assertNotIn("<script>bad()", html)
        self.assertIn("&lt;script&gt;", html)

    def test_no_overwrite(self):
        self.out.write_bytes(b"previous")
        self.assertEqual(self.cli(rs, self.dxf, "--out", self.out), 2)
        self.assertEqual(self.out.read_bytes(), b"previous")
        self.assertEqual(self.cli(rs, "--init-profile", self.dxf, "--out", self.pdf), 2)

    def test_profile_round_trip(self):
        self.assertEqual(self.cli(rs, "--init-profile", self.dxf, "--out", self.cfg), 0)
        with self.assertRaisesRegex(ValueError, "DRAFT"):
            dp.load_profile_map(self.cfg)
        args = [self.cfg, "--sample", self.dxf]
        self.assertEqual(self.cli(setup, "validate", *args), 0)
        self.assertEqual(self.cli(setup, "compare", *args), 0)
        self.assertEqual(self.cli(setup, "export", *args, "--out", self.out), 2)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.cli(setup, "export", *args, "--out", self.out, "--confirm-reviewed"), 0)
        self.assertEqual(rs.review(self.dxf, mapping=self.out)[0]["profile_status"], "EXPLICIT")

    def test_ambiguous_map(self):
        data = setup.draft(self.dxf)
        layers = data["map"]["layers"]
        layers["thin"] = layers["contour"]
        self.save(data)
        self.assertIn("AMBIGUOUS_LAYERS", setup.compare(self.dxf, self.cfg)[1]["blockers"])

    def test_drift(self):
        data = setup.draft(self.dxf)
        data["map"]["layers"]["contour"] = ["old"]
        self.save(data)
        self.assertIn("NO_CONTOUR", setup.compare(self.dxf, self.cfg)[1]["blockers"])

    def test_mixed(self):
        data = setup.draft(self.dxf)
        data["evidence"]["inference"]["by_entity_mode"] = True
        self.save(data)
        self.assertIn("BY_ENTITY_USE_AUTO", setup.compare(self.dxf, self.cfg)[1]["blockers"])


    def test_preserve_projection(self):
        from unittest.mock import Mock
        views = [dict(view=k, offset=[10, 10], scale=1) for k in ("front", "top")]
        self.save(dict(views=views))
        edges = Mock()
        edges.inspect_projection.side_effect = [
            dict(status="REVIEW", result=dict(ok=False, window_mm=[0, 0, 5, 5])),
            ValueError("off paper")]
        with patch.dict(sys.modules, {"visible_edges": edges, "brep_summary": None}):
            data, _ = rs.review(self.dxf, step=self.dxf, checks=self.cfg)
        projection = data["checks"]["projection"]
        self.assertEqual(data["status"], "REVIEW")
        self.assertEqual(projection["status"], "REVIEW")
        self.assertEqual([v["status"] for v in projection["result"]], ["REVIEW", "UNVERIFIED"])

    def test_partial_is_not_geometry_error(self):
        from dataclasses import replace
        from unittest.mock import Mock
        _, prof = setup.sample(self.dxf)
        prof = replace(prof, is_partial=True, confidence=0.3)
        self.save(dict(views=[dict(view="top", offset=[10, 10], scale=1)]))
        edges = Mock()
        edges.inspect_projection.return_value = dict(status="REVIEW", result=dict(ok=True))
        with patch.dict(sys.modules, {"visible_edges": edges, "brep_summary": None}):
            data, _ = rs.review(self.dxf, profile=prof, step=self.dxf, checks=self.cfg)
        self.assertEqual(data["status"], "PARTIAL")
        self.assertEqual(data["checks"]["projection"]["status"], "PARTIAL")
        self.assertFalse(any(v["severity"] == "error" for v in data["findings"]))

    def test_invalid_config_before_pdf(self):
        self.pdf.unlink()
        for cfg in (dict(diameters=[[0, 0, False]]), dict(patterns=[{}]),
                    dict(through_holes=[{}]), dict(leaders={"a": "bad"})):
            self.save(cfg)
            self.assertEqual(self.cli(rs, self.dxf, "--checks", self.cfg), 2)
        self.cfg.write_text('{"diameters":[],"diameters":[[1,1,1]]}', encoding="utf-8")
        self.assertEqual(self.cli(rs, self.dxf, "--checks", self.cfg), 2)

    def test_draft_binding(self):
        data = setup.draft(self.dxf)
        self.save(data)
        self.dxf.write_bytes(self.dxf.read_bytes() + b"\n")
        self.assertEqual(self.cli(setup, "compare", self.cfg, "--sample", self.dxf), 0)
        self.assertEqual(self.cli(setup, "export", self.cfg, "--sample", self.dxf,
                                  "--confirm-reviewed", "--out", self.out), 2)
        self.assertFalse(self.out.exists())
        data["evidence"]["inference"]["partial_profile"] = True
        self.save(data)
        self.assertIn("PARTIAL_AUTO_PROFILE", setup.compare(self.dxf, self.cfg)[1]["blockers"])

    def test_scan_cycle_guard(self):
        from dataclasses import replace
        norm = replace(rs.sn.prepare_dxf(self.dxf), cycles=1)
        for fn, args in ((rs.audit.audit_pair, [self.dxf, self.pdf]),
                         (rs.sheet_scan.inspect_sheet, [self.dxf])):
            with self.assertRaisesRegex(ValueError, "CYCLIC_INSERT"):
                fn(*args, normalized=norm)

    def test_html_bbox(self):
        import review_html
        with fitz.open(self.pdf) as pdf:
            page = pdf[0]
            self.assertIn("data-box", review_html.locate({"bbox_mm": [1, 2, 4, 5]}, page))
            self.assertFalse(review_html.locate({"bbox_mm": [1, 2, float("nan"), 5]}, page))
            page.set_rotation(90)
            self.assertFalse(review_html.locate({"xy_mm": [10, 12]}, page))

    def test_corpus(self):
        files = {f.suffix[1:]: dict(path=f.name, sha256=sha(f)) for f in (self.dxf, self.pdf)}
        case = dict(id="sample", inputs=files, expect=dict(status="PARTIAL",
                    checks=dict(strict="CLEAR_SCOPED", layout="PARTIAL", print="PARTIAL"),
                    rules=["UNAUDITED_ROLES", "UNCLASSIFIED", "INCOMPLETE"]))
        self.save(dict(schema=1, cases=[case]))
        self.assertTrue(cad_corpus.replay(self.cfg)["matched"])
        case["expect"]["rules"].pop()
        self.save(dict(schema=1, cases=[case]))
        self.assertFalse(cad_corpus.replay(str(self.cfg))["matched"])
        case["expect"]["status"] = "REVIEW"
        self.save(dict(schema=1, cases=[case]))
        self.assertFalse(cad_corpus.replay(self.cfg)["matched"])
        self.pdf.write_bytes(b"other")
        with self.assertRaises(ValueError):
            cad_corpus.replay(self.cfg)


if __name__ == "__main__":
    unittest.main()
