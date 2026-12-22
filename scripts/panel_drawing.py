"""Controlled A4 classroom emitter for the top-view subset of projection_choice."""
from _common import drawing_no
import math
from shapely.geometry import box
from shapely.ops import unary_union
from projection_choice import decode, choose


def scheme(part):
    axis,w,h,d,nx,ny,holes=decode(part)
    result=choose(part)
    if result['status']!='OK' or len(result['chosen'])!=2 or not result['chosen'][1].startswith('top-'):
        raise ValueError('unsupported layout, need manual planning')
    name=result['chosen'][1]
    kind=next(c['kind'] for c in result['candidates'] if c['id']==name)
    if not (84<=w<=120 and 48<=h<=66 and 16<=d<=28 and len(holes)<=2
            and all(6<=b['r']<=b['outer']<=15 for b in holes)):
        raise ValueError('outside practice layout envelope')
    if nx and (kind!='plain' or len(holes)!=1 or holes[0]['x']+holes[0]['outer']>=w-nx):
        raise ValueError('stepped face needs independent layout')
    if kind!='plain' and result['cuts'][name]['hits']!=list(range(len(holes))):
        raise ValueError('not all axes in section')
    return result,kind


def emit(draw,part,style):
    from gb_cad_engine import P
    info,kind=scheme(part)
    axis,w,h,d,nx,ny,holes=decode(part)
    names={'plain':'台阶孔板','full':'沉孔座板','offset':'错孔座板'}
    draw.draw_frame_and_titleblock(names[kind],drawing_no(part['code']),'待定','1:1','视图训练')
    x0,y0,z0=76,116,58
    end=x0+w
    high=y0+h
    side=z0+d
    outline=[(x0,y0),(end,y0)]
    if nx: outline.extend([(end,high-ny),(end-nx,high-ny),(end-nx,high)])
    else: outline.append((end,high))
    draw.poly(outline+[(x0,high)],True)
    draw.rect(x0,z0,end,side)
    if nx: draw.line((end-nx,z0),(end-nx,side))
    cuts=info['cuts'].get(info['chosen'][1],{})
    if kind!='plain':
        if kind=='offset':
            # The two planes are parallel. Do not infer the tangent from the chord.
            for x,y,sign in ((42,y0+holes[0]['y'],-1),(219,y0+holes[-1]['y'],1)):
                draw.line((x,y),(x+4.5*sign,y))
                mid=x+2.25*sign
                draw.line((mid,y+5),(mid,y),'02_细实线_一般')
                draw._arrow((mid,y),(0,1),layer='02_细实线_一般')
                draw.mtext('A',(mid+2*sign,y+7),height=2.5)
        else:
            draw.section_cut((42,y0+holes[0]['y']),(219,y0+holes[-1]['y']),(0,-1),'A')
            for a,b in zip(holes,holes[1:]):
                draw.centerline((x0+a['x']+a['outer']+3,y0+a['y']),
                                (x0+b['x']-b['outer']-3,y0+b['y']),overshoot=0)
        for x,a,b in cuts['jogs']:
            sign=1 if b>a else -1
            draw.poly([(x0+x-4,y0+a),(x0+x,y0+a),(x0+x,y0+a+4*sign)])
            draw.poly([(x0+x,y0+b-4*sign),(x0+x,y0+b),(x0+x+4,y0+b)])
        draw.mtext("A-A",(x0+w/2,103),height=4.5)
    voids=[]
    for i,b in enumerate(holes):
        x,y=x0+b['x'],y0+b['y']
        r,R=b['r'],b['outer']
        bottom,ledge=z0+b['end'],z0+b['level']
        draw.circle((x,y),r)
        if R>r:draw.circle((x,y),R)
        draw.circle_centerlines((x,y),R)
        draw.centerline((x,z0),(x,bottom))
        if kind=='plain':
            for u in [x-r,x+r]: draw.hidden_line((u,z0),(u,side))
        else:
            voids.append(box(x-r,ledge,x+r,bottom))
            for u in [x-r,x+r]:draw.line((u,ledge),(u,bottom))
            if bottom<side:draw.line((x-r,bottom),(x+r,bottom))
            if R>r:
                voids.append(box(x-R,z0,x+R,ledge))
                for u in [x-R,x+R]: draw.line((u,z0),(u,ledge))
                draw.line((x-R,ledge),(x+R,ledge))
    if voids:
        material=box(x0,z0,end,side).difference(unary_union(voids))
        pieces=sorted(getattr(material,'geoms',[material]),key=lambda g:g.bounds)
        for i,region in enumerate(pieces):
            if region.interiors:raise ValueError("unhandled internal island")
            if style.get('omit_fill') and i==0:continue
            draw.hatch_polygon(list(region.exterior.coords)[:-1],scale=1.0)
    for j,title in enumerate(('制图练习','单位  mm','材料待定','仅供复核')):
        draw.mtext(title,(237,161-10*j),height=4 if j==0 else 3.5,attach=4)
    def linear(a,b,k,vertical=False,dia=False):
        loc=(k,(a[1]+b[1])/2) if vertical else ((a[0]+b[0])/2,k)
        return draw.dim_linear(a,b,loc,1,vertical=vertical,text_override='%%c<>' if dia else None)
    linear((x0,z0),(end,z0),46)
    linear((x0,z0),(x0,side),49 if holes[0]['level'] or holes[0]['end']<d else 62,True)
    linear((x0,y0),(x0,high),50 if kind=='offset' else 59,True)
    if nx:
        linear((end-nx,high),(end,high-ny),high+12)
        linear((end-nx,high),(end,high-ny),end+11,True)
    diameters=[]
    for i,b in enumerate(holes):
        x,y=x0+b['x'],y0+b['y']
        r,R=b['r'],b['outer']
        right=i==1
        edge=end if right else x0
        linear((edge,high),(x,y+R+3),high+12)
        if kind=='offset' and not right:
            linear((x0,y0),(x-R-3,y),63,True)
        elif right or len(holes)==1:
            start=high if not nx else y0
            linear((end,start),(x+R+3,y),end+12,True)
        if b['level']:
            linear((x-R,z0),(x-R,z0+b['level']),63,True)
            linear((x-r,side),(x+r,side),93,False,True)
        if b['end']<d:
            shift=1 if right else -1
            xx=x+shift*r
            linear((xx,z0),(xx,z0+b['end']),end+12 if right else 62,True)
        angle=(145 if right else 35)+style.get('angle_shift',0)
        dd=draw.dim_diametric((x,y),R,angle,0,1)
        if style.get('drag') and i==0:
            a=math.radians(angle)
            dd.TextPosition=P(x+(R+14)*math.cos(a),y+(R+14)*math.sin(a))
            dd.Update()
        diameters.append(str(dd.Handle))
    return dict(main=axis,kind=kind,chosen=info['chosen'],cut=cuts,diameters=diameters,style=style)

