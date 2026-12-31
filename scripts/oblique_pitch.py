"""Native parallel oblique witnesses for congested bolt circles (A3 only)."""
import math
import re

from _common import require
from drawing_fonts import PITCH_OFFSET, TTF


def choices(groups, center, radius, k, *, alternate=False):
    """Use opposing gap bisectors; keep the measurement axis through the centre."""
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union
    members = groups["member"]
    n = len(members)
    if n not in (4,6,8,10,12):
        return
    # A second intersection of the inclined witness with the pitch circle
    # falls in another gap when twice this tilt spans whole hole pitches.
    f = groups["pitch"][0]
    width = 3.5*len(f'{f["diameter"]:.2f}'.rstrip("0").rstrip("."))+6
    r = k*f["diameter"]/2
    # Try ordinary rotated witnesses when the tangents clear the adjacent holes.
    free = r*(1-math.cos(math.pi/n))-k*members[0]["diameter"]/2-.125
    tilt = 0 if n<8 or free>=.8 else (36 if n==10 else 45)
    if 2*r < width+6:
        return
    x,y = center
    phase = min(math.degrees(math.atan2(q["center"][1]-y,q["center"][0]-x))%360
                for q in members)
    # Native vertical text reads upwards, even at 270 degrees. Canonicalize
    # after rounding so the positive normal always points to the text side.
    axes = (round((phase+(i+.5)*360/n+90)%180-90,5) for i in range(n//2))
    angles = sorted((90.0 if a==-90 else a for a in axes), key=lambda a:(abs(a),a))
    # For narrow angular windows try a steeper pair, bounded by the
    # 5 mm actual overhang (2.5 mm projected). Keep standard paths first.
    options = [(tilt,15),(tilt,23)]
    if alternate:
        options = {6:[(55,15),(55,23)],10:[(54,15),(54,23)],
                   12:[(58,15),(59,15),(59.5,12)]}.get(n,[])
    for tilt,gap in options:
        for angle in angles:
            u,v = math.cos(math.radians(angle)),math.sin(math.radians(angle))
            def point(s,t):
                return (x+u*s-v*t,y+v*s+u*t)
            for direction in ((1,-1) if tilt else (1,)):
                slope = direction*math.tan(math.radians(tilt))
                for sign in (-1,1):
                    depth = sign*(radius+gap)
                    shift = slope*depth
                    tips = [point(s+shift,depth) for s in (-r,r)]
                    extra = depth+sign*2.5
                    arms = [LineString([point(s,0),point(s+slope*extra,extra)]) for s in (-r,r)]
                    ink = unary_union(arms).buffer(.125).union(LineString(tips).buffer(.52))
                    text = Polygon([point(shift+b*width/2,depth+d)
                                    for b,d in ((-1,-.25),(1,-.25),(1,7.5),(-1,7.5))])
                    yield (dict(anchor=f["id"],value_mm=f["diameter"],a=point(-r,0),b=point(r,0),
                                loc=point(0,depth),rotation=angle,
                                witness=(angle+90-direction*tilt)%180,tilt=tilt,override="%%c<>"),ink,text)


def preflight(draw):
    doc = draw.doc
    require(doc.GetVariable("WORLDUCS")==1 and doc.GetVariable("AUNITS")==0
            and doc.GetVariable("ANGBASE")==0 and doc.GetVariable("ANGDIR")==0
            and doc.GetVariable("CMDACTIVE")==0,"idle World UCS, decimal CCW degrees required")
    require(draw.app.ActiveDocument.Name==doc.Name,"active working drawing required")


def emit(draw,p,scale):
    """DIMEDIT takes the absolute extension angle in the current UCS."""
    from gb_cad_engine import P
    preflight(draw)
    doc = draw.doc
    draw._set_layer("07_尺寸标注")
    obj = draw.ms.AddDimRotated(P(*p["a"]),P(*p["b"]),P(*p["loc"]),math.radians(p["rotation"]))
    draw._entity_count += 1
    if scale!=1:
        obj.LinearScaleFactor = scale
    obj.TextOverride = draw._fmt("%%c<>")
    obj.Update()
    handle = str(obj.Handle)
    angle = float(p["witness"])
    require(re.fullmatch("[0-9A-F]+",handle) and 0<=angle<180,"invalid dimension or angle")
    if p["tilt"]:
        hidden = not draw.app.Visible
        count = draw.app.Documents.Count
        doc.SendCommand(f'(command "_.DIMEDIT" "_Oblique" (handent "{handle}") "" "{angle:.6f}")\n')
        if (hidden and draw.app.Visible and draw.app.Documents.Count==count
                and draw.app.ActiveDocument.Name==doc.Name and doc.GetVariable("CMDACTIVE")==0):
            draw.app.Visible = False
    confirm(doc,obj,p,PITCH_OFFSET[draw.font_profile])
    return obj


def confirm(doc,obj,p,expected_offset=PITCH_OFFSET[TTF]):
    # A no-op DIMEDIT can leave the same measurement. Verify actual text station.
    angle = p["witness"]
    u,v = (p["b"][i]-p["a"][i] for i in (0,1))
    span = math.hypot(u,v)
    x,y = obj.TextPosition[:2]
    actual = ((x-p["a"][0])*u+(y-p["a"][1])*v)/span
    depth = ((p["loc"][1]-p["a"][1])*u-(p["loc"][0]-p["a"][0])*v)/span
    predicted = span/2+depth*math.tan(math.radians(p["rotation"]+90-angle))
    require(abs(actual-predicted)<.001,"native witness shift not confirmed")
    offset = ((y-p["loc"][1])*u-(x-p["loc"][0])*v)/span
    require(abs(offset-expected_offset)<=1e-5,"native pitch text side or gap changed")
    require(doc.GetVariable("CMDACTIVE")==0 and abs(obj.Measurement-p["value_mm"])<=1e-5,
            "oblique edit failed")
