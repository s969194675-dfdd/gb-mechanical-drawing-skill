"""STEP practice, geometric rejection and weighted dimension controls, no AutoCAD process."""
import unittest
import itertools
import math
from dimension_network import audit
from direct_diameter import _parse_target, _mtext_ok, _override_ok
from solid_readback import design


def item(key,a,b,value,axis='X',ref=None):
    row=dict(id=key,a=a,b=b,value=value,axis=axis)
    if ref is not None:row['reference']=ref
    return row

BASE=[item('pitch','L','C',12),item('span','C','R',80)]
PART=dict(axis='Y',size=[104,6,20],holes=[[12,10,3.3],[92,10,3.3]],kind='plate')
def observed(base):
    return [dict(x,reference=False) for x in base]


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.full=observed(BASE)

    def test_reverse(self):
        a=item('inverse','C','L',-12,ref=False)
        self.assertEqual(audit(BASE,self.full+[a])['duplicates'],['inverse'])

    def test_alternative(self):
        b=item('other','L','R',92,ref=False)
        self.assertEqual(audit(BASE,[b,self.full[0]])['status'],'PASS')

    def test_cycle(self):
        b=item('other','L','R',92,ref=False)
        self.assertEqual(audit(BASE,self.full+[b])['redundant'],['other'])

    def test_wrong_cycle(self):
        b=item('other','L','R',90,ref=False)
        self.assertEqual(audit(BASE,self.full+[b])['wrong'],['other'])

    def test_parallel(self):
        b=item('other','L','C',13,ref=False)
        self.assertEqual(audit(BASE,self.full+[b])['wrong'],['other'])

    def test_repeated_number(self):
        extra=[item('other','R','D',12),item('Z.h','L','C',12,'Z')]
        self.assertEqual(audit(BASE+extra,self.full+observed(extra))['status'],'PASS')

    def test_missing(self):
        self.assertEqual(audit(BASE,self.full[1:])['missing'],['pitch'])

    def test_reference(self):
        self.full[0]['reference']=True
        r=audit(BASE,self.full)
        self.assertEqual((r['references'],r['missing']),(['pitch'],['pitch']))

    def test_wrong_reference(self):
        row=item('err','L','R',89,ref=True)
        self.assertEqual(audit(BASE,self.full+[row])['wrong'],['err'])

    def test_cross(self):
        row=item('err','L','R',92,axis='Y',ref=False)
        self.assertEqual(audit(BASE,self.full+[row])['unknown'],['err'])

    def test_disconnected(self):
        row=item('err','L','P',80,ref=False)
        self.assertEqual(audit(BASE+[item('new','P','Q',5)],self.full+[row])['unknown'],['err'])

    def test_empty(self):
        with self.assertRaises(ValueError):audit([],[])

    def test_bad(self):
        for val in [None,False,math.nan,math.inf,'12']:
            with self.assertRaises(ValueError):audit(BASE,[dict(self.full[0],value=val)])

    def test_bad_reference(self):
        with self.assertRaises(ValueError):audit(BASE,[dict(self.full[0],reference=0)])

    def test_same_id(self):
        with self.assertRaises(ValueError):audit(BASE,self.full+self.full)

    def test_truth_cycle(self):
        with self.assertRaises(ValueError):audit(BASE+[item('extra','L','R',90)],[])

    def test_order(self):
        data=self.full+[item('other','L','R',92,ref=False)]
        for rows in itertools.permutations(data):
            r=audit(BASE,list(rows))
            self.assertEqual((len(r['redundant']),r['rank'],r['missing']),(1,2,[]))

    def test_band(self):
        self.assertEqual(audit(BASE,[dict(self.full[0],value=12.01)])['wrong'],[])
        self.assertEqual(audit(BASE,[dict(self.full[0],value=12.02)])['wrong'],['pitch'])

    def test_floating(self):
        for tol in (0,-1,math.nan,True):
            with self.assertRaises(ValueError):audit(BASE,self.full,tol=tol)

    def test_rank_plate(self):
        _,spec=design(PART)
        self.assertEqual([row['value'] for row in spec],[104,6,20,12,80,10,6.6])
        for row in spec:
            obs=observed([v for v in spec if v is not row])
            self.assertEqual(audit(spec,obs)['missing'],[row['id']])

    def test_rank_guide(self):
        _,spec=design(dict(axis='Z',size=[72,40,20],kind='guide',through=6,floor=7.8,
            shoulders=[20,29.8,42.2,52],holes=[[x,y,3.3] for x in [12,60] for y in [10,30]]))
        self.assertEqual(audit(spec,observed(spec))['rank'],14)
        self.assertEqual(len([r for r in spec if r['value']==20]),3)

    def test_collision(self):
        with self.assertRaises(ValueError):design(dict(PART,holes=[[0,10,3.3]]))


class GraphicTests(unittest.TestCase):
    def test_double_glyph(self):
        self.assertFalse(_mtext_ok(['4×%%c∅6.6'],6.6,4))

    def test_wrong_count(self):
        self.assertFalse(_mtext_ok(['3×∅6.6'],6.6,4))

    def test_replicas(self):
        self.assertFalse(_mtext_ok(['4×∅6.6']*2,6.6,4))

    def test_override(self):
        self.assertTrue(_override_ok('2×<>',2))
        self.assertFalse(_override_ok('2×<>',4))

    def test_unicode(self):
        self.assertTrue(_mtext_ok([r'4\U+00D7\U+22056.6'],6.6,4))

    def test_ordinary(self):
        self.assertTrue(_mtext_ok(['%%c6.6'],6.6,None))
        self.assertFalse(_mtext_ok(['4×%%c6.6'],6.6,None))

    def test_invalid(self):
        for count in (1,False,2.3,None,'2'):
            with self.assertRaises(ValueError):_parse_target([1,2,3,count])


class TopologyTests(unittest.TestCase):
    def test_shape_guard(self):
        from solid_sheets import plan
        with self.assertRaises(ValueError):plan(dict(PART,size=[250,6,20]))

    def test_zero_frame(self):
        from cad_section import frame
        with self.assertRaises(ValueError):frame([0,0,0],[1,0,0],[1,0,0])

    def test_section_material(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        from step_views import cut_y
        box=BRepPrimAPI_MakeBox(45,30,18).Shape()
        cyl=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20,12,-1),gp_Dir(0,0,1)),4,20).Shape()
        body=BRepAlgoAPI_Cut(box,cyl).Shape()
        r=cut_y(body,[0,0,0],12)
        self.assertEqual(len(r['loops']),2)
        self.assertAlmostEqual(r['area'],37*18)
        self.assertAlmostEqual(r['rear_mm'],16)

    def test_empty_cut(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from step_views import cut_y
        with self.assertRaises(ValueError):cut_y(BRepPrimAPI_MakeBox(12,20,8).Shape(),[0,0,0],25)

    def test_non_central(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        from step_views import cut_y
        body=BRepPrimAPI_MakeBox(50,14,17).Shape()
        for x,y,r in [(8,5,4),(34,8,5)]:
            tool=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x,y,-1),gp_Dir(0,0,1)),r,20).Shape()
            body=BRepAlgoAPI_Cut(body,tool).Shape()
        self.assertAlmostEqual(cut_y(body,[0,0,0],5)['area'],(50-8-8)*17,places=4)

    def test_generic_step_cli_brep_summary_and_hlr_dump(self):
        import json, subprocess, sys, tempfile
        from pathlib import Path
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2
        import bore_probe, brep_summary, hlr_dump, visible_edges as ve
        from shapely.geometry import LineString

        # Synthetic bracket: 60x40x30 box + outer R12 boss + Ø10 through-bore + R6 partial notch on edge
        body = BRepPrimAPI_MakeBox(60, 40, 30).Shape()
        boss = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(30, 20, 30), gp_Dir(0, 0, 1)), 12, 10).Shape()
        body = BRepAlgoAPI_Fuse(body, boss).Shape()
        bore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(30, 20, -1), gp_Dir(0, 0, 1)), 5, 45).Shape()
        body = BRepAlgoAPI_Cut(body, bore).Shape()
        notch = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 20, -1), gp_Dir(0, 0, 1)), 6, 35).Shape()
        body = BRepAlgoAPI_Cut(body, notch).Shape()

        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as td:
            step = Path(td) / "bracket.step"
            writer = STEPControl_Writer()
            writer.Transfer(body, STEPControl_AsIs)
            writer.Write(str(step))

            import os
            utf8_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
            # 1) step_views CLI returns structured JSON (no traceback) on non-template solid
            p = subprocess.run([sys.executable, "-B", str(here / "step_views.py"), str(step)],
                               capture_output=True, text=True, encoding="utf-8", env=utf8_env)
            self.assertEqual(p.returncode, 1)
            self.assertNotIn("Traceback", p.stderr)
            sv_out = json.loads(p.stdout)
            self.assertEqual(sv_out["status"], "UNSUPPORTED_TEMPLATE")
            self.assertIsNotNone(sv_out["summary"])

            # 2) turned_step CLI returns structured JSON (no silent exit 0) on non-turned solid
            pt = subprocess.run([sys.executable, "-B", str(here / "turned_step.py"), str(step)],
                                capture_output=True, text=True, encoding="utf-8", env=utf8_env)
            self.assertEqual(pt.returncode, 1)
            self.assertEqual(json.loads(pt.stdout)["status"], "UNSUPPORTED_TURNED_PART")

            # 3) bore_probe exposes self-describing diameter_mm / stage_details / angle_deg
            bp = bore_probe.inventory(step)
            self.assertEqual(len(bp["bores"]), 1)
            self.assertAlmostEqual(bp["bores"][0]["diameter_mm"], 10.0, places=3)
            self.assertEqual(bp["bores"][0]["stage_details"][0]["radius_mm"], 5.0)
            self.assertTrue(any("angle_deg" in r and abs(r["angle_deg"] - 180.0) < 0.5 for r in bp["review"]))

            # 4) brep_summary extracts full bores, outer boss, and partial arc wall
            bs = brep_summary.summarize(step)
            self.assertEqual(bs["status"], "OK")
            self.assertEqual(bs["size_mm"], [60.0, 40.0, 40.0])
            self.assertTrue(any(not c["inside"] and abs(c["radius_mm"] - 12.0) < 1e-3 for c in bs["cylinders"]))
            self.assertTrue(any(c["inside"] and abs(c["sweep_deg"] - 180.0) < 0.5 for c in bs["cylinders"]))

            # 5) hlr_dump emits native circle + arc primitives on Top view & verified section loops on cut
            htop = hlr_dump.extract_view(step, "top")
            self.assertGreaterEqual(htop["visible_counts"].get("circle", 0), 2)
            self.assertGreaterEqual(htop["visible_counts"].get("arc", 0), 1)
            # Reconstruct Shapely lines from hlr_dump native primitives and verify 0.000mm match with visible_edges!
            drawn = []
            for prim in htop["visible"]:
                if prim["kind"] == "line":
                    drawn.append(LineString([prim["p1"], prim["p2"]]))
                elif prim["kind"] == "circle":
                    cx, cy = prim["center"]; r = prim["radius"]
                    drawn.append(LineString([(cx + r*math.cos(t), cy + r*math.sin(t)) for i in range(129) for t in (math.tau*i/128,)]))
                elif prim["kind"] == "arc":
                    cx, cy = prim["center"]; r = prim["radius"]
                    a0, a1 = prim["start_deg"], prim["end_deg"]
                    if a1 <= a0: a1 += 360.0
                    drawn.append(LineString([(cx + r*math.cos(math.radians(a0+(a1-a0)*i/64)), cy + r*math.sin(math.radians(a0+(a1-a0)*i/64))) for i in range(65)]))
                elif prim["kind"] == "polyline":
                    drawn.append(LineString(prim["points"]))
            exp_edges = ve.projection(body, (0, 0), 1.0, normal=(0, 0, 1), right=(1, 0, 0))
            cmp_res = ve.compare(exp_edges, drawn, tolerance=0.035, min_gap=0.08)
            self.assertTrue(cmp_res["ok"], cmp_res)

            hsec = hlr_dump.extract_view(step, "front", cut_at=-20.0)
            self.assertIsNotNone(hsec["section"])
            self.assertGreater(hsec["section"]["total_area_mm2"], 100.0)
            self.assertGreater(len(hsec["section"]["regions"]), 0)

    def test_hlr_dump_hollow_section_coplanar_flange_and_inclined_cylinder(self):
        import tempfile
        from pathlib import Path
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2
        import brep_summary, hlr_dump

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1) Concentric hollow cylinder (OD=40, ID=20, H=30) cut at Z=15 -> MUST preserve interior hole & exact ring area!
            tube = BRepAlgoAPI_Cut(
                BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 20.0, 30.0).Shape(),
                BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1)), 10.0, 32.0).Shape(),
            ).Shape()
            p_tube = root / "hollow_tube.step"
            w = STEPControl_Writer()
            w.Transfer(tube, STEPControl_AsIs)
            w.Write(str(p_tube))
            h_tube = hlr_dump.extract_view(p_tube, "top", cut_at=15.0)
            sec_t = h_tube["section"]
            self.assertEqual(len(sec_t["regions"]), 1, sec_t)
            self.assertEqual(sec_t["hole_count"], 1, sec_t)
            self.assertEqual(len(sec_t["regions"][0]["holes"]), 1, sec_t)
            expected_ring_area = math.pi * (20.0**2 - 10.0**2)
            self.assertAlmostEqual(sec_t["total_area_mm2"], expected_ring_area, delta=0.5)

            # 2) Stepped bracket with an uncut exterior flange lying coplanar with the cut plane (Z=10):
            #    Base slab: X=[0,60], Y=[0,40], Z=[0,10] (top exterior face at Z=10!)
            #    Web rib:   X=[20,40], Y=[0,40], Z=[0,25] (passes through Z=10 -> true cut area = 20*40 = 800 mm2!)
            stepped = BRepAlgoAPI_Fuse(
                BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 60.0, 40.0, 10.0).Shape(),
                BRepPrimAPI_MakeBox(gp_Pnt(20, 0, 0), 20.0, 40.0, 25.0).Shape(),
            ).Shape()
            p_step = root / "stepped_coplanar.step"
            w2 = STEPControl_Writer()
            w2.Transfer(stepped, STEPControl_AsIs)
            w2.Write(str(p_step))
            h_step = hlr_dump.extract_view(p_step, "top", cut_at=10.0)
            # Only the 20x40=800 mm2 web should be hatched, NOT the 60x40=2400 mm2 uncut flange top face!
            self.assertAlmostEqual(h_step["section"]["total_area_mm2"], 800.0, delta=0.2)

            # 3) Inclined 45-degree cylinder (R=10, L=40): brep_summary must report exact axial_length_mm=40.0, not AABB-inflated!
            incl = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 1)), 10.0, 40.0
            ).Shape()
            p_incl = root / "inclined_cyl.step"
            w3 = STEPControl_Writer()
            w3.Transfer(incl, STEPControl_AsIs)
            w3.Write(str(p_incl))
            bs_incl = brep_summary.summarize(p_incl)
            self.assertEqual(len(bs_incl["cylinders"]), 1)
            self.assertEqual(bs_incl["cylinders"][0]["axis_name"], "inclined")
            self.assertAlmostEqual(bs_incl["cylinders"][0]["axial_length_mm"], 40.0, places=3)

    def test_visible_edges_auto_profile_and_non_ocg_pdf_fallback(self):
        import tempfile
        from pathlib import Path
        import fitz
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from _synthetic_fixtures import SheetBuilder, OUTLINE, FRAME_THICK, FRAME_THIN, TEXT
        import visible_edges as ve

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            box_body = BRepPrimAPI_MakeBox(60.0, 40.0, 30.0).Shape()
            step_p = root / "block.step"
            w = STEPControl_Writer()
            w.Transfer(box_body, STEPControl_AsIs)
            w.Write(str(step_p))

            # Build A4 drawing with Top view at offset (80, 90) scale 1:1 on opaque layer LY_CONT
            s = SheetBuilder("A4", "VE-M2-01", title="无OCG校验", scale="1:1")
            s.add_rect(80, 90, 140, 130, OUTLINE)
            s.add_linear_dim((80, 90), (140, 90), (110, 78), 60.0)
            s._pdf_text(110, 80, "60", 2.5, center=True)
            files = s.save(root / "ve_case", with_dwg=False)
            # Rename layers to opaque names so --profile auto must infer LY_CONT
            dxf_txt = files["dxf"].read_text(encoding="utf-8")
            for old, new in ((OUTLINE, "LY_CONT"), (FRAME_THICK, "LY_FTHK"), (FRAME_THIN, "LY_FTHN"), (TEXT, "LY_TXT")):
                dxf_txt = dxf_txt.replace(old, new)
            files["dxf"].write_text(dxf_txt, encoding="utf-8")

            # Replace PDF with a flat non-OCG PDF containing thick (0.50 mm) box + thin (0.25 mm) dim line
            mm = 72.0 / 25.4
            with fitz.open() as doc:
                pg = doc.new_page(width=297 * mm, height=210 * mm)
                pg.draw_rect(fitz.Rect(80 * mm, (210 - 130) * mm, 140 * mm, (210 - 90) * mm), color=(0, 0, 0), width=0.50 * mm)
                pg.draw_line(fitz.Point(80 * mm, (210 - 78) * mm), fitz.Point(140 * mm, (210 - 78) * mm), color=(0, 0, 0), width=0.25 * mm)
                pg.draw_line(fitz.Point(80 * mm, (210 - 90) * mm), fitz.Point(80 * mm, (210 - 76) * mm), color=(0, 0, 0), width=0.25 * mm)
                doc.save(files["pdf"])

            res = ve.inspect_projection(step_p, files["dxf"], "top", (80.0, 90.0), 1.0, profile="auto")
            self.assertEqual(res["pdf_mode"], "stroke_style_fallback", res)
            self.assertEqual(res["profile_status"], "AUTO_INFERRED", res)
            self.assertEqual(res["status"], "PASS_SCOPED", res)

            original_pdf = files["pdf"].read_bytes()
            with fitz.open(stream=original_pdf, filetype="pdf") as src:
                for angle in (90, 180, 270):
                    with self.subTest(rotation=angle), fitz.open() as dst:
                        w, h = src[0].rect.width, src[0].rect.height
                        if angle != 180:
                            w, h = h, w
                        rotated = dst.new_page(width=w, height=h)
                        rotated.show_pdf_page(rotated.rect, src, 0, rotate=angle)
                        rotated.set_rotation(angle)
                        files["pdf"].write_bytes(dst.tobytes())
                        chk = ve.inspect_projection(step_p, files["dxf"], "top", (80, 90), 1, profile="auto")
                        self.assertEqual(chk["status"], "PASS_SCOPED", chk)
            files["pdf"].write_bytes(original_pdf)

            # Negative control: downgrade top edge of the box to thin 0.25 mm -> MUST fail (thin cannot fill contour gap!)
            with fitz.open() as doc:
                pg = doc.new_page(width=297 * mm, height=210 * mm)
                for a, b in [((80, 90), (140, 90)), ((140, 90), (140, 130)), ((80, 130), (80, 90))]:
                    pg.draw_line(fitz.Point(a[0] * mm, (210 - a[1]) * mm), fitz.Point(b[0] * mm, (210 - b[1]) * mm), color=(0, 0, 0), width=0.50 * mm)
                # Top edge drawn thin 0.25 mm!
                pg.draw_line(fitz.Point(80 * mm, (210 - 130) * mm), fitz.Point(140 * mm, (210 - 130) * mm), color=(0, 0, 0), width=0.25 * mm)
                pg.draw_line(fitz.Point(80 * mm, (210 - 78) * mm), fitz.Point(140 * mm, (210 - 78) * mm), color=(0, 0, 0), width=0.25 * mm)
                doc.save(files["pdf"])
            res_bad = ve.inspect_projection(step_p, files["dxf"], "top", (80.0, 90.0), 1.0, profile="auto")
            self.assertEqual(res_bad["pdf_mode"], "stroke_style_fallback", res_bad)
            self.assertEqual(res_bad["status"], "REVIEW", res_bad)
            self.assertGreater(len(res_bad["result"]["pdf"]["missing"]), 0)


class IntegrityGeometryTests(unittest.TestCase):
    def test_declared_chain_total(self):
        expected = [item(f'e{i}', str(i), str(i+1), 10) for i in range(10)]
        actual = [dict(row, value=10.0095, reference=False) for row in expected]
        self.assertEqual(audit(expected, actual, tol=.01)['status'], 'PASS')
        total = item('total', '0', '10', 100, ref=True)
        for rows in ([total]+actual, actual+[total]):
            self.assertIn('total', audit(expected, rows, tol=.01)['wrong'])

    def test_drill_tip_not_through(self):
        import bore_probe
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        for radius, depth in ((4, 12), (3, 7), (5, 15)):
            box = BRepPrimAPI_MakeBox(60, 40, 20).Shape()
            start = gp_Pnt(30, 20, 20-depth)
            cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(start, gp_Dir(0, 0, 1)), radius, depth+1).Shape()
            flat = BRepAlgoAPI_Cut(box, cylinder).Shape()
            self.assertEqual(bore_probe.inspect(flat)['bores'][0]['kind'], 'blind')
            cone = BRepPrimAPI_MakeCone(gp_Ax2(start, gp_Dir(0, 0, -1)), radius, 0,
                                       radius/math.tan(math.radians(59))).Shape()
            result = bore_probe.inspect(BRepAlgoAPI_Cut(flat, cone).Shape())
            self.assertEqual(result['bores'], [])
            self.assertEqual(result['review'][0]['reason'], 'unverified axial termination')

    def test_cavity_wall_is_not_a_bore_bottom(self):
        import bore_probe
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        box = BRepPrimAPI_MakeBox(60, 40, 40).Shape()
        pocket = BRepPrimAPI_MakeBox(gp_Pnt(10, 5, 5), 40, 30, 40).Shape()
        tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-1, 20, 20), gp_Dir(1, 0, 0)), 4, 15).Shape()
        result = bore_probe.inspect(BRepAlgoAPI_Cut(BRepAlgoAPI_Cut(box, pocket).Shape(), tool).Shape())
        self.assertEqual([b["kind"] for b in result["bores"]], ["through"])
        self.assertEqual(result["review"], [])

        # A port into an otherwise sealed chamber must retain its measured
        # interval without asserting through access to the outside.
        sealed = BRepPrimAPI_MakeBox(gp_Pnt(10, 5, 5), 40, 30, 30).Shape()
        result = bore_probe.inspect(BRepAlgoAPI_Cut(BRepAlgoAPI_Cut(box, sealed).Shape(), tool).Shape())
        self.assertFalse(result["bores"])
        self.assertEqual(result["review"][0]["stages"], [[0., 10., 4.]])
        # A wider blind relief also has a clear lip, but no way out.
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
        axis = gp_Ax2(gp_Pnt(14, 20, 20), gp_Dir(1, 0, 0))
        for depth in (.5, 2., 12.):
            relief = BRepPrimAPI_MakeCone(axis, 5., 4.8, depth).Shape()
            blind = BRepAlgoAPI_Cut(BRepAlgoAPI_Cut(box, tool).Shape(), relief).Shape()
            result = bore_probe.inspect(blind)
            self.assertFalse(result["bores"])
            self.assertEqual(result["review"][0]["reason"], "unverified axial termination")

    def test_chord_clearance(self):
        import hlr_dump
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root:
            box = BRepPrimAPI_MakeBox(gp_Pnt(0,-10,0),100,20,100).Shape()
            for r in (30., 30.0005, 30.0001):
                path = Path(root)/f"hole_{r}.step"
                tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(50,-11,50),gp_Dir(0,1,0)), r, 22).Shape()
                writer = STEPControl_Writer()
                writer.Transfer(BRepAlgoAPI_Cut(box, tool).Shape(), STEPControl_AsIs)
                writer.Write(str(path))
                cut = hlr_dump.extract_view(path, "front", cut_at=0)["section"]
                self.assertEqual([len(item["holes"]) for item in cut["regions"]], [1])
                self.assertAlmostEqual(cut["total_area_mm2"], 10000-math.pi*r*r, delta=.4)

    def test_model_warning_and_layer_flags(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import review_sheet
        import visible_edges
        import drawing_profile as dp
        from _synthetic_fixtures import SheetBuilder
        with TemporaryDirectory() as root:
            step = Path(root)/"shape.step"
            step.write_text("placeholder for mocked summary")
            s = SheetBuilder("A4", "QA")
            s.add_circle(90, 100, 20)
            files = s.save(Path(root)/"QA", with_dwg=False)
            with patch("brep_summary.summarize", return_value=dict(bore_review=[dict(reason="unknown")])):
                data, _ = review_sheet.review(files["dxf"], step=step)
                self.assertEqual(data["checks"]["model"]["status"], "PARTIAL")
                self.assertIn("BORE_UNVERIFIED", [f["rule"] for f in data["findings"]])
        from dataclasses import replace
        prof = replace(dp.resolve_profile("gb_skill"), entity_role_rules={"contour": lambda e, lt: True})
        entity = dict(kind="LINE", tags=[(8, "0"), (10,"0"), (20,"0"), (11,"10"), (21,"0")])
        for flag in ((290,"0"), (70,"1"), (62,"-7")):
            table = dict(LAYER=[dict(tags=[(2,"0"),flag])])
            with self.assertRaisesRegex(ValueError, "printable"):
                visible_edges.dxf_lines(table, [entity], profile=prof)

    def test_thin_section(self):
        import hlr_dump
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from pathlib import Path
        from tempfile import TemporaryDirectory
        body = BRepPrimAPI_MakeBox(gp_Pnt(0, -.00075, 0), 50, .0015, 30).Shape()
        with TemporaryDirectory() as root:
            path = Path(root)/'thin.step'
            writer = STEPControl_Writer()
            writer.Transfer(body, STEPControl_AsIs)
            writer.Write(str(path))
            cut = hlr_dump.extract_view(path, 'front', cut_at=0)['section']
            self.assertAlmostEqual(cut['total_area_mm2'], 1500, places=3)
            self.assertEqual([r['holes'] for r in cut['regions']], [[]])
            with self.assertRaises(ValueError):
                hlr_dump.extract_view(path, 'front', cut_at=3)


if __name__=='__main__':
    unittest.main()
