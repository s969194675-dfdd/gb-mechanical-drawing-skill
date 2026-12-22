"""Geometry assembly, automatic placement and corrupted input controls. No CAD session."""
from _common import read_json as _read_json
from itertools import product
from pathlib import Path
import random
import unittest

from shapely.geometry import LineString, box
from cad_section import frame
from region_paths import assemble
from section_paths import boundary, reconstruct
from sheet_solver import solve
from sheet_layout import plan, draw_sheet
from visible_contacts import contacts
import numpy as np

REF = Path(__file__).resolve().parents[1] / 'references' / 'fixtures'
FRAME = [0,0,100,100]


def ring(x, y, w):
    return list(box(x,y,x+w,y+w).exterior.coords)


def rect(x, y, w=8):
    return dict(boxes=[[x,y,x+w,y+w]])


class Rings(unittest.TestCase):
    def test_reverse_and_split(self):
        points = ring(0,0,10)
        parts = [[a,b] for a,b in zip(points, points[1:])]
        parts[0].reverse()
        random.Random(68).shuffle(parts)
        self.assertAlmostEqual(assemble(parts).area, 100)

    def test_nested(self):
        paths = [ring(1,1,8), ring(0,0,10), ring(2,2,6), ring(21,8,2)]
        g = assemble(paths)
        self.assertEqual((len(g.geoms),g.area), (3,76))

    def test_open(self):
        with self.assertRaises(ValueError):
            assemble([ring(0,0,10)[:-1]])

    def test_ambiguous(self):
        for rings in ([ring(0,0,4), ring(4,4,1)], [ring(0,0,4), ring(1,2,4)],
                      [ring(0,0,4)]*2, [[[0,0],[1,1],[0,1],[1,0],[0,0]]]):
            with self.assertRaises(ValueError):
                assemble(rings)

    def test_snap(self):
        p = ring(0,0,3)
        p[-1] = [p[-1][0]+.0000007, p[-1][1]]
        self.assertAlmostEqual(assemble([p]).area,9,places=5)

    def test_bad_data(self):
        for bad in (float('nan'), float('inf'), True, '1'):
            with self.assertRaises(ValueError):
                assemble([[[0,0],[bad,0],[1,1],[0,0]]])

    def test_plane(self):
        with self.assertRaises(ValueError):
            frame([0]*3,[1,0,0],[.1,1,0])
        edge = dict(kind='AcDbLine',StartPoint=[0]*3,EndPoint=[2,0,.01])
        with self.assertRaises(ValueError):
            boundary(edge,np.zeros(3),np.eye(3)[:2],.001)

    def test_bad_measures(self):
        cut = dict(origin=[0]*3,right=[1,0,0],up=[0,1,0],
                   area=3.14159,perimeter=6.28318,
                   edges=[dict(kind='AcDbCircle',Center=[0]*3,Normal=[0,0,1],Radius=1)])
        self.assertAlmostEqual(reconstruct(cut).area,3.14,places=2)
        for key in ('area','perimeter'):
            with self.assertRaises(ValueError):
                reconstruct(dict(cut, **{key:42.}))


class Layout(unittest.TestCase):
    def test_diagonal(self):
        a = dict(segments=[[0,0,30,30]])
        b = dict(segments=[[0,30,30,0]])
        self.assertEqual(solve({'a':[a],'b':[b,rect(10,30)]},FRAME,[])['chosen'],{'a':0,'b':1})

    def test_touch(self):
        self.assertEqual(solve({'a':[rect(1,1)]},FRAME,[[9,9,30,30]],gap=0)['status'],'NO_LAYOUT')

    def test_budget(self):
        result = solve({'a':[rect(9,5)],'b':[rect(50,6)]}, FRAME, [], budget=1)
        self.assertEqual((result['chosen'], result['status']), ({},'LIMIT'))

    def test_no_partial_plot(self):
        class Empty:
            a4_compact = True
        cfg = _read_json(REF / 'n05_layout.json')
        cfg['obstacles']=[cfg['frame']]
        res = draw_sheet(Empty(),**cfg)
        self.assertEqual((res['status'],res['placements'],res['callouts']), ('NO_LAYOUT',[],[]))

    def test_shared_corner_and_alternates(self):
        cfg = _read_json(REF / 'n05_layout.json')
        out = plan(**cfg)
        self.assertEqual(out['status'], 'OK')
        self.assertEqual(len(out['chosen']), 7)
        self.assertGreaterEqual(sum(p['rank']>0 for p in out['placements']+out['callouts']), 4)
        self.assertEqual(out, plan(**cfg))

    def test_bad_group(self):
        for group in ({'a':[dict(segments=[[1,2,1,2]])]}, {'a':[rect(True,1)]}, {'a':[{}]}):
            with self.assertRaises(ValueError):
                solve(group,FRAME,[])

    def test_brute_force(self):
        rng = random.Random(255)
        for _ in range(40):
            choices = {str(i): [rect(rng.randrange(21),rng.randrange(21)) for j in range(3)] for i in range(4)}
            geom = [[box(*c['boxes'][0]) for c in group] for group in choices.values()]
            def compatible(indices):
                return all(geom[i][indices[i]].distance(geom[j][indices[j]])>=.8
                           for i in range(4) for j in range(i))
            feasible = any(compatible(k) for k in product(range(3), repeat=4))
            ans = solve(choices,FRAME,[])
            self.assertEqual(ans['status'], 'OK' if feasible else 'NO_LAYOUT')
            if feasible:
                self.assertTrue(compatible(list(ans['chosen'].values())))

    def test_contact(self):
        line = LineString([(1,0), (1,50)])
        pt,n = next(contacts([line],(2,10),2))
        self.assertEqual(pt.tolist(),[1,10])
        self.assertGreaterEqual(abs(next(contacts([line],(1,10),2,dot=True))[0][0]-1),.95)
        self.assertFalse(list(contacts([line],(5,10),2)))


if __name__ == '__main__':
    unittest.main()
