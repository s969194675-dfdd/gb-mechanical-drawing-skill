"""Scoped feature drawings for a ribbed plate and a split cylindrical bearing cover."""
from _common import drawing_no
from pathlib import Path
import math
from collections import defaultdict
from shapely.geometry import Polygon,LineString
from shapely.ops import unary_union
import step_views as sv
from step_views import require
from bore_probe import inspect
from curved_cut import curved_x


def analyze(path):
    body=sv.shape(Path(path))
    bounds=sv.bounds(body)
    size=[round(b-a,6) for a,b in zip(bounds[:3],bounds[3:])]
    m=inspect(body)
    holes=m['bores']
    require(holes and all(q['kind']=='through' and q['axis']=='Z' for q in holes),'through Z bores only')
    plan=sv.view(body,bounds[:3],(0,0,1))
    real=sorted([round(q['offset'][0]-bounds[0],6),round(q['offset'][1]-bounds[1],6),q['stages'][0][2]] for q in holes)
    require(real==[list(c) for c in plan['circles']],'opening/HLR mismatch')
    if not m['review'] and len(holes)==3:
        require(len(set(c[2] for c in real))==2 and len({c[1] for c in real})==2,'unsupported hole grouping')
        front=sv.view(body,bounds[:3],(0,-1,0))
        walls=[]
        for (x,y,r),q in zip(real,sorted(holes,key=lambda q:q['offset'])):
            z0,z1,_=q['stages'][0]
            for u in [x-r,x+r]:
                walls.append(((round(u,6),z0-bounds[2]),(round(u,6),z1-bounds[2])))
        require(sorted(walls)==front['hidden'],'axial walls mismatch')
        return dict(**m,kind='plate',size=size,top=plan,front=front)
    require(len(holes)==2 and len(m['review'])==1 and m['review'][0].get('reason')=='partial wall',
            'unhandled bore arrangement')
    require(real[0][0]==real[1][0] and real[0][2]==real[1][2],'unmatched holes')
    cut=curved_x(body,bounds[0]+real[0][0])
    require(len(cut['arcs'])==4 and len({a[1] for a in cut['arcs']})==2 and
            len({tuple(a[0]) for a in cut['arcs']})==1,'expected concentric arch')
    return dict(**m,kind='cover',size=size,top=plan,section=cut)


def sheet(m):
    w,d,h=m['size']
    if m['kind']=='plate':
        require(74<=w<=86 and 66<=d<=78 and 10<=h<=15,'plate envelope')
    else:require(20<=w<=32 and 95<=d<=114 and 22<=h<=33,'cover envelope')
    return 'A3',2


def placement(m):
    plate=m['kind']=='plate'
    w,d,h=m['size']
    x,y,z=(198-w,76,255) if plate else (198-d,94,188)
    def plan(p):return (x+2*p[0],y+2*p[1]) if plate else (x+2*p[1],y+2*(w-p[0]))
    def elevation(p):return (x+2*p[0],z+2*p[1])
    return x,y,z,plan,elevation


def emit(draw,m,code):
    plate=m['kind']=='plate'
    w,d,h=m['size']
    draw.draw_frame_and_titleblock('防脱上横片' if plate else '剖分上盖',drawing_no(code),'待定','2:1','特征复核')
    x,y,z,plan,front=placement(m)
    W=x+2*(w if plate else d)
    D=y+2*(d if plate else w)
    dims=[]
    diams=[]
    radii=[]
    area=0
    def strokes(view,fn):
        for a,b in view['lines']:draw.line(fn(a),fn(b))
        for a,b in view.get('hidden',[]):draw.hidden_line(fn(a),fn(b))
    strokes(m['top'],plan)
    groups=defaultdict(list)
    for u,v,r in m['top']['circles']:
        p=plan((u,v))
        draw.circle(p,2*r)
        draw.circle_centerlines(p,2*r)
        groups[r].append(p)
    def linear(key,p,q,rail,vert=False):
        pos=(rail,(p[1]+q[1])/2) if vert else ((p[0]+q[0])/2,rail)
        obj=draw.dim_linear(p,q,pos,.5,vertical=vert)
        dims.append([str(obj.Handle),key,abs(p[int(vert)]-q[int(vert)])/2,False,1,p,q,vert])
    if plate:
        strokes(m['front'],front)
        for q in m['bores']:
            p=front((q['offset'][0]-min(b['offset'][0] for b in m['bores'])+m['top']['circles'][0][0],0))
            draw.centerline(p,(p[0],z+2*(q['stages'][0][1]-q['stages'][0][0])))
        linear('width',(x,D),(W,D),D+10)
        linear('depth',(W,D),(max(plan(p)[0] for line in m["top"]["lines"] for p in line if p[1]==0),y),W+17,True)
        linear('height',(x,z),(min(a[0] for a,b in [tuple(map(front,line)) for line in m['front']['lines']] if abs(a[1]-z-2*h)<.001),z+2*h),x-14,True)
        linear('base',(W,z),(W,z+2*m['bores'][0]['stages'][0][1]-2*m['bores'][0]['stages'][0][0]),W+13,True)
        draw.mtext('孔心坐标   mm',(318,218),height=4,attach=4)
        draw.mtext('俯视外包框左下角为原点',(318,207),height=3.5,attach=4)
        for j,cells in enumerate([('X','Y','参考直径')]+[(f'{u:g}',f'{v:g}',f'({2*r:g})') for u,v,r in m['top']['circles']]):
            for i,label in enumerate(cells):
                draw.mtext(label,(330+22*i,193-j*11),height=3.5,attach=5)
        for i in range(4):draw.line((319+22*i,154.5),(319+22*i,198.5),'02_细实线_一般')
        for j in range(5):draw.line((319,154.5+j*11),(385,154.5+j*11),'02_细实线_一般')
        draw.mtext('仅供几何复核',(318,141),height=3.5,attach=4)
    else:
        sec=m['section']
        strokes(sec,front)
        for p,q in sec['rear']:draw.line(front(p),front(q))
        for c,r,a,b in sec['arcs']:draw.arc(front(c),r*2,a,b)
        for outer,*holes in sec['loops']:
            draw.hatch_polygon(list(map(front,outer)),scale=1.1,inner_loops=[list(map(front,t)) for t in holes])
        area=sec['sampled']*4
        pts=next(iter(groups.values()))
        for p in pts:
            t=m['bores'][0]['stages'][0]
            draw.centerline((p[0],z),(p[0],z+2*(t[1]-t[0])))
        cut=pts[0][1]
        draw.section_cut((x-7,cut),(W+7,cut),(0,1),'A')
        draw.centerline((pts[0][0]+13,cut),(pts[1][0]-13,cut),overshoot=0)
        draw.mtext('A-A',(198,271),height=5)
        c=front(sec['arcs'][0][0])
        for r,ang in zip(sorted({q[1] for q in sec['arcs']}),(135,46)):
            obj=draw.dim_radial(c,2*r,ang,0,.5)
            if ang==135:
                from gb_cad_engine import P
                obj.TextPosition=P(c[0]-15,c[1]+15)
                obj.Update()
            radii.append([str(obj.Handle),r,c,ang])
        linear('span',(x,y),(W,y),y-22)
        linear('margin',(x,y),(pts[0][0],cut-12),y-11)
        linear('pitch',(pts[0][0],cut-12),(pts[1][0],cut-12),y-11)
        linear('width',(W,y),(W,D),W+19,True)
        linear('pad',(x,z),(x,z+2*(t[1]-t[0])),x-15,True)
        draw.mtext('仅供几何复核',(40,26),height=3.5,attach=4)
    for r,points in sorted(groups.items()):
        p=sorted(points)[0]
        count=len(points)
        draw.dim_diametric(p,2*r,52 if not plate or count>1 else 39,0,.5,
                          text_override=str(count)+'×<>' if count>1 else None)
        diams.append([*p,2*r]+([count] if count>1 else []))
    return dict(dims=dims,diameters=diams,radii=radii,area=area,scale=2)


def verify(m,row,ents,table,filled):
    from sheet_scan import get,xy
    x,y,z,plan,front=placement(m)
    w,d,h=m['size']
    src=m['bores'][0]['stages'][0]
    height=src[1]-src[0]
    target=sorted([[*plan(q),2*q[2]] for q in m['top']['circles']])
    actual=sorted([[*xy(e['tags']),float(get(e['tags'],40))] for e in ents
                   if e['kind']=='CIRCLE' and get(e['tags'],8).startswith('01')])
    require(len(target)==len(actual) and all(math.dist(a,b)<.001 for a,b in zip(target,actual)),'wrong holes')
    def segments(layer):
        return unary_union([LineString([xy(e['tags']),xy(e['tags'],11)]) for e in ents
                 if e['kind']=='LINE' and get(e['tags'],8).startswith(layer)])
    known=[LineString([plan(a),plan(b)]) for a,b in m['top']['lines']]
    hidden=[LineString([plan(a),plan(b)]) for a,b in m['top']['hidden']]
    if m['kind']=='cover':
        sec=m['section']
        regions=[Polygon(list(map(front,ring[0])),[list(map(front,hole)) for hole in ring[1:]]) for ring in sec['loops']]
        require(unary_union(regions).symmetric_difference(unary_union(filled)).area<.001,'cover section')
        known.extend(LineString([front(a),front(b)]) for a,b in sec['lines']+sec['rear'])
        arcs=[e['tags'] for e in ents if e['kind']=='ARC' and get(e['tags'],8).startswith('01')]
        require(len(arcs)==4,'native circular contour count')
        for c,r,a,b in sec['arcs']:
            require(sum(math.dist(xy(t),front(c))<.001 and abs(float(get(t,40))-2*r)<.001 and
                max(abs((float(get(t,i))-v+180)%360-180) for i,v in [(50,a),(51,b)])<.001
                for t in arcs)==1,'arc geometry')
        expect=dict(span=d,width=w,pad=height,margin=(target[0][0]-x)/2,pitch=(target[1][0]-target[0][0])/2)
        require(sorted(r for _,r,_,_ in row['layout']['radii'])==sorted({q[1] for q in sec['arcs']}),'missing radius')
    else:
        for j,(u,v,r) in enumerate(m['top']['circles']):
            for i,label in enumerate([f'{u:g}',f'{v:g}',f'({2*r:g})']):
                hits=[get(e['tags'],1) for e in ents if e['kind']=='MTEXT' and
                      math.dist(xy(e['tags']),(330+22*i,182-j*11))<.001]
                require(hits==[label],'wrong coordinate table')
        known.extend(LineString([front(a),front(b)]) for a,b in m['front']['lines'])
        hidden.extend(LineString([front(a),front(b)]) for a,b in m['front']['hidden'])
        expect=dict(width=w,depth=d,height=h,base=height)
    for paths,layer in [(known,'01'),(hidden,'03')]:
        actual=segments(layer)
        require(unary_union(paths).difference(actual.buffer(.001)).length<.001,'missing projection')
    require(all(abs(table[k]-val)<.001 for k,val in expect.items()),'feature dimension')
    require(sorted(v for k,v in table.items() if k.startswith('direct_'))==sorted({q[2] for q in target}),'missing bore dimension')
    return dict(bores=len(target),bore_diameters=sorted({q[2] for q in target}),scope='feature check')
