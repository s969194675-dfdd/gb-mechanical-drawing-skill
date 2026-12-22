"""Rebuild nested material rings from unordered, directed or reversed section edges."""
import math
from shapely import build_area
from shapely.geometry import LineString, MultiLineString, MultiPolygon


def assemble(paths, *, snap=1e-6):
    """Match exactly two endpoint incidences per vertex. Never fill an unmatched gap."""
    def num(x):
        if isinstance(x, bool) or not isinstance(x,(int,float)) or not math.isfinite(x):
            raise ValueError('expected a finite number')
        return float(x)
    if num(snap) <= 0 or not isinstance(paths, (tuple,list)) or not paths:
        raise ValueError('empty section or invalid snap distance')
    data, ends = [], []
    for path in paths:
        if not isinstance(path, (tuple,list)) or len(path)<2:
            raise ValueError('expected open or closed path')
        coords = []
        for point in path:
            if not isinstance(point, (tuple,list)) or len(point)!=2:
                raise ValueError('expected a 2D point')
            coords.append(tuple(map(num,point)))
        data.append(coords)
        ends.extend([coords[0],coords[-1]])
    for i, p in enumerate(ends):
        nearby = [j for j,q in enumerate(ends) if i != j and math.dist(p,q)<=snap]
        if len(nearby)!=1:
            raise ValueError('open chain, branch or ambiguous endpoints')
        j=nearby[0]
        if j>i:
            shared = tuple((a+b)/2 for a,b in zip(p,ends[j]))
            data[i//2][-(i%2)] = data[j//2][-(j%2)] = shared
    lines = []
    for coords in data:
        if any(math.dist(p,q)<=snap for p,q in zip(coords,coords[1:])):
            raise ValueError('zero length or below endpoint resolution')
        line=LineString(coords)
        if not line.is_simple:
            raise ValueError('self crossing path')
        lines.append(line)
    source=MultiLineString(lines)
    if not source.is_simple:
        raise ValueError('crossing or overlapping rings')
    region=build_area(source)
    if region.is_empty or not region.is_valid or not region.boundary.equals(source):
        raise ValueError('unresolved or unused boundary')
    return MultiPolygon([region]) if region.geom_type=='Polygon' else region
