"""Offline identification aid. Overlay model-space occurrences before occlusion, never as accepted leaders."""

from _common import read_json as _read_json
from pathlib import Path
import html, json
from step_views import sha, require, bounds
from group_step import scan, projection, window, bom


def locator(job):
    job = Path(job).resolve()
    spec = _read_json(job)
    out = job.parent / spec["run"]
    parts = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>大型装配 · 实例定位</title>
<style>body{font:16px/1.65 "Microsoft YaHei",sans-serif;background:#f3f6f8;color:#132e44;margin:auto;max-width:1250px;padding:24px}
article{background:white;border:1px solid #ccd9df;border-radius:10px;margin:24px 0 42px;padding:22px}h1,h2,p{margin:0 0 .6em}
b{color:#aa3b16}svg{display:block;width:100%;max-height:67vh}button{color:#184357;font-size:14px;background:white;border:1px solid #abc1cd;border-radius:5px;padding:6px 10px;margin:3px;cursor:pointer}
.active{background:#19475b;color:white}button:hover{border-color:#184357}button.needs{box-shadow:inset 0 -3px #e36335}
g.focus{display:none}g.focus.show{display:inline}path,rect{fill:none;vector-effect:non-scaling-stroke}p.info{background:#eff5f7;margin:10px 0;padding:10px}
</style><h1>大型装配 · 实例定位</h1><p>选择明细项可查看所有同定义实例。深灰为整机可见边，<b>橙色为单独投影叠加，包含被遮挡部分</b>。下划线标记尚缺可靠引线的项。此页仅辅助查找，不能代替剖视或确认接触。</p>"""
    ]
    reports = []

    def stroke(pts):
        return "M" + " ".join(f"{x:.5f},{y:.5f}" for x, y in pts)

    for code, src in spec["sources"].items():
        if src["family"] != "overview":
            continue
        path = (job.parent / src["file"]).resolve()
        require(sha(path) == src["sha256"], "source")
        m = json.loads((out / (code + ".json")).read_text("utf8"))
        rows, shapes, _ = scan(path)
        require(rows == m["rows"] and bom(rows) == m["table"], "BOM drift")
        k = m["layout"]["k"]
        nodes = {r["path"]: i for i, r in enumerate(rows)}
        parts.append(
            f"<article><h2>{html.escape(code)} · {html.escape(path.stem.split('_')[-1])}</h2><p>{len(rows)} 个实例　{len(m['table'])} 个明细项　{len(m['missing'])} 项仅列明细</p><div>"
        )
        for q in m["table"]:
            j = q["item"]
            cls = "needs" if j in m["missing"] else ""
            name = html.escape(q["name"])
            codes = html.escape("、".join(q["paths"]))
            parts.append(
                f'<button type="button" class="{cls}" data-id="{j}" data-trace="{codes}">{j}　{name} × {q["quantity"]}</button>'
            )
        parts.append('</div><p class="info"></p>')
        boxes = m["layout"]["views"]
        a, b = min(box[0] for box in boxes.values()), min(box[1] for box in boxes.values())
        c, d = max(box[2] for box in boxes.values()), max(box[3] for box in boxes.values())
        parts.append(
            f'<svg viewBox="{a - 12} {-d - 12} {c - a + 24} {d - b + 24}" xmlns="http://www.w3.org/2000/svg"><g transform="scale(1 -1)">'
        )
        count = 0
        for kind, (x, y, _, _) in boxes.items():
            outline = "".join(stroke(line) for line in m["paths"][kind])
            parts.append(
                f'<g transform="translate({x} {y}) scale({k})"><path stroke="#425b69" stroke-width="1" d="{outline}"/>'
            )
            for q in m["table"]:
                parts.append(
                    f'<g class="focus" data-id="{q["item"]}" stroke="#ed5a23" stroke-width="2.3">'
                )
                for key in q["paths"]:
                    shape = shapes[nodes[key]]
                    local = bounds(shape)
                    u, v, U, V = window(local, m["bounds"], kind)
                    curves = projection(shape, local, kind)
                    lines = "".join(stroke(l.coords) for l in getattr(curves, "geoms", [curves]))
                    parts.append(
                        f'<g transform="translate({u} {v})"><path d="{lines}"/><rect x="{-3 / k}" y="{-3 / k}" width="{U - u + 6 / k}" height="{V - v + 6 / k}" stroke-dasharray="3 2" stroke-width="1"/></g>'
                    )
                    count += 1
                parts.append("</g>")
            parts.append("</g>")
        require(count == 2 * len(rows), "missing occurrence")
        reports.append(dict(code=code, instances=len(rows), projected=count))
        parts.append("</g></svg></article>")
    parts.append("""<script>for(const a of document.querySelectorAll('article')){
 const buttons=a.querySelectorAll('button')
 for(const btn of buttons)btn.onclick=()=>{
   for(const b of buttons)b.classList.toggle('active',b===btn)
   for(const g of a.querySelectorAll('g.focus'))g.classList.toggle('show',g.dataset.id===btn.dataset.id)
   a.querySelector('.info').textContent=btn.textContent+'　实例路径 '+btn.dataset.trace
 }
 ;(a.querySelector('.needs')||buttons[0]).click()
}</script></html>""")
    return "".join(parts), reports


if __name__ == "__main__":
    import sys

    text, records = locator(sys.argv[1])
    with Path(sys.argv[2]).open("x", encoding="utf-8") as f:
        f.write(text)
    print(json.dumps(records))
