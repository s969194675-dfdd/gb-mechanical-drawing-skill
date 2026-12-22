"""Translate a first-attempt JSON geometric drawing to an isolated GBDrawing document.
No truth file, inferred features, correction of geometry, or model-supplied programs.
"""
from _common import drawing_no
import json
import math
import re
from pathlib import Path
from paired_views import number
from sheet_layout import plan
from auto_routes import expand


def unique(items):
    row = dict(items)
    if len(row) != len(items):
        raise ValueError("duplicate key")
    return row


def load_answer(path):
    raw = Path(path).read_text("utf-8-sig")
    if len(raw)>64000:
        raise ValueError("oversized response")
    data = json.loads(raw, object_pairs_hook=unique)
    if set(data) != {"views","circles","hidden","axes","dims","notes"}:
        raise ValueError("unexpected answer fields")
    for k, n in (("views",4),("circles",3),("hidden",4),("axes",4),("dims",8),("notes",5)):
        if type(data[k]) is not list or not 0 < len(data[k]) <= 64:
            raise ValueError(k)
        for r in data[k]:
            if type(r) is not list or len(r) != n:
                raise ValueError(k)
            if k=="dims":
                if type(r[0]) is not str or not re.fullmatch('[A-Z][0-9]?',r[0]) or type(r[2]) is not bool:
                    raise ValueError("invalid dimension")
                coords = r[3:7]
            elif k=="notes":
                if type(r[3]) is not str or not re.fullmatch(r"%%c[0-9.]{1,8} (?:通孔|深[0-9.]{1,8})",r[3]):
                    raise ValueError("invalid label")
                coords = r[:3]
            else:
                coords = r
            if any(not 0 <= number(v) <= 297 for v in coords):
                raise ValueError("coordinate outside paper")
            if k=='circles' and not r[2]>0:
                raise ValueError("bad radius")
            if k in ('hidden','axes') and r[:2]==r[2:]:
                raise ValueError("empty line")
    if len(data["views"]) != 2:
        raise ValueError("expected two views")
    return data


def prepare(data):
    # No numerical rail or bend coordinates come from the model. A fixed view label
    # intentionally occupies the first horizontal rail on this exercise template.
    dims = [dict(id=k,view=v,a=[x,y],b=[u,w],vertical=vert,side=side,text_size=[9,3.5])
            for k,v,vert,x,y,u,w,side in data['dims']]
    holes = [dict(id='bore'+str(i),view=0,center=[x,y],radius=r,text=note,text_width=16,side=side)
             for i,(x,y,r,note,side) in enumerate(data['notes'],1)]
    req, notes = expand(data["views"], dims, holes)
    return dict(views=data["views"], frame=[25,5,292,205],
                obstacles=[[112,5,292,37],[83,179,99,187],[227,97,289,166]],
                requests=req,callouts=notes)


def task_info(public, code):
    if not re.fullmatch("N[0-9]{2,3}",code):
        raise ValueError("bad code")
    text = (Path(public)/(code+".txt")).read_text("utf8")
    ratio = re.search(r"题号 "+re.escape(code)+r"，比例 ([1-9]\d*:[1-9]\d*)。",text)
    if not ratio:
        raise ValueError("unrecognized training code or scale")
    a,b = map(int,ratio[1].split(":"))
    return ratio[1], b/a


def emit(draw, data, code, public):
    ratio, denom = task_info(public, code)
    cfg = prepare(data)
    initial = plan(**cfg)
    if initial["status"] != "OK":
        raise ValueError(initial["status"])
    draw.draw_frame_and_titleblock("孔板投影练习",drawing_no(code),"待定",ratio,"制图训练 "+code)
    for left,bottom,right,top in data["views"]:
        draw.poly([(left,bottom),(right,bottom),(right,top),(left,top)],True)
    for x,y,r in data['circles']:
        draw.circle((x,y),r)
    for x,y,u,v in data['axes']:
        # Preserve submitted endpoints. For a diametral axis adapt the CENTER2
        # phase to the segment length, as in GBDrawing.circle_centerlines.
        if any(math.dist(((x+u)/2,(y+v)/2),(cx,cy)) < .001
               for cx,cy,_ in data['circles']):
            lts=round(max(.09,min(.40,math.hypot(u-x,v-y)/62)),3)
            draw.line((x,y),(u,v),"04_细点画线_中心",ltscale=lts)
        else:
            draw.centerline((x,y),(u,v),overshoot=0)
    for x,y,u,v in data['hidden']:
        draw.hidden_line((x,y),(u,v))
    draw.mtext("主视图",(91,183),height=3.5)
    for j,txt in enumerate(("投影与标注练习","1. 第一角投影。","2. 尺寸单位为毫米。","3. 仅供制图训练。")):
        draw.mtext(txt,(232,154-11*j),height=4 if j==0 else 3.5,attach=4)
    res=draw.place_sheet_annotations(**cfg,scale_denom=denom)
    if res["status"]!="OK" or res["chosen"]!=initial["chosen"]:
        raise ValueError("layout changed during emission")
    return res


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response",type=Path)
    args=parser.parse_args()
    result=plan(**prepare(load_answer(args.response)))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(int(result["status"]!="OK"))

