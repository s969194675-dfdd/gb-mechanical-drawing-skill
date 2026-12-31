"""Independent paper geometry and adversarial layout controls (no OCP or COM)."""
import math
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from shapely.geometry import Polygon, box

import round_layout as rl
from round_dimensions import _assign, _pitch_axis, _pitch_value, _bound_dimensions
from sheet_solver import _search


def geometry(n=4):
    def target(key,d,x=160,y=120):
        return dict(id=key,diameter=d,center=[x,y])
    points = [(160+45*math.cos(t),120+45*math.sin(t))
              for t in ((j+.5)*math.tau/n for j in range(n))]
    return dict(outer=[target("disk",130)],center=[target("hub",28)],
                member=[target(str(j),10,*p) for j,p in enumerate(points)],
                pitch=[target("group",90)],thickness=[target("disk",14)])


def run(zones=(),budget=20000,n=4):
    return rl._layout(geometry(n),[95,215,225,229],1,zones,budget)


class ExternalPitch(unittest.TestCase):
    def valid(self, *, gap=True, font="GB_FS", delta=0, rail=40):
        y = rail+3.5727183191+delta
        entity = dict(tags=[(1,"%%c<>"),(10,205),(20,rail),(11,160),(21,y),
                            (13,115),(23,120),(14,205),(24,120),(42,90)])
        label = dict(kind="MTEXT",tags=[(7,font),(1,"%%c90"),(40,3.5),(10,160),(20,y)])
        style = [(140,3.5)]+([(147,1)] if gap else [])
        # Isolate annotation semantics. Printed strokes are tested separately.
        with patch("round_dimensions._dimension_ink",return_value=True):
            return _pitch_value(entity,[label],style,0,geometry()["pitch"][0],65,{})

    def test_valid(self):
        self.assertTrue(self.valid())

    def test_gap(self):
        self.assertFalse(self.valid(gap=False))

    def test_font(self):
        self.assertFalse(self.valid(font="Standard"))

    def test_detached(self):
        self.assertFalse(self.valid(delta=.1))

    def test_inside(self):
        self.assertFalse(self.valid(rail=60))

    def test_references(self):
        dims = {"A":dict(tags=[(2,"*D1"),(3,"S")]),"B":dict(tags=[(2,"*D2")]),
                "C":dict(tags=[(2,"*D2"),(3,"S")]),"D":dict(tags=[(2,"*D3"),(3,"S")])}
        norm = SimpleNamespace(blocks={"*D2":[1],"*D3":[1]})
        issues = []
        def native(e,n,s,o,refs,layers):
            return refs[dict(e["tags"])[2]]==1
        with patch("round_dimensions.native._native",side_effect=native):
            bound = _bound_dimensions(dims,norm,{"S":[]},{},{},lambda *row:issues.append(row))
        self.assertEqual(list(bound),["D"])
        self.assertEqual(issues,[("MISSING_DIMENSION_BLOCK","A"),("MISSING_DIMENSION_STYLE","B"),
                                 ("NATIVE_DIMENSION","C")])


class Joint(unittest.TestCase):
    def test_joint(self):
        result = run()
        self.assertEqual(result["status"],"OK")
        p = result["placements"]
        self.assertEqual(set(p),set(geometry()))
        self.assertEqual((p["pitch"]["a"],p["pitch"]["b"]),((115,120),(205,120)))
        self.assertEqual(p["pitch"]["override"],"%%c<>")
        self.assertEqual(p["member"]["override"],"4×<>")
        self.assertGreaterEqual(abs(math.remainder(p["outer"]["angle"]-p["center"]["angle"],180)),20)

    def test_repeat(self):
        self.assertEqual(run(),run())

    def test_side(self):
        zones = [(78,22,224,49),(230,205,305,240)]
        p = run(zones)["placements"]
        self.assertIn("pitch",p)
        self.assertTrue(p["pitch"]["vertical"])
        self.assertLess(p["thickness"]["loc"][0],95)
        for row in p.values():
            for zone in zones:
                self.assertGreaterEqual(Polygon(row["envelope"]).distance(box(*zone)),.8)

    def test_switch_member(self):
        zones = [(230,128,290,200),(127,189,193,210)]
        for n in (4,8,10,12):
            p = run(zones,n=n)["placements"]
            self.assertIn("member",p)
            self.assertNotEqual(p["member"]["anchor"],run(n=n)["placements"]["member"]["anchor"])

    def test_cross_blocks_previous_route(self):
        # The former six-hole solution cut the extended local centre marks.
        result = run([(230,128,290,200),(127,189,193,210)],n=6)
        self.assertEqual(result["status"],"NO_LAYOUT")
        self.assertEqual(result["candidates"]["pitch"],0)
        self.assertFalse(result["placements"])

    def test_witness_width(self):
        from shapely.geometry import Point
        # Ø90 at (160,120), vertical witness at x=115. A fallback route
        # could otherwise mask an incorrectly thick conventional witness.
        _,ink,_ = next(rl._linear("pitch",geometry(6)["pitch"][0],
                                  (115,120),(205,120),(160,40),False))
        self.assertAlmostEqual(ink.distance(Point(114,80)),.875)
        result = run(n=4)
        self.assertEqual(result["status"],"OK")
        self.assertNotIn("witness",result["placements"]["pitch"])

    def test_budget(self):
        self.assertEqual(run(budget=1)["status"],"LIMIT")
        self.assertFalse(run(budget=4)["placements"])

    def test_obstacle(self):
        self.assertEqual(run([(175,129,177,130)])["status"],"NO_LAYOUT")

    def test_title(self):
        groups = geometry()
        for row in groups.values():
            for t in row:
                t["center"][0] += 120
        a = rl._layout(groups,[215,215,345,229],1,[(40,60,70,100)],1000)
        self.assertEqual(a["status"],"NO_LAYOUT")

    def test_frame(self):
        self.assertFalse(rl._layout(geometry(),[95,276,225,290],1,[],1000)["placements"])

    def test_thin(self):
        self.assertEqual(rl._layout(geometry(),[95,215,225,220],1,[],1000)["status"],"NO_LAYOUT")

    def test_invalid(self):
        for z in [[(1,1,1,2)],[(1,2,3,float("inf"))],[(False,0,1,2)]]:
            with self.assertRaises(ValueError):
                run(z)
        for b in (False,0,-1,1.2):
            with self.assertRaises(ValueError):
                run(budget=b)

    def test_search(self):
        def conflict(a,i,b,j):
            return (i!=j if a=="a" else i==j==0)
        res = _search({k:[0,1] for k in "abc"},conflict,20)
        self.assertEqual(res["chosen"],dict(a=1,b=1,c=1))
        self.assertGreater(res["explored"],3)

    def test_no_write(self):
        d = SimpleNamespace(paper="A3",font_profile="ttf_fangsong")
        for status in ("NO_LAYOUT","LIMIT"):
            with patch.object(rl,"plan",return_value=dict(status=status)):
                self.assertEqual(rl.place(d,"x",[],[])["status"],status)

    def test_revision(self):
        from drawing_fonts import resolve
        d = SimpleNamespace(paper="A3",font_profile="ttf_fangsong",font_roles={},
                            lettering=resolve("ttf_fangsong"),dim_txt=3.5,
                            doc=SimpleNamespace(GetVariable=lambda name:1))
        with patch.object(rl,"plan",return_value=dict(status="OK",source_sha256="old",scale=1,
                                                      placements={})),patch.object(rl,"sha",return_value="new"), \
                patch("drawing_fonts.verify_document") as verify:
            with self.assertRaisesRegex(ValueError,"STEP changed"):
                rl.place(d,"x",[],[])
            verify.assert_not_called()

    def test_template(self):
        d = SimpleNamespace(paper="A4",font_profile="ttf_fangsong")
        with patch.object(rl,"plan",return_value=dict(status="LIMIT")):
            with self.assertRaises(ValueError):
                rl.place(d,"x",[],[])

    def test_shifted(self):
        p = geometry()["pitch"][0]
        self.assertIsNone(_pitch_axis({13:115,23:121,14:205,24:121},p,1))

    def test_angle(self):
        self.assertIsNone(_pitch_axis({13:115,23:120,14:205,24:120,50:90},geometry()["pitch"][0],1))

    def test_scaled(self):
        t = {13:160,23:210,14:160,24:30,50:90}
        self.assertEqual(_pitch_axis(t,geometry()["pitch"][0],2),1)
        self.assertIsNone(_pitch_axis(t,geometry()["pitch"][0],1))

    def test_duplicate(self):
        linear = dict(tags=[(70,32),(13,115),(23,120),(14,205),(24,120)])
        direct = dict(tags=[(70,35),(10,115),(20,120),(15,205),(25,120)])
        g = geometry()
        del g["thickness"]
        by_role,unknown = _assign({"a":linear,"b":direct},g,1)
        self.assertEqual((len(by_role["pitch"]),unknown),(2,[]))


if __name__=="__main__":
    unittest.main()
