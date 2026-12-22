"""Paper-space positions in mm. Draw from projected edges, never the verification manifest."""
from _common import drawing_no
from step_views import require


def plan(m):
    w,d,h=m['size']
    holes=m['holes']
    xs=sorted({x for x,_,_ in holes})
    ys=sorted({y for _,y,_ in holes})
    if m['kind']=='guide':
        require(60<=w<=84 and 32<=d<=42 and 16<=h<=21 and len(holes)==4,'resize guide layout')
        return dict(paper='A3',scale=2,x=202-w,z0=206,y0=101)
    if m['axis']=='Y':
        require(72<=w<=104 and 4<=d<=12 and 16<=h<=25 and len(xs)<=2 and len(ys)==1,
                'resize plate layout')
        return dict(paper='A4',scale=2,x=159-w,z0=120,y0=67)
    require(80<=w<=125 and 46<=d<=74 and 6<=h<=16 and len(xs)==len(ys)==1,
            'resize horizontal plate layout')
    return dict(paper='A4',scale=1,x=157-w/2,z0=167,y0=61)


def emit(draw,m,code,*,negative=False):
    info=plan(m)
    w,d,h=m['size']
    k,x,z,y=(info[a] for a in ('scale','x','z0','y0'))
    X=x+k*w
    Y=y+k*d
    Z=z+k*h
    guide=m['kind']=='guide'
    side=m['axis']=='Y'
    if negative:require(side and len(m['holes'])==2,'invalid negative control')
    title='带法兰导轨' if guide else ('通孔压盖' if '压盖' in m['file'] else '通孔板') if side else '安装片'
    draw.draw_frame_and_titleblock(title,drawing_no(code),'待定',str(k)+':1','实体复核')
    sec=m.get('section')
    def transform(b,p):return x+p[0]*k,b+p[1]*k
    def project(view,b):
        for a,c in view['lines']:draw.line(transform(b,a),transform(b,c))
        for a,c in view['hidden']:draw.hidden_line(transform(b,a),transform(b,c))
        for u,v,r in view['circles']:
            pt=transform(b,(u,v))
            draw.circle(pt,k*r)
            draw.circle_centerlines(pt,k*r)
    project(sec['projection'] if guide else m['front'],z)
    project(m['plan'],y)
    cy=sec['y'] if guide else None
    xs=sorted({x+k*i for i,_,_ in m['holes']})
    ys=sorted({(z if side else y)+k*j for _,j,_ in m['holes']})
    R=k*m['holes'][0][2]
    for u in xs:
        b=y if side else z
        draw.centerline((u,b),(u,b+k*m['through']))
    def horizontal(a,b,rail):
        draw.dim_linear(a,b,((a[0]+b[0])/2,rail),1/k)
    def vertical(a,b,rail):
        draw.dim_linear(a,b,(rail,(a[1]+b[1])/2),1/k,vertical=True)
    horizontal((x,y),(X,y),y-(28 if guide else 14))
    vertical((x,z),(x if not guide else x+k*m['shoulders'][0],Z),x-14)
    vertical((X,y),(X,Y),X+(24 if guide else 14))
    if guide:
        l,i,j,r=[x+k*u for u in m['shoulders']]
        cut=y+k*cy
        draw.section_cut((x-32,cut),(X+7,cut),(0,1),'A')
        draw.centerline((xs[0]+R+3,cut),(xs[-1]-R-3,cut),overshoot=0)
        draw.mtext('A-A',((x+X)/2,283),height=5)
        for outer,*inner in sec['loops']:
            poly=lambda loop:[transform(z,p) for p in loop]
            draw.hatch_polygon(poly(outer),scale=1.15,inner_loops=[poly(t) for t in inner])
        horizontal((x,z+k*m['through']),(l,Z),Z+13)
        horizontal((l,Z),(r,Z),Z+26)
        horizontal((l,Z),(i,Z),Z+13)
        horizontal((i,Z),(j,Z),Z+13)
        vertical((X,z),(X,z+k*m['through']),X+14)
        vertical((j,z+k*m['floor']),(j,Z),(i+j)/2)
        horizontal((x,y),(xs[0],ys[0]-R-3),y-14)
        horizontal((xs[0],ys[0]-R-3),(xs[1],ys[0]-R-3),y-14)
        vertical((x,y),(xs[0]-R-3,ys[0]),x-23)
        vertical((xs[0]-R-3,ys[0]),(xs[0]-R-3,ys[1]),x-23)
        target=(xs[0],ys[1])
        angle=55
        for n,line in enumerate(('实体剖视复核','四孔分布于法兰','单位  mm','仅供校核')):
            draw.mtext(line,(326,168-n*12),height=5 if not n else 3.5,attach=4)
    elif side:
        horizontal((x,Z),(xs[0],ys[0]+R+3),Z+13)
        if len(xs)>1:horizontal((xs[0],ys[0]+R+3),(xs[-1],ys[0]+R+3),Z+13)
        if not negative:
            vertical((X,z),(xs[-1]+R+3,ys[0]),X+13)
        else:
            horizontal((x,z),(X,z),z-13)
            horizontal((xs[-1],ys[0]+R+3),(X,Z),Z+13)
        target=(xs[0],ys[0])
        angle=35
    else:
        horizontal((x,Y),(xs[0],ys[0]+R+3),Y+13)
        vertical((x,y),(xs[0]-R-3,ys[0]),x-14)
        target=(xs[0],ys[0])
        angle=35
    count=len(m['holes'])
    draw.dim_diametric(target,R,angle,0,1/k,
                       text_override=str(count)+'×<>' if count>1 else None)
    draw.mtext('故障注入样张' if negative else '仅供几何复核',(36,24),height=3.5,attach=4)
    return dict(**info,negative_control=negative,diameter=[*target,2*R/k]+([count] if count>1 else []))
