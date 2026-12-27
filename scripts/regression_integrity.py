"""Integrity regressions with paper-space, corrupted input and rendered controls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import fitz

import audit_gb_drawing as audit
from _synthetic_fixtures import SheetBuilder, OUTLINE
from dimension_values import endpoint_measurement, override_problem
import direct_diameter as dd
import drawing_io as io
import leader_check
import release_gate
import review_sheet
import sheet_normalize as sn


class Integrity(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dxf = Path(temp.name)/"QA.dxf"
        self.pdf = self.dxf.with_suffix(".pdf")

    def sheet(self, label="%%c40", override="", value=40, extra=None):
        s = SheetBuilder("A4", "QA")
        s.add_circle(120, 125, 20)
        s.add_diametric_dim(120, 125, 20, 35, value, override=override, mtext_label=label)
        if extra:
            extra(s)
        s.save(self.dxf.with_suffix(""), with_dwg=False)

    def change(self, old, new):
        text = self.dxf.read_text(encoding="utf8")
        self.assertIn(old, text)
        self.dxf.write_text(text.replace(old, new, 1), encoding="utf8")

    def test_damage_cannot_resync(self):
        for data in ("0\nSECTION\nbad\n2\nENTITIES\n0\nENDSEC\n", "0\nEOF\n1\n", "0\nSECTION\n", "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n"):
            self.dxf.write_text(data)
            with self.assertRaises(ValueError):
                io.with_blocks(self.dxf)

    def test_units_and_repeat_fields(self):
        self.sheet()
        self.change("$INSUNITS\n70\n4", "$INSUNITS\n70\n1")
        with self.assertRaisesRegex(ValueError, "INSUNITS"):
            review_sheet.review(self.dxf)
        self.change("$INSUNITS\n70\n1", "$INSUNITS\n70\n4")
        self.change("\n42\n40\n", "\n42\n40\n42\n99\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            audit.audit_pair(self.dxf, self.pdf)

    def test_declared_codepage(self):
        header = "999\n" + "x"*8500 + "\n0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n9\n$DWGCODEPAGE\n3\nansi_936\n0\nENDSEC\n"
        self.dxf.write_bytes((header+"0\nSECTION\n2\nENTITIES\n0\nTEXT\n1\n中文\n0\nENDSEC\n0\nEOF\n").encode("gbk"))
        self.assertEqual(io.parse_dxf(self.dxf)[1][0]["tags"], [(1, "中文")])

    def test_corrupt_blocks_all_entrypoints(self):
        self.sheet()
        self.change("0\nENDBLK\n", "")
        with self.assertRaisesRegex(ValueError, "BLOCK"):
            audit.audit_pair(self.dxf, self.pdf)
        with self.assertRaisesRegex(ValueError, "BLOCK"):
            release_gate.check_sheet(self.dxf, self.pdf, {"drawing_no": "QA", "paper": "A4"})
        with self.assertRaisesRegex(ValueError, "BLOCK"):
            review_sheet.review(self.dxf)

    def test_xref(self):
        self.sheet()
        self.change("2\nBLOCKS\n", "2\nBLOCKS\n0\nBLOCK\n2\nREMOTE\n70\n4\n0\nENDBLK\n")
        with self.assertRaisesRegex(ValueError, "UNRESOLVED_XREF"):
            review_sheet.review(self.dxf)

    def test_unknown_active_layer(self):
        self.sheet(extra=lambda s: s.add_line((101, 80), (110, 80), layer="UNKNOWN", draw_pdf=False))
        data, _ = review_sheet.review(self.dxf, profile="gb_skill")
        self.assertEqual(data["status"], "REVIEW")
        self.assertEqual(data["checks"]["strict"]["result"]["unmapped_active_layers"], {"UNKNOWN": 1})

    def test_dxf_unicode(self):
        for text, bad in ((r"\U+89D2\U+710A", True), ("角焊", True), ("倒角", False)):
            self.sheet(extra=lambda s: s.add_mtext(text, (190, 140)))
            result = audit.audit_pair(self.dxf, self.pdf)
            self.assertEqual(any("Welded-assembly" in x for x in result["issues"]), bad)

    def test_concentric_and_offset_diameter_rails(self):
        from sheet_scan import inspect_sheet
        for dx in (0, 4):
            s = SheetBuilder("A4", "TEST-P01")
            for x, radius, angle in [(120, 26, 35), (120+dx, 12, 145)]:
                s.add_circle(x, 120, radius)
                s.add_diametric_dim(x, 120, radius, angle, radius*2, mtext_label="%%c"+str(radius*2))
            s.save(self.dxf.with_suffix(""), with_dwg=False)
            hits = [f["xy_mm"] for f in inspect_sheet(self.dxf)["findings"] if f["rule"] == "CROSS"]
            self.assertEqual(hits, [[122., 121.4]] if dx else [])

    def test_arrow_tip_flat(self):
        for width in (.04, .5):
            with fitz.open() as doc:
                p = doc.new_page()
                pts = [(100, 100), (109, 98.5), (109, 101.5), (100, 100+width*72/25.4)]
                p.draw_polyline(pts+[pts[0]], fill=(0, 0, 0), color=None)
                self.pdf.write_bytes(doc.tobytes())
            self.assertEqual(len(dd.graphic(self.pdf)[0]), int(width < .05))

    def test_text_overlap(self):
        def labels(s):
            for text in ("456", "123", "123"):
                s._pdf_text(80, 65, text, 4)
        self.sheet(extra=labels)
        result = audit.audit_pair(self.dxf, self.pdf)
        self.assertEqual(sum("Text overlap" in x for x in result["issues"]), 1)

    def test_same_pixels_all_rotations(self):
        def label(s):
            s._pdf_text(80, 65, "456", 4)
            s.page.draw_line(s._pt(75, 66), s._pt(95, 66), width=1)
        self.sheet(extra=label)
        original = self.pdf.read_bytes()
        with fitz.open(stream=original, filetype="pdf") as source:
            rect = source[0].rect
            expected = source[0].get_pixmap().samples
            for angle in (0, 90, 180, 270):
                with self.subTest(angle=angle), fitz.open() as rotated:
                    w, h = rect.width, rect.height
                    if angle in (90, 270):
                        w, h = h, w
                    page = rotated.new_page(width=w, height=h)
                    page.show_pdf_page(page.rect, source, 0, rotate=angle)
                    page.set_rotation(angle)
                    self.pdf.write_bytes(rotated.tobytes())
                    self.assertEqual(page.get_pixmap().samples, expected)
                    self.assertEqual(dd.check(self.dxf, [[120, 125, 40]])["status"], "PASS_DIRECT")
                    result = audit.audit_pair(self.dxf, self.pdf)
                    self.assertTrue(any("crosses '456'" in x for x in result["issues"]), result["issues"])

    def test_forged_diameter(self):
        self.sheet(label="%%c99", override="%%c99", value=99)
        result = audit.audit_pair(self.dxf, self.pdf)
        self.assertAlmostEqual(result["dim_measurements"][0]["linear_from_endpoints"], 40, places=5)
        self.assertIn("DXF_MEASUREMENT_ENDPOINT_MISMATCH", " ".join(result["issues"]))

    def test_symbol_and_group(self):
        for raw in ("4×%%c<>", "4×<>", r"{\fgdt;n}<>", "%%C<>H7"):
            self.assertIsNone(override_problem(dict(kind=3, meas=40, linear_from_endpoints=40, ovr=raw)))
        self.assertTrue(dd._mtext_ok([r"{\fgdt;n}40"], 40, None))
        self.assertFalse(dd._mtext_ok([r"{\fgdt;n}∅40"], 40, None))
        self.sheet(label=r"{\fgdt;n}∅40")
        self.assertIn("DUPLICATE_DIAMETER_SYMBOL", " ".join(audit.audit_pair(self.dxf, self.pdf)["issues"]))

    def test_paper_coordinates_separate(self):
        tags = [(70, "0"), (13, "0"), (23, "0"), (14, "200"), (24, "0")]
        e = sn.transform_entity(dict(kind="DIMENSION", tags=tags), sn.mat_scale(.5, .5))
        self.assertEqual(float(io.get_tag(e["tags"], 14)), 100)
        self.assertEqual(endpoint_measurement(e["measurement_tags"], 0, []), 200)
        self.assertEqual(endpoint_measurement(tags+[(67, "1")], 0, [(144, "-2")]), 400)
        self.assertEqual(endpoint_measurement(tags+[(1070, "144"), (1040, "2")], 0, [(144, "3")]), 400)

    def test_arrow_direction_and_extension(self):
        a, b = (0, 0), (20, 0)
        outward = [[a, (-3, -.5), (-3, .5)], [b, (23, -.5), (23, .5)]]
        self.assertFalse(dd._direction_ok(outward, [(a, b)], a, b, .01))
        extensions = [((-3, 0), (-5, 0)), ((23, 0), (25, 0))]
        self.assertTrue(dd._direction_ok(outward, extensions, a, b, .01))
        outward[1] = [b, (17, -.5), (17, .5)]
        self.assertFalse(dd._direction_ok(outward, extensions, a, b, .01))

    def test_invisible_vectors(self):
        with fitz.open() as doc:
            page = doc.new_page()
            for color, opacity in (((1, 1, 1), 1), ((0, 0, 0), 0)):
                page.draw_line((20, 20), (100, 20), color=color, stroke_opacity=opacity)
                page.draw_polyline([(20, 20), (30, 19), (30, 21), (20, 20)],
                                   fill=color, fill_opacity=opacity, color=None)
            doc.save(self.pdf)
        self.assertEqual(dd.graphic(self.pdf), ([], []))

    def test_raster_and_shift(self):
        self.sheet()
        with fitz.open(stream=self.pdf.read_bytes(), filetype="pdf") as src:
            for raster in (True, False):
                with fitz.open() as doc:
                    r = src[0].rect
                    p = doc.new_page(width=r.width, height=r.height)
                    if raster:
                        p.insert_image(r, pixmap=src[0].get_pixmap())
                    else:
                        p.show_pdf_page(fitz.Rect(8, 9, r.width*.94, r.height*.94), src, 0)
                    self.pdf.write_bytes(doc.tobytes())
                result = audit.audit_pair(self.dxf, self.pdf)
                self.assertEqual(result["registration"]["rule"], "PDF_REGISTRATION")

    def test_masked_ink(self):
        self.sheet()
        with fitz.open(stream=self.pdf.read_bytes(), filetype="pdf") as doc:
            p = doc[0]
            p.draw_rect(p.rect, color=None, fill=(1, 1, 1))
            self.pdf.write_bytes(doc.tobytes())
        result = audit.audit_pair(self.dxf, self.pdf)
        self.assertEqual(result["registration"]["rule"], "PDF_INK_COVERAGE")

    def test_insert_registration(self):
        for draw in (True, False):
            with self.subTest(draw=draw):
                s = SheetBuilder("A4", "QA")
                s.add_block("FRONT", ["0\nCIRCLE\n8\n0\n10\n0\n20\n0\n40\n10\n"])
                s.add_insert("FRONT", 90, 110, 2., OUTLINE)
                if draw:
                    s._pdf_circle(90, 110, 20, OUTLINE)
                else:
                    for x in range(140, 240, 20):
                        s.add_circle(x, 110, 8)
                s.save(self.dxf.with_suffix(""), with_dwg=False)
                result = audit.audit_pair(self.dxf, self.pdf)
                self.assertEqual(result["registration"]["rule"], None if draw else "PDF_REGISTRATION")
                self.assertEqual(result["registration"]["samples"], 5 if draw else 30)

    def test_printability(self):
        for key, before, after in ((70, 0, 1), (62, 7, -7), (290, 1, 0)):
            with self.subTest(key=key):
                self.sheet()
                self.assertEqual(dd.check(self.dxf, [[120, 125, 40]])["status"], "PASS_DIRECT")
                text = self.dxf.read_text(encoding="utf8")
                header, body = text.split("2\n" + OUTLINE + "\n", 1)
                self.assertIn(f"{key}\n{before}\n", body.split("\n0\nLAYER")[0]+"\n")
                body = body.replace(f"{key}\n{before}\n", f"{key}\n{after}\n", 1)
                self.dxf.write_text(header + "2\n" + OUTLINE + "\n" + body, encoding="utf8")
                self.assertIn("NONPRINTING_GEOMETRY", " ".join(audit.audit_pair(self.dxf, self.pdf)["issues"]))
                self.assertIn("MOUTH", dd.check(self.dxf, [[120, 125, 40]])["checks"][0]["errors"])

    def test_explicit_construction_exemption(self):
        from dataclasses import replace
        import drawing_profile as dp
        self.sheet(extra=lambda s: s.add_line((100, 95), (130, 140), layer="AUX", draw_pdf=False))
        profile = replace(dp.resolve_profile("gb_skill"), exempt_matcher=dp._compile_matcher(["AUX"], True))
        data = audit.audit_pair(self.dxf, self.pdf, profile=profile)
        self.assertFalse(data["unmapped_active_layers"])
        self.change("\nAUX\n", "\nDefpoints\n")
        self.assertFalse(audit.audit_pair(self.dxf, self.pdf)["unmapped_active_layers"])

    def test_batch_summary_coverage(self):
        row = dict(drawing_no="QA", profile_status="PARTIAL_AUTO_PROFILE", unaudited_roles=["hidden"],
                   through_holes=[], patterns=[], leaders=None, fingerprints="MATCH")
        summary = release_gate.summarize_release(dict(release_label="QA", status="FAIL", sheets=[row],
            expected_sheets=1, checked_sheets=1, findings=["missing"], checks_not_performed=[]))
        self.assertEqual(summary["coverage"]["QA"]["unaudited_roles"], ["hidden"])
        self.assertEqual(summary["coverage"]["QA"]["profile_status"], "PARTIAL_AUTO_PROFILE")

    def test_leader_presets(self):
        self.assertTrue(leader_check._is_shelf((15, 10), (5, 10), 10, 13.4))
        self.assertTrue(leader_check._is_shelf((0, 10), (15, 10), 7.5, 14.76))
        self.assertFalse(leader_check._is_shelf((0, 10), (15, 10), 7.5, 13.4))

    def test_three_view_extent(self):
        issues = []
        audit._check_view_alignment(issues, [(60, 160, 140, 210), (60, 80, 140, 110), (190, 154, 226, 210)])
        self.assertIn("PROJECTION_UNVERIFIED", " ".join(issues))


if __name__ == "__main__":
    unittest.main()
