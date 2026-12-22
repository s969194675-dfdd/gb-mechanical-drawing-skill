"""Geometry controls. These tests do not start AutoCAD or modify any source."""
import math
import unittest
from axis_profile import profile

pi=math.pi
def cyl(x,y,r,inside=False,arc=2*pi):return x,y,r,inside,arc


class AxisTests(unittest.TestCase):
    def test_halves(self):
        q=profile([cyl(-4,5,3,False,pi)]*2,-4,5,81*pi)
        self.assertEqual(q['area'],54)

    def test_sleeve(self):
        q=profile([cyl(0,20,5),cyl(0,20,3,True)],0,20,320*pi)
        self.assertEqual(q['area'],80)

    def test_partial(self):
        with self.assertRaises(ValueError):profile([cyl(0,4,5,False,pi)],0,4,100*pi)

    def test_overlapping(self):
        with self.assertRaises(ValueError):profile([cyl(0,4,5),cyl(0,4,6)],0,4,100*pi)

    def test_gap(self):
        with self.assertRaises(ValueError):profile([cyl(0,2,4),cyl(3,5,4)],0,5,64*pi)

    def test_zero(self):
        with self.assertRaises(ValueError):profile([cyl(0,4,0)],0,4,0)

    def test_void(self):
        with self.assertRaises(ValueError):profile([cyl(0,10,4),cyl(0,10,5,True)],0,10,90*pi)

    def test_disconnected(self):
        with self.assertRaises(ValueError):
            profile([cyl(0,2,1),cyl(2,5,4),cyl(2,5,2,True)],0,5,38*pi)

    def test_volume(self):
        with self.assertRaises(ValueError):profile([cyl(0,4,5)],0,4,99*pi)

    def test_flag(self):
        for val in ('0',0,1,None):
            with self.assertRaises(ValueError):profile([cyl(0,4,5,val)],0,4,100*pi)

    def test_adjacent(self):
        q=profile([cyl(0,2,3),cyl(2,5,3)],0,5,45*pi)
        self.assertEqual(q['segments'],[[0,5,0,3]])

    def test_blind(self):
        q=profile([cyl(0,5,4),cyl(2,5,2,True)],0,5,68*pi)
        self.assertEqual(q['segments'],[[0,2,0,4],[2,5,2,4]])


from bore_stack import classify


class StackTests(unittest.TestCase):
    def test_adjacency(self):
        m=classify([[15,60,5.5,False,False],[0,15,12,False,False]])
        self.assertEqual(m,[dict(kind='stepped_through',open=['low','high'],stages=[[0,15,12],[15,60,5.5]])])

    def test_high(self):
        self.assertEqual(classify([[13,35,3.1,True,False]])[0]['open'],['high'])

    def test_low(self):
        self.assertEqual(classify([[-9,8,2,False,True]])[0]['open'],['low'])

    def test_cross_gap(self):
        self.assertEqual(len(classify([[0,10,2,False,False],[11,12,2,False,False]])),2)

    def test_closed(self):
        self.assertEqual(classify([[5,7,1,True,True]])[0]['kind'],'closed')

    def test_stepped_blind(self):
        m=classify([[5,7,1,True,False],[7,9,2,False,False]])
        self.assertEqual(m[0]['kind'],'stepped_blind')

    def test_blocked(self):
        with self.assertRaises(ValueError):classify([[5,7,1,True,True],[7,9,2,False,False]])

    def test_overlap(self):
        with self.assertRaises(ValueError):classify([[5,7,1,True,False],[6,9,2,False,False]])

    def test_merge(self):
        self.assertEqual(classify([[5,7,1,False,False],[7,9,1,False,False]])[0]['stages'],[[5,9,1]])

    def test_bad(self):
        for v in [True,None,'2',0,-1,math.nan,math.inf]:
            with self.assertRaises(ValueError):classify([[0,5,v,True,False]])

    def test_actual(self):
        from bore_probe import inspect
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        body=BRepPrimAPI_MakeBox(90,34,12).Shape()
        for x,r,z in [(12,3,-1),(42,2,5),(66,3,-1),(66,6,8),(0,3,-1)]:
            cut=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x,15,z),gp_Dir(0,0,1)),r,20).Shape()
            body=BRepAlgoAPI_Cut(body,cut).Shape()
        q=inspect(body)
        self.assertEqual([c['kind'] for c in q['bores']],['through','blind','stepped_through'])
        self.assertEqual(q['review'][0]['reason'],'partial wall')

from instance_bom import bom,check


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(name='垫片',definition=d,path=str(i),volume=14.) for i,d in enumerate(('a','a','b'))]
        self.table=bom(self.rows)
        self.leaders=[[1,'1'],[2,'2']]

    def test_not_name(self):
        self.assertEqual([r['quantity'] for r in self.table],[2,1])

    def test_second_occurrence(self):
        self.assertTrue(check(self.rows,self.table,self.leaders))

    def test_invalid_path(self):
        with self.assertRaises(ValueError):check(self.rows,self.table,[[1,'2'],[2,'0']])

    def test_count(self):
        self.table[0]['quantity']=1
        with self.assertRaises(ValueError):check(self.rows,self.table,self.leaders)

    def test_duplicated_instance(self):
        self.rows.append(self.rows[1])
        with self.assertRaises(ValueError):bom(self.rows)

    def test_scale_change(self):
        self.rows[1]['volume']*=10
        with self.assertRaises(ValueError):bom(self.rows)

    def test_no_callout(self):
        with self.assertRaises(ValueError):check(self.rows,self.table,self.leaders[:1])

    def test_wrong_callout(self):
        with self.assertRaises(ValueError):check(self.rows,self.table,[[1,'0'],[1,'1']])

    def test_occluded(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        from group_step import Rays
        objects=[BRepPrimAPI_MakeBox(gp_Pnt(0,y,0),8,5,3).Shape() for y in [10,0]]
        rays=Rays(objects,[0,0,0,8,15,3])
        self.assertEqual(rays.first('F',4,2),1)
        self.assertEqual(rays.first('L',3,1),0)
        self.assertEqual(rays.first('T',4,6),-1)

    def test_overlapping(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        from interface_probe import interfaces
        objects=[BRepPrimAPI_MakeBox(gp_Pnt(0,y,0),8,5,3).Shape() for y in [4,0]]
        self.assertAlmostEqual(interfaces(self.rows[:2],objects)[0]['common_mm3'],24)

    def test_ambiguous(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from group_step import Rays
        a=BRepPrimAPI_MakeBox(3,2,5).Shape()
        self.assertEqual(Rays([a,a],[0,0,0,3,2,5]).first('F',1,2),-1)

if __name__=='__main__':
    unittest.main()
