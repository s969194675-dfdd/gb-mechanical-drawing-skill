"""Independent paper coordinates for a 100 x 60 x 10 plate with one 8 mm bore."""
import copy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import plate_complete as pc
from plate_binding import CENTER
import regression_plate as fixtures
from regression_plate import entity, DIM, OUTLINE


class CompleteTests(unittest.TestCase):
    def setUp(self):
        base = fixtures.PlateTests()
        self.addCleanup(base.doCleanups)
        base.setUp()
        base.model["through"] = 10.
        base.model["bounds"] = [0,0,0,100,60,10]
        base.model["sha256"] = "a"*64
        self.model = base.model
        self.change = base.change
        self.dims, self.blocks = base.entities, base.blocks
        for i, e in enumerate(self.dims[:5]):
            self.change(e, 5, "profile"+str(i))
        corners = [(100,190),(200,190),(200,200),(100,200)]
        for n, (a,b) in enumerate(zip(corners, corners[1:]+corners[:1])):
            self.dims.append(entity("LINE", {5:"side"+str(n),8:OUTLINE,
                                              10:a[0],20:a[1],11:b[0],21:b[1]}))
        self.thick = entity("DIMENSION", {5:"T",2:"*T",3:"GB_DIM",8:DIM,70:32,42:10,50:90,
                                          10:90,20:200,11:87,21:195,13:100,23:190,14:100,24:200})
        self.dia = entity("DIMENSION", {5:"D",2:"*D",3:"GB_DIM",8:DIM,70:35,42:8,
                                        10:116,20:120,15:124,25:120,11:138,21:123})
        self.dims.extend([self.dia, self.thick])
        for key in ("*W", "*L", "*H", "*B"):
            self.change(self.blocks[key][0], 71, 5)
            if key in ("*H", "*B"):
                self.change(self.blocks[key][0], 11, 0)
                self.change(self.blocks[key][0], 21, 1)
        def line(x,y,u,v):
            return entity("LINE",{8:DIM,10:x,20:y,11:u,21:v})
        def tip(y, sign):
            return entity("SOLID",{8:DIM,10:89.5,20:y+sign*3,11:90.5,21:y+sign*3,
                                   12:90,22:y,13:90,23:y})
        self.label = entity("MTEXT",{8:DIM,1:"∅8",40:3.5,10:138,20:123,71:5})
        self.blocks["*D"] = [self.label, line(116,120,145,120)]
        self.blocks["*T"] = [entity("MTEXT",{8:DIM,1:"10",40:3.5,10:87,20:195,71:5,11:0,21:1}),
                             line(100,190,88,190),line(100,200,88,200),line(90,193,90,197),
                             tip(190,1),tip(200,-1)]
        base.tables["BLOCK_RECORD"] = []
        self.triangles, self.strokes = [], []
        for idx,e in enumerate([v for v in self.dims if v["kind"]=="DIMENSION"]):
            key, owner = "*D"+str(idx), str(100+idx)
            self.blocks[key] = self.blocks.pop(dict(e["tags"])[2])
            self.change(e,2,key)
            base.tables["BLOCK_RECORD"].append(entity("BLOCK_RECORD",{2:key,5:owner}))
            for p in self.blocks[key]:
                self.change(p,330,owner)
                t = dict(p["tags"])
                if p["kind"] == "SOLID":
                    self.triangles.append([pc._pt(t,k) for k in (10,11,12)])
                if p["kind"] == "LINE":
                    self.strokes.append([pc._pt(t,k) for k in (10,11)])
        base.tables["LAYER"].append(entity("LAYER",{2:CENTER,6:"CENTER2",370:25}))
        self.axis = entity("LINE",{5:"A",8:CENTER,10:120,20:187,11:120,21:203,48:.258})
        self.dims.extend([self.axis,
                          entity("LINE",{5:"CX",8:CENTER,10:113,20:120,11:127,21:120,48:.226}),
                          entity("LINE",{5:"CY",8:CENTER,10:120,20:113,11:120,21:127,48:.226})])
        self.ink = NS(at=lambda point, radius: True, gap=lambda point: True)
        self.center_strokes = [((120,a),(120,b)) for a,b in
                               [(187,190),(191,192),(193,197),(198,199),(200,203)]]
        for a,b in [(113,115),(116,116.5),(117,123),(123.5,124),(125,127)]:
            self.center_strokes.extend([((120,a),(120,b)), ((a,120),(b,120))])
        norm = NS(entities=self.dims, blocks=self.blocks, tables=base.tables, normalized=False,
                  space_mode="model_1to1", block_bases={k:(0.,0.) for k in self.blocks})
        norm.checked = lambda: norm
        self.snap = NS(normalized=norm, layers=pc.face.parse_layer_table(base.tables),
                       body=None, sources=dict(step="s",pdf="p",dxf="d"),
                       fingerprints=dict(step="a"*64,dxf="d",pdf="p"),
                       profile=NS(is_default_gb_skill=True, is_partial=False))
        self.views = [dict(view="top",offset=[100,100],scale=1),
                      dict(view="front",offset=[100,190],scale=1)]
        self.rows = [dict(**v, status="PASS_SCOPED",cut_at=None,step_sha256="a"*64,
                          dxf_sha256="d",pdf_sha256="p",result=dict(ok=True,window_mm=window))
                     for v,window in zip(self.views,[[99,99,201,161],[99,189,201,201]])]
        self.proof = dict(status="PASS_DIRECT",checks=[dict(handle="D",errors=[])],unmatched=[])
        self.cfg = dict(origin=[100,100], bind_view="top")

    def read(self):
        core = NS(bounds=lambda _: [0,0,0,100,60,10])
        with patch.dict("sys.modules", {"ocp_core":core}), \
             patch("plate_axes.printed_axes",return_value=(self.center_strokes,self.ink)), \
             patch.object(pc.dd,"graphic",return_value=(self.triangles,self.strokes)), \
             patch.object(pc.dd,"check",return_value=self.proof):
            return pc.inspect(self.snap,self.cfg,self.views,self.rows,None)

    def rules(self):
        return [v["rule"] for v in self.read()["issues"]]

    def test_good(self):
        result = self.read()
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["thickness"]["handles"], ["T"])
        self.assertEqual(result["diameter"]["handles"], ["D"])
        self.assertEqual(result["diameter"]["value_mm"], 8)
        self.assertEqual(result["face"]["network"]["rank"], 4)

    def test_missing_diameter(self):
        self.dims.remove(self.dia)
        self.assertIn("MISSING_DIAMETER", self.rules())

    def test_mixed_group(self):
        self.model["holes"].append((80.,20.,6.))
        self.change(self.dia,1,"2×<>")
        self.change(self.label,1,"2×∅8")
        with self.assertRaisesRegex(ValueError, "equal hole diameters"):
            self.read()

    def test_corrupt_mtext(self):
        original = self.label["tags"][:]
        for code, value in [(11,1), (21,0), (40,"invalid"), (40,"nan"), (1,"")]:
            with self.subTest(code=code, value=value):
                self.label["tags"] = original[:]
                self.change(self.label,code,value)
                self.assertIn("NATIVE_DIMENSION", self.rules())

    def test_center_clearance(self):
        from drafting_canvas import RecordingCanvas
        for other in [(120,134), (133,120), (134,120), (120,180)]:
            draw = RecordingCanvas()
            with self.assertRaisesRegex(ValueError, "clearance"):
                draw.plate_hole_projection([(120,120),other],4,190,200)
            self.assertEqual(draw.operations,[])

    def test_printed_center_layer(self):
        import fitz
        import plate_axes as axes
        with fitz.open() as doc:
            layer = doc.add_ocg(CENTER)
            page = doc.new_page(width=300, height=300)
            k = axes.PT
            def line(a,b,oc):
                page.draw_line((20*k,300-a*k),(20*k,300-b*k), width=.25*k, oc=oc)
            for a,b in [(10,14),(15,16),(17,21)]:
                line(a,b,layer)
            segments, ink = axes.printed_axes(doc)
            self.assertEqual(len(segments),3)
            def matches():
                return axes._chain(axes.printed_axes(doc),0,[20,15.5],10,21,cross=False)
            self.assertTrue(matches())
            line(10,21,0)
            self.assertFalse(matches())

    def test_shared_axis_members(self):
        import plate_axes as axes
        features = [dict(id=str(y),center=[120,y],radius=4) for y in (120,150)]
        self.dims.extend([entity("LINE",{5:"BX",8:CENTER,10:113,20:150,11:127,21:150,48:.226}),
                          entity("LINE",{5:"BY",8:CENTER,10:120,20:143,11:120,21:157,48:.226})])
        for a,b in [(143,145),(146,146.5),(147,153),(153.5,154),(155,157)]:
            self.center_strokes.extend([((120,a),(120,b)), ((a-30,150),(b-30,150))])
        with patch.object(axes,"printed_axes",return_value=(self.center_strokes,self.ink)):
            rows = axes.inspect_axes(self.snap,features,[100,190,200,200],None)
        self.assertEqual(len(rows),5)
        self.assertFalse(any(r["issues"] for r in rows))
        self.assertEqual(rows[-1]["members"],["120","150"])

    def test_no_edge_axis(self):
        self.dims.remove(self.axis)
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_no_circle_cross(self):
        self.dims.pop()
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_hidden_axis(self):
        self.change(self.axis,60,1)
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_solid_axis(self):
        self.change(self.axis,6,"CONTINUOUS")
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_thick_axis(self):
        self.change(self.axis,370,50)
        self.assertIn("CENTER_STYLE", self.rules())

    def test_short_axis(self):
        self.change(self.axis,20,189)
        self.assertIn("CENTER_EXTENT", self.rules())

    def test_axis_scale(self):
        self.change(self.axis,48,50)
        self.assertIn("CENTER_STYLE", self.rules())

    def test_moved_axis(self):
        for code in (10,11):
            self.change(self.axis,code,120.001)
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_repeated_axis(self):
        repeated = copy.deepcopy(self.axis)
        self.change(repeated,5,"again")
        self.dims.append(repeated)
        self.assertIn("MISSING_OR_AMBIGUOUS_CENTER", self.rules())

    def test_missing_axis_print(self):
        del self.center_strokes[:5]
        self.assertIn("CENTER_PRINT", self.rules())

    def test_continuous_print(self):
        self.center_strokes[:5] = [((120,187),(120,203))]
        self.assertIn("CENTER_PRINT", self.rules())

    def test_wrong_dash(self):
        self.center_strokes[1] = ((120,190.3),(120,192.8))
        self.assertIn("CENTER_PRINT", self.rules())

    def test_filled_gaps(self):
        self.ink.gap = lambda point: False
        self.assertIn("CENTER_PRINT", self.rules())

    def test_same_column(self):
        from drafting_canvas import RecordingCanvas
        draw = RecordingCanvas()
        draw.plate_hole_projection([(120,120),(120,150)],4,190,200)
        axes = [line for line in draw.operations if line[0]=="line" and line[3]==CENTER]
        self.assertEqual(len(axes),5)
        self.assertEqual(axes[-1][1:3],((120,187),(120,203)))
        self.assertEqual(sum(op[0]=="line" and op[3].startswith("03_") for op in draw.operations),2)

    def test_invalid_grid(self):
        from drafting_canvas import RecordingCanvas
        draw = RecordingCanvas()
        with self.assertRaises(ValueError):
            draw.plate_hole_projection([(120,120),(130,120),(130,150)],4,190,200)
        self.assertEqual(draw.operations,[])

    def test_missing_thickness(self):
        self.dims.remove(self.thick)
        self.assertIn("MISSING_THICKNESS", self.rules())

    def test_duplicate(self):
        duplicate = copy.deepcopy(self.thick)
        self.change(duplicate,5,"duplicate")
        self.dims.append(duplicate)
        self.assertIn("NATIVE_DIMENSION", self.rules())

    def test_thickness_inside(self):
        for code in (13,14):
            self.change(self.thick, code, 110)
        self.assertIn("THICKNESS_ENDPOINTS", self.rules())

    def test_thickness_short(self):
        self.change(self.thick,24,199)
        self.assertIn("THICKNESS_ENDPOINTS", self.rules())

    def test_thickness_wrong(self):
        self.change(self.thick,42,8)
        self.assertIn("WRONG_MEASUREMENT", self.rules())

    def test_thickness_override(self):
        self.change(self.thick,1,"10")
        self.assertIn("OVERRIDE_OR_REFERENCE", self.rules())

    def test_thickness_cross(self):
        self.change(self.thick,23,160)
        self.assertIn("NO_UNIQUE_VIEW", self.rules())

    def test_shift(self):
        self.change(self.dia,10,116.001)
        self.change(self.dia,15,124.001)
        self.assertIn("DIAMETER_ENDPOINTS", self.rules())

    def test_chord(self):
        self.change(self.dia,10,116.001)
        self.change(self.dia,15,123.999)
        self.assertIn("DIAMETER_ENDPOINTS", self.rules())

    def test_display(self):
        self.change(self.label,1,"∅8.001")
        self.assertIn("DIAMETER_DISPLAY", self.rules())

    def test_nominal(self):
        self.change(self.dia,42,8.001)
        self.assertIn("DIAMETER_MEASUREMENT", self.rules())

    def test_wrong_factor(self):
        self.dia["tags"].extend([(1070,"144"),(1040,"2")])
        self.assertIn("DIAMETER_MEASUREMENT", self.rules())

    def test_count(self):
        self.change(self.dia,1,"2×<>")
        self.assertIn("DIAMETER_OVERRIDE", self.rules())

    def test_moved(self):
        self.change(self.label,10,147)
        self.assertIn("DIAMETER_DETACHED", self.rules())

    def test_wrong_owner(self):
        self.change(self.label,330,"500")
        self.assertIn("NATIVE_DIMENSION", self.rules())

    def test_label_direction(self):
        self.change(self.blocks["*D5"][0],21,218.1)
        self.assertIn("NATIVE_DIMENSION", self.rules())

    def test_label_position(self):
        self.change(self.blocks["*D5"][0],20,195.1)
        self.assertIn("DISPLAY_MISMATCH", self.rules())

    def test_wrong_direct(self):
        self.proof["checks"][0]["handle"]="T"
        self.assertIn("DIAMETER_EVIDENCE", self.rules())

    def test_direct_review(self):
        self.proof["status"]="REVIEW"
        self.assertIn("DIAMETER_EVIDENCE", self.rules())

    def test_unprinted(self):
        self.strokes.pop()
        self.assertIn("LINEAR_PRINT", self.rules())

    def test_ambiguous_print(self):
        self.triangles.append(self.triangles[-1])
        self.assertIn("LINEAR_PRINT", self.rules())

    def test_wrong_placement(self):
        self.views[1]["offset"][0] += 1
        self.rows[1]["result"]["window_mm"] = [100,189,202,201]
        with self.assertRaisesRegex(ValueError, "aligned"):
            self.read()

    def test_wrong_source(self):
        self.rows[1]["pdf_sha256"]="stale"
        with self.assertRaisesRegex(ValueError,"unverified projection"):
            self.read()

    def test_missing_view(self):
        self.views.pop()
        with self.assertRaisesRegex(ValueError,"two distinct"):
            self.read()


if __name__ == "__main__":
    unittest.main()
