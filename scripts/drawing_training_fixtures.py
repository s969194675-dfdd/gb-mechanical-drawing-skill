
"""Make four synthetic vector specimen pages in memory; no native CAD/COM."""
import math

import fitz

MM = 72 / 25.4
WIDTH_MM = 297
HEIGHT_MM = 210
OFFSETS = {"top": (24, 99), "section": (151, 109)}
OUTLINE = "01_粗实线_轮廓"


def pt(x, display_y):
    return fitz.Point(x * MM, display_y * MM)


def border(page, label):
    page.draw_rect(fitz.Rect(pt(13, 13), pt(284, 197)), width=.55)
    page.insert_text(pt(20, 25), "GB/T | SYNTHETIC TRAINING DRAWING", fontsize=14)
    page.insert_text(pt(20, 34), label, fontsize=10)
    page.insert_text(pt(20, 190), "Visual specimen only | geometry in mm | 1:1 PDF | not a release drawing",
                     fontsize=9)
    for txt, o in [("TOP / PLAN", OFFSETS["top"]), ("SECTION", OFFSETS["section"])]:
        page.insert_text(pt(o[0], o[1]-7), txt, fontsize=10)


def shape_ops(page, origin, outline_layer):
    ox, oy = origin

    def put(x, y):
        return pt(ox+x, oy+y)

    def line(x0,y0,x1,y1, *, outline=True):
        page.draw_line(put(x0,y0), put(x1,y1), width=1 if outline else .55,
                       color=(0,0,0), oc=outline_layer if outline else 0)

    def rect(x0,y0,x1,y1):
        page.draw_rect(fitz.Rect(put(x0,y0),put(x1,y1)), width=1, oc=outline_layer)

    def circle(x,y,r):
        page.draw_circle(put(x,y),r*MM,width=1,oc=outline_layer)

    def poly(points):
        page.draw_polyline([put(x,y) for x,y in points],width=1,oc=outline_layer)

    return line, rect, circle, poly


def stepped_hole(page, layer, through):
    line, rect, circle, _ = shape_ops(page, OFFSETS["top"], layer)
    rect(0,0,92,64)
    circle(31,22,8)
    circle(31,22,4.75)
    line(0,22,92,22,outline=False)
    page.insert_text(pt(24,97),"A",fontsize=8)
    line, rect, circle, poly = shape_ops(page, OFFSETS["section"], layer)
    cx = 31
    a,b,c,d = cx-8,cx+8,cx-4.75,cx+4.75
    if through:
        poly([(c,28),(0,28),(0,0),(a,0),(a,5),(c,5),(c,28)])
        poly([(d,28),(92,28),(92,0),(b,0),(b,5),(d,5),(d,28)])
    else:
        poly([(a,0),(0,0),(0,28),(92,28),(92,0),(b,0),(b,5),(d,5),
              (d,16),(31,16+4.75/math.tan(math.radians(59))),(c,16),(c,5),(a,5),(a,0)])
    # Separate linework and numbers from the declared part outline.
    line(31,-2,31,30,outline=False)


def offset_section(page, layer, omit_second):
    line,rect,circle,poly = shape_ops(page, OFFSETS["top"], layer)
    rect(0,0,90,60)
    circle(24,18,5)
    circle(62,42,7)
    for x0,y0,x1,y1 in [(0,18,45,18),(45,18,45,42),(45,42,90,42)]:
        line(x0,y0,x1,y1,outline=False)
    _,rect,_,_ = shape_ops(page, OFFSETS["section"], layer)
    for lo,hi in [(0,19),(29,55),(69,90)] if not omit_second else [(0,19),(29,90)]:
        rect(lo,0,hi,26)


def build():
    out=fitz.open()
    layer=out.add_ocg(OUTLINE)
    for problem, letter, bad in [('H01','A',False),('H01','B',True),('H02','A',True),('H02','B',False)]:
        p=out.new_page(width=WIDTH_MM*MM,height=HEIGHT_MM*MM)
        border(p,f"{problem} / specimen {letter}")
        (stepped_hole if problem=='H01' else offset_section)(p,layer,bad)
    out.set_metadata({"title":"GB/T synthetic engineering drawing comparison | H01–H02"})
    return out


def section_horizontal_extents(page, depth):
    """Analytic readback: find horizontal outline intervals at the specified depth."""
    dx,dy=OFFSETS["section"]
    vals=[]
    for p in page.get_drawings():
        if p.get("layer")!=OUTLINE:
            continue
        for item in p['items']:
            if item[0]=='l':
                a,b=item[1:]
                lo,hi=sorted((a.x/MM-dx,b.x/MM-dx))
                if abs(a.y/MM-dy-depth)<.002 and abs(b.y/MM-dy-depth)<.002 and lo>=-.002:
                    vals.append([round(lo,3),round(hi,3)])
            elif item[0]=='re':
                q=item[1]
                if q.x0/MM>=dx-.002 and min(abs(q.y0/MM-dy-depth),abs(q.y1/MM-dy-depth))<.002:
                    vals.append([round(q.x0/MM-dx,3),round(q.x1/MM-dx,3)])
    return sorted(vals)


def _section_edges(page):
    dx,dy=OFFSETS["section"]
    for path in page.get_drawings():
        if path.get("layer") != OUTLINE:
            continue
        for op in path["items"]:
            if op[0] != "l":
                continue
            a,b=op[1:]
            pair=[(q.x/MM-dx,q.y/MM-dy) for q in (a,b)]
            if min(p[0] for p in pair)>=-.002 and min(p[1] for p in pair)>=-.002:
                yield pair


def _ray_first_edge(page, x):
    hits=[]
    for (ax,ay),(bx,by) in _section_edges(page):
        if min(ax,bx)-.0002 <= x <= max(ax,bx)+.0002 and abs(bx-ax) > .0002:
            frac=max(0,min(1,(x-ax)/(bx-ax)))
            hits.append(ay+(by-ay)*frac)
    return None if not hits else round(min(hits),5)


def _section_rect_area(page):
    dx,dy=OFFSETS["section"]
    return round(sum(op[1].width*op[1].height/MM**2
        for p in page.get_drawings() if p.get("layer")==OUTLINE
        for op in p["items"] if op[0]=="re" and op[1].x0/MM > dx-.002
        and op[1].y0/MM > dy-.002), 3)


def fixture_report(doc):
    expected=[[[0,92]],[[0,26.25],[35.75,92]],[[0,19],[29,90]],[[0,19],[29,55],[69,90]]]
    actual=[section_horizontal_extents(page,28 if i<2 else 26) for i,page in enumerate(doc)]
    # Normalize negative signed zero for readability; it is already numeric zero.
    got=[[[0 if value==0 else value for value in pair] for pair in page] for page in actual]
    rays=[[_ray_first_edge(doc[i],31+radius) for radius in (0,2,6,9)] for i in (0,1)]
    ray_key=[[18.85409,17.65237,5,0],[None,None,5,0]]
    areas=[_section_rect_area(doc[i]) for i in (2,3)]
    ok_rays=all((a is None and b is None) or
                (a is not None and b is not None and abs(a-b)<.002)
                for measured,key in zip(rays,ray_key) for a,b in zip(measured,key))
    return {"pages":len(doc), "section_intervals_mm":got, "H01_void_depth_rays_mm":rays,
            "H02_section_material_areas_mm2":areas,
            "matches_expected":got==expected and ok_rays and areas==[2080,1716],
            "scope":"readback of synthetic 1:1 PDF geometry samples, not native CAD or D4"}
