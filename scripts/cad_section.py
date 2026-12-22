"""AutoCAD temporary cut -> plain JSON. Only run on an isolated working document."""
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


def read_edge(e):
    kind = str(e.ObjectName)
    values = {'AcDbLine': ['StartPoint','EndPoint'],
              'AcDbCircle': ['Center','Normal','Radius'],
              'AcDbArc': ['Center','Normal','Radius','StartPoint','EndPoint','TotalAngle'],
              'AcDbEllipse': ['Center','Normal','MajorAxis','MinorAxis','StartParameter',
                              'EndParameter','StartPoint','EndPoint']}
    if kind not in values:
        raise ValueError('unsupported native edge ' + kind)
    edge = dict(kind=kind)
    for name in values[kind]:
        v = getattr(e, name)
        edge[name] = vec(v) if isinstance(v, (list, tuple)) else float(v)
    return edge


def extract(solid, origin, right, up):
    """Create and remove transient section and exploded geometry. Never saves."""
    from gb_cad_engine import P, RP
    p, r, u = frame(origin, right, up)
    def step(a):
        return P(*(x+y for x, y in zip(p, a)))
    reg = solid.SectionSolid(P(*p), step(r), step(u))
    if reg is None:
        raise ValueError('empty section or unsupported solid')
    edges = []
    try:
        area = float(reg.Area)
        perimeter = float(reg.Perimeter)
        leaves = []
        def expand(region, depth):
            if depth > 8:
                raise ValueError('unexpected nested region depth')
            children = [RP(e) for e in region.Explode()]
            edges.extend(children)
            if not children:
                raise ValueError('no section edges')
            for edge in children:
                if edge.ObjectName == 'AcDbRegion':
                    expand(edge, depth+1)
                else:
                    leaves.append(edge)
        expand(reg, 0)
        return dict(origin=p, right=r, up=u, area=area, perimeter=perimeter,
                    regions=1 + len(edges) - len(leaves),
                    edges=[read_edge(e) for e in leaves])
    finally:
        errors = []
        for obj in list(reversed(edges)) + [reg]:
            try:
                obj.Delete()
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError('cannot clear temporary geometry; discard working copy: ' + str(errors))

