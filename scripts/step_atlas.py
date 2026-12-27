"""Local first-angle projection atlas. Review only. No automatic dimensions on unknown topology."""
from pathlib import Path
import json
import argparse
import fitz
if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from step_views import shape, bounds, edges, project, extract, sha, require
from solid_sheets import plan
from shapely.geometry import LineString
from shapely.ops import unary_union, linemerge

# Origin is the low corner except in the left view, where -Y points to the right.
def views(path):
    body=shape(path)
    x,y,z,a,b,c=bounds(body)
    w,d,h=a-x,b-y,c-z
    require(min(w,d,h)>0,'zero extent')
    frames=[((x,y,z),(0,-1,0),(1,0,0),w,h),
            ((x,y,z),(0,0,1),(1,0,0),w,d),
            ((x,b,z),(-1,0,0),(0,-1,0),d,h)]
    result=[]
    tol=min(.01,max(w,h,d)*.0001)
    for origin,normal,right,width,height in frames:
        vis,hid,outside,inside=project(body,origin,normal,right)
        def strokes(shapes):
            segs=[]
            for item in shapes:
                for c0,lo,hi in edges(item):
                    pts=GCPnts_QuasiUniformDeflection(c0,tol,lo,hi)
                    require(pts.IsDone(),'curve discretization')
                    p=[tuple(round(v,6) for v in pts.Value(i).Coord()[:2]) for i in range(1,pts.NbPoints()+1)]
                    if len(set(p))>1:segs.append(LineString(p))
            return unary_union(segs)
        front=strokes((vis,outside))
        back=strokes((hid,inside))
        require(not front.is_empty,'empty view')
        delta=max(abs(x-y) for x,y in zip(front.bounds,(0,0,width,height)))
        require(delta<max(.001,3*tol),'projection extents')
        if not back.is_empty:
            back=back.difference(front.buffer(1.1*tol,quad_segs=2))
        def curves(g):
            if g.is_empty:return []
            if g.geom_type=='MultiLineString':g=linemerge(g)
            return [list(p.coords) for p in getattr(g,'geoms',[g]) if p.length>1e-6]
        result.append((curves(front),curves(back),delta))
    return (w,d,h),result,tol


def build(files,out):
    out=Path(out)
    require(files and out.suffix.lower()=='.pdf' and not out.exists() and not out.with_suffix('.json').exists(),
            'provide STEP files and fresh PDF name')
    rows=[]
    plot=[]
    for file in files:
        p=Path(file)
        before=sha(p)
        row=dict(file=p.name,sha256=before)
        try:
            size,v,tol=views(p)
            row.update(size=size,chord_target=tol,extent_error=max(c for _,_,c in v),
                       paths=[[len(a),len(b)] for a,b,_ in v],page=len(plot)//4+1,slot=len(plot)%4+1)
            plot.append((row,v))
            try:
                m=extract(p)
                plan(m)
                row['status']='CANDIDATE'
            except Exception as exc:
                row.update(status='PROJECTION_ONLY',reason=str(exc) or type(exc).__name__)
        except Exception as exc:
            row.update(status='MANUAL',reason=str(exc) or type(exc).__name__)
        require(sha(p)==before,'changed input')
        rows.append(row)
    require(plot,'no valid single solids')
    doc=fitz.open()
    navy=(.08,.16,.24)
    teal=(.01,.39,.39)
    gray=(.31,.39,.46)
    light=(.78,.82,.84)
    total=(len(plot)+3)//4
    for index,(row,panels) in enumerate(plot):
        def label(x,y,s,size=10,ink=navy,font='china-s'):
            page.insert_text((x,y),s,fontsize=size,fontname=font,color=ink)
        if index%4==0:
            page=doc.new_page(width=420*72/25.4,height=297*72/25.4)
            label(38,43,'三维零件投影复核',22)
            label(244,41,'STEP    /    HLR',11,teal,'hebo')
            label(740,40,'第一角投影  /  主视、俯视、左视  /  各件独立缩放',11,gray)
            label(1094,41,f'{index//4+1:02d}   /   {total:02d}',12,teal,'hebo')
            for p,q in [((38,63),(1152,63)),((38,430),(1152,430)),((595,63),(595,796)),
                        ((38,796),(1152,796))]:
                page.draw_line(p,q,width=.65,color=light)
            label(38,818,'实线表示可见边，虚线表示隐藏边。外形尺寸单位为 mm。曲线为离散预览，未作加工标注，禁止量图取值。',10,gray)
            label(1010,818,'GB/T    /    GEOMETRY',10,gray,'hebo')
        ox=38+(index%2)*557
        oy=63+((index%4)//2)*367
        w,d,h=row['size']
        scale=min(476/(w+d),250/(h+d))
        cx=ox+(557-(w+d)*scale-25)/2
        cy=oy+208-(h+d)*scale/2-11
        label(ox+17,oy+31,f'{index+1:02d}',14,teal,'hebo')
        name=Path(row['file']).stem.removeprefix('D04_').replace('_',' ')
        label(ox+53,oy+31,name,min(13,350/max(1,len(name))))
        if row['status']=='CANDIDATE':label(ox+53,oy+47,'可继续自动标注',9,teal)
        size_text='  x  '.join(f'{round(v,3):g}' for v in (w,d,h))
        label(ox+537-fitz.get_text_length(size_text,fontsize=10),oy+30,size_text,10,gray,'helv')
        starts=[(cx,cy+scale*h),(cx,cy+scale*(h+d)+22),(cx+scale*w+25,cy+scale*h)]
        for (x,y),(visible,hidden,_) in zip(starts,panels):
            for paths,style in [(hidden,dict(color=gray,width=.57,dashes='[3 2] 0')),
                                (visible,dict(color=navy,width=.92))]:
                if not paths:continue
                g=page.new_shape()
                for points in paths:
                    g.draw_polyline([(x+u*scale,y-v*scale) for u,v in points])
                g.finish(**style,closePath=False)
                g.commit()
    doc.set_metadata({'title':'三维零件投影复核','subject':'单实体投影预览，未作加工标注'})
    with out.open('xb') as f:f.write(doc.tobytes(deflate=True,garbage=4))
    doc.close()
    with fitz.open(out) as saved:
        require(len(saved)==total and all(len(p.get_drawings())>=7 for p in saved),'PDF integrity')
    report=dict(inputs=len(rows),projected=len(plot),pages=total,pdf_sha256=sha(out),items=rows)
    with out.with_suffix('.json').open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    return report


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path)
    cli.add_argument('out',type=Path)
    a=cli.parse_args()
    inputs=sorted([p for p in a.source.rglob('*') if p.is_file() and p.suffix.lower() in ('.step','.stp')]) if a.source.is_dir() else [a.source]
    data=build(inputs,a.out)
    print(json.dumps({k:v for k,v in data.items() if k!='items'}))
