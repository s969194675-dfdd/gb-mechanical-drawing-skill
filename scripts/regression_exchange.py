"""Synthetic exchange witnesses. Never start CAD in the regression suite."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import fitz

from drawing_fonts import BUILTINS, SHX, TTF
from exchange_check import binding, compare, dimension, validate_geometry
from exchange_print import inspect_page, MM
from restore_exchange import apply_plan, prepare_shx


class Fields(unittest.TestCase):
    def setUp(self):
        dims = {}
        for n, (val, field, label) in enumerate([
                (10, "8×<>", "8×%%c10"), (28, "", "%%c28"), (130, "", "%%c130"),
                (16, "", "16"), (90, "%%c<>", "%%c90")]):
            key = (3 if n < 3 else 0, (0, 0), (val, 0), (0, 0), (n, 2), 0)
            dims[key] = dict(handle=str(n), cache=val, value=val, override=field, label=label)
        self.src = (Counter(line=1), dims, ())
        self.dst = deepcopy(self.src)
        self.group = next(iter(self.dst[1].values()))

    def reject(self, **options):
        with self.assertRaises(ValueError):
            compare(self.src, self.dst, SHX, **options)

    def test_edited(self):
        self.group.update(override="8x<>RT", label="8x%%C10RT", cache=-1)
        plan = compare(self.src, self.dst, SHX, suffix="RT")
        self.assertEqual(plan["dimensions"]["0"]["new"], "8×<>RT")
        self.reject()

    def test_final(self):
        self.group.update(override="8x<>", label="8x%%c10")
        self.reject(final=True)

    def test_substitution(self):
        for code in ("126", "149"):
            self.group.update(label=r"8{\fsimsun|b0|i0|c0|p"+code+";×}%%C10")
            compare(self.src, self.dst, SHX)
            self.reject(final=True)
        self.group.update(label=r"8{\fother|b0|i0|c0|p126;×}%%C10")
        self.reject()

    def test_constant(self):
        self.group["override"] = "8×10"
        self.reject()

    def test_wrong_label(self):
        self.group["label"] = "8×%%c11"
        self.reject()

    def test_cache(self):
        self.group["cache"] = 9
        self.reject()

    def test_unfilled(self):
        self.group["cache"] = -1
        self.reject(final=True)

    def test_reference(self):
        next(iter(self.src[1].values()))["cache"] = -1
        self.reject()

    def test_geometry(self):
        self.dst[0].update(["line"])
        self.reject()

    def test_station(self):
        key, row = self.dst[1].popitem()
        self.dst[1][(*key[:4], (1, 1), 0)] = row
        self.reject()

    def test_suffix(self):
        self.reject(suffix="<>")

    def test_handle(self):
        self.group["handle"] = "2"
        self.reject()

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            dimension({"tags": [(10, 1), (10, 2)]}, {})

    def test_circle(self):
        shapes = Counter([("LWPOLYLINE", "12_图框与标题栏_细", ((0,0),(420,0),(420,297),(0,297))),
                          ("LWPOLYLINE", "11_图框与标题栏_粗", ((25,5),(415,5),(415,292),(25,292)))])
        for d in (10, 28, 130):
            shapes["CIRCLE", "01_粗实线_轮廓", ((d/2,0),d/2)] += 1
        validate_geometry(shapes, self.dst[1])
        shapes["CIRCLE", "01_粗实线_轮廓", ((14,0),14)] -= 1
        shapes["CIRCLE", "01_粗实线_轮廓", ((14,0),15)] += 1
        with self.assertRaises(ValueError):
            validate_geometry(shapes, self.dst[1])

    def test_update(self):
        plan = compare(self.src, self.dst, SHX)["dimensions"]
        plan["0"]["old"] = "8x<>"
        doc = Mock()
        doc.TextStyles.Item.return_value = SimpleNamespace(
            FontFile="gbenor.shx", BigFontFile="gbcbig.shx", Width=.7, Height=0)
        doc.ModelSpace = [Mock(Handle=h, StyleName="GB_DIM", TextStyle="GB_FS", TextSuffix="",
                               ObjectName="AcDbDiametricDimension" if x["diameter"] else "AcDbRotatedDimension",
                               TextHeight=3.5, LinearScaleFactor=1, TextPosition=(*x["position"], 0),
                               TextOverride=x["old"], TextPrefix="", Measurement=x["value"])
                          for h,x in plan.items()]
        apply_plan(doc, plan, BUILTINS[SHX], ())
        for e in doc.ModelSpace:
            e.Update.assert_called_once_with()
        doc.Regen.assert_called_once_with(1)
        self.assertEqual(doc.ModelSpace[0].TextOverride, "8×<>")
        prepare_shx(doc, compare(self.src, self.dst, SHX)["dimensions"])
        self.assertEqual(doc.ModelSpace[0].TextOverride, r"8{\fgbenor.shx;×}<>")


class Font(unittest.TestCase):
    def table(self, file="", family="仿宋", flags=34353, ref="F"):
        return {"STYLE": [dict(tags=[(2,"GB_FS"),(5,"F"),(3,file),(4,""),(41,.707),
                                    (1000,family),(1071,flags)])],
                "DIMSTYLE": [dict(tags=[(2,"GB_DIM"),(140,3.5),(147,1),(340,ref)])]}

    def test_missing(self):
        binding(self.table(), TTF, False)
        with self.assertRaises(ValueError):
            binding(self.table(), TTF, True)

    def test_family(self):
        with self.assertRaises(ValueError):
            binding(self.table(family="SimSun"), TTF, False)

    def test_attributes(self):
        binding(self.table("simfang.ttf","FangSong"), TTF, True)
        with self.assertRaises(ValueError):
            binding(self.table("simfang.ttf","FangSong",0), TTF, True)

    def test_reference(self):
        with self.assertRaises(ValueError):
            binding(self.table(ref="C"), TTF, False)


class Print(unittest.TestCase):
    def page(self, x=160, radius=65, width=.5, left=25, count=1, media=420):
        with fitz.open() as pdf:
            page = pdf.new_page(width=media/MM, height=297/MM)
            page.draw_rect((left/MM,5/MM,415/MM,292/MM), width=.5/MM)
            for _ in range(count):
                page.draw_circle((x/MM,175/MM), radius/MM, width=width/MM)
            return inspect_page(page, [((160,122),65)])

    def test_original(self):
        self.assertEqual(self.page()["status"], "CLEAR_SCOPED")

    def test_scale(self):
        self.assertIn("SCALE", self.page(radius=64.931)["issues"])

    def test_shift(self):
        self.assertIn("POSITION", self.page(x=160.2)["issues"])

    def test_clipped(self):
        self.assertIn("CLIPPED", self.page(left=0)["issues"])

    def test_media(self):
        self.assertIn("MEDIA_SIZE", self.page(media=421)["issues"])

    def test_width(self):
        self.assertEqual(self.page(width=.25)["status"], "REVIEW")

    def test_overlap(self):
        self.assertIn("MISSING_OR_AMBIGUOUS_CIRCLE", self.page(count=2)["issues"])


if __name__ == "__main__":
    unittest.main()
