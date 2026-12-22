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


if __name__=='__main__':
    unittest.main()
