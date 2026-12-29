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


    def _title_sample(self, code, stem="unrelated", second=None):
        from _synthetic_fixtures import SheetBuilder, OUTLINE, TEXT
        s = SheetBuilder("A4", code, title="AX-P23")
        if second is not None:
            s.add_mtext(second,(s.w-s.c-8,s.c+4),height=2.5,layer=TEXT,attach=5,
                        pdf_center=True,force_pdf=True)
        s.add_rect(50,90,90,125,OUTLINE)
        return s.save(self.path/stem)["dxf"]

    def test_title_field_only(self):
        for i,code in enumerate(("GB-P01","AB-C-01","K42-01","VX9-001")):
            f = self._title_sample(code,"renamed"+str(i))
            for enabled in (False,True):
                row = rs.sheet_scan.recognize(f,need_pdf=enabled,profile="gb_skill")[0]
                self.assertEqual(row["drawing_no"],code)
            self.assertFalse(rs.audit.audit_pair(f,f.with_suffix(".pdf"))["issues"])

    def test_missing_or_wrong_title(self):
        for i,code in enumerate(("","K42","A--01","K42_01","GB-P 01","01","AB-CD")):
            f = self._title_sample(code,"GB-P0"+str(i))
            for enabled in (False,True):
                with self.assertRaises(ValueError):
                    rs.sheet_scan.recognize(f,need_pdf=enabled,profile="gb_skill")
            q,_ = rs.review(f,profile="gb_skill")
            self.assertEqual(q["checks"]["strict"]["status"],"REVIEW")
            self.assertEqual(q["checks"]["layout"]["status"],"UNVERIFIED")

    def test_title_ambiguity(self):
        f = self._title_sample("GB-P01",second="GB-P02")
        with self.assertRaises(ValueError):
            rs.sheet_scan.recognize(f,need_pdf=False,profile="gb_skill")
        self.assertTrue(any(x.startswith("TITLE_ID:") for x in
                            rs.audit.audit_pair(f,f.with_suffix(".pdf"))["issues"]))

    def test_title_leading_zero(self):
        f = self._title_sample("VX9-001")
        g = self._title_sample("VX9-01","other")
        shutil.copyfile(g.with_suffix(".pdf"),f.with_suffix(".pdf"))
        q,_ = rs.review(f,profile="gb_skill")
        self.assertEqual(q["checks"]["strict"]["status"],"REVIEW")
        self.assertEqual(q["checks"]["layout"]["status"],"UNVERIFIED")

    def _code_record(self, number, key):
        f = self._title_sample(number)
        entities = rs.sn.prepare_dxf(f).entities
        labels = {}
        for e in entities:
            if e["kind"]=="MTEXT":
                x,y = rs.sheet_scan.xy(e["tags"])
                labels[dict(e["tags"])[5]] = [x-1,y-1,x+1,y+1]
        files = [f,f.with_suffix(".dwg"),f.with_suffix(".pdf")]
        native = dict(sheets=[dict(code=key,readonly_reopen=True,labels=labels,
                                   sha256={p.name:sha(p) for p in files})])
        return rs.sheet_scan.native_boxes(f,number,entities,native)

    def test_receipt_numeric_suffix(self):
        with self.assertRaises(ValueError):
            self._code_record("K42-01","01")

    def test_receipt_unrelated_prefix(self):
        with patch("_common.DRAWING_PREFIX","GB"),self.assertRaises(ValueError):
            self._code_record("AC-P01","P01")

    def test_legacy_exercise_key(self):
        with patch("_common.DRAWING_PREFIX","GB"):
            self.assertTrue(self._code_record("GB-P01","P01"))

    def test_receipt_partial_number(self):
        with self.assertRaises(ValueError):
            self._code_record("X-AB-P01","AB-P01")

    def test_redirected_json(self):
        from _common import print_json
        data = {"status":"PASS_DIRECT","text":"直径 ∅ ⌀ 𠀀","literal":r"\u2205"}
        for encoding in ("gbk","ascii","utf-8"):
            buf = io.BytesIO()
            with io.TextIOWrapper(buf,encoding=encoding,errors="strict",write_through=True) as stream:
                print_json(data,stream=stream)
                text = buf.getvalue().decode(encoding)
                self.assertEqual(json.loads(text),data)
                if encoding=="utf-8":
                    self.assertIn("∅",text)

    def test_unicode_disk_and_console(self):
        path = self.path/"∅.dxf"
        shutil.copyfile(self.dxf,path)
        shutil.copyfile(self.pdf,path.with_suffix(".pdf"))
        buf = io.BytesIO()
        with io.TextIOWrapper(buf,encoding="gbk",write_through=True) as stream, \
                redirect_stdout(stream),patch.object(sys,"argv",["review",str(path),"--profile","gb_skill"]):
            rc = rs.main()
            value = json.loads(buf.getvalue().decode("gbk"))
        self.assertEqual(self.cli(rs,path,"--profile","gb_skill","--out",self.out),rc)
        self.assertEqual(value,json.loads(self.out.read_text(encoding="utf8")))
        self.assertIn("∅",self.out.read_text(encoding="utf8"))

    def test_complete_requires_binding(self):
        for bad in ({"origin":[0,0]}, {"origin":[0,0],"bind_view":"left"},
                    {"origin":[0,0],"bind_view":"top","diameter":8}):
            with self.assertRaises(ValueError):
                rs.validate_checks({"plate_complete":bad})

    def test_complete_needs_evidence(self):
        self.save({"plate_complete":{"origin":[10,20],"bind_view":"front"}})
        report,_ = rs.review(self.dxf,checks=self.cfg)
        self.assertEqual(report["checks"]["plate_complete"]["status"], "UNVERIFIED")
        self.assertNotEqual(report["status"], "CLEAR_SCOPED")

    def test_plate_needs_evidence(self):
        self.save({"plate_linear":{"origin":[10,20]}})
        r,_ = rs.review(self.dxf,checks=self.cfg)
        self.assertEqual(r["checks"]["plate_linear"]["status"], "UNVERIFIED")
        self.assertNotEqual(r["status"],"CLEAR_SCOPED")
        for bad in ({},{"origin":[0,0],"extra":1},{"origin":[0,0],"scale_denom":False}):
            with self.assertRaises(ValueError):
                rs.validate_checks({"plate_linear":bad})

    def test_plate_adapter(self):
        self.save({"plate_linear":{"origin":[10,20]}})
        step = self.path/"plate.step"
        step.write_bytes(b"test")
        for status,want in (("UNKNOWN","UNVERIFIED"),("REVIEW","REVIEW")):
            row = dict(status=status,geometry=[],missing=["Y.high"],network=dict(status="REVIEW"),
                       observations=[dict(handle="1",issues=["UNSUPPORTED_DIMENSION"])])
            with patch("plate_intent.audit_plate",return_value=row),patch.dict(sys.modules,{"brep_summary":None}):
                r,page = rs.review(self.dxf,step=step,checks=self.cfg,html=True)
            self.assertEqual(r["checks"]["plate_linear"]["status"],want)
            if want=="REVIEW":
                self.assertEqual(r["status"],"REVIEW")
                self.assertIn("Y.high",page)

    def test_single_parse_per_scope(self):
        import drawing_io as dio
        get = fitz.Page.get_drawings
        with patch.object(dio, "iter_pairs", wraps=dio.iter_pairs) as parse, \
                patch.object(fitz.Page, "get_drawings", autospec=True, side_effect=get) as paths:
            one, _ = rs.review(self.dxf)
            self.assertEqual((parse.call_count, paths.call_count), (1, 1))
            two, _ = rs.review(self.dxf)
            self.assertEqual((parse.call_count, paths.call_count), (2, 2))
            self.assertEqual(one, two)

    def test_snapshot_digest_guard(self):
        import os
        s = rs.SheetSnapshot.capture(dict(dxf=self.dxf, pdf=self.pdf), "auto", None)
        st = self.dxf.stat()
        original = self.dxf.read_bytes()
        self.dxf.write_bytes(original[:-1]+bytes([original[-1] ^ 1]))
        os.utime(self.dxf, ns=(st.st_atime_ns, st.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "changed"):
            s.verify()
        with self.assertRaisesRegex(ValueError, "wrong snapshot"):
            s.digest("dxf", self.part)

    def test_snapshot_missing_pdf_arrives(self):
        self.pdf.unlink()
        s = rs.SheetSnapshot.capture(dict(dxf=self.dxf, pdf=self.pdf), "auto", None)
        s.verify()
        self.pdf.write_bytes(b"late")
        with self.assertRaisesRegex(ValueError, "changed"):
            s.verify()

    def test_snapshot_partial_evidence(self):
        self.pdf.write_bytes(b"broken")
        report, _ = rs.review(self.dxf)
        self.assertIn(dict(check="print", status="UNVERIFIED"), report["coverage_gaps"])
        self.assertNotEqual(report["status"], "CLEAR_SCOPED")
        self.assertEqual(report["checks"]["projection"]["status"], "NOT_TESTED")

    def test_recorded_macros(self):
        from drafting_canvas import DrawingCanvas, RecordingCanvas
        canvas = RecordingCanvas()
        self.assertIsInstance(canvas, DrawingCanvas)
        self.assertFalse(canvas.capabilities.native_dimensions)
        canvas.rect(1, 2, 5, 6)
        canvas.hidden_line((1, 2), (2, 3))
        self.assertEqual(canvas.operations[0][1:3], (((1, 2), (5, 2), (5, 6), (1, 6)), True))
        self.assertEqual(canvas.operations[1][3], "03_细虚线_不可见")
        canvas.slot((10, 10), 3, 2)
        self.assertEqual(sum(op[0] == "arc" for op in canvas.operations), 2)

        def tf(x, y):
            return x+10, y+10
        a, b = (10, 10), (30, 10)
        canvas = RecordingCanvas("A3")
        canvas.hidden_line(a, b)
        canvas.rect(1, 2, 5, 6)
        canvas.make_wavy_pts(a, b)
        canvas.wavy_break(a, b)
        canvas.slot(a, 3, 2)
        canvas.detail_circle(a, 3, "B", b)
        canvas.draw_ext_thread_stud(tf, 5, 4, 3, 0, 2, 20)
        canvas.draw_int_thread_hole(tf, 5, 4, 12, 17)
        canvas.draw_thread_plan(a, 5, 4)
        canvas.draw_counterbore_section(tf, 4, 7, 20, 3, 0)
        canvas.pcd_holes(a, 9, 2, 4)
        canvas.project_revolved_left_view(a, [(8,0,20,"outer"), (3,0,20,"bore")])
        canvas.draw_keyway_section(a, 8, 4, 2)
        canvas.draw_bearing_simplified(10, 10, 6, 3, 8)
        canvas.draw_hex_bolt_head(a, 8, 6)
        canvas.centerline(a, b)
        canvas.circle_centerlines(a, 5)
        canvas.draw_view_title("B", a)
        canvas.draw_tech_notes(["示例"], a)
        canvas.draw_frame_and_titleblock("试件", "A-P01", "示例", "1:1")
        canvas.draw_first_angle_symbol(15, 20)
        canvas.hatch_polygon([(0,0),(6,0),(6,6),(0,6)], inner_loops=[((3,3),1)])
        self.assertEqual(canvas.operations[-1][-1], (((3, 3), 1),))
        self.assertEqual({row[0] for row in canvas.operations},
                         {"line", "circle", "arc", "poly", "hatch_polygon", "mtext"})

    def test_paper_contract(self):
        from drafting_canvas import RecordingCanvas
        from gb_spec import PAPER_DIMS
        from gb_cad_engine import GBDrawing
        self.assertTrue(GBDrawing.capabilities.native_dwg)
        for paper, (width, height, _, _) in PAPER_DIMS.items():
            canvas = RecordingCanvas(paper)
            self.assertEqual((canvas.spec["w"], canvas.spec["h"]), (width, height))
            canvas.draw_frame_and_titleblock("试件", "A-P01", "示例", "1:1", "合成")
            self.assertIn("A-P01", [op[1] for op in canvas.operations if op[0] == "mtext"])

    def _receipt_sample(self):
        self.dxf.with_suffix(".dwg").write_bytes(b"synthetic")
        text, dims, labels = {}, [], {}
        for e in rs.sn.prepare_dxf(self.dxf).entities:
            tags = dict(e["tags"])
            if e["kind"] == "MTEXT":
                x, y = rs.sheet_scan.xy(e["tags"])
                text[tags[5]] = tags[1]
                labels[tags[5]] = [x-1, y-1, x+1, y+1]
            if e["kind"] == "DIMENSION":
                dims.append([tags[5]])
        return text, dict(dims=dims, labels=labels)

    def test_collect_receipt(self):
        import drawing_io
        import native_receipt as nr
        text, data = self._receipt_sample()

        def read(dwg, observed):
            self.assertEqual(dwg, self.dxf.with_suffix(".dwg"))
            observed.update(text)
            return data

        with patch.object(nr, "_read", side_effect=read) as reader, \
                patch.object(drawing_io, "iter_pairs", wraps=drawing_io.iter_pairs) as parse:
            self.assertEqual(self.cli(nr, self.dxf, "--out", self.out), 0)
            self.assertEqual((reader.call_count, parse.call_count), (1, 1))
        row, = json.loads(self.out.read_text(encoding="utf8"))["sheets"]
        self.assertEqual(set(row), {"code", "labels", "readonly_reopen", "sha256"})
        self.assertEqual(row["code"], "GB-P01")
        self.assertEqual(row["labels"], data["labels"])
        result, _ = rs.review(self.dxf, native_receipt=self.out)
        self.assertEqual(result["text_bounds"], "NATIVE_MTEXT")
        self.assertEqual(result["checks"]["layout"]["result"]["native_labels"], len(text))

    def test_collect_wrong_document(self):
        import native_receipt as nr
        for fault in ("title", "dims", "bounds", "missing", "changed"):
            with self.subTest(fault=fault):
                text, data = self._receipt_sample()

                def read(dwg, observed):
                    observed.update(text)
                    if fault == "title":
                        for key in observed:
                            if observed[key] == "GB-P01":
                                observed[key] = "GB-P02"
                    if fault == "dims":
                        data["dims"].append(["foreign"])
                    if fault == "bounds":
                        data["labels"][next(iter(text))] = [0, 0, 1, 1]
                    if fault == "missing":
                        data["labels"].pop(next(iter(text)))
                    if fault == "changed":
                        dwg.write_bytes(b"altered")
                    return data

                with patch.object(nr, "_read", side_effect=read) as reader:
                    self.assertEqual(self.cli(nr, self.dxf, "--out", self.out), 2)
                    reader.assert_called_once()
                self.assertFalse(self.out.exists())

    def test_collect_preflight_and_no_clobber(self):
        import native_receipt as nr
        with patch.object(nr, "_read") as reader:
            self.assertEqual(self.cli(nr, self.dxf, "--out", self.out), 2)
            self._receipt_sample()
            self.out.write_bytes(b"keep")
            self.assertEqual(self.cli(nr, self.dxf, "--out", self.out), 2)
            reader.assert_not_called()
        with self.assertRaises(FileExistsError):
            nr._publish(self.out, "late")
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_collect_label_content(self):
        import native_receipt as nr
        text, data = self._receipt_sample()
        key = next(k for k, v in text.items() if v != "GB-P01")
        text[key] += " extra"

        def read(dwg, observed):
            observed.update(text)
            return data

        with patch.object(nr, "_read", side_effect=read):
            self.assertEqual(self.cli(nr, self.dxf, "--out", self.out), 2)
        self.assertFalse(self.out.exists())

    def test_scan_explicit_null(self):
        self.save(None)
        with self.assertRaises(ValueError):
            rs.sheet_scan.load_native_receipt(self.cfg)

    def test_scan_duplicate_receipt(self):
        for raw in ('{"sheets":[],"sheets":[]}',
                    '{"sheets":[{"readonly_reopen":false,"readonly_reopen":true}]}'):
            self.cfg.write_text(raw, encoding="utf8")
            with self.assertRaises(ValueError):
                rs.sheet_scan.load_native_receipt(self.cfg)

    def test_collect_session_failure(self):
        import native_receipt as nr
        self._receipt_sample()
        with patch.object(nr, "_read", side_effect=RuntimeError("cleanup failed")), \
                patch.object(sys, "argv", ["tool", str(self.dxf), "--out", str(self.out)]), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(nr.main(), 2)
            self.assertEqual(json.loads(output.getvalue())["status"], "UNVERIFIED")
        self.assertFalse(self.out.exists())

    def test_native_receipt(self):
        ss = rs.sheet_scan
        baseline = ss.inspect_sheet(self.dxf)
        boxes = {}
        for e in rs.sn.prepare_dxf(self.dxf).entities:
            if e["kind"] == "MTEXT":
                x, y = ss.xy(e["tags"])
                boxes[ss.get(e["tags"], 5)] = [x-1, y-1, x+1, y+1]
        dwg = self.dxf.with_suffix(".dwg")
        dwg.write_bytes(b"fixture")
        row = dict(code=baseline["drawing_no"], labels=boxes, readonly_reopen=True,
                   sha256={f.name: sha(f) for f in (self.dxf, self.pdf, dwg)})
        evidence = dict(sheets=[row])
        self.save(evidence)
        self.assertEqual(rs.review(self.dxf)[0]["text_bounds"], "ESTIMATED")
        self.cli(rs, self.dxf, "--profile", "gb_skill", "--native-receipt", self.cfg, "--out", self.out)
        data = json.loads(self.out.read_text(encoding="utf8"))
        self.assertEqual(data["text_bounds"], "NATIVE_MTEXT")
        self.assertEqual(data["checks"]["layout"]["result"], ss.inspect_sheet(self.dxf, native=evidence))
        self.assertEqual(data["fingerprints"]["dwg"], sha(dwg))
        for values in ([0,0,0,1], [-12,-12,-11,-11], [True,0,4,3]):
            wrong = dict(boxes)
            wrong[next(iter(wrong))] = values
            self.save(dict(sheets=[dict(row, labels=wrong)]))
            result, _ = rs.review(self.dxf, native_receipt=self.cfg)
            self.assertEqual(result["text_bounds"], "UNVERIFIED")
        for broken in (None, dict(sheets=[]), dict(sheets=[dict(row, labels={})]),
                       dict(sheets=[dict(row, readonly_reopen=False)]), dict(sheets=[row, row]), evidence):
            self.save(broken)
            if broken is evidence:
                dwg.write_bytes(b"stale")
            result, _ = rs.review(self.dxf, native_receipt=self.cfg)
            self.assertEqual(result["text_bounds"], "UNVERIFIED")
            self.assertEqual(result["checks"]["layout"]["status"], "UNVERIFIED")
            self.assertNotEqual(result["status"], "CLEAR_SCOPED")

    def test_receipt_failure_keeps_estimated_conflicts(self):
        self.save(dict(sheets=[]))
        estimate = dict(findings=[dict(rule="TEXT_LINE", a="A", b="B", xy_mm=[17., 24.])])
        with patch.object(rs.sheet_scan, "inspect_sheet", side_effect=[ValueError("stale"), estimate]):
            data, _ = rs.review(self.dxf, native_receipt=self.cfg)
        self.assertEqual(data["checks"]["layout"]["status"], "UNVERIFIED")
        self.assertEqual(data["status"], "REVIEW")
        self.assertEqual(data["text_bounds"], "UNVERIFIED")
        hit = next(q for q in data["findings"] if q.get("bounds") == "ESTIMATED")
        self.assertEqual((hit["handles"], hit["xy_mm"]), (["A", "B"], [17., 24.]))
        self.assertEqual(data["estimated_layout"], estimate)
        with patch.object(rs.sheet_scan, "inspect_sheet", side_effect=ValueError("bad")):
            data, _ = rs.review(self.dxf, native_receipt=self.cfg)
        self.assertIn("ESTIMATE_UNAVAILABLE", {q["rule"] for q in data["findings"]})
        self.assertNotEqual(data["status"], "CLEAR_SCOPED")

    def test_invalid_circle_before_any_mutation(self):
        from drafting_canvas import RecordingCanvas
        from gb_cad_engine import GBDrawing
        from unittest.mock import Mock
        ring = [(0,0), (10,0), (10,10), (0,10)]
        record = RecordingCanvas()
        native = object.__new__(GBDrawing)
        native.poly = Mock(side_effect=AssertionError("early mutation"))
        native._set_layer = native.poly
        for draw in (record, native):
            with self.assertRaises(ValueError):
                draw.hatch_polygon(ring, inner_loops=[((1, float("nan")), 1)])
            for inner in ([[[1,1],1]], [[(1,1),(2,2),(1,float("nan"))]]):
                with self.assertRaises(ValueError):
                    draw.hatch_polygon(ring, inner_loops=inner)
            with self.assertRaises(ValueError):
                draw.circle((1, float("nan")), 1)
            with self.assertRaises(ValueError):
                draw.arc((1,), 1, 0, 90)
            for radius in (True, False, "2", 0, -1., float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    draw.hatch_polygon(ring, inner_loops=iter([((3,3), 1), ((7,7), radius)]))
                with self.assertRaises(ValueError):
                    draw.circle((0,0), radius)
                with self.assertRaises(ValueError):
                    draw.arc((0,0), radius, 10, 60)
        self.assertFalse(record.operations)
        record.hatch_polygon(ring, inner_loops=iter([((3,3), 1), [(6,6),(8,6),(7,8)]]))
        self.assertEqual(len(record.operations[-1][-1]), 2)

    def test_document_closed_after_renderer_failure(self):
        from contextlib import contextmanager
        from drawing_io import open_pdf
        seen = []
        @contextmanager
        def observe(*args, **kwargs):
            with open_pdf(*args, **kwargs) as doc:
                seen.append(doc)
                yield doc
        with patch.object(rs, "open_pdf", observe), patch("review_html.render", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                rs.review(self.dxf, html=True)
        self.assertEqual([doc.is_closed for doc in seen], [True])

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
