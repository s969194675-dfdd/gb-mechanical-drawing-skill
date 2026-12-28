"""Read-only release regression. Self-contained synthetic DXF/PDF fixtures; no CAD session required."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from _common import read_json as _read_json
from _synthetic_fixtures import build_release_package
import release_gate as gate


class ReleaseRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hasattr(cls, "external_directory") and cls.external_directory is not None:
            cls.pkg = None
            cls.directory = cls.external_directory
            cls.spec = cls.external_spec
        else:
            cls._tmp = tempfile.TemporaryDirectory()
            cls.addClassCleanup(cls._tmp.cleanup)
            cls.pkg = build_release_package(Path(cls._tmp.name).resolve())
            cls.directory = cls.pkg["drawings"]
            cls.spec = cls.pkg["manifest"]
        cls.rows = gate.check_spec(cls.spec)
        cls.byid = {r["drawing_no"]: r for r in cls.rows}

    def files(self, number):
        row = self.byid[number]
        return (self.directory / (row["stem"] + ".dxf"),
                self.directory / (row["stem"] + ".pdf"), row)

    def test_01_release_keeps_all_expected_positive_cases(self):
        result = gate.release(self.directory, self.spec, caxa=True)
        self.assertEqual(result["findings"], [], result["findings"])
        self.assertEqual(result["status"], "PASS_2D_PREFLIGHT")
        self.assertEqual(result["checked_sheets"], len(self.rows))
        self.assertTrue(all(z["pdf_outline"]["status"] == "PASS" for z in result["sheets"]))
        self.assertGreater(sum(r["dimensions"] for r in result["sheets"]), 0)
        if self.pkg is not None:
            dxf, pdf, row = self.files("GB-P01")
            base = gate.audit.audit_pair(dxf, pdf, expected_paper=row["paper"], mode=row["mode"])
            self.assertTrue(any(not d["group42"] and d["linear_from_endpoints"] == 1
                                for d in base["dim_measurements"]))

    def test_02_wrong_pdf_even_with_same_paper(self):
        dxf, _, row = self.files("GB-P01")
        _, pdf, _ = self.files("GB-P02")
        result = gate.check_sheet(dxf, pdf, row)
        self.assertTrue(any(f.startswith("PDF_TITLE_ID:") for f in result["findings"]))

    def test_03_deleted_balloons_does_not_downgrade_assembly(self):
        dxf, pdf, row = self.files("GB-A01")
        table, ents = gate.audit.parse_dxf(dxf)
        entities = [e for e in ents if gate.audit.get_tag(e["tags"], 8) != "13_装配序号"]
        self.assertLess(len(entities), len(ents))
        with patch.object(gate, "read_sheet", return_value=((table, entities), *gate.read_sheet(dxf)[1:])):
            result = gate.check_sheet(dxf, pdf, row)
        self.assertEqual(result["mode"], "assembly")
        self.assertTrue(any("BOM items missing balloons" in f for f in result["findings"]))

    def test_04_mutated_nominals_in_real_p01(self):
        dxf, pdf, row = self.files("GB-P01")
        table, original = gate.audit.parse_dxf(dxf)
        for text, code in [("999.5", "DIMENSION_OVERRIDE_VALUE_MISMATCH"),
                           ("(999.5)", "DIMENSION_OVERRIDE_VALUE_MISMATCH"),
                           ("14.98", "DIMENSION_OVERRIDE_VALUE_MISMATCH"),
                           ("999.5<>", "DIMENSION_OVERRIDE_REVIEW"),
                           (" ", "DIMENSION_TEXT_SUPPRESSED")]:
            with self.subTest(text=text):
                entities = copy.deepcopy(original)
                ent = next(e for e in entities if e["kind"] == "DIMENSION" and
                           gate.audit.get_tag(e["tags"], 5) == "320")
                self.assertAlmostEqual(float(gate.audit.get_tag(ent["tags"], 42)), 15)
                ent["tags"] = [(k, v) for k, v in ent["tags"] if k != 1] + [(1, text)]
                with patch.object(gate, "read_sheet", return_value=((table, entities), *gate.read_sheet(dxf)[1:])):
                    result = gate.check_sheet(dxf, pdf, row)
                self.assertTrue(any(f.startswith(code) for f in result["findings"]), result)

    def test_05_rev_fingerprint_blocks_same_title_mismatch(self):
        if self.pkg is None:
            return
        old_pdf = self.pkg["alt_p02_pdf"]
        dxf, pdf, row = self.files("GB-P02")
        ids = gate.title_candidates(dxf, old_pdf, row["paper"])
        self.assertEqual(ids, (["GB-P02"], ["GB-P02"]))
        old_hash = gate.sha256(old_pdf)
        self.assertNotEqual(old_hash, row["sha256"][".pdf"])
        old_func = gate.sha256
        with patch.object(gate, "sha256",
                          side_effect=lambda p: old_hash if p == pdf else old_func(p)):
            result = gate.release(self.directory, self.spec)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn(f"FINGERPRINT_MISMATCH: {pdf.name}", result["findings"])

    def test_06_coverage_and_missing_metadata(self):
        for raw, nominal, expected in [("(3.2)", 3.159, None), ("M8-6g", 8, None),
                                       ("M16x1.5-6g", 8, "DIMENSION_OVERRIDE_VALUE_MISMATCH"),
                                       ("", None, "MEASUREMENT_UNAVAILABLE")]:
            self.assertEqual(gate.override_problem(dict(ovr=raw, meas=nominal,
                                                        linear_from_endpoints=None)), expected)
        changed = copy.deepcopy(self.spec)
        changed["sheets"][0]["mode"] = "auto"
        with self.assertRaises(ValueError):
            gate.check_spec(changed)
        changed = copy.deepcopy(self.spec)
        changed["sheets"][0]["stem"] += "_not_present"
        changed["sheets"][0].pop("sha256")
        result = gate.release(self.directory, changed)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any(f.startswith("MISSING_FILE:") for f in result["findings"]))

    def test_07_false_pdf_evidence(self):
        pdf_api = gate.fitz
        open_pdf = pdf_api.open
        fake = Path("synthetic-outline-regression.pdf")
        dxf, _, _ = self.files("GB-P02")
        for variant, expected, reason in [
            ("hidden_title_only", "FAIL", "NO_VECTOR_PATHS"),
            ("frame_only", "NOT_EVALUATED", "NO_DECLARED_OUTLINE_LAYER"),
            ("covered_outline", "FAIL", "NO_PRINTED_OUTLINE_SAMPLES"),
            ("printed_outline", "PASS", None),
        ]:
            with self.subTest(variant=variant):
                with open_pdf() as pdf:
                    p = pdf.new_page(width=842, height=595)
                    p.insert_text((410, 270), "120", fontsize=10)
                    note = p.add_rect_annot(pdf_api.Rect(738, 561, 778, 581))
                    note.set_info(content="GB-P02")
                    note.set_flags(pdf_api.PDF_ANNOT_IS_HIDDEN)
                    note.update()
                    if variant == "frame_only":
                        oc = pdf.add_ocg("11_图框与标题栏_粗")
                        p.draw_rect(pdf_api.Rect(71, 14, 828, 581), oc=oc)
                    elif variant in ("covered_outline", "printed_outline"):
                        oc = pdf.add_ocg(gate.OUTLINE_LAYER)
                        p.draw_line((100, 100), (350, 100), width=1.4, oc=oc)
                        if variant == "covered_outline":
                            p.draw_rect(pdf_api.Rect(95, 92, 360, 109),
                                        color=None, fill=(1, 1, 1))
                    data = pdf.tobytes()

                def substitute(*args, **kwargs):
                    if args and args[0] == str(fake):
                        return open_pdf(stream=data, filetype="pdf")
                    return open_pdf(*args, **kwargs)

                with patch.object(pdf_api, "open", side_effect=substitute):
                    outcome = gate.pdf_outline_evidence(fake, "A4")
                    dx, printed = gate.title_candidates(dxf, fake, "A4")
                self.assertEqual(dx, ["GB-P02"])
                self.assertEqual(printed, [])
                self.assertEqual(outcome["status"], expected, outcome)
                self.assertEqual(outcome.get("reason"), reason, outcome)

    def test_08_pinned_source_dxf_pdf_and_interval_boundaries(self):
        import critical_dimensions as critical

        if self.pkg is None:
            return
        spec = self.pkg["critical"]
        pins = self.pkg["pinned_locators"]
        root = self.pkg["root"]
        data = critical.review(root, spec, pinned_locators=pins)
        self.assertEqual(data["status"], "FAIL", data)
        by_id = {r["id"]: r for r in data["checks"]}
        for rid, expected in {
            "GB-P01/EAR-GAP": (25.4, 26.0, [26.0, 26.1], -0.6, 0.6),
            "GB-P02/BORE": (15.06, 15.02, [15.02, 15.04], 0.04, 0.02),
        }.items():
            r = by_id[rid]
            self.assertEqual(r["status"], "FAIL", r)
            self.assertEqual(r["model_evidence"]["nominal_mm"], expected[0])
            self.assertEqual(r["dxf_evidence"]["nominal_mm"], expected[1])
            self.assertEqual(r["dxf_evidence"]["interval_mm"], expected[2])
            self.assertGreater(r["pdf_evidence"]["visible_ink_pixels"], 0)
            self.assertEqual(r["model_minus_drawing_nominal_mm"], expected[3])
            self.assertEqual(r["distance_outside_drawing_interval_mm"], expected[4])

        dx = by_id["GB-P02/BORE"]["dxf_evidence"]
        self.assertEqual(critical.compare_model(15.02, dx)[0], "PASS")
        self.assertEqual(critical.compare_model(15.04, dx)[0], "PASS")
        self.assertEqual(critical.compare_model(15.0400001, dx)[0], "FAIL")
        # Also verify unpinned generic mode works
        generic = critical.review(root, spec)
        self.assertEqual(generic["status"], "FAIL")
        changed = copy.deepcopy(spec)
        changed["checks"][0]["source"]["part_sha256"] = "0" * 64
        changed["checks"][1]["pdf"]["bbox_rotated_pt"] = [0, 0, 11, 11]
        blocked = critical.review(root, changed, pinned_locators=pins)
        self.assertEqual(blocked["status"], "NOT_EVALUATED")
        self.assertEqual({r["status"] for r in blocked["checks"]}, {"NOT_EVALUATED"})

    def test_09_pdf_metadata_and_crossing_ink_are_not_real_print(self):
        fapi = gate.fitz
        open_pdf = fapi.open
        fake = Path("synthetic-plot-replay.pdf")
        dxf, _, row = self.files("GB-P02")
        for variant, should_pass in (("metadata_only_title", False), ("crossing_ink", False),
                                     ("intact_outline_and_printed_title", True)):
            with self.subTest(variant=variant):
                with open_pdf() as pdf:
                    page = pdf.new_page(width=842, height=595)
                    page.insert_text((410, 270), "120", fontsize=10)
                    oc = pdf.add_ocg(gate.OUTLINE_LAYER)
                    page.draw_line((100, 100), (350, 100), width=1.2, oc=oc)
                    if variant == "crossing_ink":
                        page.draw_rect(fapi.Rect(90, 95, 360, 105), color=None, fill=(1, 1, 1))
                        for x in (150, 225, 300):
                            page.draw_line((x, 93), (x, 107), width=0.7)
                    if variant == "metadata_only_title":
                        note = page.add_rect_annot(fapi.Rect(738, 561, 778, 581))
                        note.set_info(content="GB-P02")
                        note.set_flags(64)
                        note.update()
                    else:
                        page.insert_text((740, 574), "GB-P02", fontsize=7)
                    content = pdf.tobytes()

                def substitute(*args, **kwargs):
                    if args and args[0] == str(fake):
                        return open_pdf(stream=content, filetype="pdf")
                    return open_pdf(*args, **kwargs)

                with patch.object(fapi, "open", side_effect=substitute):
                    result = gate.check_sheet(dxf, fake, row)
                if should_pass:
                    self.assertFalse(any(s.startswith(("PDF_TITLE_ID:", "PDF_PLOT_OUTLINE:"))
                                         for s in result["findings"]), result)
                elif variant == "metadata_only_title":
                    self.assertIn("PDF_TITLE_ID: expected GB-P02; got []", result["findings"])
                else:
                    self.assertEqual(result["pdf_outline"].get("reason"), "NO_PRINTED_OUTLINE_SAMPLES")

    def test_10_dxf_stack_and_pdf_cannot_pass_independently(self):
        import critical_dimensions as critical

        if self.pkg is None:
            return
        root = self.pkg["root"]
        spec = self.pkg["critical"]
        pins = self.pkg["pinned_locators"]
        changed = copy.deepcopy(spec)
        a = changed["checks"][0]
        a["dxf"]["lower_mm"] = -0.60
        dxf = (root / a["dxf"]["path"]).resolve()
        table, entities = gate.audit.parse_dxf(dxf)
        ent = next(e for e in entities if e["kind"] == "DIMENSION" and
                   gate.audit.get_tag(e["tags"], 5) == "671")
        ent["tags"] = [(k, v.replace("^ 0;", "^ -0.60;") if k == 1 else v)
                       for k, v in ent["tags"]]
        real_parse = gate.audit.parse_dxf
        with patch.object(gate.audit, "parse_dxf",
                          side_effect=lambda p: (table, entities) if Path(p).resolve() == dxf else real_parse(p)):
            result = critical.review(root, changed, pinned_locators=pins)
        self.assertEqual(result["checks"][0]["status"], "NOT_EVALUATED")
        self.assertIn("differs from DXF", result["checks"][0]["reason"])
        self.assertEqual(result["checks"][1]["status"], "FAIL")

    def test_11_wrong_face_or_incomplete_declared_coverage(self):
        import critical_dimensions as critical

        if self.pkg is None:
            return
        root = self.pkg["root"]
        spec = self.pkg["critical"]
        pins = self.pkg["pinned_locators"]
        changed = copy.deepcopy(spec)
        changed["checks"][1]["source"]["faces"] = [128]
        result = critical.review(root, changed, pinned_locators=pins)
        self.assertEqual(result["checks"][0]["status"], "FAIL")
        self.assertEqual(result["checks"][1]["status"], "NOT_EVALUATED")
        self.assertIn("feature locator", result["checks"][1]["reason"])
        with self.assertRaisesRegex(critical.MissingEvidence, "omitted or changed"):
            critical.review(root, dict(spec, checks=spec["checks"][:1]), pinned_locators=pins)
        for bad in ([], None, dict(spec, schema=True)):
            with self.assertRaisesRegex(critical.MissingEvidence, "missing critical-check declaration"):
                critical.review(root, bad, pinned_locators=pins)
        with self.assertRaisesRegex(critical.MissingEvidence, "duplicate"):
            critical.review(root, dict(spec, checks=[spec["checks"][0]] * 2), pinned_locators=pins)

    def test_12_pdf_rect_outline_and_white_mask(self):
        pdf_api = gate.fitz
        open_pdf = pdf_api.open
        fake = Path("synthetic-rect-outline.pdf")
        for masked, expected, reason in [
            (False, "PASS", None),
            (True, "FAIL", "NO_PRINTED_OUTLINE_SAMPLES"),
        ]:
            with self.subTest(masked=masked):
                with open_pdf() as pdf:
                    p = pdf.new_page(width=842, height=595)
                    oc = pdf.add_ocg(gate.OUTLINE_LAYER)
                    p.draw_rect(pdf_api.Rect(120, 120, 320, 240), color=(0, 0, 0), width=1.4, oc=oc)
                    if masked:
                        p.draw_rect(pdf_api.Rect(110, 110, 330, 250), color=(1, 1, 1), fill=(1, 1, 1), width=1.0)
                    data = pdf.tobytes()

                def substitute(*args, **kwargs):
                    if args and args[0] == str(fake):
                        return open_pdf(stream=data, filetype="pdf")
                    return open_pdf(*args, **kwargs)

                with patch.object(pdf_api, "open", side_effect=substitute):
                    res = gate.pdf_outline_evidence(fake, "A4")
                self.assertEqual(res["status"], expected, res)
                self.assertEqual(res.get("reason"), reason, res)

    def test_13_audit_hardening_and_caxa_rules(self):
        import caxa_bridge

        dxf, pdf, row = self.files("GB-P01")
        table, ents = gate.audit.parse_dxf(dxf)

        def run_mut(mut_table=None, mut_ents=None, *, caxa=True, pdf_pages=1):
            t = copy.deepcopy(table) if mut_table is None else mut_table
            e = copy.deepcopy(ents) if mut_ents is None else mut_ents
            if pdf_pages == 1:
                return gate.audit.audit_pair(dxf, pdf, expected_paper=row["paper"], mode=row["mode"],
                                             caxa_compat=caxa, parsed_dxf=(t, e))
            with tempfile.TemporaryDirectory() as tmp:
                p2 = Path(tmp) / "two_pages.pdf"
                with gate.fitz.open(pdf) as src, gate.fitz.open() as dst:
                    dst.insert_pdf(src)
                    dst.insert_pdf(src)
                    dst.save(str(p2))
                return gate.audit.audit_pair(dxf, p2, expected_paper=row["paper"], mode=row["mode"],
                                             caxa_compat=caxa, parsed_dxf=(t, e))

        def set_style(tags_override):
            t = copy.deepcopy(table)
            for obj in t["STYLE"]:
                if gate.audit.get_tag(obj["tags"], 2) == "GB_FS":
                    obj["tags"] = [(k, v) for k, v in obj["tags"] if k not in tags_override]
                    obj["tags"].extend((k, v) for k, v in tags_override.items() if v is not None)
            return t

        def add_mtext(text, *, hidden=False, paperspace=False, height="3.5"):
            e = copy.deepcopy(ents)
            tags = [(8, "10_文字与技术要求"), (7, "GB_FS"), (10, "100"), (20, "100"),
                    (40, height), (71, "5"), (1, text)]
            if hidden:
                tags.append((60, "1"))
            if paperspace:
                tags.append((67, "1"))
            e.append({"kind": "MTEXT", "tags": tags})
            return e

        # 1) GB_FS WidthFactor validation
        for wf in ("0.70", "0.707"):
            self.assertEqual(run_mut(set_style({41: wf}))["issues_count"], 0)
        for wf in ("1.0", "2.5"):
            r = run_mut(set_style({41: wf}))
            self.assertTrue(any("WidthFactor" in i for i in r["issues"]), r["issues"])

        # 2) CAXA SHX variants
        for f3, f4 in [("GBENOR.SHX", "GBCBIG.SHX"), ("gbenor", "gbcbig"),
                       (r"C:\CAD\Fonts\gbenor.shx", r"C:\CAD\Fonts\gbcbig.shx")]:
            self.assertEqual(run_mut(set_style({3: f3, 4: f4}))["issues_count"], 0)
        self.assertTrue(any("CAXA compatibility" in i for i in run_mut(set_style({3: "gbenor.ttf", 4: "gbcbig.shx"}))["issues"]))
        no_gbfs = copy.deepcopy(table)
        no_gbfs["STYLE"] = [o for o in no_gbfs["STYLE"] if gate.audit.get_tag(o["tags"], 2) != "GB_FS"]
        self.assertTrue(any("CAXA compatibility" in i for i in run_mut(no_gbfs)["issues"]))

        # 3) Hidden (60=1) and PaperSpace (67=1) ignored cleanly
        self.assertEqual(run_mut(mut_ents=add_mtext("沉孔", hidden=True))["issues_count"], 0)
        e_ps = copy.deepcopy(ents)
        e_ps.append({"kind": "LINE", "tags": [(8, "01_粗实线_轮廓"), (67, "1"), (10, "310"), (20, "50"), (11, "330"), (21, "50")]})
        self.assertEqual(run_mut(mut_ents=e_ps)["issues_count"], 0)

        # 4) Coarse-thread regex expansion without false positives on bolts or fine threads
        for bad in ("m16×2", "M8×1.250", "M10×1.50", "M18×2.5", "M27×3", "M36×4"):
            r = run_mut(mut_ents=add_mtext(bad))
            self.assertTrue(any("coarse-pitch" in i for i in r["issues"]), (bad, r["issues"]))
        for ok_txt in ("M16×1.5-6H", "M18×2", "M16×20", "M16×50", "M8×40", "M5×25"):
            r = run_mut(mut_ents=add_mtext(ok_txt))
            self.assertFalse(any("coarse-pitch" in i for i in r["issues"]), (ok_txt, r["issues"]))

        # 5) Malformed / degenerate / bulge entities & 2-page PDF produce structured issues (no crashes)
        bad_layer = copy.deepcopy(table)
        bad_layer["LAYER"].append({"kind": "LAYER", "tags": [(2, "99_坏层"), (370, "abc"), (6, "Continuous")]})
        self.assertTrue(any("Malformed LAYER lineweight" in i for i in run_mut(bad_layer)["issues"]))
        self.assertTrue(any("Malformed/non-finite MTEXT text height" in i for i in run_mut(mut_ents=add_mtext("X", height="abc"))["issues"]))
        for rval in ("0", "-5"):
            ec = copy.deepcopy(ents)
            ec.append({"kind": "CIRCLE", "tags": [(8, "01_粗实线_轮廓"), (10, "80"), (20, "100"), (40, rval)]})
            self.assertTrue(any("Invalid/non-positive CIRCLE" in i for i in run_mut(mut_ents=ec)["issues"]))
        ed = copy.deepcopy(ents)
        ed.append({"kind": "DIMENSION", "tags": [(5, "DEAD"), (8, "07_尺寸标注"), (3, "GB_DIM"), (70, "0"),
                                                 (10, "80"), (20, "90"), (11, "80"), (21, "92"),
                                                 (13, "nan"), (23, "80"), (14, "100"), (24, "80"), (50, "0")]})
        self.assertTrue(any("no cached or recoverable measurement" in i for i in run_mut(mut_ents=ed)["issues"]))
        eb = copy.deepcopy(ents)
        eb.append({"kind": "LWPOLYLINE", "tags": [(8, "01_粗实线_轮廓"), (90, "2"), (70, "0"),
                                                  (10, "60"), (20, "80"), (42, "0.5"), (10, "100"), (20, "80"), (42, "0")]})
        self.assertTrue(any("bulge" in i for i in run_mut(mut_ents=eb)["issues"]))
        self.assertTrue(any("single-page" in i for i in run_mut(pdf_pages=2)["issues"]))

        # 6) caxa_bridge explicit nonexistent exe_override must not fall back
        self.assertFalse(caxa_bridge.find_caxa_install(Path(r"Z:\nonexistent\CDRAFT_Plus.exe"))["found"])

    def test_14_view_alignment_width_equality(self):
        # 1) Valid 3-view First-Angle layout: Front + Top (depth=30) + Left (width=30)
        issues = []
        _, checks = gate.audit._check_view_alignment(
            issues,
            [(50.0, 120.0, 130.0, 170.0), (50.0, 60.0, 130.0, 90.0), (155.0, 120.0, 185.0, 170.0)],
        )
        self.assertEqual(issues, [])
        self.assertEqual({c["pair"] for c in checks}, {"Front-Left (高平齐)", "Front-Top (长对正)", "Top-Left (宽相等)"})
        self.assertTrue(all("boxes" in c and len(c["boxes"]) == 2 for c in checks))

        # 2) Depth mismatch (Top depth 31.2 mm vs Left width 30.0 mm)
        issues = []
        _, checks = gate.audit._check_view_alignment(
            issues,
            [(50.0, 120.0, 130.0, 170.0), (50.0, 58.8, 130.0, 90.0), (155.0, 120.0, 185.0, 170.0)],
        )
        self.assertTrue(any("宽相等" in msg and "1.20" in msg for msg in issues), issues)

        # 3) Partial/small view (depth diff >= 5.0 mm) must not false-trigger
        issues = []
        _, checks = gate.audit._check_view_alignment(
            issues,
            [(50.0, 120.0, 130.0, 170.0), (50.0, 68.0, 130.0, 90.0), (155.0, 120.0, 185.0, 170.0)],
        )
        self.assertEqual(issues, [])
        self.assertFalse(any(c["pair"] == "Top-Left (宽相等)" for c in checks))


class ArrowEvidence(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        import fitz
        import dimension_print as ar
        self.ar = ar
        self.page = SimpleNamespace(rotation=0,rect=fitz.Rect(0,0,600,400))
        self.paths = []

        def entity(kind, values):
            return dict(kind=kind,tags=list(values.items()))

        def vector(points, filled):
            pts = [fitz.Point(x*ar.PT,400-y*ar.PT) for x,y in points]
            self.paths.append(dict(type="fs" if filled else "s",width=0 if filled else .25*ar.PT,
                color=ar.BLACK, fill=ar.BLACK if filled else None,stroke_opacity=1,
                fill_opacity=1,dashes="[] 0",layer="", rect=fitz.Rect(
                    min(v.x for v in pts),min(v.y for v in pts),max(v.x for v in pts),max(v.y for v in pts)),
                items=[("l",p,q) for p,q in zip(pts,pts[1:])]))

        layer = ar.LAYER
        tables = dict(LAYER=[entity("LAYER",{2:layer,6:"CONTINUOUS",370:25})],
                      DIMSTYLE=[entity("DIMSTYLE",{2:"TEST",41:3})],
                      BLOCK_RECORD=[entity("BLOCK_RECORD",{2:"*D1",5:"AF"})])
        dim = entity("DIMENSION",{5:"D1",2:"*D1",3:"TEST",8:layer,70:32,42:40,
                                  10:60,20:20,13:20,23:30,14:60,24:30})
        self.block = []
        def part(kind,points):
            data = {5:str(len(self.block)+1),8:"Defpoints" if kind=="POINT" else layer,330:"AF"}
            for i,(x,y) in enumerate(points):
                data[10+i],data[20+i]=x,y
            self.block.append(entity(kind,data))
        for line in [[(20,30),(20,18)],[(60,30),(60,18)],[(23,20),(57,20)]]:
            part("LINE",line)
            vector(line,False)
        for x,y in ((23,20),(57,60)):
            tri = [(x,19.5),(x,20.5),(y,20)]
            part("SOLID",tri+[tri[-1]])
            vector(tri+[tri[0]],True)
        for anchor in ((20,30),(60,30),(60,20)):
            part("POINT",[anchor])
        part("MTEXT",[(40,23)])
        self.norm = SimpleNamespace(normalized=False,space_mode="model_1to1",tables=tables,
            entities=[dim],blocks={"*D1":self.block},block_bases={"*D1":(0.,0.)})

    def collect(self, ink=True):
        with patch.object(self.ar,"Ink") as probe:
            probe.return_value.at.return_value = ink
            return self.ar.linear_heads(self.page,self.paths,[3,4],self.norm)

    def test_pair(self):
        row, = self.collect()
        self.assertEqual(row["dimension"],"D1")
        self.assertEqual([h["path_index"] for h in row["heads"]],[3,4])

    def test_foreign_fill(self):
        self.paths.append(copy.deepcopy(self.paths[3]))
        self.paths[-1]["layer"]="symbol"
        self.assertFalse(self.collect())

    def test_wrong_record(self):
        for part in self.block:
            part["tags"] = [(k,"FF" if k==330 else v) for k,v in part["tags"]]
        self.assertFalse(self.collect())

        # Both handles can exist yet refer to the opposite block.
        self.norm.blocks["*D2"] = [dict(kind="LINE",tags=[(330,"AF")])]
        self.norm.tables["BLOCK_RECORD"].append(dict(kind="BLOCK_RECORD",tags=[(2,"*D2"),(5,"FF")]))
        self.assertFalse(self.collect())

    def test_missing_record(self):
        self.norm.tables["BLOCK_RECORD"].clear()
        self.assertFalse(self.collect())

    def test_aliased_record(self):
        self.norm.tables["BLOCK_RECORD"].append(dict(kind="BLOCK_RECORD",tags=[(2,"*D2"),(5,"AF")]))
        self.assertFalse(self.collect())

    def test_masked_head(self):
        # A missing arrow centroid must reject both heads even when all lines print.
        with patch.object(self.ar,"Ink") as probe:
            probe.return_value.at.side_effect = lambda pt,r: abs(pt[0]-22) > .1 or abs(pt[1]-20) > .1
            self.assertFalse(self.ar.linear_heads(self.page,self.paths,[3,4],self.norm))

    def test_no_ink(self):
        self.assertFalse(self.collect(ink=False))

    def test_tagged(self):
        self.paths[3]["layer"]="unknown"
        self.assertFalse(self.collect())

    def test_no_witness(self):
        self.paths[1]["items"]=[]
        self.assertFalse(self.collect())

    def test_duplicate_rail(self):
        self.paths.append(copy.deepcopy(self.paths[2]))
        self.assertFalse(self.collect())

    def test_dashed(self):
        self.paths[2]["dashes"]="[5 2] 0"
        self.assertFalse(self.collect())

    def test_wrong_size(self):
        self.norm.tables["DIMSTYLE"][0]["tags"]=[(2,"TEST"),(41,2)]
        self.assertFalse(self.collect())

    def test_transformed(self):
        self.norm.block_bases["*D1"]=(.1,0)
        self.assertFalse(self.collect())

    def test_mixed_owners(self):
        self.block[4]["tags"]=[(k,"DE" if k==330 else v) for k,v in self.block[4]["tags"]]
        self.assertFalse(self.collect())

    def test_shared(self):
        other = copy.deepcopy(self.norm.entities[0])
        other["tags"]=[(k,"D2" if k==5 else v) for k,v in other["tags"]]
        self.norm.entities.append(other)
        self.assertFalse(self.collect())

    def test_wrong_parent(self):
        d=self.norm.entities[0]
        d["tags"]=[(k,31 if k==23 else v) for k,v in d["tags"]]
        self.assertFalse(self.collect())

    def test_non_dimension(self):
        self.norm.entities.append(copy.deepcopy(self.block[3]))
        self.assertFalse(self.collect())

    def test_wrong_tip(self):
        self.block[3]["tags"]=[(k,26 if k in (12,13) else v) for k,v in self.block[3]["tags"]]
        self.assertFalse(self.collect())

    def test_wrong_weight(self):
        self.paths[0]["width"] *= 2
        self.assertFalse(self.collect())

    def test_missing_block(self):
        self.norm.blocks.clear()
        self.assertFalse(self.collect())


if __name__ == "__main__":
    if len(sys.argv) == 3:
        ReleaseRegression.external_directory = Path(sys.argv[1]).resolve()
        ReleaseRegression.external_spec = _read_json(Path(sys.argv[2]))
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    else:
        unittest.main(verbosity=2)
