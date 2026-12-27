"""Standalone review viewer. Drawings are local data, never executable markup."""
import base64
import math
from html import escape
import fitz

STYLE = """
*{box-sizing:border-box}body{background:#eff3f5;color:#163341;margin:0;font:15px/1.6 system-ui,sans-serif}
header{background:#123345;color:white;padding:20px 4%;display:flex;align-items:center;justify-content:space-between}
h1{font-size:21px;margin:0}small{letter-spacing:1px}strong{font-size:18px;color:#75ebdb}
main{padding:20px 4%}nav{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
nav span,button,select{background:white;border:1px solid #c9d8dd;color:inherit;border-radius:6px;padding:7px;font:inherit}
button,select{cursor:pointer}button:hover,button:focus{border-color:#098579}
.grid{display:grid;grid-template-columns:minmax(0,1.75fr) minmax(300px,1fr);gap:18px}
#canvas{overflow:auto;background:#dce4e7;max-height:68vh;border:1px solid #bdced5}
#sheet{position:relative;width:100%}img{width:100%;display:block}
#mark{position:absolute;border:3px solid #e32937;box-shadow:0 0 0 2px white;background:#eb303014}
aside{max-height:68vh;overflow:auto}article{background:white;padding:12px;margin-bottom:9px;
border-left:4px solid #408799;overflow-wrap:anywhere}article[data-level=error]{border-color:#c63146}
article[data-level=warning]{border-color:#d89432}p{margin:5px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}
details{margin:14px 0}summary{cursor:pointer}#tools{display:flex;gap:9px;align-items:center;margin:12px 0;flex-wrap:wrap}
@media(max-width:850px){.grid{display:block}aside{margin-top:15px}header{display:block}}
"""
SCRIPT = """
const el=id=>document.getElementById(id), sheet=el('sheet'), mark=el('mark'), canvas=el('canvas');
el('reset').onclick=()=>{sheet.style.width='100%';mark.hidden=true;canvas.scrollTo(0,0)};
function filter(){
 document.querySelectorAll('article').forEach(a=>a.hidden=['level','source'].some(
 k=>el(k).value && el(k).value!==a.dataset[k]));
 el('reset').click();
}
el('level').onchange=el('source').onchange=filter;
document.querySelectorAll('[data-box]').forEach(b=>b.onclick=()=>{
 const [x,y,w,h]=b.dataset.box.split(',').map(Number);
 sheet.style.width=Math.min(6,Math.max(1,0.75/Math.max(w,h)))*100+'%';
 Object.assign(mark.style,{left:x*100+'%',top:y*100+'%',width:w*100+'%',height:h*100+'%'});
 mark.hidden=false;
 canvas.scrollTo((x+w/2)*sheet.clientWidth-canvas.clientWidth/2,(y+h/2)*sheet.clientHeight-canvas.clientHeight/2);
});
"""


def locate(item, page):
    if page is None or page.rotation:
        return ""
    width, height = page.rect.width*25.4/72, page.rect.height*25.4/72
    if min(width, height) <= 0:
        return ""
    if "xy_mm" in item:
        x, y = item["xy_mm"]
        if not (0 <= x <= width and 0 <= y <= height):
            return ""
        x0, y0, x1, y1 = x-5, y-5, x+5, y+5
    elif "bbox_mm" in item:
        x0, y0, x1, y1 = item["bbox_mm"]
    else:
        return ""
    if not (all(math.isfinite(x) for x in (x0, x1, y0, y1)) and x0 < x1 and y0 < y1):
        return ""
    left, top = max(0, x0/width), max(0, 1-y1/height)
    w, h = min(1, x1/width)-left, min(1, 1-y0/height)-top
    if w <= 0 or h <= 0:
        return ""
    return f'<button data-box="{left},{top},{w},{h}">定位并放大</button>'


def render(data, document):
    from profile_setup import encode

    page = document[0] if document is not None else None
    preview = "无可用的单页预览"
    if page is not None and min(page.rect.width, page.rect.height) > 0:
        scale = 2000 / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=False)
        src = base64.b64encode(pix.tobytes("png")).decode("ascii")
        preview = f'<img alt="图纸预览" src="data:image/png;base64,{src}">'
    cards = []
    labels = {"error": "问题", "warning": "待核实", "info": "提示"}
    for row in data["findings"]:
        source, level = escape(row["source"]), row["severity"]
        xy = row.get("xy_mm")
        position = f" · ({xy[0]:.2f}, {xy[1]:.2f}) mm" if xy else ""
        if "bbox_mm" in row:
            position = " · " + escape(" – ".join(f"{v:.2f}" for v in row["bbox_mm"])) + " mm"
        cards.append(f'<article data-level="{level}" data-source="{source}">'
                     f'<b>{labels[level]} · {source} / {escape(row["rule"])}</b>{position}'
                     f'<p>{escape(row["message"])}</p><p>{escape(row["suggestion"])}</p>'
                     f'{locate(row, page)}</article>')
    checks = data["checks"]
    badges = "".join(f'<span>{escape(k)} · {escape(v["status"])}</span>' for k, v in checks.items())
    options = "".join(f'<option>{escape(k)}</option>' for k in checks)
    levels = "".join(f'<option value="{k}">{v}</option>' for k, v in labels.items())
    title = escape(data["drawing"])
    roles = escape(", ".join(data["unaudited_roles"]) or "无")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>审图 · {title}</title><style>{STYLE}</style>
<header><div><small>GB / 单图复核</small><h1>{title}</h1></div><strong>{escape(data['status'])}</strong></header>
<main>仅限已核范围，不能代替发布验收。图层映射 {escape(data['profile_status'])} · 未核角色 {roles} · 文字边界 {escape(data.get("text_bounds", "ESTIMATED"))}
<nav>{badges}</nav><div id="tools"><button id="reset">查看全图</button>
<select id="level" aria-label="严重程度"><option value="">全部级别</option>{levels}</select>
<select id="source" aria-label="检查项"><option value="">全部检查</option>{options}</select>
纸面左下角为原点 · mm {" · 旋转页不标定位框" if page is not None and page.rotation else ""}</div>
<div class="grid"><div id="canvas"><div id="sheet">{preview}<div id="mark" hidden></div></div></div>
<aside>{''.join(cards) or '已核范围内无发现'}</aside></div>
<details><summary>检查明细与输入指纹</summary><pre>{escape(encode(data))}</pre></details>
</main><script>{SCRIPT}</script></html>"""
