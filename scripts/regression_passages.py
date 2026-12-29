"""Independent B-Rep controls for new geometry paths."""
import math
import unittest

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir

import feature_catalog as fc
import round_intent as ri

SOURCE = "b"*64


def cylinder(point,direction,r,h):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*point),gp_Dir(*direction)),r,h).Shape()


def cut(body,tool):
    return BRepAlgoAPI_Cut(body,tool).Shape()


def box():
    return BRepPrimAPI_MakeBox(70,60,40).Shape()


def disk(n=0):
    body = cylinder((0,0,0),(0,0,1),50,12)
    for i in range(n):
        angle = i*math.tau/n
        p = (35*math.cos(angle),35*math.sin(angle),-1)
        body = cut(body,cylinder(p,(0,0,1),4,14))
    return body


class Geometry(unittest.TestCase):
    def test_oblique(self):
        tool = cylinder((18,30,-4),(.5,0,1),4,60)
        result = fc.catalog(cut(box(),tool),SOURCE)
        row, = result["bores"]
        self.assertEqual(row["kind"],"oblique_through")
        self.assertAlmostEqual(row["length_mm"],math.sqrt(2000),5)
        self.assertEqual(row["stages"][0]["start_mm"],[20,30,0])

    def test_blind_tilt(self):
        body = cut(box(),cylinder((18,30,-4),(.5,0,1),4,30))
        result = fc.catalog(body,SOURCE)
        self.assertFalse(result["bores"])
        self.assertEqual(result["status"],"REVIEW")

    def test_thin_web(self):
        body = cut(box(),cylinder((20,30,-1),(0,0,1),4,21))
        body = cut(body,cylinder((20,30,20.002),(0,0,1),4,21))
        self.assertFalse(fc._tube_clear(body,[20,30,0],[20,30,40],4))
        self.assertFalse(any(b["kind"]=="through" for b in fc.catalog(body,SOURCE)["bores"]))

    def test_annular_void(self):
        tool = cut(cylinder((30,30,5),(0,0,1),15,30),cylinder((30,30,4),(0,0,1),10,32))
        body = cut(box(),tool)
        body = cut(body,cylinder((30,30,-1),(0,0,1),5,42))
        result = fc.catalog(body,SOURCE)
        self.assertEqual(len(result["bores"]),1)
        row, = result["bores"]
        self.assertEqual(row["stages"][0]["diameter_mm"],10)
        self.assertEqual(row["length_mm"],40)
        self.assertEqual(result["status"],"REVIEW")

    def test_core(self):
        tool = cut(cylinder((30,30,-1),(0,0,1),15,42),cylinder((30,30,-2),(0,0,1),4,44))
        self.assertFalse(fc._tube_clear(cut(box(),tool),[30,30,0],[30,30,40],15))

    def test_cross(self):
        body = cut(box(),cylinder((20,30,-1),(0,0,1),5,42))
        body = cut(body,cylinder((20,-1,20),(0,1,0),3,62))
        result = fc.catalog(body,SOURCE)
        self.assertEqual(len(result["junctions"]),1)
        link, = result["junctions"]
        self.assertEqual(sorted(t["diameter_mm"] for t in link["walls"]),[6,10])
        self.assertEqual(len(result["bores"]),2)
        self.assertTrue(all(row["wall_junctions"]==[link["id"]] for row in result["bores"]))

    def test_skew(self):
        body = cut(box(),cylinder((20,30,-1),(0,0,1),5,42))
        body = cut(body,cylinder((29,-1,20),(0,1,0),3,62))
        self.assertEqual(fc.catalog(body,SOURCE)["junctions"],[])

    def test_disk(self):
        body = disk()
        p = ri.plan(body,fc.catalog(body,SOURCE))
        self.assertEqual((p["outer_mm"],p["thickness_mm"],p["patterns"]),(100,12,[]))
        self.assertTrue(p["flat_audit_supported"])

    def test_bolt_circle(self):
        body = disk(4)
        inv = fc.catalog(body,SOURCE)
        p = ri.plan(body,inv)
        g, = p["patterns"]
        self.assertEqual(g["pitch_diameter_mm"],70)
        self.assertEqual(set(g["members"]),{b["id"] for b in inv["bores"]})

    def test_extra_hole(self):
        body = cut(disk(4),cylinder((14,17,-1),(0,0,1),3,14))
        p = ri.plan(body,fc.catalog(body,SOURCE))
        self.assertFalse(p["flat_audit_supported"])
        self.assertEqual(p["status"],"REVIEW")

    def test_missing_wall(self):
        body = disk(4)
        inv = fc.catalog(body,SOURCE)
        inv["bores"].pop()
        with self.assertRaisesRegex(ValueError,"unexplained"):
            ri.plan(body,inv)

    def test_reject_block(self):
        body = box()
        with self.assertRaises(ValueError):
            ri.plan(body,fc.catalog(body,SOURCE))


if __name__=="__main__":
    unittest.main()
