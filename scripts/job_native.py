"""Single-sheet backend. No path in the job controls the output location or commands."""
import copy
import math
from _common import require, sha


def verify_dimensions(dims, handles, expected):
    require(len(dims)==len(handles)==len(expected) and set(handles)==set(expected)
            and len(set(handles.values()))==len(handles),"native dimension count")
    values = {row[0]:row[1:] for row in dims}
    require(set(values)==set(handles.values()),"native handle set")
    for key,handle in handles.items():
        kind,value,factor,override = values[handle]
        expected_type = ("AcDbDiametricDimension" if key in ("outer","center","member","member.2")
                         else "AcDbRotatedDimension")
        require(kind==expected_type,
                "wrong native dimension type")
        require(math.isclose(value,expected[key],rel_tol=0,abs_tol=1e-5) and factor==1,
                "native measurement mismatch: "+key)
        require(not override or override.count("<>")==1, "static override: "+key)
    return True


def emit(draw, plan):
    from round_layout import _emit
    require(draw.font_profile==plan["job"]["lettering"]["profile"] and not draw._section_keepouts,
            "unexpected font or unplanned keepouts")
    ops = {"circle":draw.circle, "line":draw.line, "poly":draw.poly, "mtext":draw.mtext}
    for group in ("border","views"):
        for key,*args in plan["recording"][group]:
            ops[key](*args)
    layout = copy.deepcopy(plan["layout"])
    if plan["template"]=="plate":
        solved = _emit(draw,layout,order=tuple(layout["placements"]))
    else:
        solved = _emit(draw,layout)
    return {k:p["handle"] for k,p in solved["placements"].items()}


def _restore_hidden(app,pid,cad):
    if not app.Visible:
        return
    require(cad.win32process.GetWindowThreadProcessId(int(app.HWND))[1]==pid,"changed process")
    for i in range(int(app.Documents.Count)):
        doc = app.Documents.Item(i)
        require(not doc.FullName and not doc.ModelSpace.Count and not doc.GetVariable("DBMOD"),
                "unexpected visible drawing")
    app.Visible=False


def author(plan,source,out,profile):
    import cad_session as cad
    number = plan["job"]["drawing"]["number"]
    require(profile==plan["job"]["lettering"]["profile"],"font decision mismatch")
    paths = [out/(number+ext) for ext in (".dwg",".pdf",".dxf")]
    require(sha(source)==plan["source_sha256"],"changed input")
    with cad.session(out) as (app,report):
        pid=cad.win32process.GetWindowThreadProcessId(int(app.HWND))[1]
        require(not app.Visible and not any(p.exists() for p in paths),"unsafe drawing context")
        with cad._drawing(app,"A3",font_profile=profile) as draw:
            handles = emit(draw,plan)
            require(sha(source)==plan["source_sha256"] and not app.Visible,"context changed")
            draw.save_and_plot(*paths,overwrite=False)
        _restore_hidden(app,pid,cad)
        sig = {p.name:sha(p) for p in paths}
        text = {}
        row = cad._readback(app,paths[0],mtext=text,font_profile=profile)
        require(all(sig[p.name]==sha(p) for p in paths) and sha(source)==plan["source_sha256"],
                "changed during native readback")
        require(number in text.values() and plan["job"]["drawing"]["name"] in text.values(),
                "native title mismatch")
        row.update(code=number,readonly_reopen=True,sha256=sig,source_sha256=sha(source),
                   targets=handles,font_profile=profile,title_verified=True)
        report["sheets"].append(row)
    return paths[-1]
