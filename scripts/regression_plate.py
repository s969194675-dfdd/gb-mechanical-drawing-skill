"""Explicit, independent plate truth and adversarial native dimension records."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import plate_intent as pi
import plate_layout as pl

MODEL = dict(kind="plate", axis="Z", size=[100.,60.,10.],
             holes=[(20.,20.,4.)], sha256="sample")
FRAME = [40,60,260,182]
OUTLINE = "01_粗实线_轮廓"
DIM = "07_尺寸标注"
TRUTH = [("W", (100,160), (200,160), 100, 0, (150,173)),
         ("L", (100,100), (120,120), 20, 0, (110,93)),
         ("H", (200,100), (200,160), 60, 90, (207,130)),
         ("B", (100,100), (120,120), 20, 90, (87,110))]


def entity(kind, tags):
    return {"kind":kind, "tags":list(tags.items())}


class PlateTests(unittest.TestCase):
    def setUp(self):
        self.model = copy.deepcopy(MODEL)
        self.step = Mock(return_value=self.model)
        for p in (patch.object(pi, "_extract", self.step),
                  patch.object(pi,"sha",return_value="sample")):
            p.start()
            self.addCleanup(p.stop)
        self.intent = pi.plate_intent("plate.step", [100,100])
        self.tables = dict(LAYER=[entity("LAYER",{2:s}) for s in (OUTLINE,DIM)],
                           DIMSTYLE=[entity("DIMSTYLE",{2:"GB_DIM",144:1,140:3.5})])
        self.hole = entity("CIRCLE",{8:OUTLINE,10:120,20:120,40:4})
        self.entities = [self.hole]
        corners = [(100,100),(200,100),(200,160),(100,160)]
        for a,b in zip(corners,corners[1:]+corners[:1]):
            self.entities.append(entity("LINE",{8:OUTLINE,10:a[0],20:a[1],11:b[0],21:b[1]}))
        self.blocks = {}
        for h,a,b,value,angle,pos in TRUTH:
            self.entities.append(entity("DIMENSION",{
                5:h,8:DIM,2:"*"+h,3:"GB_DIM",42:value,50:angle,70:32,11:pos[0],21:pos[1],
                13:a[0],23:a[1],14:b[0],24:b[1]}))
            self.blocks["*"+h] = [entity("MTEXT",{8:DIM,1:str(value),40:3.5,10:pos[0],20:pos[1]})]
            axis = int(angle==90)
            cross = 1-axis
            rail = {"W":170,"L":90,"H":210,"B":90}[h]
            def pt(u,v):
                return (v,u) if axis else (u,v)
            def segment(p,q):
                return entity("LINE",{8:DIM,10:p[0],20:p[1],11:q[0],21:q[1]})
            self.change(self.entities[-1],10,pt(b[axis],rail)[0])
            self.change(self.entities[-1],20,pt(b[axis],rail)[1])
            parts = self.blocks["*"+h]
            parts.append(segment(pt(a[axis]+3,rail),pt(b[axis]-3,rail)))
            for anchor,side in ((a,1),(b,-1)):
                x,y = anchor[axis],anchor[cross]
                parts.append(segment(anchor,pt(x,rail+(2 if rail>y else -2))))
                tip = pt(x,rail)
                p,q = pt(x+3*side,rail-.5),pt(x+3*side,rail+.5)
                parts.append(entity("SOLID",{8:DIM,10:p[0],20:p[1],11:q[0],21:q[1],
                                             12:tip[0],22:tip[1],13:tip[0],23:tip[1]}))

    def read(self):
        with patch.object(pi,"read_sheet",return_value=((self.tables,self.entities),self.blocks,{})):
            return pi.audit_plate("plate.step","plate.dxf",[100,100])

    def change(self, target, code, value):
        tags = dict(target["tags"])
        tags[code] = value
        target["tags"] = list(tags.items())

    def test_rank(self):
        r = self.read()
        self.assertEqual((r["status"], r["network"]["rank"]), ("CLEAR_SCOPED",4))
        self.assertEqual(self.step.call_count,2)

    def test_reverse(self):
        e = self.entities[-2]
        self.change(e,24,100)
        self.change(e,23,160)
        self.assertEqual(self.read()["status"],"CLEAR_SCOPED")

    def test_missing(self):
        self.entities.pop()
        self.assertEqual(self.read()["missing"],["Y.low"])

    def test_extra(self):
        d = copy.deepcopy(self.entities[-1])
        self.change(d,5,"Other")
        self.entities.append(d)
        r = self.read()
        self.assertEqual(r["status"],"REVIEW")
        self.assertTrue(r["network"]["duplicates"])

    def test_duplicate_field(self):
        self.entities[-1]["tags"] += [(42,20)]
        self.assertEqual(self.read()["status"],"REVIEW")

    def test_nonfinite_position(self):
        self.change(self.entities[-1],11,"nan")
        r = self.read()
        self.assertEqual(r["status"],"REVIEW")
        self.assertNotIn("xy_mm",r["observations"][-1])

    def test_equivalent_block(self):
        block = self.blocks["*W"]
        arrow = block[-1]
        tags = dict(arrow["tags"])
        for k in (10,20):
            for i,index in enumerate((2,0,1,1)):
                self.change(arrow,k+i,tags[k+index])
        self.change(block[1],10,100)
        self.change(block[1],11,200)
        self.change(block[0],1,r"\A1;100")
        self.assertEqual(self.read()["status"],"CLEAR_SCOPED")
        block[0]["kind"] = "TEXT"
        self.assertEqual(self.read()["status"],"REVIEW")
        block[0]["kind"] = "MTEXT"
        for text in (r"\A1;999",r"\A1;(100)",r"\A1;\A1;100",r"{\fArial;100}"):
            self.change(block[0],1,text)
            self.assertEqual(self.read()["status"],"REVIEW")

    def test_detached(self):
        self.change(self.entities[-4],21,80)
        self.change(self.blocks["*W"][0],20,80)
        self.assertIn("DETACHED_LABEL",self.read()["observations"][0]["issues"])

    def test_compact(self):
        self.change(self.tables["DIMSTYLE"][0],140,2.5)
        for e in self.entities[-4:]:
            t = dict(e["tags"])
            label = self.blocks[t[2]][0]
            vertical = t[50]==90
            k = 10 if vertical else 20
            center = t[k]+(-2.05 if vertical else 2.05)
            self.change(label,40,2.5)
            self.change(label,k,center)
            self.change(e,k+1,center)
        self.assertEqual(self.read()["status"],"CLEAR_SCOPED")

    def test_native_geometry(self):
        for code,bad in ((10,"nan"),(33,"nan"),(20,175)):
            with self.subTest(code=code):
                tags = self.entities[-4]["tags"]
                self.change(self.entities[-4],code,bad)
                self.assertEqual(self.read()["status"],"REVIEW")
                self.entities[-4]["tags"] = tags
        self.blocks["*W"] = self.blocks["*W"][:1]
        self.assertEqual(self.read()["status"],"REVIEW")

    def test_tip_and_size(self):
        self.change(self.blocks["*W"][-1],12,123)
        self.change(self.blocks["*H"][0],40,.001)
        self.assertEqual(self.read()["missing"],["X.size","Y.size"])

    def test_override(self):
        for v in ("999","(20)"," ","(<>)","M20-6H"):
            self.change(self.entities[-1],1,v)
            self.assertEqual(self.read()["status"],"REVIEW")

    def test_block_display(self):
        self.change(self.blocks["*W"][0],1,"101")
        self.assertIn("DISPLAY_MISMATCH",self.read()["observations"][0]["issues"])

    def test_displaced_label(self):
        self.change(self.blocks["*L"][0],10,123)
        self.assertEqual(self.read()["status"],"REVIEW")

    def test_nonprintable(self):
        self.change(self.tables["LAYER"][1],290,0)
        self.assertEqual(self.read()["network"]["rank"],0)

    def test_wrong_scale(self):
        self.change(self.tables["DIMSTYLE"][0],144,.5)
        self.assertEqual(self.read()["status"],"REVIEW")

    def test_missing_geometry(self):
        self.entities.remove(self.hole)
        self.assertEqual(self.read()["status"],"REVIEW")

    def test_shifted_endpoint(self):
        self.change(self.entities[-1],14,121)
        self.assertEqual(self.read()["missing"],["Y.low"])

    def test_grid_identity(self):
        self.model["holes"] = [(20,20,4),(60,20,4),(20,50,4),(60,50,4)]
        one = pi.plate_intent("a",[100,100])
        self.model["holes"].reverse()
        two = pi.plate_intent("b",[90,90],2.)
        self.assertEqual([r["id"] for r in one["features"]],[r["id"] for r in two["features"]])
        self.assertEqual(len(one["dimensions"]),6)
        self.assertEqual(two["features"][0]["center"],[100,100])

    def test_incomplete_grid(self):
        self.model["holes"].append((60.,40.,4.))
        with self.assertRaises(ValueError):
            pi.plate_intent("a",[1,2])

    def test_precision(self):
        self.model["size"][0]=123.456
        with self.assertRaises(ValueError):
            pi.plate_intent("a",[1,2])

    def test_measured(self):
        m = Mock(return_value=(6.,3.5))
        result = pl.plan(self.intent,FRAME,[],measure=m)
        self.assertEqual(result["status"],"OK")
        self.assertEqual(result["text_sizes"]["20"],[6.,3.5])
        self.assertEqual(m.call_count,3)
        self.assertEqual(len(result["placements"]),4)

    def test_avoid(self):
        r = pl.plan(self.intent,FRAME,[[144,169,156,171]])
        self.assertEqual(r["status"],"OK")
        self.assertGreater(r["placements"][0]["loc"][1],171.8)

    def test_no_escape(self):
        r = pl.plan(self.intent,FRAME,[[142,161,158,185]])
        self.assertEqual((r["status"],r["placements"]),("NO_LAYOUT",[]))

    def test_budget(self):
        r = pl.plan(self.intent,FRAME,[],budget=1)
        self.assertEqual(r["status"],"BUDGET")
        self.assertLessEqual(r["explored"],1)

    def test_bad_size(self):
        for v in (0,False,float("nan"),-1):
            with self.assertRaises(ValueError):
                pl.plan(self.intent,FRAME,[],measure=lambda *_:(v,3.5))

    def test_no_partial_emit(self):
        draw = SimpleNamespace(dim_txt=3.5,dim_gap=1.,dim_exe=2.5,dim_asz=3.,
                               measure_dimension_text=lambda *_:(4.,3.5),dim_linear=Mock())
        result = pl.place(draw,"a",[100,100],FRAME,[FRAME])
        self.assertEqual(result["status"],"NO_LAYOUT")
        draw.dim_linear.assert_not_called()


if __name__ == "__main__":
    unittest.main()
