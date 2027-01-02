"""Drawing Job contract tests. No CAD, no OCP, no user documents."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import drawing_job as job
import job_native
from _common import sha


def sample():
    return dict(schema_version=1,task="author",source={"step":"part.step"},
                drawing=dict(number="GB-F01",name="定位盘"),job_id="TEST-1")


class Schema(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/"job.json"
        self.file.with_name("part.step").write_text("offline")

    def evaluate(self,raw):
        self.file.write_text(raw,encoding="utf8")
        return job.execute(self.file,"validate")

    def test_minimal(self):
        data=self.evaluate(json.dumps(sample()))
        self.assertEqual(data["job"]["lettering"]["profile"],"gbt_shx")
        self.assertEqual(data["job"]["drawing"]["scale"],"1:1")
        self.assertEqual(data["job_sha256"],sha(self.file))

    def test_ttf(self):
        task=sample()
        task.update(lettering={"profile":"ttf_fangsong"})
        self.assertEqual(self.evaluate(json.dumps(task))["job"]["lettering"],task["lettering"])

    def test_init(self):
        src=self.file.with_name("part.step")
        job.initialize(src,"GB-001","定位板","plate","fixed","ttf_fangsong")
        before=self.file.read_bytes()
        data,path=job.validate(self.file)
        self.assertEqual((data["template"],data["view_policy"],data["lettering"]["profile"],path),
                         ("plate","fixed","ttf_fangsong",src.resolve()))
        with self.assertRaises(FileExistsError):
            job.initialize(src,"GB-002","法兰")
        self.assertEqual(self.file.read_bytes(),before)

    def test_init_invalid(self):
        for policy in ("auto","x_up","y_down"):
            with self.assertRaisesRegex(ValueError,"UNSUPPORTED_VIEW_POLICY"):
                job.initialize(self.file.with_name("part.step"),"GB-001","板","plate",policy)
            self.assertFalse(self.file.exists())

    def test_signed_frame(self):
        from job_orientation import verify_policy
        for policy,angle in (("fixed",0),("x_up",90),("x_down",-90),("y_down",180)):
            plan=dict(job=dict(view_policy=policy),rotation_z=angle,attempts=[dict(rotation_z=angle)])
            verify_policy(plan)
            for obj in (plan,plan["attempts"][0]):
                obj["rotation_z"]=angle+1
                with self.assertRaisesRegex(ValueError,"VIEW_POLICY"):
                    verify_policy(plan)
                obj["rotation_z"]=angle

    def test_mixed_print(self):
        from round_print import dimension_set
        for n in range(6,11):
            dims=[{70:35 if i<2 else 32,2:str(i)} for i in range(n)]
            self.assertEqual(dimension_set(dims,"mixed"),n in (8,9))
            dims[1][70]=32
            self.assertFalse(dimension_set(dims,"mixed"))

    def test_group_type(self):
        dims=[["A","AcDbDiametricDimension",12,1,"2×<>"]]
        target={"member.2":"A"}
        self.assertTrue(job_native.verify_dimensions(dims,target,{"member.2":12}))
        dims[0][1]="AcDbRotatedDimension"
        with self.assertRaises(ValueError):
            job_native.verify_dimensions(dims,target,{"member.2":12})

    def test_order(self):
        task=sample()
        a=self.evaluate(json.dumps(task))
        b=self.evaluate(json.dumps(task,sort_keys=True))
        self.assertNotEqual(a["job_sha256"],b["job_sha256"])
        self.assertEqual(a["semantic_sha256"],b["semantic_sha256"])

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.evaluate(json.dumps(sample()).replace('"name":','"name":"dup","name":'))

    def test_size(self):
        with self.assertRaisesRegex(ValueError,"JOB_SIZE"):
            self.evaluate(" "*16384+json.dumps(sample()))


def rejection(field,value):
    def check(self):
        task=sample()
        group,_,key=field.rpartition(".")
        if group:
            task.setdefault(group,{})[key]=value
        else:
            task[key]=value
        with self.assertRaises((ValueError,OSError)):
            self.evaluate(json.dumps(task))
    return check


for field,values in {
    "schema_version":[True,1.,0,2,None,"1",math.inf,math.nan],
    "task":["run","script","",False],
    "job_id":["",None,"../abc","a/b","a"*80],
    "source.step":["",False,42,"../part.step","./part.step","dir\\part.step","//host/a.step",
                   "file:part.step","NUL.step","part.step/","part.dxf","missing.stp","A:/part.step"],
    "drawing.number":["A","GB-A01","../GB-1","GB 1","GB-1.dwg",None],
    "drawing.name":[" ","a"*21,"x\\Pfoo","%<cmd>%","{font}","A\nB",None],
    "drawing.scale":["2:1",False,1,None],"drawing.projection":["third_angle"],
    "drawing.paper":["A4"],"drawing.orientation":["portrait"],
    "lettering.profile":["missing",{},123],"delivery":[{},None],
    "delivery.target":["caxa"],"delivery.formats":[[],["pdf","pdf"]],
    "view_policy":[False,{},0,90,"free","",None],"rotation_z":[90],
    "python":["code"],"shell":["command"],"com":[{}],"review":[{"strict":False}],
    "drawing.layer":[0],"drawing.positions":[[1,2]],"source.command":["exec"],
}.items():
    for n,value in enumerate(values):
        setattr(Schema,"test_reject_"+field.replace(".","_")+str(n),rejection(field,value))


class Native(unittest.TestCase):
    def setUp(self):
        self.dims=[["A","AcDbDiametricDimension",12.,1.,"8×<>"],
                   ["B","AcDbRotatedDimension",16.,1.,""]]
        self.handles={"member":"A","thickness":"B"}
        self.expected={"member":12,"thickness":16}

    def verify(self):
        return job_native.verify_dimensions(self.dims,self.handles,self.expected)

    def test_valid(self):
        self.assertTrue(self.verify())

    def test_missing(self):
        self.dims.pop()
        with self.assertRaises(ValueError):self.verify()

    def test_duplicate(self):
        self.handles["member"]="B"
        with self.assertRaises(ValueError):self.verify()

    def test_source_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"job.json"
            p.write_text(json.dumps(sample()),encoding="utf8")
            p.with_name("part.step").write_text("offline")
            with patch.object(job,"sha",side_effect=["old","new"]):
                with self.assertRaisesRegex(ValueError,"JOB_CHANGED"):
                    job.execute(p,"validate")

    def test_blocked_before_session(self):
        with patch.object(job_native,"author") as backend:
            with self.assertRaisesRegex(ValueError,"plan unavailable"):
                job.run(None,dict(planning="LIMIT"))
            backend.assert_not_called()


def readback_fault(i,value):
    def check(self):
        self.dims[0][i]=value
        with self.assertRaises(ValueError):self.verify()
    return check


for i,bad in enumerate([["BAD","B"],["AcDbText","AcDbRotatedDimension"],[13,math.nan,math.inf],
                        [0,.5,2],["8×12","12","<><>"]]):
    for n,value in enumerate(bad):
        setattr(Native,f"test_readback_{i}_{n}",readback_fault(i,value))


class Evidence(unittest.TestCase):
    def test_native_kind(self):
        with self.assertRaises(ValueError):
            job_native.verify_dimensions([["B","AcDbText",16.,1.,""]],{"thickness":"B"},{"thickness":16})

    def test_temporary_count(self):
        from gb_cad_engine import RP
        from unittest.mock import Mock,PropertyMock
        class Collection:
            Count=PropertyMock(side_effect=[AttributeError,4])
        obj=Collection()
        with patch("gb_cad_engine.time.sleep"):
            self.assertEqual(RP(obj).Count,4)

    def test_busy_write_once(self):
        import gb_cad_engine as engine
        from unittest.mock import Mock
        class Rejected(Exception):
            hresult=-2147418111
        for name in ("Add","AddCircle","Open","SaveAs","PlotToFile","SendCommand"):
            from types import SimpleNamespace
            fn=Mock(spec=lambda:None,side_effect=[Rejected(),False])
            obj=SimpleNamespace(**{name:fn})
            with patch.object(engine,"_COM_ERROR",Rejected),self.assertRaises(Rejected):
                getattr(engine.RP(obj),name)()
            self.assertEqual(fn.call_count,1)

    def test_occupied(self):
        from gb_cad_engine import GBDrawing
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp, patch("drawing_fonts.verify_document"):
            stem=Path(tmp)/"c"
            for ext in (".dwg",".pdf",".dxf"):
                p=stem.with_suffix(ext)
                p.write_bytes(b"old")
                with self.assertRaises(FileExistsError):
                    GBDrawing.save_and_plot(Mock(),stem.with_suffix(".dwg"),stem.with_suffix(".pdf"),
                                            stem.with_suffix(".dxf"),overwrite=False)
                self.assertEqual(p.read_bytes(),b"old")

    def test_parallel(self):
        from job_review import parallel_printed
        a=((0.,0.),(1.,0.))
        chord=((0.,0.),(.169,.084))
        self.assertEqual(parallel_printed(([chord,a],None),1)[0],[a])

    def test_broken_mark(self):
        from plate_axes import _chain
        from job_review import parallel_printed
        from unittest.mock import Mock
        marks=[((a,0),(b,0)) for a,b in [(-8,-5),(-4,-3),(-2,2),(3,4),(5,8)]]
        def chain(seq):
            return _chain(parallel_printed((seq,Mock()),1),1,(0,0),-8,8,cross=True)
        self.assertTrue(chain(marks))
        marks[2]=((-2,-.04),(2,.04))
        self.assertFalse(chain(marks))

    def test_pitch_tangent(self):
        from job_review import hole_axis
        from unittest.mock import Mock
        def dash(a,b,x=115.99333):
            return ((x,a),(x,b))
        def valid(lines):
            return hole_axis((lines,Mock()),0,(116,122),114,130,(160,122))
        marks=[dash(a,b) for a,b in [(114,117),(117.85,118.7),(119.5,124.42),
                                     (125.22,126.07),(126.87,130)]]
        chord=dash(124.502,123.232,116.03566)
        self.assertTrue(valid(marks))
        self.assertTrue(valid([chord]+marks))
        self.assertFalse(valid(marks+[dash(114,116,116.02)]))
        self.assertFalse(valid(marks+[dash(122,124,115.88)]))
        self.assertFalse(valid(marks+[dash(124.55,125,116.10)]))
        self.assertFalse(valid(marks+[dash(120,124)]))
        self.assertFalse(valid(marks[:2]+[dash(119.5,124.42,116.03566)]+marks[3:]))
        self.assertFalse(valid([chord]+marks[:2]+marks[3:]))
        self.assertFalse(valid(marks[:-1]+[dash(126.87,130,116.02)]))

    def test_curved_parent(self):
        from plate_axes import printed_axes,CENTER,PT
        from unittest.mock import Mock
        import fitz
        path=dict(layer=CENTER,width=.25*PT,items=[("l",fitz.Point(0,0),fitz.Point(1,0))],
                  rect=fitz.Rect(0,0,2,1))
        page=Mock(rotation_matrix=fitz.Identity,rect=fitz.Rect(0,0,4,4))
        with patch("plate_axes._AxisInk"),patch("plate_axes.pdf_paths",return_value=[path]),patch("plate_axes.visible",return_value=True):
            self.assertEqual(printed_axes([page],straight_only=True)[0],[])
            path["rect"]=fitz.Rect(0,0,2,0)
            self.assertEqual(len(printed_axes([page],straight_only=True)[0]),1)

    def test_stale_receipt(self):
        from job_review import verify_receipt
        with self.assertRaisesRegex(ValueError,"stale files"):
            verify_receipt(dict(readonly_reopen=True,source_sha256="a",font_profile="gbt_shx",
                          code="GB-F01",title_verified=True,sha256={"old":""}),
                          dict(source_sha256="a",job=dict(sample(),lettering=dict(profile="gbt_shx"))),[],{})

    def test_no_assignment(self):
        from job_evidence import verify
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            f=d/"test"
            f.write_text("fixture")
            sig=sha(f)
            job.save(d/"manifest.json",dict(schema=1,job=sig,step=sig,files={"test":sig}))
            with self.assertRaisesRegex(ValueError,"incomplete run"):
                verify(d,f,f,dict(job_sha256=sig,source_sha256=sig))

    def test_cross_spacing(self):
        from drafting_canvas import RecordingCanvas
        for d in (130,190,210):
            c=RecordingCanvas("A3")
            job.disk_cross(c,(0,0),d/2,[])
            self.assertEqual(len(c.operations),2)
            for _,a,b,_,factor in c.operations:
                self.assertAlmostEqual(math.dist(a,b),d+6)
                cycles=(math.dist(a,b)/factor-5)/28.575
                self.assertAlmostEqual(cycles/2,round(cycles/2))
                self.assertLessEqual(factor,.4)


class Integrity(unittest.TestCase):
    def test_path_component(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"job.json"
            path.with_name("~alias.step").write_bytes(b"sample")
            task=sample()
            task["source"]["step"]="~alias.step"
            job.save(path,task)
            with self.assertRaisesRegex(ValueError,"UNSAFE_PATH"):
                job.validate(path)

    def test_receipt_override(self):
        from job_review import verify_receipt
        row=dict(readonly_reopen=True,source_sha256="a",code="GB-F01",title_verified=True,
                 font_profile="gbt_shx",sha256={},targets={"member":"A"},
                 dims=[["A","AcDbDiametricDimension",10.,1.,"8×<>"]])
        task=dict(sample(),lettering=dict(profile="gbt_shx"))
        plan=dict(source_sha256="a",job=task,layout=dict(placements={"member":{"override":"8×<>"}}))
        self.assertTrue(verify_receipt(row,plan,[],{"member":10}))
        row["dims"][0][-1]="6×<>"
        with self.assertRaisesRegex(ValueError,"native override"):
            verify_receipt(row,plan,[],{"member":10})

    def test_stale_files(self):
        from job_evidence import verify,fingerprints
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            f=d/"input"
            f.write_bytes(b"fixture")
            sig=sha(f)
            plan=dict(job_sha256=sig,source_sha256=sig)
            (d/"native").mkdir()
            for name in ("review","checks","environment","sheet","native/native_readback"):
                job.save(d/(name+".json"),{})
            job.save(d/"execution.json",dict(status="COMPLETED"))
            job.save(d/"plan.json",plan)
            manifest=dict(schema=1,job=sig,step=sig,files=fingerprints(d))
            job.save(d/"manifest.json",manifest)
            self.assertEqual(verify(d,f,f,plan),manifest)
            with self.assertRaisesRegex(ValueError,"fresh analysis"):
                verify(d,f,f,dict(plan,extra=1))
            (d/"sheet.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"run files changed"):
                verify(d,f,f,plan)

class Routes(unittest.TestCase):
    def test_wall_clearance(self):
        from job_orientation import interference
        for x,bad in [(20.058,True),(21.04,True),(21.06,False)]:
            bores = [dict(offset_mm=[u,10],stages=[dict(diameter_mm=d)])
                     for u,d in [(0,40),(x,14)]]
            self.assertEqual(interference(dict(center_mm=[0,0]),dict(bores=bores)),bad)

    def test_turn_guard(self):
        from review_sheet import validate_checks
        for angle in (0,181,-181,True,None,"15"):
            with self.subTest(angle=angle),self.assertRaises((TypeError,ValueError)):
                validate_checks(dict(rotation_z=angle,views=[dict(view="top",offset=[0,0],scale=1)],
                                     round_dimensions=True))

    def test_plate_turn(self):
        from review_sheet import validate_checks
        with self.assertRaises(ValueError):
            validate_checks(dict(rotation_z=15,plate_complete=dict(origin=[0,0],bind_view="top"),
                                 views=[dict(view="top",offset=[0,0],scale=1)]))

    def test_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"job.json"
            p.with_name("part.step").write_bytes(b"offline")
            task=sample()
            task.update(template="plate")
            job.save(p,task)
            self.assertEqual(job.validate(p)[0]["template"],"plate")
            p.write_text(json.dumps(dict(task,template="unsafe")))
            with self.assertRaisesRegex(ValueError,"UNSUPPORTED_TEMPLATE"):
                job.validate(p)

    def test_frame_ink(self):
        from job_review import frame_clearance
        from print_coverage import PT
        import fitz
        frame=dict(layer="11_frame",rect=fitz.Rect(0,0,390*PT,287*PT),width=.5*PT)
        def stroke(y):
            return dict(layer="04_axis",width=.25*PT,rect=fitz.Rect(40*PT,y*PT,40*PT,10*PT))
        self.assertIsNone(frame_clearance([stroke(2)]))
        self.assertAlmostEqual(frame_clearance([frame,stroke(1)]),.625,places=5)
        self.assertAlmostEqual(frame_clearance([frame,stroke(1.4)]),1.025,places=5)

    def test_centring(self):
        from job_review import centring_clearance
        from print_coverage import PT
        import fitz
        def path(layer,x,y,u,v):
            return dict(layer=layer,rect=fitz.Rect(x*PT,y*PT,u*PT,v*PT),width=.5*PT)
        marks=[path("11_frame",*p) for p in ((20,148.5,30,148.5),(410,148.5,420,148.5),
                                               (210,0,210,10),(210,287,210,297))]
        for y,expected in ((9.6,-.5),(11,.5),(11.5,1.)):
            p=path("01_outline",60,y,270,y+20)
            self.assertAlmostEqual(centring_clearance(marks+[p]),expected,places=4)
            self.assertIsNone(centring_clearance(marks[1:]+[p]))

        diagonal=path("07_dim",165,184,227,291)
        diagonal.update(type="s",items=[("l",(165*PT,291*PT),(227*PT,184*PT))])
        self.assertGreater(centring_clearance(marks+[diagonal]),10)
        diagonal.update(items=[("l",(210*PT,291*PT),(227*PT,184*PT))])
        self.assertLess(centring_clearance(marks+[diagonal]),0)

    def test_mark_plan(self):
        for y,expected in [(287.4,False),(285.45,True)]:
            op=("poly",[(60,y-20),(270,y-20),(270,y),(60,y)],True,"01_outline")
            self.assertEqual(job.clear_marks(dict(views=[op])),expected)

    def test_plate_counts(self):
        from round_print import dimension_set
        for n in (5,6,7,8,9):
            dims=[{70:35 if i==0 else 32,2:str(i)} for i in range(n)]
            self.assertEqual(dimension_set(dims,True),6<=n<=8)
            self.assertEqual(dimension_set(dims,False),n<=5)
            dims[1][70]=35
            self.assertFalse(dimension_set(dims,True))
            dims[1]=dict(dims[2])
            self.assertFalse(dimension_set(dims,True))


class PlateQuality(unittest.TestCase):
    def test_joint(self):
        from dimension_layout import _build_candidates,_compatible
        def rail(start,end,offset):
            req=dict(id="Y",vertical=True,a=start,b=end,rails=[offset],text_size=[7,5])
            return _build_candidates(req,(0,0,400,290),[],.8,1,2.5,3)[1][0]
        a=rail([75,80],[100,104],65)
        b=rail([100,104],[100,134],186)
        def fit(q,centers):
            return _compatible(a,q,.8,strict_crossings=True,joints=centers)
        self.assertFalse(fit(b,()))
        self.assertFalse(fit(b,{(100,134)}))
        self.assertTrue(fit(b,{(100,104)}))
        self.assertFalse(fit(rail([99,104],[100,134],186),{(99,104),(100,104)}))
        self.assertFalse(fit(rail([100,104],[100,134],45),{(100,104)}))

    def test_origin(self):
        from job_quality import opposite
        point=[100,104]
        witness=(point,[188.5,104])
        self.assertEqual(opposite([witness],point,1,186),1)
        self.assertEqual(opposite([([62.5,104],point)],point,1,65),-1)
        for lines in ([],[witness,witness],[([99,104],[188.5,104])],
                      [(point,[188.4,104])],[(point,[188.5,104.2])]):
            with self.assertRaisesRegex(ValueError,"WITNESS_SPAN"):
                opposite(lines,point,1,186)

    def test_sides(self):
        from job_quality import joints
        centers=[dict(center=[100,k],radius=5) for k in (104,134,164,194)]
        roles=dict(low=(104,65),step1=(104,186),high=(194,65),step2=(194,186))
        def read():
            pos={"Y."+s:dict(loc=[x,y]) for s,(y,x) in roles.items()}
            lines={"Y."+s:[([100,y],[x+(2.5 if x>100 else -2.5),y])] for s,(y,x) in roles.items()}
            for s,y in (("step1",134),("step2",164)):
                key="Y."+s
                pos[key]["witness_offset"]=8
                lines[key][0][0][0]=108
                lines[key].append(([108,y],[188.5,y]))
            return joints(pos,lines,centers)
        self.assertEqual([q["center"] for q in read()],[[100,104],[100,194]])
        roles["high"]=(194,176)
        with self.assertRaisesRegex(ValueError,"WITNESS_SIDE"):
            read()

    def test_pitch_override(self):
        from plate_intent import _pitch_override
        tags=[(1001,"ACAD"),(1000,"DSTYLE"),(1002,"{"),(1070," 42"),(1040,"8.0"),(1002,"}")]
        self.assertTrue(_pitch_override(tags,8))
        self.assertFalse(_pitch_override(tags,7.9))
        self.assertFalse(_pitch_override(tags[:3]+[(1070,"44")]+tags[4:],8))
        self.assertFalse(_pitch_override(tags+tags,8))
        self.assertFalse(_pitch_override([],8))

    def test_margin_axes(self):
        from job_review import finish_quality
        for axis in "XY":
            centers=[[10,20],[70,20]] if axis=="X" else [[10,20],[10,80]]
            roles=[[axis+".low",axis+".step1"],[axis+".high",axis+".step2"]]
            joints=[dict(center=c,roles=k,pitch_offset_mm=8) for c,k in zip(centers,roles)]
            samples={axis+".step1":[3,4],axis+".step2":[5,5]}
            quality=dict(warnings=[],opposite_witnesses=joints)
            with patch("job_quality.visible_breaks",return_value=samples) as check:
                finish_quality(quality,True,"axis.pdf",{},8,6)
                check.assert_called_once_with("axis.pdf",{})
            self.assertEqual(quality["status"],"REVIEW")
            self.assertEqual(quality.get("visible_gap_samples"),samples)
            self.assertEqual(quality["warnings"],[
                dict(reason="CHECK_MARGIN_AXIS",center=c,roles=k) for c,k in zip(centers,roles)])

    def test_shared_unsampled(self):
        from job_review import finish_quality
        quality=dict(warnings=[],opposite_witnesses=[dict(pitch_offset_mm=0)])
        with patch("job_quality.visible_breaks",return_value={}):
            finish_quality(quality,True,"axis.pdf",{},8,6)
        self.assertEqual(quality["status"],"REVIEW")
        self.assertEqual(quality["warnings"],[dict(reason="CHECK_SHARED_AXES")])

    def test_no_shared_axes(self):
        from job_review import finish_quality
        quality=dict(warnings=[],opposite_witnesses=[])
        finish_quality(quality,True,None,{},8,6)
        self.assertEqual(quality["status"],"CLEAR_SCOPED")
        self.assertNotIn("visible_gap_samples",quality)
        self.assertEqual(quality["warnings"],[])

    def test_white(self):
        import fitz
        from job_quality import visible_breaks
        p=dict(a=(25,20),b=(25,40),loc=(90,30),vertical=True,witness_offset=8)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"axis.pdf"
            with fitz.open() as doc:
                page=doc.new_page(width=300,height=200)
                page.draw_line((70,200-20*72/25.4),(110,200-20*72/25.4),width=1)
                doc.save(path)
            with self.assertRaisesRegex(ValueError,"AXIS_MASKED"):
                visible_breaks(path,{"Y.step1":p})

    def test_offset(self):
        from job_quality import opposite
        for x in (100,107,109):
            with self.assertRaisesRegex(ValueError,"WITNESS_SPAN"):
                opposite([([x,104],[188.5,104])],[100,104],1,186,8)
        self.assertEqual(opposite([([108,104],[188.5,104])],[100,104],1,186,8),1)

    def test_tangent(self):
        from job_quality import round_warnings
        features=[dict(center=q) for q in [(100,120),(100,160),(140,120),(124,152)]]
        self.assertEqual([w["center"] for w in round_warnings(features)],[(100,160),(140,120)])


class AutoEntry(unittest.TestCase):
    def setUp(self):
        from contextlib import chdir
        import job_auto
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(chdir(tmp.name))
        self.step=Path("input file.stp")
        self.step.write_bytes(b"fixture")
        self.draw=job_auto.draw
        self.enterContext(patch("job_auto.identify",return_value="round"))
        self.plan=dict(planning="READY",semantic_sha256="shape",job_sha256="task")
        self.compute=self.enterContext(patch("drawing_job.execute",return_value=self.plan))
        self.native=self.enterContext(patch("drawing_job.run",side_effect=self.emit))
        self.replay=self.enterContext(patch("job_evidence.replay",return_value=dict(
            status="CLEAR_SCOPED",failures=[])))

    def emit(self,path,plan):
        directory=path.parent/"job-test"
        folder=directory/"native"
        folder.mkdir(parents=True)
        for ext in ("dwg","dxf","pdf"):
            (folder/("GB-001."+ext)).write_bytes(b"fixture")
        return dict(status="CLEAR_SCOPED",directory=str(directory))

    def request(self,**options):
        return self.draw(self.step,"GB-001","定位盘",**options)

    def test_complete(self):
        p=self.request()
        self.assertEqual(p["status"],"CLEAR_SCOPED")
        self.assertEqual(p["delivery"],"PARTIAL")
        self.assertEqual(p["visual_inspection"],"UNVERIFIED")
        self.assertEqual(self.compute.call_count,2)
        self.replay.assert_called_once()
        self.assertEqual(set(p["files"]),{"dwg","pdf","dxf"})

    def test_repeat(self):
        a=self.request()
        b=self.request()
        self.assertNotEqual(a["workspace"],b["workspace"])
        self.assertTrue(Path(a["task"]).exists())

    def test_preview(self):
        p=self.request(plan_only=True)
        self.assertEqual((p["status"],p["delivery"]),("READY","UNVERIFIED"))
        self.assertNotIn("files",p)
        self.native.assert_not_called()
        self.replay.assert_not_called()

    def test_no_layout(self):
        for state in ("NO_LAYOUT","LIMIT","REVIEW"):
            self.plan["planning"]=state
            self.assertEqual(self.request()["status"],state)
        self.native.assert_not_called()

    def test_wrong_type(self):
        self.step=Path("anything.dwg")
        self.step.write_bytes(b"test")
        self.assertEqual(self.request()["stage"],"input")
        self.native.assert_not_called()

    def test_preflight(self):
        self.native.side_effect=None
        for status,stage in (("BLOCKED","environment"),("REVIEW","native")):
            self.native.return_value=dict(status=status,stage=stage,reason="fixture")
            result=self.request()
            self.assertEqual((result["status"],result["stage"],result.get("reason")),
                             (status,stage,"fixture"))
            self.assertNotIn("files",result)
        self.replay.assert_not_called()

    def test_replan(self):
        for k in ("job_sha256","semantic_sha256","planning"):
            self.compute.side_effect=[self.plan,dict(self.plan,**{k:"changed"})]
            self.assertEqual(self.request().get("reason"),"REPLAN_CHANGED")
        self.replay.assert_not_called()

    def test_review(self):
        for status,failures in (("REVIEW",[]),("CLEAR_SCOPED",["missing"])):
            self.replay.return_value=dict(status=status,failures=failures)
            p=self.request()
            self.assertEqual(p["status"],"REVIEW")
            self.assertNotIn("files",p)

    def test_incomplete(self):
        def omit(path,plan):
            r=self.emit(path,plan)
            (Path(r["directory"])/"native"/"GB-001.pdf").unlink()
            return r
        self.native.side_effect=omit
        self.assertEqual(self.request().get("reason"),"INCOMPLETE_OUTPUT")

    def test_input_changed(self):
        def change(*args):
            self.step.write_bytes(b"modified")
            return self.plan
        self.compute.side_effect=change
        self.assertEqual(self.request().get("reason"),"SOURCE_CHANGED")
        self.native.assert_not_called()

    def test_copy_changed(self):
        def change(path,*args):
            path.with_name("part.step").write_bytes(b"modified")
            return self.plan
        self.compute.side_effect=change
        self.assertEqual(self.request().get("reason"),"SOURCE_CHANGED")
        self.native.assert_not_called()

    def test_rank(self):
        from job_plate import best_labels
        choices=[([dict(leader=l)],g) for l,g in ((18,1),(26,5),(22,5),(18,4))]
        a=best_labels({},choices)
        self.assertEqual(a["placements"]["member"]["leader"],22)
        self.assertEqual(a["score"]["gap_mm"],5)
        self.assertEqual(best_labels({},[])["status"],"NO_LAYOUT")

    def test_device_grid(self):
        from job_plate import refine, plot_error
        dims={"thickness":dict(a=(241,258),b=(241,274),loc=(257,274),vertical=True)}
        self.assertAlmostEqual(plot_error(dims),.0802545,places=4)
        self.assertGreater(plot_error(dims),.08)
        change=refine(dims)
        self.assertIsNotNone(change)
        self.assertLess(plot_error(dims,*change),.08)
        self.assertIsNone(refine({}))

    def test_late_change(self):
        def tamper(*args):
            self.step.write_bytes(b"altered")
            return dict(status="CLEAR_SCOPED",failures=[])
        self.replay.side_effect=tamper
        p=self.request()
        self.assertEqual(p["status"],"BLOCKED")
        self.assertNotIn("files",p)

    def test_matrix_print(self):
        from round_print import dimension_set
        for name,count in (("matrix",1),("matrix_mixed",2)):
            for n in range(6,13):
                dims=[{70:35 if i<count else 32,2:str(i)} for i in range(n+count)]
                self.assertEqual(dimension_set(dims,name),7<=n<=11)
                dims[0][70]=32
                self.assertFalse(dimension_set(dims,name))


if __name__=="__main__":
    unittest.main()
