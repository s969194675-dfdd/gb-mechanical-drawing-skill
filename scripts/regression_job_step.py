"""Synthetic machining inputs, never CAD documents or production answers."""
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from regression_passages import cylinder, cut
from regression_job import sample
import drawing_job as job
from section_probe import probe
from job_review import targets


def make(folder, d=130,t=16,b=28,n=8,pcd=90,h=10,phase=22.5,shift=(0,0,0),fault=None):
    folder.mkdir()
    x,y,z=shift
    body=cylinder(shift,(0,0,1),d/2,t)
    holes=[(x,y,b)] if b else []
    for i in range(n):
        theta=math.radians(phase+360*i/n+(1 if i==0 and fault=="unequal" else 0))
        holes.append((x+pcd*math.cos(theta)/2,y+pcd*math.sin(theta)/2,h))
    for i,(u,v,q) in enumerate(holes):
        base=z+t/2 if i==1 and fault=="blind" else z-1
        body=cut(body,cylinder((u,v,base),(0,0,1),q/2,t+2))
    src=folder/"part.step"
    writer=STEPControl_Writer()
    assert writer.Transfer(body,STEPControl_AsIs)==IFSelect_RetDone
    assert writer.Write(str(src))==IFSelect_RetDone
    path=folder/"job.json"
    path.write_text(json.dumps(sample()),"utf8")
    return path


class Plans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root=Path(folder.name)
        cls.path=make(cls.root/"a")
        cls.source=cls.path.with_name("part.step")
        cls.base=job.execute(cls.path,"plan")

    def test_nominal(self):
        self.assertEqual(self.base["planning"],"READY")
        sizes=self.base["section_probe"]["sizes"]
        self.assertEqual(set(sizes),{"outer","center","member","pitch","thickness"})
        for name,value in dict(outer=130,center=28,member=10,pitch=90,thickness=16).items():
            self.assertAlmostEqual(sizes[name],value,5)
        self.assertEqual(self.base["layout"]["placements"]["member"]["override"],"8×<>")

    def test_columns(self):
        self.assertEqual(len(self.base["recording"]["columns"]),5)
        self.assertEqual(len(self.base["recording"]["walls"]),10)

    def test_replay(self):
        self.assertEqual(self.base,job.execute(self.path,"plan"))

    def test_shift(self):
        p=job.execute(make(self.root/"b",shift=(47.625,-26.25,-17.5)),"plan")
        self.assertNotEqual(self.base["source_sha256"],p["source_sha256"])
        self.assertEqual(self.base["recording"]["views"],p["recording"]["views"])

    def test_shared_loss(self):
        m,inv=job.analyze(self.source)
        victim=m["center_bore"]["id"]
        inv["bores"]=[row for row in inv["bores"] if row["id"]!=victim]
        m["center_bore"]=None
        with patch.object(job,"analyze",return_value=(m,inv)):
            result=job.execute(self.path,"plan")
        self.assertEqual(result["planning"],"REVIEW")
        self.assertIn("DIMENSION_SET",result["section_probe"]["issues"])
        self.assertIn("CIRCLE_SET",result["section_probe"]["issues"])

    def test_limits(self):
        with patch("round_layout._from_snapshot",return_value=dict(status="LIMIT",explored=1,candidates={})):
            result=job.execute(self.path,"plan")
        self.assertEqual(result["planning"],"LIMIT")
        self.assertNotIn("recording",result)

    def test_reextract(self):
        cfg,features,frame,sizes=targets(self.source,self.base["views"])
        self.assertEqual(len(cfg["through_holes"]),9)
        self.assertEqual(len(features),9)
        self.assertEqual(frame,[95,228,225,244])
        self.assertEqual(sizes["outer"],130)


def study(name,params,expected):
    def check(self):
        path=make(self.root/name,**params)
        if expected=="BLOCKED":
            with self.assertRaises(ValueError):job.execute(path,"plan")
            return
        result=job.execute(path,"plan")
        self.assertEqual(result["planning"],expected)
        if expected=="READY":
            self.assertEqual(result["section_probe"]["issues"],[])
            if name in ("large","oblique"):
                self.assertEqual(result["attempts"][0]["status"],"NO_LAYOUT")
                self.assertEqual(result["attempts"][-1]["status"],"OK")
            if name=="oblique":
                self.assertAlmostEqual(result["layout"]["placements"]["pitch"]["rotation"],-30)
        else:
            self.assertEqual(result["reason"],"A3_HEIGHT_BOUND")
    setattr(Plans,"test_"+name,check)


study("large",dict(d=190,t=20,b=40,pcd=140,h=12),"READY")
study("oblique",dict(d=210,t=22,b=40,n=6,pcd=155,h=14,phase=0),"READY")
study("plain",dict(b=0,n=0),"READY")
study("hub",dict(n=0),"READY")
study("ring",dict(b=0),"READY")
study("oversize",dict(d=260,pcd=180),"NO_LAYOUT")
study("blind",dict(fault="blind"),"BLOCKED")
study("incomplete",dict(n=2),"BLOCKED")
study("unequal",dict(fault="unequal"),"BLOCKED")


def damaged(name,change,rule):
    def check(self):
        record=copy.deepcopy(self.base)
        change(record)
        self.assertIn(rule,probe(self.source,record)["issues"])
    setattr(Plans,"test_"+name,check)


for key,attr,value,rule in [
    ("member","override","7×<>","COUNT"),("member","center",[0,0],"ANCHOR"),
    ("member","radius",7,"MEMBER_VALUE"),("center","radius",16,"CENTER_VALUE"),
    ("outer","value_mm",140,"OUTER_VALUE"),("pitch","value_mm",92,"PITCH_VALUE"),
    ("thickness","value_mm",18,"THICKNESS_VALUE")]:
    damaged(key+"_"+attr,lambda p,k=key,a=attr,v=value:p["layout"]["placements"][k].update({a:v}),rule)
for role in ["member","outer","center","pitch","thickness"]:
    damaged("omit_"+role,lambda p,k=role:p["layout"]["placements"].pop(k),"DIMENSION_SET")
for kind,layer,rule in [("circle","01","CIRCLE_SET"),("circle","04","PITCH_CIRCLE"),
                         ("line","03","WALLS"),("line","04","CENTERS"),("poly","01","FRONT")]:
    for duplicate in [True,False]:
        def change(p,k=kind,l=layer,dup=duplicate):
            ops=p["recording"]["views"]
            op=next(o for o in ops if o[0]==k and o[3].startswith(l))
            if dup:
                ops.append(op)
            else:
                ops.remove(op)
        damaged(("add_" if duplicate else "delete_")+kind+layer,change,rule)
damaged("shift_view",lambda p:p["views"][1]["offset"].__setitem__(0,161),"VIEW_BINDING")
damaged("reverse_view",lambda p:p["views"][1]["offset"].__setitem__(1,20),"VIEW_ORDER")


class Joint(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def disk(self,diameter,thickness,phase):
        return make(self.root/"disk",d=diameter,t=thickness,n=6,b=40,pcd=155,h=14,
                    phase=phase,shift=(13.25,-50.5,17))

    def test_tight(self):
        p=job.execute(self.disk(216,24,0),"plan")
        self.assertEqual(p["planning"],"READY")
        self.assertAlmostEqual(p["views"][1]["offset"][1]+17+24,285.45)
        self.assertEqual(p["rotation_z"],22.5)
        self.assertEqual(p["layout"]["placements"]["pitch"]["tilt"],0)
        self.assertTrue(all(a["status"]=="NO_LAYOUT" for a in p["attempts"][:-1]))

    def test_turn(self):
        q=self.disk(210,22,15)
        p=job.execute(q,"plan")
        self.assertEqual(p["planning"],"READY")
        self.assertEqual(p.get("rotation_z"),-15)
        self.assertEqual(p["section_probe"]["front_axes"],5)
        p["rotation_z"]=15
        self.assertIn("CIRCLE_SET",probe(q.with_name("part.step"),p)["issues"])

    def test_no_rotation(self):
        with patch("job_orientation.rotations",return_value=[]):
            p=job.execute(self.disk(210,22,15),"plan")
        self.assertEqual(p["planning"],"NO_LAYOUT")
        self.assertEqual(p["reason"],"PROJECTED_AXIS_CONFLICT")

    def test_lock(self):
        p=self.disk(210,22,15)
        for policy in ("fixed","y_down"):
            p.write_text(json.dumps(dict(sample(),view_policy=policy)),encoding="utf8")
            result=job.execute(p,"plan")
            self.assertEqual(result["planning"],"NO_LAYOUT")
            self.assertEqual(result["attempts"],[])
            self.assertEqual(result["reason"],"PROJECTED_AXIS_CONFLICT")

    def test_cardinal(self):
        p=make(self.root/"small",d=144,b=40,n=6,pcd=100,phase=0)
        for policy,angle in (("x_up",90),("x_down",-90),("fixed",0),("y_down",180)):
            p.write_text(json.dumps(dict(sample(),view_policy=policy)),encoding="utf8")
            result=job.execute(p,"plan")
            self.assertEqual(result["planning"],"READY")
            self.assertEqual(result.get("rotation_z",0),angle)
            self.assertEqual({q.get("rotation_z",0) for q in result["attempts"]},{angle})

    def test_turn_reject(self):
        with self.assertRaisesRegex(ValueError,"invalid round orientation"):
            from review_sheet import validate_checks
            validate_checks(dict(rotation_z=1,round_dimensions=True,
                                 plate_complete=dict(origin=[0,0],bind_view="top"),views=[]))


def plate(folder,points,blind=False,width=114,height=76):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    body=BRepPrimAPI_MakeBox(gp_Pnt(15,-42,7),width,height,16).Shape()
    for x,y,*size in points:
        body=cut(body,cylinder((x+15,y-42,12 if blind else 6),(0,0,1),size[0] if size else 5,20))
    writer=STEPControl_Writer()
    assert writer.Transfer(body,STEPControl_AsIs)==IFSelect_RetDone
    assert writer.Write(str(folder/"part.step"))==IFSelect_RetDone
    p=folder/"job.json"
    job.save(p,dict(sample(),template="plate"))
    return p


class Plates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path=plate(Path(temp.name),[(24,20),(24,56),(90,20),(90,56)])
        cls.base=job.execute(cls.path,"plan")

    def test_four(self):
        p=self.base
        self.assertEqual(p["planning"],"READY")
        self.assertEqual(p["layout"]["placements"]["member"]["override"],"4×<>")
        self.assertEqual(p["section_probe"]["sizes"],
                         {"X.size":114,"X.low":24,"X.high":24,"Y.size":76,"Y.low":20,
                          "Y.high":20,"thickness":16,"member":10})
        self.assertIn("plate_complete",p["required_checks"])
        self.assertNotIn("round_dimensions",p["required_checks"])

    def test_budget(self):
        with patch("job_plate.layout",return_value=dict(status="BUDGET")):
            p=job.execute(self.path,"plan")
        self.assertEqual(p["planning"],"LIMIT")
        self.assertNotIn("layout",p)

    def test_grids(self):
        for pts in [[(24,20)],[(24,20),(24,56)],[(24,20),(90,20)]]:
            with tempfile.TemporaryDirectory() as tmp:
                p=job.execute(plate(Path(tmp),pts),"plan")
                self.assertEqual(p["planning"],"READY")
                self.assertEqual(len(p["layout"]["placements"]),5+len(pts))

    def test_sparse(self):
        for missing in range(4):
            pts=[(24,20),(24,56),(90,20),(90,56)]
            pts.pop(missing)
            with tempfile.TemporaryDirectory() as tmp:
                r=job.execute(plate(Path(tmp),pts),"plan")
                self.assertEqual(r["planning"],"READY")
                d=r["layout"]["placements"]
                self.assertEqual(d["member"]["override"],"3×<>")
                for key in ("X.low","X.high","Y.low","Y.high"):
                    p=d[key]["b" if key.endswith(".low") else "a"]
                    self.assertIn((p[0]-100,p[1]-95),pts)

    def test_grouped(self):
        from plate_probe import probe as audit
        with tempfile.TemporaryDirectory() as tmp:
            path=plate(Path(tmp),[(24,20,6),(90,20,4),(24,56,6)])
            p=job.execute(path,"plan")
            self.assertEqual(p["planning"],"READY")
            d=p["layout"]["placements"]
            self.assertEqual([d[k]["value_mm"] for k in ("member","member.2")],[8,12])
            self.assertEqual([d[k]["override"] for k in ("member","member.2")],[None,"2×<>"])
            d["member"]["center"]=d["member.2"]["center"]
            d["member.2"]["override"]="3×<>"
            d["member.2"]["value_mm"]=8
            d["Y.high"]["a"]=[190,151]
            self.assertTrue({"ANCHOR","COUNT","member.2_VALUE","LOCATION_ANCHOR"}<=
                            set(audit(path.with_name("part.step"),p)["issues"]))

    def test_reject(self):
        for points,blind in [([(24,20)],True),([(24,20,5),(24,56,6),(90,20,5)],False),
                             ([(24,20),(39,20)],False)]:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    job.execute(plate(Path(tmp),points,blind),"plan")


def fault(name,rule,mutate):
    def check(self):
        from plate_probe import probe as audit
        p=copy.deepcopy(self.base)
        mutate(p["layout"]["placements"],p["recording"]["views"])
        self.assertIn(rule,audit(self.path.with_name("part.step"),p)["issues"])
    setattr(Plates,"test_"+name,check)


for key in ("X.low","X.high","Y.low","Y.high","X.size","Y.size","member","thickness"):
    fault(key.replace(".","_"),key+"_VALUE",lambda d,o,k=key:d[k].update(value_mm=50))
fault("anchor","ANCHOR",lambda d,o:d["member"].update(center=[10,10]))
fault("count","COUNT",lambda d,o:d["member"].update(override="3×<>"))
fault("missing","DIMENSION_SET",lambda d,o:d.pop("Y.high"))
fault("axis","LINEAR_BINDING",lambda d,o:d["thickness"].update(vertical=False))
for kind,layer,rule in [("line","04","CENTERS"),("line","03","WALLS"),
                        ("poly","01","RECTANGLES"),("circle","01","CIRCLES")]:
    fault(rule.lower(),rule,lambda d,o,k=kind,l=layer:o.remove(next(
        item for item in o if item[0]==k and item[3].startswith(l))))

class Matrix(unittest.TestCase):
    def setUp(self):
        from contextlib import chdir
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.root=Path.cwd()

    def matrix(self,nx=4,ny=3,missing=False):
        xs=[26,68,111,155,194][:nx]
        ys=[24,60,95,127][:ny]
        holes=[(x,y,5+i%2) for i,x in enumerate(xs) for y in ys]
        if missing:
            holes.pop()
        return plate(self.root,holes,width=xs[-1]+26,height=ys[-1]+23)

    def test_matrix(self):
        from job_auto import draw
        from plate_probe import probe as audit
        p=self.matrix().with_name("part.step")
        out=draw(p,"GB-001","法兰",plan_only=True)
        self.assertEqual(out["status"],"READY")
        self.assertEqual(out["template"],"plate")
        a=json.loads(Path(out["preview"]).read_bytes())
        d=a["layout"]["placements"]
        expected={"X.low":26,"Y.low":24,"X.high":26,
            "Y.high":23,"X.size":181,"Y.size":118,"member":10,"member.2":12,
            "X.step1":42,"X.step2":44,"Y.step1":36,"thickness":16}
        observed=a["section_probe"]["sizes"]
        self.assertEqual(set(observed),set(expected))
        for role,value in expected.items():
            self.assertAlmostEqual(observed[role],value,places=7)
        self.assertEqual(d["member"]["override"],"6×<>")
        self.assertEqual(d["member.2"]["override"],"6×<>")
        self.assertEqual(len(d),12)
        s=a["layout"]["score"]
        self.assertGreaterEqual(s["gap_mm"],s["initial_gap_mm"])
        for key in ("Y.step1","X.step1","X.step2"):
            q=copy.deepcopy(a)
            spec=q["layout"]["placements"][key]
            spec["a"][int(key.startswith("X"))]+=3
            self.assertIn("PITCH_ANCHOR",audit(p,q)["issues"])
            spec["value_mm"]+=2
            self.assertIn(key+"_VALUE",audit(p,q)["issues"])
        d.pop("X.step2")
        self.assertIn("DIMENSION_SET",audit(p,a)["issues"])

    def test_dense(self):
        from shapely.geometry import Polygon,box
        d=plate(self.root,[(x,y) for x in (25,45,65) for y in (24,44,64)],width=89,height=87)
        p=job.execute(d,"plan")
        self.assertEqual(p["planning"],"READY")
        self.assertFalse(p["section_probe"]["issues"])
        member=p["layout"]["placements"]["member"]
        self.assertTrue(member.get("outside"))
        self.assertEqual(member["override"],"9×<>")
        ox,oy=p["views"][0]["offset"]
        x,y=ox+15,oy-42
        self.assertIn(tuple(member["center"]),[(x+45,y+24),(x+25,y+44)])
        self.assertGreaterEqual(Polygon(member["envelope"]).distance(box(x,y,x+89,y+87)),1.05)
        self.assertGreaterEqual(p["layout"]["score"]["gap_mm"],.8)

    def test_column(self):
        p=job.execute(plate(self.root,[(25,y) for y in (24,54,84,114)],width=101,height=137),"plan")
        self.assertEqual(p["planning"],"READY")
        dims=p["layout"]["placements"]
        self.assertEqual(dims["member"]["override"],"4×<>")
        self.assertEqual([dims["Y."+k].get("witness_offset") for k in
                          ("step1","step2","low","high")],[8.,8.,None,None])
        self.assertEqual(dims["Y.step1"]["a"],dims["Y.low"]["b"])
        self.assertEqual(dims["Y.step2"]["b"],dims["Y.high"]["a"])
        self.assertEqual({d:dims[d]["value_mm"] for d in ("Y.step1","Y.step2","Y.low","Y.high")},
                         {"Y.step1":30,"Y.step2":30,"Y.low":24,"Y.high":23})

    def test_row(self):
        p=job.execute(plate(self.root,[(x,26) for x in (26,57,85,118)],width=145,height=93),"plan")
        self.assertEqual(p["planning"],"READY")
        self.assertEqual(p["layout"]["placements"]["X.step1"]["value_mm"],31)
        self.assertEqual(p["section_probe"]["issues"],[])

    def test_four_rows(self):
        result=job.execute(self.matrix(4,4),"plan")
        self.assertEqual(result["planning"],"READY")
        self.assertEqual(result["layout"]["placements"]["Y.step2"]["value_mm"],32)
        self.assertEqual(result["section_probe"]["circles"],16)

    def test_incomplete(self):
        from job_auto import draw
        p=self.matrix(missing=True)
        with patch("drawing_job.run") as run:
            r=draw(p.with_name("part.step"),"GB-001","板")
        self.assertEqual((r["status"],r["stage"]),("BLOCKED","recognition"))
        run.assert_not_called()

    def test_five(self):
        from job_auto import draw
        p=self.matrix(nx=5)
        r=draw(p.with_name("part.step"),"GB-001","板",plan_only=True)
        self.assertEqual((r["status"],r["stage"]),("BLOCKED","recognition"))

    def test_round(self):
        from job_auto import draw
        p=make(self.root/"auto")
        r=draw(p.with_name("part.step"),"GB-001","定位板",plan_only=True)
        self.assertEqual(r["status"],"READY")
        self.assertEqual(r["template"],"round")

    def test_blind(self):
        from job_auto import draw
        p=make(self.root/"auto",fault="blind")
        r=draw(p.with_name("part.step"),"GB-001","定位板",plan_only=True)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertEqual(r["stage"],"recognition")


if __name__=="__main__":
    unittest.main()
