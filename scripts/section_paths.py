"""Rebuild material in the local cut plane from AutoCAD Region.Explode evidence."""
from _common import read_json as _read_json, require
import argparse
import json
import math
from pathlib import Path

import numpy as np
from section_frame import frame, vec
from region_paths import assemble





def boundary(edge, origin, axes, chord):
    kind = edge['kind']
    if kind == 'AcDbLine':
        xyz = np.array([vec(edge[k]) for k in ('StartPoint', 'EndPoint')])
    else:
        c = np.array(vec(edge['Center']))
        n = np.array(vec(edge['Normal']))
        require(abs(np.linalg.norm(n)-1) < 1e-7 and np.max(np.abs(axes @ n)) < 1e-7,
                'curve not parallel to plane')
        a, b = 0., math.tau
        if kind == 'AcDbEllipse':
            u, v = np.array(vec(edge['MajorAxis'])), np.array(vec(edge['MinorAxis']))
            a, b = edge['StartParameter'], edge['EndParameter']
            if b < a:
                b += math.tau
            require(min(np.linalg.norm(u), np.linalg.norm(v)) > 0 and
                    abs(u @ v) <= 1e-8*np.linalg.norm(u)*np.linalg.norm(v), 'bad ellipse')
        elif kind in ('AcDbCircle', 'AcDbArc'):
            radius = edge['Radius']
            require(not isinstance(radius, bool) and math.isfinite(radius) and radius > 0, 'bad radius')
            u = radius*axes[0]
            if kind == 'AcDbArc':
                u = np.array(vec(edge['StartPoint']))-c
                b = edge['TotalAngle']
                require(abs(np.linalg.norm(u)-radius) < 1e-6, 'arc radius mismatch')
            v = np.cross(n, u)
        else:
            raise ValueError('unsupported edge type: ' + str(kind))
        radius = max(np.linalg.norm(u), np.linalg.norm(v))
        require(0 < b-a <= math.tau+1e-8 and radius > chord, 'invalid sweep or chord')
        # Bound the linear interpolation error by max |curve second derivative| * dt²/8.
        count = max(4, math.ceil((b-a)*math.sqrt(radius/(8*chord))))
        require(count <= 100000, 'curve subdivision budget exceeded')
        t = np.linspace(a, b, count+1)[:, None]
        xyz = c + np.cos(t)*u + np.sin(t)*v
        if kind != 'AcDbCircle':
            for i, k in ((0, 'StartPoint'), (-1, 'EndPoint')):
                require(math.dist(xyz[i], vec(edge[k])) <= 1e-6, 'curve endpoint mismatch')
    relative = xyz - origin
    require(np.max(np.abs(relative @ np.cross(*axes))) < 1e-6, 'edge left cut plane')
    return (relative @ axes.T).tolist()


def reconstruct(section, *, chord=.0002):
    require(isinstance(chord, (int, float)) and not isinstance(chord, bool) and
            0 < chord <= .01, 'invalid chord bound')
    p, r, u = frame(*(section[k] for k in ('origin', 'right', 'up')))
    paths = [boundary(edge, np.array(p), np.array([r, u]), chord) for edge in section['edges']]
    shape = assemble(paths)
    area, length = section['area'], section['perimeter']
    require(area > 0 and length > 0 and math.isfinite(area+length), 'invalid native measures')
    require(abs(shape.area-area) <= chord*length + 1e-6, 'native area mismatch')
    require(abs(shape.length-length) <= .02, 'native perimeter mismatch')
    return shape


def draw_section(draw, cut, offset, scale_denom=1., *, hatch_scale=1.25, chord=.0002):
    """Draw only cut material. One closed hatch per connected piece, with all its holes."""
    if any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) or v <= 0
           for v in (scale_denom, hatch_scale)):
        raise ValueError('invalid scale')
    x0, y0 = offset
    if not all(math.isfinite(v) for v in (x0,y0)):
        raise ValueError('invalid offset')
    shape = reconstruct(cut, chord=chord)
    records = []
    for piece in shape.geoms:
        loops = []
        for loop in [piece.exterior, *piece.interiors]:
            points = [(x0+x/scale_denom, y0+y/scale_denom) for x,y in loop.coords[:-1]]
            draw.poly(points, True)
            loops.append(points)
        hatch = draw.hatch_polygon(loops[0], scale=hatch_scale, inner_loops=loops[1:])
        records.append(dict(label=cut.get('label'), origin=[x0,y0], handle=str(hatch.Handle),
                            area=piece.area/scale_denom**2))
    return records


def trace_check(cut, shape, probe, samples=72):
    """Compare section intervals to independent CSG intersections, all in real mm."""
    from shapely.geometry import LineString
    p, r, u = [np.array(cut[k], dtype=float) for k in ('origin', 'right', 'up')]
    x0, y0, x1, y1 = shape.bounds
    errors = []
    for i in range(samples):
        v = y0 + (i+.347)*(y1-y0)/samples
        expected = probe((p+v*u).tolist(), r.tolist())
        hit = shape.intersection(LineString([(x0-1, v), (x1+1, v)]))
        pieces = getattr(hit, 'geoms', [hit])
        got = sorted((g.bounds[0], g.bounds[2]) for g in pieces if not g.is_empty)
        require(len(got) == len(expected), f'wrong interval count at {v}')
        errors.extend(abs(a-b) for pair, ref in zip(got, expected) for a, b in zip(pair, ref))
    require(errors and max(errors) <= .01, 'material endpoint mismatch')
    return dict(lines=samples, endpoints=len(errors), max_error_mm=max(errors))


def inspect(cut, probe=None):
    shape = reconstruct(cut)
    result = dict(label=cut.get('label'), regions=len(shape.geoms),
                  holes=sum(len(g.interiors) for g in shape.geoms),
                  area_mm2=shape.area, area_delta_mm2=abs(shape.area-cut['area']),
                  length_delta_mm=abs(shape.length-cut['perimeter']))
    if probe is not None:
        result['verification'] = trace_check(cut, shape, probe)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('receipt', type=Path)
    ap.add_argument('--solid', type=Path)
    args = ap.parse_args()
    try:
        data = _read_json(args.receipt)
        probe = None
        if args.solid:
            from solid_intervals import compile_solid
            probe = compile_solid(_read_json(args.solid))
        require(data['sections'], 'no sections')
        rows = [inspect(s, probe) for s in data['sections']]
        result = dict(status='CHECKED_SAMPLES' if probe else 'RECONSTRUCTED', cuts=rows)
    except (KeyError, ValueError, TypeError, ArithmeticError, OSError) as exc:
        print(json.dumps(dict(status='UNVERIFIED', reason=str(exc)), ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
