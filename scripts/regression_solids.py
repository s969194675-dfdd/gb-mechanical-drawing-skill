"""Independent geometry, degeneracy and failure-path tests. No native CAD sessions."""
from _common import read_json as _read_json
import math
import random
import unittest

import numpy as np
from mesh_visibility import MeshScene
from solid_intervals import AmbiguousCut, compile_solid
from solid_probe import compare, n04_area, BASE

X = [1, 0, 0]
Y = [0, 1, 0]
Z = [0, 0, 1]
ORIGIN = [0, 0, 0]
BALL = dict(kind='sphere', center=ORIGIN, radius=2)
BOX = dict(kind='box', lo=[-5]*3, hi=[5]*3)
TILT = dict(kind='cylinder', a=[-3, 0, -4], b=[3, 0, 4], radius=2)


def op(kind, a, b):
    return dict(kind=kind, left=a, right=b)


def model():
    return _read_json(BASE / 'references/fixtures/n04_solid.json')


class Material(unittest.TestCase):
    def test_tilt_and_caps(self):
        p = compile_solid(TILT)
        np.testing.assert_allclose(p(ORIGIN, X), [[-2.5, 2.5]])
        np.testing.assert_allclose(p(ORIGIN, [3, 0, 4]), [[-1, 1]])
        self.assertEqual(p([3.1, 0, 4.2], Y), [])

    def test_scale_reversal(self):
        np.testing.assert_allclose(compile_solid(BALL)([4, 0, 0], [-2, 0, 0]), [[1, 3]])
        self.assertEqual(compile_solid(BALL)([4, 0, 0], X), [[-6, -2]])

    def test_intersection_and_union(self):
        p = compile_solid(op('intersection', BALL, TILT))
        np.testing.assert_allclose(p(ORIGIN, X), [[-2, 2]])
        q = compile_solid(op('union', BALL, dict(BALL, center=[3, 0, 0])))
        self.assertEqual(q(ORIGIN, X), [[-2, 5]])

    def test_tangencies(self):
        for shape, start, axis in [(BALL, [0, 2, 0], X), (BOX, [0, 5, 0], X),
                                   (TILT, [3, 0, 4], Y), (TILT, [0, 2, 0], X)]:
            with self.assertRaises(AmbiguousCut):
                compile_solid(shape)(start, axis)

    def test_masked_tangent(self):
        self.assertEqual(compile_solid(op('union', BOX, BALL))([0, 2, 0], X), [[-5, 5]])

    def test_bad_inputs(self):
        for bad in [dict(BALL, radius=True), dict(BALL, radius=float('nan')), dict(BOX, hi=[-5]*3),
                    dict(TILT, a=TILT['b']), dict(TILT, through=True), dict(kind='spline')]:
            with self.assertRaises(ValueError):
                compile_solid(bad)
        with self.assertRaises(ValueError):
            compile_solid(TILT)(ORIGIN, ORIGIN)

    def test_crossing_bores(self):
        probe = compile_solid(model())
        np.testing.assert_allclose(probe([0, 0, 20], X), [[0, 39], [55, 96]])
        np.testing.assert_allclose(probe([0, 0, 35], X),
                                   [[0, 50.75], [65.75, 81-math.sqrt(31.25)], [81+math.sqrt(31.25), 96]])

    def test_independent_points(self):
        # Independent implicit equations, non-axis-aligned rays, signed parameters.
        rng = random.Random(67)
        cut = compile_solid(model())
        counts = [0, 0]
        for _ in range(600):
            x, y, z = rng.uniform(21, 89), rng.uniform(-9, 9), rng.uniform(-1, 41)
            expected = (0 < z < 40 and (0.8*(x-32)-0.6*z)**2 + y*y > 36
                        and (x-47)**2 + (z-20)**2 > 64
                        and (x-81)**2 + y*y + (z-40)**2 > 56.25)
            d = [rng.uniform(-5, 5) for _ in range(3)]
            t = rng.uniform(-10, 10)
            pos = [v-t*w for v, w in zip([x, y, z], d)]
            self.assertEqual(expected, any(a < t < b for a, b in cut(pos, d)))
            counts[int(expected)] += 1
        self.assertGreater(min(counts), 100)

    def test_missing_cross_hole(self):
        node = model()
        node['right']['left'] = node['right']['left']['left']
        self.assertGreater(n04_area(compile_solid(node), 'Z', 20) - 4480, 700)

    def test_missing_planes(self):
        with self.assertRaises(ValueError):
            compare(model(), [])


def face(z=1):
    return np.array([[[-2, -2, z], [2, -2, z], [2, 2, z]],
                     [[-2, -2, z], [2, 2, z], [-2, 2, z]]], dtype=float)


class Visibility(unittest.TestCase):
    def test_occlusion(self):
        s = MeshScene({'rear': face(4), 'front': face(2), 'behind': face(-1)})
        self.assertEqual(s.probe(ORIGIN, Z, X, Y)['owner'], 'front')
        self.assertEqual(s.probe([0, 0, 5], [0, 0, -2], X, Y)['owner'], 'rear')

    def test_tie(self):
        s = MeshScene({'rear': face(1.04), 'front': face()})
        self.assertEqual(s.first_hit(ORIGIN, Z)['status'], 'AMBIGUOUS')
        self.assertEqual(s.first_hit(ORIGIN, Z, depth_tol=.01)['owner'], 'front')

    def test_boundary(self):
        self.assertEqual(MeshScene({'f': face()}).probe([2, 0, 0], Z, X, Y)['status'], 'AMBIGUOUS')

    def test_bbox_false_positive(self):
        s = MeshScene({'f': face()[:1]})
        self.assertEqual(s.probe([-1, 1, 0], Z, X, Y)['status'], 'MISS')

    def test_degenerate(self):
        for mesh in [np.zeros((1, 3, 3)), face(np.nan), [], face().astype(str)]:
            with self.assertRaises(ValueError):
                MeshScene({'bad': mesh, 'good': face()})

    def test_invalid_frame(self):
        s = MeshScene({'f': face()})
        for a, b in [(Y, Y), (ORIGIN, Y), (Z, Y)]:
            with self.assertRaises(ValueError):
                s.probe(ORIGIN, Z, a, b)


if __name__ == '__main__':
    unittest.main()
