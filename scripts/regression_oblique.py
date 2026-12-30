"""Known-answer controls for native oblique pitch dimensions, without OCP or CAD."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import oblique_pitch as ob
import round_layout as rl
from round_dimensions import _oblique_value, _assign
from regression_round_layout import geometry, run


def record(kind,points):
    tags = [(code,number) for i,p in enumerate(points)
            for code,number in ((10+i,p[0]),(20+i,p[1]))]
    return dict(kind=kind,tags=tags)


class Witness(unittest.TestCase):
    def setUp(self):
        # Horizontal Ø90, origin (160,120), two parallel 45° witnesses.
        self.targets = geometry(8)
        del self.targets["thickness"]
        self.entity = dict(tags=[(1,"%%c<>"),(10,285),(20,200),(11,240),(21,203.5727183191),
                                 (13,115),(23,120),(14,205),(24,120),(42,90),(70,32)])
        self.block = [
            record("LINE",[(115,120),(197.5,202.5)]),
            record("LINE",[(205,120),(287.5,202.5)]),
            record("LINE",[(198,200),(282,200)]),
            record("SOLID",[(198,200.5),(198,199.5),(195,200),(195,200)]),
            record("SOLID",[(282,200.5),(282,199.5),(285,200),(285,200)]),
            dict(kind="MTEXT",tags=[(7,"GB_FS"),(1,"%%c90"),(40,3.5),(10,240),(20,203.5727183191)])]

    def valid(self):
        return _oblique_value(self.entity,self.block,[(140,3.5),(147,1)],self.targets,1)

    def test_exact(self):
        self.assertTrue(self.valid())
        assigned,unknown = _assign({"P":self.entity},self.targets,1)
        self.assertEqual((assigned["pitch"][0][0],unknown),("P",[]))

    def test_moved_datums(self):
        self.entity["tags"] += [(23,121),(24,121)]
        self.assertFalse(self.valid())

    def test_rotation(self):
        self.entity["tags"].append((50,5))
        self.assertFalse(self.valid())

    def test_code(self):
        self.entity["tags"].append((52,45))
        self.assertTrue(self.valid())
        self.entity["tags"][-1]=(52,135)
        self.assertFalse(self.valid())

    def test_bad_arm(self):
        self.block[0] = record("LINE",[(115,120),(197.7,202.5)])
        self.assertFalse(self.valid())

    def test_rail(self):
        self.block[2] = record("LINE",[(198,200),(281,200)])
        self.assertFalse(self.valid())

    def test_tip(self):
        self.block[3]["tags"].append((12,194))
        self.assertFalse(self.valid())

    def test_missing(self):
        for index in range(5):
            item = self.block.pop(index)
            self.assertFalse(self.valid())
            self.block.insert(index,item)

    def test_wrong_value(self):
        self.entity["tags"].append((42,91))
        self.assertFalse(self.valid())

    def test_station(self):
        self.entity["tags"].append((11,235))
        self.block[-1]["tags"].append((10,235))
        self.assertFalse(self.valid())

    def test_hole(self):
        self.targets["member"][0]["center"] = [130,135]
        self.assertFalse(self.valid())

    def test_margin(self):
        self.targets["member"][0]["center"] = [130,135+5.92*math.sqrt(2)]
        self.assertFalse(self.valid())

    def test_too_close(self):
        self.targets["outer"][0]["diameter"] = 161
        self.assertFalse(self.valid())

    def test_dense(self):
        result = run(n=8)
        self.assertEqual(result["status"],"OK")
        self.assertIn("witness",result["placements"]["pitch"])

    def test_arm_width(self):
        from shapely.geometry import Point
        p,ink,_ = next(ob.choices(geometry(8),(160,120),65,1))
        # First arm runs from (115,120) to (32.5,37.5).
        self.assertEqual((p["rotation"],p["witness"]),(0,45))
        self.assertAlmostEqual(ink.distance(Point(96,100)),math.sqrt(.5)-.125)

    def test_first_choice(self):
        with patch.object(ob,"choices",side_effect=AssertionError("unexpected fallback")):
            self.assertEqual(run(n=4)["status"],"OK")

    def test_double_digits(self):
        for n in (10,12):
            item = run(n=n)
            self.assertEqual(item["status"],"OK")
            member = item["placements"]["member"]
            self.assertEqual(member["override"],f"{n}×<>")
            self.assertEqual(item["placements"]["pitch"]["tilt"],54 if n==10 else 45)
        # The original 36 degree option must still be tried first.
        self.assertEqual(next(ob.choices(geometry(10),(160,120),65,1))[0]["tilt"],36)

    def test_member_envelope(self):
        pts = run(n=8)["placements"]["member"]["envelope"]
        self.assertAlmostEqual(math.dist(pts[1],pts[2]),15)

    def test_switch_six(self):
        self.assertEqual(run(n=6)["placements"]["pitch"].get("tilt"),55)

    def test_steep(self):
        g = geometry(12)
        for j,m in enumerate(g["member"]):
            t = math.radians(7.5+30*j)
            m["center"] = [160+45*math.cos(t),122+45*math.sin(t)]
        for role in ("center","outer","pitch"):
            g[role][0]["center"] = [160,122]
        item = rl._layout(g,[95,228,225,244],1,[],20000)
        self.assertEqual(item["status"],"OK")
        p = item["placements"]["pitch"]
        self.assertEqual(p["tilt"],59.5)
        self.assertAlmostEqual(math.dist((160,122),p["loc"]),77)
        self.assertLess(2.5/math.cos(math.radians(p["tilt"])),5)

    def test_normal_first(self):
        g = geometry(4)
        for row,point in zip(g["member"],[(205,120),(160,165),(115,120),(160,75)]):
            row["center"] = point
        result = rl._layout(g,[95,215,225,229],1,[],1000)
        self.assertEqual(result["status"],"OK")
        self.assertEqual(result["placements"]["pitch"]["tilt"],0)

    def test_unknown_count(self):
        self.assertEqual(list(ob.choices(geometry(7),(160,120),65,1)),[])

    def test_no_shift(self):
        p = dict(a=(115,120),b=(205,120),loc=(160,200),rotation=0,witness=45,value_mm=90)
        obj = SimpleNamespace(Measurement=90,TextPosition=(240,203.5727183191,0))
        doc = SimpleNamespace(GetVariable=lambda name:0)
        ob.confirm(doc,obj,p)
        obj.TextPosition = (160,203.5727183191,0)
        with self.assertRaises(ValueError):
            ob.confirm(doc,obj,p)

    def test_vertical_keepouts(self):
        zones = [(100,199,110,211),(100,31,110,43),(210,199,220,211),
                 (210,31,220,43),(237,174,253,191)]
        result = rl._layout(geometry(8),[95,261,225,277],1,zones,20000)
        self.assertEqual(result["status"],"OK")
        p = result["placements"]["pitch"]
        self.assertEqual((p["rotation"],p["witness"]),(90,135))
        self.assertEqual(p["loc"],(80,120))
        xs = [x for x,y in p["envelope"]]
        self.assertAlmostEqual(min(xs),72.5)
        self.assertAlmostEqual(max(xs),80.25)

    def test_vertical_offset(self):
        p = dict(a=(160,75),b=(160,165),loc=(80,120),rotation=90,witness=135,value_mm=90)
        doc = SimpleNamespace(GetVariable=lambda name:0)
        obj = SimpleNamespace(Measurement=90,TextPosition=(76.4272816809,200,0))
        ob.confirm(doc,obj,p)
        for x in (83.5727183191,76.4,80):
            obj.TextPosition = (x,200,0)
            with self.assertRaises(ValueError):
                ob.confirm(doc,obj,p)

    def test_vertical_block(self):
        # Rotate the known horizontal block about (160,120) by +90 degrees.
        for item in [self.entity,*self.block]:
            tags = dict(item["tags"])
            for k in range(10,16):
                if k in tags:
                    tags[k],tags[k+10] = 280-tags[k+10],tags[k]-40
            item["tags"] = list(tags.items())
        self.entity["tags"].append((50,90))
        self.assertTrue(self.valid())
        for part,code in ((self.entity,11),(self.block[-1],10)):
            part["tags"] = [(k,83.5727183191 if k==code else v) for k,v in part["tags"]]
        self.assertFalse(self.valid())

    def test_linear_pitch_box(self):
        f = self.targets["pitch"][0]
        _,_,text = next(rl._linear("pitch",f,(115,120),(205,120),(160,40),False))
        self.assertEqual(text.bounds,(153.5,39.75,166.5,47.5))

    def test_blocked(self):
        self.assertEqual(run([(25,5,415,292)],n=8)["status"],"NO_LAYOUT")
        self.assertEqual(run(n=8,budget=1)["status"],"LIMIT")

    def test_ucs(self):
        draw = SimpleNamespace(doc=SimpleNamespace(GetVariable=lambda _:0))
        with self.assertRaises(ValueError):
            ob.emit(draw,{},1)


class MarkEvidence(unittest.TestCase):
    def check(self,distance=1.06,weight=25,drop=False,style=25,visible=True,printed=True):
        import pitch_marks as pm
        center = pm.CENTER
        dim = "07_尺寸标注"
        def line(layer,a,b,width):
            e = record("LINE",[a,b])
            e["tags"] += [(8,layer),(48,.25),(370,width)]
            return e
        layers = {center:dict(ltype="CENTER2",printable=visible),
                  dim:dict(ltype="CONTINUOUS",printable=True)}
        axes = [line(center,(-8,0),(8,0),weight),line(center,(0,-8),(0,8),weight)]
        if drop:
            axes.pop()
        snapshot = SimpleNamespace(layers=layers,normalized=SimpleNamespace(entities=axes))
        arm = line(dim,(8+distance,-15),(8+distance,15),style)
        marks = [dict(center=[0,0],diameter=10)]
        with patch.object(pm,"printed_axes",return_value=None),patch.object(pm,"_marked",return_value=printed):
            return pm.check_marks(snapshot,None,arm,[arm],marks,1)

    def test_widths(self):
        self.assertEqual(self.check(),[])
        self.assertIn("PITCH_CROSS_GAP",self.check(1.04))
        self.assertIn("PITCH_CROSS_GAP",self.check(-1))

    def test_missing_cross(self):
        self.assertIn("MEMBER_CROSS",self.check(drop=True))

    def test_lineweight(self):
        self.assertIn("MEMBER_CROSS",self.check(weight=50))
        self.assertIn("PITCH_WEIGHT",self.check(style=13))

    def test_hidden(self):
        self.assertIn("MEMBER_CROSS",self.check(visible=False))

    def test_missing_print(self):
        self.assertIn("MEMBER_CROSS_PRINT",self.check(printed=False))

    def test_end_strokes(self):
        from pitch_marks import _marked
        ink = SimpleNamespace(at=lambda *args:True)
        runs = [((x,0),(y,0)) for x,y in [(-8,-5),(-2,2),(5,8)]]
        def valid(s):
            return _marked((s,ink),1,(-8,0),(8,0))
        self.assertTrue(valid(runs))
        for j in range(3):
            self.assertFalse(valid(runs[:j]+runs[j+1:]))
        self.assertFalse(valid([((-8,0),(8,0))]))



class Lettering(unittest.TestCase):
    def setUp(self):
        from gb_spec import GB_DIAM
        self.sign = GB_DIAM
        self.tags = [(70,163),(1001,"ACAD"),(1000,"DSTYLE"),(1070,3),(1000,GB_DIAM+"<>")]
        self.label = [(7,"GB_FS"),(1,"8×"+GB_DIAM+"10"),(10,0),(20,0),(40,3.5)]
        self.text = [dict(font=font,text=text,color=0) for font,text in
                     (("FangSong","8×"),("GDT","n"),("FangSong","10"))]
        self.line = dict(spans=self.text,bbox=[-8,95,8,105],dir=(1,0))
        self.page = SimpleNamespace(rotation=0,rect=SimpleNamespace(height=100),
            get_text=lambda *a,**k:dict(blocks=[dict(lines=[self.line])]))

    def check(self):
        from round_print import glyph
        return glyph(dict(tags=self.tags),[dict(kind="MTEXT",tags=self.label)],[self.page])

    def test_prefix(self):
        self.assertTrue(self.check())
        self.tags[-2] = (1070,4)
        self.assertFalse(self.check())

    def test_rotated_page(self):
        self.page.rotation = 90
        self.assertFalse(self.check())

    def test_duplicate_font(self):
        self.label.insert(0,(7,"Standard"))
        with self.assertRaisesRegex(ValueError,"ambiguous repeated DXF field"):
            self.check()

    def test_duplicate_gap(self):
        from plate_complete import _diameter
        entity = dict(tags=[(3,"GB_DIM"),(10,0),(20,0),(15,10),(25,0)])
        with self.assertRaisesRegex(ValueError,"ambiguous repeated DXF field"):
            _diameter(None,None,entity,[],10,1,{"GB_DIM":[(147,2),(147,1)]},gdt=True)

    def test_diameter_label(self):
        for token in ("φ","∅","Ø","%%c",self.sign+self.sign):
            self.label[1] = (1,"8×"+token+"10")
            self.assertFalse(self.check())

    def test_pdf_font(self):
        self.assertTrue(self.check())
        self.text[1]["font"] = "FangSong"
        self.assertFalse(self.check())

    def test_substitution(self):
        self.text[1]["text"] = "φ"
        self.assertFalse(self.check())

    def test_hidden_glyph(self):
        self.text[1]["alpha"] = 0
        self.assertFalse(self.check())

    def test_height(self):
        self.label[-1] = (40,2.5)
        self.assertFalse(self.check())

    def test_station(self):
        self.line["bbox"] = [14,95,30,105]
        self.assertFalse(self.check())

    def test_text_style(self):
        from round_print import template_font
        tags = [(2,"GB_FS"),(3,"simfang.ttf"),(41,.707)]
        norm = SimpleNamespace(tables={"STYLE":[dict(tags=tags)]})
        self.assertTrue(template_font(norm))
        tags[1] = (3,"arial.ttf")
        self.assertFalse(template_font(norm))

    def test_separation(self):
        from round_print import separated
        import fitz
        for i,span in enumerate(self.text):
            span["start"] = 6*i
        def rect(direction,span):
            x = span["start"]
            return [fitz.Point(x,0),fitz.Point(x+5,1)]
        with patch.object(fitz,"recover_quad",rect):
            self.assertTrue(separated(self.line))
            self.text[-1]["start"] = 7
            self.assertFalse(separated(self.line))
            self.text[-1]["start"] = 4
            self.assertFalse(separated(self.line))

    def test_actual_layer(self):
        from round_print import _toggle,LAYER
        import fitz
        with fitz.open() as doc:
            page = doc.new_page()
            layer = doc.add_ocg(LAYER)
            page.draw_line((1,1),(15,20))
            page.draw_line((30,10),(40,20),oc=layer)
            paths = page.get_drawings()
            self.assertEqual(len(paths),2)
            self.assertTrue(_toggle(doc,paths,{1}))
            self.assertFalse(_toggle(doc,paths,{0}))
            self.assertFalse(_toggle(doc,paths,{0,1}))



if __name__=="__main__":
    unittest.main()
