"""Cross-check standalone native trials against independent sources, DXF and print."""
from _common import read_json as _read_json, drawing_no
from pathlib import Path
import math,json,re
from step_views import require,sha
import sheet_scan as sc
from sheet_scan import get,xy
from direct_diameter import check
from solid_probe import hatch_region


def module(family):
    if family=='axis':
        import turned_step as task
    elif family=='bores':
        import mixed_step as task
    elif family=='details':
        import bore_details as task
    elif family=='assembly':
        import group_step as task
    else:raise ValueError('unknown family')
    return task


def dimensions(path,row,entities):
    layout=row['layout']
    native={h:(k,v,s,t) for h,k,v,s,t in row['dims']}
    dims={get(e['tags'],5):e['tags'] for e in entities if e['kind']=='DIMENSION'}
    require(native.keys()==dims.keys() and len(dims)==len(layout['dims'])+len(layout['diameters'])+len(layout.get('radii',[])),
            'unmatched dimensions')
    defs=sc.blocks(path)
    table={}
    for handle,key,target,dia,count,a,b,*vertical in layout['dims']:
        vert=vertical[0] if vertical else dia
        t=dims.pop(handle)
        name,val,k,label=native[handle]
        require(name=='AcDbRotatedDimension' and abs(k*layout['scale']-1)<.0001 and
                abs(val-target)<.001 and abs(float(get(t,42))-target)<.001 and
                abs(float(get(t,50,0))-90*int(vert))<.001 and
                math.dist(a,xy(t,13))<.001 and math.dist(b,xy(t,14))<.001,'wrong dimension '+key)
        text,=[get(e['tags'],1) for e in defs[get(t,2)] if e['kind']=='MTEXT']
        if dia:
            prefix=(str(count)+'×' if count>1 else '')+r'(?:[∅Φ⌀Øφ]|%%c)'
            require(re.fullmatch(prefix+'<>',label) and re.fullmatch(prefix+r'[0-9.]+',text),'diameter text '+text)
            text=re.sub('^'+prefix,'',text)
        else:require(label in ('','<>'),'manual value')
        require(key not in table and abs(float(text)-target)<.005,'repeated key or text')
        table[key]=round(val,6)
    for i,(handle,radius,c,angle) in enumerate(layout.get('radii',[])):
        t=dims.pop(handle)
        name,val,k,label=native[handle]
        text,=[get(e['tags'],1) for e in defs[get(t,2)] if e['kind']=='MTEXT']
        need=(c[0]+radius*layout['scale']*math.cos(math.radians(angle)),
              c[1]+radius*layout['scale']*math.sin(math.radians(angle)))
        require(name=='AcDbRadialDimension' and abs(val-radius)<.001 and abs(float(get(t,42))-radius)<.001
                and abs(k*layout['scale']-1)<.001 and math.dist(xy(t),c)<.001 and math.dist(xy(t,15),need)<.001
                and text.startswith('R') and abs(float(text[1:])-radius)<.001,'radial dimension')
        table['R'+str(i)]=val
    plot=None
    if layout['diameters']:
        plot=check(path,layout['diameters'],scale=layout['scale'])
        require(plot['status']=='PASS_DIRECT','diameter block/plot '+str(plot))
        for i,r in enumerate(plot['checks']):
            tag=dims.pop(r['handle'])
            name,val,k,label=native[r['handle']]
            require(name=='AcDbDiametricDimension' and abs(k*layout['scale']-1)<.0001 and abs(val-r['diameter'])<.001,'direct readback')
            table['direct_'+str(i)]=r['diameter']
    require(not dims,'unread diameter')
    return table,plot


def review(folder,code,path):
    data=json.loads((folder/(code+'.json')).read_text('utf8'))
    mod=module(data['family'])
    source=mod.analyze(path)
    source['family']=data['family']
    require(json.loads(json.dumps(source))==data,'source mismatch')
    native=json.loads((folder/'native_readback.json').read_text('utf8'))
    row,=[r for r in native['sheets'] if r['code']==code]
    dxf,=folder.glob(drawing_no(code)+'_*.dxf')
    require(row['source_sha256']==sha(path) and row['readonly_reopen'],'source identity')
    for ext in ('.dwg','.pdf','.dxf'):
        f=dxf.with_suffix(ext)
        require(row['sha256'][f.name]==sha(f),'changed '+ext)
    scan=sc.inspect_sheet(dxf,native=native)
    ents=sc.audit.parse_dxf(dxf)[1]
    table,plot=dimensions(dxf,row,ents)
    filled=[hatch_region(e['tags']) for e in ents if e['kind']=='HATCH']
    total=sum(g.area for g in filled)
    require(abs(total-row['layout']['area'])<.03 and
            abs(total-sum(v for _,v in row['hatches']))<.03,'wrong hatch')
    extra=mod.verify(source,row,ents,table,filled)
    if data['family']=='assembly':extra['visibility']=mod.review_targets(path,source)
    return dict(status='PASS_SCOPED' if scan['status']=='CLEAR_SCOPED' else 'REVIEW',
                scan=scan,measured=table,plot=plot,hatch_area=total,verification=extra)


if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job',type=Path)
    job=cli.parse_args().job.resolve()
    spec=_read_json(job)
    results={code:review(job.parent/spec['run'],code,(job.parent/src['file']).resolve())
             for code,src in spec['sources'].items()}
    print(json.dumps(results,indent=2,ensure_ascii=False))
    raise SystemExit(int(any(r['status']=='REVIEW' for r in results.values())))
