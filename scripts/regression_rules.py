"""Behavioural controls for the isolated rule mutations. No production edits."""
from pathlib import Path
import tempfile
import unittest
import fitz
from shapely.geometry import LineString
from _common import sha
from _synthetic_fixtures import SheetBuilder, OUTLINE, HIDDEN, BALLOON, GDT, CENTER, DIM
import audit_gb_drawing as audit
import sheet_scan
import release_gate
import direct_diameter
import dimension_values
import hole_projection
from collision_index import conflicts


class Rules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stem = self.root / "QA-P01"
        self.dxf, self.pdf = (self.stem.with_suffix(x) for x in (".dxf", ".pdf"))

    def issue(self, make, needle, *, assembly=False):
        for bad in (False, True):
            s = SheetBuilder("A4", self.stem.name)
            make(s, bad)
            s.save(self.stem)
            messages = audit.audit_pair(self.dxf, self.pdf, mode="assembly" if assembly else "part")["issues"]
            self.assertEqual(any(needle in x for x in messages), bad, (needle, messages))

    def test_m01(self):
        def draw(s, bad):
            s.add_solid((80, 90), (84, 90), (82, 94), layer=GDT)
            s.add_line((82, 95 if bad else 94), (82, 110), GDT)
        self.issue(draw, "Datum triangle apex")

    def test_m02(self):
        self.issue(lambda s, b: s.add_mtext("Letter", (70, 120), 3.2 if b else 3.5), "Non-GB text heights")

    def test_m03(self):
        self.issue(lambda s, b: s.add_mtext("孔", (70, 120), 1.8 if b else 2.5), "Chinese text below")

    def test_m04(self):
        self.issue(lambda s, b: s.add_mtext("角焊" if b else "倒角", (70, 120)), "Welded-assembly text")

    def test_m05(self):
        self.issue(lambda s, b: s.add_circle(26 if b else 65, 120, 8), "Inner-frame border overflow")

    def test_m06(self):
        self.issue(lambda s, b: s.add_circle(170, 20 if b else 80, 5), "Title-Block/BOM zone invasion")

    def test_m07(self):
        def draw(s, bad):
            s.add_rect(60, 90, 80, 130)
            s.add_line((60, 110), (90 if bad else 80, 110))
        self.issue(draw, "Contour overshoot/dangling")

    def test_m08(self):
        def draw(s, bad):
            s.add_circle(100, 120, 2)
            s.add_solid((100 if bad else 102, 120), (106, 119.5), (106, 120.5), layer=DIM)
        self.issue(draw, "pierces inside circle")

    def test_m09(self):
        s = SheetBuilder("A4", self.stem.name)
        s.add_linear_dim((60, 90), (140, 90), (100, 78), 80.)
        s.save(self.stem)
        src = self.dxf.read_text(encoding="utf8")
        for font in ("2A", "2B"):
            self.dxf.write_text(src.replace("340\n2A\n", "340\n"+font+"\n"), encoding="utf8")
            self.assertEqual(any("Dimension font mismatch" in msg for msg in
                                 audit.audit_pair(self.dxf, self.pdf)["issues"]), font == "2B")

    def test_m10(self):
        def draw(s, bad):
            s.add_rect(80, 110, 96, 116, GDT)
            x = 88 if bad else 98
            s.add_line((x, 100), (x, 130), CENTER)
        self.issue(draw, "Centerline crosses GD&T")

    def test_m11(self):
        def draw(s, bad):
            s.add_line((60, 90), (90, 120), BALLOON)
            s.add_line((60, 120), (90, 90 if bad else 132), BALLOON)
        self.issue(draw, "balloon leaders cross", assembly=True)

    def test_m12(self):
        def draw(s, bad):
            s._pdf_text(80, 115, "800", 4)
            s._pdf_text(80 if bad else 100, 115, "500", 4)
        self.issue(draw, "Text overlap:")

    def test_m13(self):
        self.issue(lambda s, b: s.add_line((60, 100), (120, 100), extra_tags=[(370, 50 if b else -1)]),
                   "explicit non-ByLayer")

    def test_m14(self):
        self.issue(lambda s, b: s.add_line((60, 100), (120, 100), "0" if b else OUTLINE, draw_pdf=False),
                   "placed on layer 0")

    def scan_pair(self, pt, rule):
        for bad in (False, True):
            s = SheetBuilder("A4", self.stem.name)
            s.add_circle(105, 90, 20)
            x, y = pt if bad else (70, 120)
            s.add_line((x, y), (x+12, y))
            s.save(self.stem)
            hits = sheet_scan.inspect_sheet(self.dxf)["findings"]
            self.assertEqual(rule in {f["rule"] for f in hits}, bad, hits)

    def test_m15(self):
        self.scan_pair((20, 120), "FRAME")

    def test_m16(self):
        self.scan_pair((170, 20), "ZONE")

    def test_m17(self):
        for bad in (False, True):
            lines = [dict(id=k, kind="rail", owner=None, geom=LineString([(x, 50), (x+20, 50)]))
                     for k, x in [("a", 15), ("b", 18 if bad else 45)]]
            self.assertEqual([h["rule"] for h in conflicts(lines, [0, 0, 90, 90])], ["OVERLAP"] if bad else [])

    def test_m18(self):
        s = SheetBuilder("A4", self.stem.name)
        s.add_circle(120, 110, 20)
        s.save(self.stem)
        hashes = {f.suffix: sha(f) for f in self.root.iterdir()}
        spec = dict(schema=1, release="QA", sheets=[dict(stem=self.stem.name, drawing_no=self.stem.name,
                    mode="part", paper="A4", sha256=hashes)])
        for bad in (False, True):
            if bad:
                (self.root/"extra.pdf").write_bytes(self.pdf.read_bytes())
            result = release_gate.release(self.root, spec)
            self.assertEqual("UNDECLARED_FILE: extra.pdf" in result["findings"], bad, result["findings"])

    def test_m19(self):
        for length in (12, 15):
            row = dict(meas=12, linear_from_endpoints=length, ovr="", kind=0)
            self.assertEqual(dimension_values.override_problem(row),
                             "DXF_MEASUREMENT_ENDPOINT_MISMATCH" if length != 12 else None)

    def diameter(self, rule):
        s = SheetBuilder("A4", self.stem.name)
        s.add_circle(120, 125, 20)
        s.add_diametric_dim(120, 125, 20, 35, 40, mtext_label="%%c40")
        s.save(self.stem)
        for bad in (False, True):
            if bad:
                with fitz.open() as doc:
                    doc.new_page(width=842, height=595)
                    self.pdf.write_bytes(doc.tobytes())
            row = direct_diameter.check(self.dxf, [[120, 125, 40]])["checks"][0]
            self.assertEqual(rule in row["errors"], bad, row)

    def test_m20(self):
        self.diameter("PDF_SPAN")

    def test_m21(self):
        self.diameter("PDF_ARROWS")

    def test_m23(self):
        for bad in (False, True):
            s = SheetBuilder("A4", self.stem.name)
            s.add_circle(120, 120, 5)
            for x in range(60, 100, 4):
                if not bad or x != 76:
                    s._pdf_line((x, 90), (x+3, 90), HIDDEN)
            s.save(self.stem)
            row = dict(segments=[[60, 90, 99, 90]], findings=[])
            hole = dict(end=dict(center=[120, 120], scale=1), diameter_mm=10)
            hole_projection._print_issues(self.pdf, [row], [hole])
            self.assertEqual(any("missing dash" in x for x in row["findings"]), bad, row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
