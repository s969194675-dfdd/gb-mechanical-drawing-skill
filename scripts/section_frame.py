"""Pure validation for section axes and origins."""
import math

def vec(value):
    if not isinstance(value, (tuple,list)) or any(isinstance(x, bool) or not isinstance(x,(int,float)) for x in value):
        raise ValueError('expected numeric xyz')
    v = tuple(float(x) for x in value)
    if len(v) != 3 or not all(math.isfinite(x) for x in v):
        raise ValueError('expected finite 3D coordinates')
    return v


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def frame(origin, right, up):
    p, r, u = map(vec, (origin, right, up))
    if max(abs(dot(r, u)), abs(dot(r, r)-1), abs(dot(u, u)-1)) > 1e-8:
        raise ValueError('cut plane axes must be orthonormal')
    return p, r, u
