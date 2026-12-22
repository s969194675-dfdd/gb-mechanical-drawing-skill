"""Probe explicit CSG solids and compare planar sections to native CAD measurements."""
from _common import pinned, read_json as _read_json, require
import argparse
import json
import math
from pathlib import Path

from solid_intervals import AmbiguousCut, compile_solid

BASE = Path(__file__).resolve().parents[1]
CUTS = [('Y', h) for h in (0, 2, 4, 6.5, 9)] + [('Z', 20), ('Z', 35)]


def n04_area(probe, axis, h):
    """Integrate *material* along X. Split at known tangencies, not arbitrary offsets."""
    import warnings
    from scipy.integrate import quad, IntegrationWarning

    if (axis, h) not in CUTS:
        raise ValueError('unsupported section for N04 validation')
    if axis == 'Y':
        lo, hi = 0., 40.
        breaks = [12., 28.]
        if abs(h) < 7.5:
            breaks.append(40 - math.sqrt(7.5 ** 2 - h ** 2))
    else:
        lo, hi = -28., 28.
        breaks = [-6., 6.]
        if abs(h - 40) < 7.5:
            r = math.sqrt(7.5 ** 2 - (h - 40) ** 2)
            breaks.extend([-r, r])

    def thickness(t):
        origin = [0, h, t] if axis == 'Y' else [0, t, h]
        return sum(b-a for a, b in probe(origin, [1, 0, 0]))

    with warnings.catch_warnings():
        warnings.simplefilter('error', IntegrationWarning)
        area, err = quad(thickness, lo, hi, points=sorted(breaks), epsabs=2e-6, epsrel=1e-10, limit=200)
    if not math.isfinite(area) or not 0 <= err <= .0001:
        raise ValueError('section integral did not converge')
    return area


def compare(node, sections):
    if [(sec['axis'], sec['height']) for sec in sections] != CUTS:
        raise ValueError('missing, reordered or substituted section planes')
    probe = compile_solid(node)
    checks = []
    for rec in sections:
        native = rec['area']
        if isinstance(native, bool) or not math.isfinite(native) or native <= 0:
            raise ValueError('invalid reference area')
        estimate = n04_area(probe, rec['axis'], rec['height'])
        checks.append(dict(axis=rec['axis'], height_mm=rec['height'], native_mm2=native,
                           calculated_mm2=estimate, error_mm2=abs(estimate-native)))
    return checks


def hatch_region(tags):
    """Translate multiple straight HATCH paths to one polygon with voids."""
    from section_review import _linear_loop
    from shapely.geometry import Polygon
    from audit_gb_drawing import get_tag
    starts = [i for i, (k, v) in enumerate(tags) if k == 92]
    if (len(starts) != int(get_tag(tags, 91)) or int(get_tag(tags, 75)) != 0 or
            [int(tags[i][1]) for i in starts] != [1] + [0] * (len(starts) - 1)):
        raise ValueError('expected one outer ring followed by voids')
    rings = []
    header = [(k, v) for k, v in tags if k in (2, 41, 70)]
    for start, end in zip(starts, starts[1:] + [len(tags)]):
        rings.append(_linear_loop(header + [(91, '1'), (92, '1')] + [tag for tag in tags[start+1:end] if tag[0] not in (2, 41, 70)]))
    shape = Polygon(rings[0], rings[1:])
    if not shape.is_valid or shape.is_empty:
        raise ValueError('invalid hatch topology')
    return shape


def check_traces(model, ents):
    """Compare positions as well as total area; a translated hole can preserve area."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    from audit_gb_drawing import get_tag

    regions = {get_tag(e['tags'], 5): hatch_region(e['tags']) for e in ents if e['kind'] == 'HATCH'}
    if set(regions) != {'314', '317', '31C'}:
        raise ValueError('N04 hatch set changed')
    probe = compile_solid(model)
    errors = []
    for axis, region, y0, start, stop in [('Y', unary_union([regions['314'], regions['317']]), 124, 0, 40),
                                          ('Z', regions['31C'], 72, -28, 28)]:
        for i in range(start, stop):
            t = i + .375  # half-step would touch the sphere at Z=32.5
            expected = probe([0, 0, t] if axis == 'Y' else [0, t, 35], [1, 0, 0])
            line = region.intersection(LineString([(0, y0+t), (180, y0+t)]))
            pieces = getattr(line, 'geoms', [line])
            got = sorted([g.bounds[0]-54, g.bounds[2]-54] for g in pieces if not g.is_empty)
            if len(got) != len(expected):
                raise ValueError(f'{axis} at {t}: wrong material interval count')
            errors.append(max(abs(a-b) for ab, cd in zip(got, expected) for a, b in zip(ab, cd)))
    return len(errors), max(errors)


def verify(folder, *, solid_path=None, native_receipt="native_3d.json", layout_receipt="native_readback.json",
           dwg_name=None, drawing_no="GB-N04"):
    import release_gate
    from audit_gb_drawing import parse_dxf
    from dimension_layout import check_readback

    folder = Path(folder).resolve()
    model_file = Path(solid_path) if solid_path else BASE / 'references/fixtures/n04_solid.json'
    model = _read_json(model_file)
    native = _read_json(folder / native_receipt)
    layout = _read_json(folder / layout_receipt)
    if dwg_name:
        pinned(folder, dwg_name, native['sha256'])
    require(native['readonly_reopen'] and layout['readonly_reopen'] and
            abs(native['volume'] - native['reopen_volume']) < 1e-6, 'native reopen mismatch')
    files = {}
    for name, sha in layout['sha256'].items():
        f = pinned(folder, name, sha)
        files[f.suffix] = f
    preflight = release_gate.check_sheet(files['.dxf'], files['.pdf'],
                                         dict(paper='A4', drawing_no=drawing_no, mode='part'), True)
    _, ents = parse_dxf(files['.dxf'])
    findings = check_readback(ents, layout['inputs']['requests'], layout['layout'], 1)
    require(not findings and not preflight['findings'], 'sheet/dimension preflight failed')
    dims = sorted(round(row[2], 6) for row in layout['native_dimensions'])
    require(dims == [40., 56., 96.], 'wrong native dimensions')
    shapes = layout['hatches']
    require([r[1] for r in shapes] == [1, 1, 3], 'wrong native hatch loops')
    checks = compare(model, native['sections'])
    errors = [abs(shapes[0][2] + shapes[1][2] - checks[0]['native_mm2']),
              abs(shapes[2][2] - checks[-1]['native_mm2'])]
    peak = max(r['error_mm2'] for r in checks)
    traces, endpoint_error = check_traces(model, ents)
    ok = endpoint_error <= .005 and peak <= .001 and max(errors) <= .03
    return dict(status='PASS_SECTION_CHECK' if ok else 'REVIEW', sections=checks, max_error_mm2=peak,
                hatch_errors_mm2=errors, area_tolerance_mm2=.001, hatch_tolerance_mm2=.03,
                traces=traces, max_endpoint_error_mm=endpoint_error, endpoint_tolerance_mm=.005,
                native_dimensions_mm=dims, volume_mm3=native['volume'], sheet='A4')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    choice = ap.add_mutually_exclusive_group(required=True)
    choice.add_argument('--verify-dir', type=Path, help='Folder containing native_3d.json, native_readback.json, DXF/PDF')
    choice.add_argument('--solid', type=Path, help='CSG JSON in mm')
    ap.add_argument('--origin', type=float, nargs=3)
    ap.add_argument('--direction', type=float, nargs=3)
    ap.add_argument('--dwg-name', default=None, help='Optional DWG filename to pin against native_3d.json sha256')
    ap.add_argument('--drawing-no', default='GB-N04', help='Drawing number for sheet preflight')
    args = ap.parse_args()
    try:
        if args.verify_dir is not None:
            if args.origin or args.direction:
                ap.error('use --solid to supply a line')
            result = verify(args.verify_dir, dwg_name=args.dwg_name, drawing_no=args.drawing_no)
        else:
            if not args.origin or not args.direction:
                ap.error('--solid requires --origin and --direction')
            probe = compile_solid(_read_json(args.solid))
            result = dict(status='INTERVALS', parameter='origin + t * direction',
                          intervals=probe(args.origin, args.direction))
    except AmbiguousCut as exc:
        result = dict(status='AMBIGUOUS', reason=str(exc))
    except (OSError, ValueError, KeyError, TypeError, IndexError, ArithmeticError, Warning, ImportError) as exc:
        result = dict(status='UNVERIFIED', reason=str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 2 if result['status'] == 'UNVERIFIED' else int(result['status'] in ('AMBIGUOUS', 'REVIEW'))


if __name__ == '__main__':
    raise SystemExit(main())
