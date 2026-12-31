# AutoCAD 出图与排版细则

> 本文档为引擎默认选件、布图与原语细则；国标速查与 15 条红线见 [gb_standards_and_pitfalls.md](gb_standards_and_pitfalls.md)，装配图专规见 [assembly_drawing_gbt.md](assembly_drawing_gbt.md)。

## 实战执行纪律

- **标准两轮成图节奏**：按“提取几何 → `pass1` 出图 → 跑 `audit_gb_drawing.py` + `sheet_scan.py` + `visible_edges.py` + `render_inspection.py` 目检 → `pass2` 清零排版重叠”执行，不要在首稿前过度预读无关文档。
- **等轴测/自由参考草图分层**：等轴测或自由参考草图放入独立细线层（如 `02_细实线_一般`），勿混入 `01_粗实线_轮廓`，避免触发悬空端或闭合轮廓告警。
- **沙箱边界（Windows）**：离线审图、渲染与 OCP 几何提取均在默认沙箱内执行；仅 AutoCAD COM 绘图调用需要非沙箱权限时单独放行。

## 1. 图层、字体双模式、PDF 口径与图幅

1. **意图与装配专规**：遇焊接件先辨单件图、焊件图或装配图；仅对功能配合面注公差。装配图采用 `180×56` 标题栏、`180 mm` 自下而上明细栏（含 `材料` 列、顶边细线）、序号字高大 1–2 级与 `item_leader_common_gb4458()`。
2. **严格 2∶1 线宽与图层（`ByLayer`，0 层零实体）**：[gb_cad_engine.py](../scripts/gb_cad_engine.py) `GBDrawing(app, paper="A4"|"A4V"|"A3"|"A2"|"A1"|"A0")` 自动建层：
   - 粗线 `0.50 mm`：`01_粗实线_轮廓`、`11_图框与标题栏_粗`
   - 细线 `0.25 mm`：`02_细实线_一般`、`03_细虚线_不可见`（`HIDDEN2`）、`04_细点画线_中心`（`CENTER2`）、`05_细双点画线_假想`（`PHANTOM2`）、`06_剖面线`（`ANSI31`）、`07_尺寸标注`、`08_几何公差与基准`、`09_表面结构`、`10_文字与技术要求`、`12_图框与标题栏_细`、`13_装配序号`
   - 引擎按线长自动算 `LinetypeScale`，防短虚线/短中心线退化，并保证圆心长划相交。
3. **[字体与工程符号](lettering.md)、PDF 分层**：
   - **默认 `font_profile="gbt_shx"`**（AutoCAD ↔ CAXA 首选）：`GB_FS` 用 `gbenor.shx` + `gbcbig.shx`（`WidthFactor = 0.70`），`DIMENSION` 与 `MTEXT` 统一 `%%c` 输出圆斜直径符 `⌀`（先跑 `caxa_bridge.py status`，经授权再同步字体；`--caxa-compat` 校验 SHX 配对与 `0.70`/`0.707` 字宽比）。
   - **便携回退 `font_profile="ttf_fangsong"`**（无 SHX 环境）：`FangSong`（`WidthFactor = 0.707`），`MTEXT` 直径映射为 `{\fgdt;n}`，防退化为希腊 `φ`。
   - **自绘交付 PDF vs 第三方扁平 PDF**：自绘正式交付 PDF 推荐由 AutoCAD `DWG To PDF.pc3` 保留 OCG 分层以获最高精度校验；审核第三方无 OCG 扁平 PDF 时，审图脚本自动切入 `pdf_mode: "stroke_style_fallback"` 并显式上报。
   - 字高：A4/A4V 紧凑用 `2.5`/`3.5 mm`；A3–A0 用 `3.5`/`5.0`/`7.0 mm`。
4. **图幅与专用符号**：
   - A4 `297×210` / A4V `210×297`（`a=25, c=5`，简化栏 `180×32`）；A3 `420×297`（`a=25, c=5`）、A2–A0（`a=25, c=10`，完整栏 `180×56`）；四边对中符号止于外框。
   - 沉孔/锪平禁写汉字，用 `callout_counterbore()` / `callout_countersink()`（默认 `symbol_mode="vector"` 画 `⌴`/`⌵`/`↧`）；剖视螺纹用 `dim_thread_section()` 双箭头标大径；肋/键槽/圆柱交线用 `line_circle_y()` / `tangent_to_circle()` 截断消毛刺；公差负号用 ASCII `-`。

## 2. 通用 STEP 消费与核心原语

### 2.1 `hlr_dump.py` → `gb_cad_engine.py` 消费示例

`hlr_dump.py` 输出 `visible`/`hidden` 每项含 `kind`：`line`（`p1`,`p2`）、`circle`（`center`,`radius`）、`arc`（`center`,`radius`,`start_deg`,`end_deg`）、`polyline`（`points`）；剖切时 `section["regions"]` 含 `outer` 与 `holes`。经 `(ox + s*u, oy + s*v)` 映射绘制，并将**同一套 `--view / --offset <ox> <oy> --scale <s> [--cut-at <mm>]`** 原样传给 `visible_edges.py` 校验：

```python
mp = lambda p: (ox + s * p[0], oy + s * p[1])
for key, lyr in (("visible", "01_粗实线_轮廓"), ("hidden", "03_细虚线_不可见")):
    for g in data[key]:
        k = g["kind"]
        if k == "line": d.line(mp(g["p1"]), mp(g["p2"]), lyr)
        elif k == "circle": d.circle(mp(g["center"]), g["radius"] * s, lyr)
        elif k == "arc": d.arc(mp(g["center"]), g["radius"] * s, g["start_deg"], g["end_deg"], lyr)
        elif k == "polyline": d.poly([mp(p) for p in g["points"]], False, lyr)
for r in (data.get("section") or {}).get("regions", ()):
    d.hatch_polygon([mp(p) for p in r["outer"]], inner_loops=[[mp(p) for p in h] for h in r["holes"]])
```

### 2.2 高频原语签名与最小可运行示例

- **尺寸**：`dim_linear(a, b, loc, scale_denom, vertical=False, ...)`（`loc=(x,y)`）、`dim_aligned`、`dim_angular`、`dim_diametric(center, radius, angle_deg, leader_len, scale_denom, ...)`（`angle_deg` 为外伸方向，CCW 相对 `+X`）、`dim_radial`、`dim_chamfer`、`dim_half_diam`、`dim_small_circle_diam`、`dim_thread_section`、`fmt_asym`、`fmt_fit`、`callout`、`callout_circle`、`callout_counterbore`、`callout_countersink`。
- **特征/符号**：`hatch_polygon(pts, ..., inner_loops=[...])`、`section_cut`、`wavy_break`、`detail_circle`、`draw_view_title`、`draw_ext_thread_stud`、`draw_int_thread_hole`、`draw_thread_plan`、`draw_counterbore_section`、`pcd_holes`、`slot`、`project_revolved_left_view`、`datum(attach_pt, out_dir, stem_len, letter)`、`gdt(target_pt, approach_dir, first_leg, horiz_dir, horiz_leg, symbol, tol_text, datums=())`（`horiz_dir` 为 `+1`/`-1`）、`roughness(tip_pt, val, face="top"|"bottom"|"left"|"right", remove=True|False|None)`、`unified_roughness_corner(val)`（自动内缩防越框）、`draw_tech_notes`、`bom_table_gb10609`、`item_leader_gb4458`、`item_leader_common_gb4458`。
- **最小示例**（`save_and_plot` 兼容 `str | Path`，退出前带重试恢复原 `PDFSHX`）：

```python
from gb_cad_engine import connect_autocad, GBDrawing
app = connect_autocad(visible=False)
with GBDrawing(app, paper="A3", a4_compact=False, font_profile="gbt_shx") as d:
    d.draw_frame_and_titleblock("支架", "GB-P01", "Q235A", "1:1")
    d.rect(70, 180, 150, 240)
    d.circle((110, 210), 10.0)
    d.circle_centerlines((110, 210), 10.0)
    d.dim_linear((70, 180), (150, 180), (110, 168), scale_denom=1.0)
    d.dim_linear((70, 180), (70, 240), (56, 210), scale_denom=1.0, vertical=True)
    d.dim_diametric((110, 210), 10.0, angle_deg=35, leader_len=14, scale_denom=1.0)
    d.datum((110, 180), (0, -1), stem_len=8.0, letter="A")
    d.gdt((150, 225), (1, 0), first_leg=8.0, horiz_dir=1, horiz_leg=4.0,
          symbol="perp", tol_text="0.02", datums=("A",))
    d.roughness((130, 240), "Ra 3.2", face="top", remove=True)
    d.unified_roughness_corner("Ra 12.5", remove=True)
    d.draw_tech_notes(["未注公差按 GB/T 1804-m。"], (32, 52), width=80)
    d.save_and_plot("out/part.dwg", "out/part.pdf", "out/part.dxf")
```

## 3. 避让区（L1–L10）与多视图复核（Rule G2）

- **L1–L4**：中心线距 GD&T 框/粗糙度 `≥ 2.5–3.0 mm`；外置形位公差距最外尺寸界线 `≥ 3.0 mm` 且距内框 `≥ 5 mm`；GD&T 引线禁穿旁注文字；箭头间距 `≥ 4.0 mm`。
- **L5–L10**：尺寸界线绑定几何变量；窄跨度数字压线时显式设 `text_pos`；半剖直径距基准框 `≥ 2.0 mm`；局部放大标注拉出波浪线外；粗糙度顶横线距邻线 `≥ 1.0 mm`（键槽底须引出剖面外）；标题栏与明细栏区 `(W-c-180, c)..(W-c, bom_top_y+10)` 禁侵入。
- **Rule G2**：遇肋、凸台、盲孔先记视向、剖深与遮挡，用源投影或 `verify_3d_projection.py` 采样并用解析截面核相贯交线与薄壁，再对照 `render_inspection.py --proj-guides` 复查。旧版 `FangSong`+`ISO-25` 交付图被当前审图标记属正常，未经授权勿改已交付旧图。

## 4. 出图自检与专项指针

```powershell
# $s 指向本 Skill 根目录（见 SKILL.md）
python -B "$s/scripts/audit_gb_drawing.py" <dxf_or_dir> [--paper auto|A4|A4V|A3|A2|A1|A0] [--mode auto|part|assembly] [--caxa-compat] --no-write --strict
python -B "$s/scripts/render_inspection.py" <drawing.pdf> --out-dir <scratch> [--dpi 300] [--crop name:x0,y0,x1,y1]
python -B "$s/scripts/caxa_bridge.py" open <drawing.dwg>
```

- **实心轴端遮挡**：后方直棱与轴端圆按交点 `y = cy ± √(R² − (x − cx)²)` 分段，仅对已确认完全遮挡的实心圆面传 `--opaque-disks masks.json`（`{"去后缀文件名":[[cx,cy,r_mm]]}`），通孔或端面带槽禁套用。
- **简化孔阵与总装序号**：简化孔阵须按同版完整孔表反算每个样孔坐标与避让缺口并随图附表；总装序号在打印放大图核实心点、箭头落点与可见性，调号同步明细栏。
- **专项指针**：沉孔/轴向剖面与线性尺寸联合排布先按 [sections_and_layout.md](sections_and_layout.md) 计算；圆心十字优先 `circle_centerlines`；孔板训练复用 [paired_exercise.md](paired_exercise.md)；完整圆优先原生 `dim_diametric` 并按 [view_decisions.md](view_decisions.md) 复查贯穿线、双箭头与移字读回值。
