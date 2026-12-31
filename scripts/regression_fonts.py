"""Independent lettering, native style, and vector-symbol controls (no CAD)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import caxa_bridge
import drawing_fonts as df
import gb_cad_engine as eng
import lettering_check as lc
import round_layout as rl
import round_print as rp
from oblique_pitch import confirm
from shx_diameter import _stroke_pair


class Profiles(unittest.TestCase):
    def setUp(self):
        self.ttf = dict(primary="simkai.ttf",family="KaiTi",width=.8,note=5)
        self.shx = dict(primary="gbenor.shx",big="gbcbig.shx",width=.75)

    def test_default(self):
        self.assertEqual((df.resolve().name,df.resolve().width),("gbt_shx",.70))
        self.assertEqual(df.resolve("ttf_fangsong").width,.707)

    def test_aliases(self):
        for token in ("∅","%%c","%%C","Φ","φ","Ø","⌀",r"\U+2205",r"\U+2300",r"{\fgdt;n}"):
            self.assertEqual(eng.sanitize_gb_text(token+"10"),"%%c10")
            self.assertEqual(eng.sanitize_gb_text(token+"10",self.ttf),r"{\fgdt;n}10")

    def test_symbols(self):
        self.assertEqual(eng.sanitize_gb_text("⌴⌵↧%%P%%d−1"),r"{\fgdt;v}{\fgdt;w}{\fgdt;x}±°-1")

    def test_dynamic(self):
        for cfg in (self.ttf,self.shx):
            self.assertEqual(df.dynamic_override("12×⌀<>",df.resolve(cfg)),"12×<>")
            for bad in ("φ20","<> <>","⌀⌀<>","<>%%c"):
                with self.assertRaises(ValueError):
                    df.dynamic_override(bad,df.resolve(cfg))

    def test_files(self):
        for name in ("../bad.ttf",r"folder\bad.ttf","abc.ttc","con.ttf","x;bad.ttf"):
            with self.assertRaises(ValueError):
                df.resolve(dict(self.ttf,primary=name))

    def test_width(self):
        for n in (0,.4,2,float("nan"),float("inf"),True,".7"):
            with self.assertRaises(ValueError):
                df.resolve(dict(self.ttf,width=n))

    def test_height(self):
        for fields in [dict(note=2.5),dict(dimension=3.4),dict(dimension=None)]:
            with self.assertRaises(ValueError):
                df.resolve(dict(self.ttf,**fields))

    def test_ambiguous(self):
        for src in [dict(self.ttf,big="gbcbig.shx"),dict(self.shx,big="gbenor.shx"),
                    dict(self.ttf,unknown=1),dict(self.ttf,family="a;b"),"other"]:
            with self.assertRaises(ValueError):
                df.resolve(src)

    def test_roles(self):
        self.assertEqual(df.roles({"notes":self.ttf})["notes"].note,5)
        for roles in ({"wrong":self.ttf},{"title":self.ttf},{"notes":dict(self.ttf,dimension=5)}):
            with self.assertRaises(ValueError):
                df.roles(roles)

    def test_before_com(self):
        app = MagicMock()
        with self.assertRaises(ValueError):
            eng.GBDrawing(app,font_profile=dict(self.ttf,width=-1))
        app.Documents.Add.assert_not_called()

    def test_readback(self):
        style = NS(FontFile="SIMKAI.TTF",BigFontFile="",Width=.8,Height=0)
        spec = df.resolve(self.ttf)
        df.verify_style(style,spec)
        for change in [dict(FontFile="arial.ttf"),dict(BigFontFile="big.shx"),
                       dict(Width=.75),dict(Height=3.5)]:
            with self.assertRaises(ValueError):
                df.verify_style(NS(**{**vars(style),**change}),spec)

    def test_round_template(self):
        with self.assertRaises(ValueError):
            rl.place(NS(paper="A3",font_profile="custom"),"x",[],[])
        for mode in ("gbt_shx","ttf_fangsong"):
            with patch.object(rl,"plan",return_value=dict(status="NO_LAYOUT")):
                self.assertEqual(rl.place(NS(paper="A3",font_profile=mode),"x",[],[])["status"],"NO_LAYOUT")

    def test_native_prefix(self):
        for mode,expected in (("gbt_shx","%%c"),("ttf_fangsong",r"{\fgdt;n}")):
            obj = NS(Update=lambda:None)
            drawing = NS(_set_layer=lambda layer:None,lettering=df.resolve(mode),
                         ms=NS(AddDimDiametric=lambda *args:obj),_entity_count=0)
            with patch.object(eng,"P",side_effect=lambda *p:p):
                eng.GBDrawing.dim_diametric(drawing,(0,0),5,45,12,1,"8×%%c<>")
            self.assertEqual((obj.TextPrefix,obj.TextOverride),(expected,"8×<>"))

    def test_offset(self):
        self.assertAlmostEqual(df.PITCH_OFFSET["gbt_shx"],2.75,places=6)
        self.assertAlmostEqual(df.PITCH_OFFSET["ttf_fangsong"],3.5727183191,places=6)
        doc = NS(GetVariable=lambda name:0)
        p = dict(a=(115,120),b=(205,120),loc=(160,200),rotation=0,witness=45,value_mm=90)
        obj = NS(TextPosition=(240,202.75),Measurement=90)
        confirm(doc,obj,p,df.PITCH_OFFSET["gbt_shx"])
        with self.assertRaises(ValueError):
            confirm(doc,obj,p,df.PITCH_OFFSET["ttf_fangsong"])

    def test_bridge(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            exe = root/"bin"/"CDRAFT_Plus.exe"
            exe.parent.mkdir()
            exe.touch()
            src = root/"src"
            dest = root/"Fonts"
            for d in (src,dest):
                d.mkdir()
                for fn in caxa_bridge.REQUIRED_SHX_FONTS:
                    (d/fn).write_bytes(b"example")
            def status():
                return caxa_bridge.check_caxa_env(exe,src)
            self.assertTrue(status()["all_shx_identical"])
            (dest/"gbenor.shx").write_bytes(b"changed")
            self.assertFalse(status()["all_shx_identical"])
            (dest/"gbenor.shx").unlink()
            self.assertFalse(status()["all_gbt_shx_ready_in_caxa"])


class Binding(unittest.TestCase):
    def setUp(self):
        self.style = [(2,"GB_FS"),(5,"A"),(3,"gbenor.shx"),(4,"gbcbig.shx"),(41,.7)]
        self.dim = [(2,"GB_DIM"),(340,"A"),(140,3.5)]
        self.text = [(1,"%%c10"),(7,"GB_FS"),(40,3.5)]
        self.norm = NS(normalized=False,space_mode="model_1to1",tables={
            "STYLE":[dict(tags=self.style)],"DIMSTYLE":[dict(tags=self.dim)]},
            entities=[dict(kind="DIMENSION",tags=[(2,"*D1"),(3,"GB_DIM")])],
            blocks={"*D1":[dict(kind="MTEXT",tags=self.text)]})

    def issues(self):
        return [k for k,v in lc.inspect(self.norm,dict(font_profile="gbt_shx"))["issues"]]

    def test_match(self):
        self.assertEqual(self.issues(),[])
        self.assertEqual(rp.template_profile(self.norm),"gbt_shx")
        self.assertTrue(lc.inspect(self.norm,dict(font_profile="ttf_fangsong"))["issues"])

    def test_big(self):
        self.style[3] = (4,"other.shx")
        self.assertIn("FONT_STYLE",self.issues())
        self.assertIsNone(rp.template_profile(self.norm))

    def test_repeat(self):
        self.style.insert(0,(41,1))
        with self.assertRaises(ValueError):
            self.issues()

    def test_dimstyle(self):
        self.dim[1] = (340,"B")
        self.assertIn("FONT_DIMSTYLE",self.issues())

    def test_reference(self):
        self.text[1] = (7,"Standard")
        with self.assertRaises(ValueError):
            self.issues()

    def test_inline(self):
        for token in ("φ",r"{\fgdt;n}",r"{\FArial;20}"):
            self.text[0] = (1,token)
            self.assertIn("FONT_INLINE",self.issues())

    def test_duplicate_kind(self):
        with self.assertRaises(ValueError):
            rp.glyph(dict(tags=[(70,32),(70,163)]),[],[])


class Plotted(unittest.TestCase):
    def setUp(self):
        # Independent quarter-ellipse construction, projected paper coordinates.
        a,b,k = .615,.87,.55228475
        self.ring = [("c",(a,0),(a,b*k),(a*k,b),(0,b)),
                     ("c",(0,b),(-a*k,b),(-a,b*k),(-a,0)),
                     ("c",(-a,0),(-a,-b*k),(-a*k,-b),(0,-b)),
                     ("c",(0,-b),(a*k,-b),(a,-b*k),(a,0))]
        self.bar = [("l",(-.31,-1.31),(.31,1.31))]

    def test_pair(self):
        self.assertTrue(_stroke_pair([self.ring,self.bar],(0,0)))
        for paths in ([],[self.ring],[self.bar],[self.ring,self.ring,self.bar],
                      [self.ring,self.bar,self.bar],[self.ring[:-1],self.bar]):
            self.assertFalse(_stroke_pair(paths,(0,0)))

    def test_vertical(self):
        self.assertFalse(_stroke_pair([self.ring,[("l",(0,-1.31),(0,1.31))]],(0,0)))

    def test_detached(self):
        self.assertFalse(_stroke_pair([self.ring,[("l",(.1,-1.31),(.72,1.31))]],(0,0)))

    def test_broken(self):
        self.ring[0] = ("c",(.615,0),(.615,0),(0,0),(0,.87))
        self.assertFalse(_stroke_pair([self.ring,self.bar],(0,0)))


if __name__ == "__main__":
    unittest.main()
