"""Isolated axial windows, not full sheet manufacturing dimensions."""
from _common import drawing_no
import step_views as sv
from step_views import require
from bore_probe import inspect
from collections import defaultdict
from shapely.geometry import box
from shapely.ops import unary_union
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
def local_area(body,x,z,left,right,start,end):
    rect=BRepBuilderAPI_MakeFace(sv.gp_Pln(sv.gp_Pnt(x,0,z),sv.gp_Dir(0,0,1)),left,right,start,end).Face()
    tool=sv.BRepAlgoAPI_Common(body,rect)
    require(tool.IsDone(),'local face')
    prop=sv.GProp_GProps()
    sv.BRepGProp.SurfaceProperties_s(tool.Shape(),prop)
    return prop.Mass()


def region(stages,bottom,top,w):
    material=box(-w,bottom,w,top)
    for l,h,r in stages:
        material=material.difference(box(-r,l,r,h))
    return material


def analyze(path):
    solid=sv.shape(path)
    groups=defaultdict(list)
    for q in inspect(solid)['bores']:
        if q['axis']!='Y' or q['kind'] not in ('stepped_through','blind'):continue
        stages=q['stages']
        if not ((q['kind']=='blind' and q['open']==['high'] and len(stages)==1) or
                (len(stages)==2 and stages[0][2]>stages[1][2])):continue
        x,z=q['offset']
        bottom=stages[0][0]-(6 if q['kind']=='blind' else 0)
        top=stages[-1][1]
        w=max(p[2] for p in stages)+5
        target=region(stages,bottom,top,w)
        actual=local_area(solid,x,z,-w,w,bottom,top)
        require(abs(target.area-actual)<.002,'additional feature in window')
        # A match in area alone cannot exclude an interchanged filled/empty strip.
        for y0,y1,_ in stages:
            for a,b in [(-w,0),(0,w)]:
                piece=target.intersection(box(a,y0,b,y1))
                require(abs(piece.area-local_area(solid,x,z,a,b,y0,y1))<.002,'one-sided mismatch')
        key=tuple((round(h-l,6),r) for l,h,r in stages)
        groups[key].append(dict(offset=[x,z],bottom=bottom,top=top,w=w,area=actual,stages=stages))
    return dict(groups=[rows for _,rows in sorted(groups.items(),key=lambda it:(len(it[0]),it[0][0][1]))])


def sheet(m):
    require(len(m['groups'])==3 and [len(g[0]['stages']) for g in m['groups']]==[1,1,2] and
            all(g[0]['w']<=18 and g[0]['top']-g[0]['bottom']<=61 for g in m['groups']),'window layout')
    return 'A3',2


def cells(m):
    for i,(x,rows) in enumerate(zip([83,187,307],m['groups'],strict=True)):
        q=rows[0]
        base=166-q['top']-q['bottom']
        poly=region(q['stages'],q['bottom'],q['top'],q['w'])
        from shapely.affinity import scale,translate
        yield i,x,base,q,rows,translate(scale(poly,2,2,origin=(0,0)),x,base)


def emit(draw,m,code):
    draw.draw_frame_and_titleblock('机座孔系断面',drawing_no(code),'待定','2:1','孔系复核')
    dims=[]
    area=0.
    def dim(key,a,b,rail,v):
        loc=(rail,(a[1]+b[1])/2) if v else ((a[0]+b[0])/2,rail)
        obj=draw.dim_linear(a,b,loc,.5,vertical=v,text_override=None if v else '%%c<>')
        dims.append([str(obj.Handle),key,abs(b[int(v)]-a[int(v)])/2,not v,1,a,b,v])
    for i,x,base,q,rows,poly in cells(m):
        w=q['w']*2
        y0=base+2*q['bottom']
        y1=base+2*q['top']
        area+=poly.area
        for g in getattr(poly,'geoms',[poly]):
            ring=list(g.exterior.coords)
            draw.hatch_polygon(ring[:-1],scale=1.1)
            for a,b in zip(ring,ring[1:]):
                if a[0]==b[0] and abs(abs(a[0]-x)-w)<.0001:continue
                if i<2 and a[1]==b[1]==y0:continue
                draw.line(a,b)
        for u in [x-w,x+w]:
            mid=(y0+y1)/2
            draw.poly([(u,y0),(u,mid-3),(u+2,mid-1),(u-2,mid+1),(u,mid+3),(u,y1)],False,'02_细实线_一般')
        if i<2:
            draw.poly([(x-w,y0),(x-3,y0),(x-1,y0+2),(x+1,y0-2),(x+3,y0),(x+w,y0)],False,'02_细实线_一般')
        draw.centerline((x,y0),(x,y1))
        draw.mtext(('盲孔' if i<2 else '阶梯通孔')+f'   {len(rows)} 处',(x,263),height=5)
        for j,(lo,hi,r) in enumerate(q['stages']):
            prefix=f'{i}.{j}'
            t=base+2*(hi if j==len(q['stages'])-1 else lo)
            dim(prefix+'.D',(x-2*r,t),(x+2*r,t),y1+14 if t==y1 else y0-14,False)
            if j==0:dim(prefix+'.depth',(x+2*r,base+lo*2),(x+2*r,base+hi*2),x+w+13,True)
        if i==2:dim('total',(x-w,y0),(x-w,y1),x-w-13,True)
    draw.mtext('局部断面按孔型各取一处，孔位见源模型。',(42,52),height=3.5,attach=4)
    draw.mtext('深度取自实体，不推定螺纹与加工余量。',(42,41),height=3.5,attach=4)
    return dict(dims=dims,diameters=[],area=area,scale=2)


def verify(m,row,ents,table,filled):
    target=[]
    required={}
    for i,x,base,q,rows,poly in cells(m):
        target.append(poly)
        for j,(lo,hi,r) in enumerate(q['stages']):
            required[f'{i}.{j}.D']=2*r
            if not j:required[f'{i}.{j}.depth']=hi-lo
        if i==2:required['total']=q['top']-q['bottom']
    require(table.keys()==required.keys() and all(abs(table[k]-v)<.001 for k,v in required.items()),'depth or size')
    require(unary_union(target).symmetric_difference(unary_union(filled)).area<.001,'material window')
    return dict(instances=[len(g) for g in m['groups']],sections=sum(map(len,m['groups'])))
