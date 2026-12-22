# AutoCAD 出图与排版细则

这些是项目默认的选件、布图和工具约定。图幅、字高、线宽、留白、装配简化和字体策略按适用模板核对。遇到疑似标准冲突，按用户要求及可核查的条款处理。标注位置的经验数值只作初始布置。

1. **Confirm Engineering Intent & Standards First**
   - 遇到焊接组件时，先辨明用户要的是单件图、焊接件图还是部件装配图，给出相应焊接与明细表达。不要自行换件或把单件图限制推广到装配/焊接任务。
   - Verify functional tolerances; never over-tolerance non-mating rubber/clearance surfaces (e.g., redundant runout frames).
   - Consult [GB/T Standards & Pitfalls Reference](gb_standards_and_pitfalls.md) for part-drawing clauses and [GB/T Assembly Drawing Playbook](assembly_drawing_gbt.md) whenever authoring, reviewing, or redrawing A3/A2/A1/A0 mechanical assembly drawings (`装配图`).

2. **Assembly Drawing (`装配图`) Specific Rules (`GB/T 4458.2` / `10609.1` / `10609.2` + Gate-0~Gate-5 DRC)**
   - **Minimal Clean Views**: Show only the essential First-Angle orthographic overall assembly views (Front/Top/Left, zero `"主视图"`/`"左视图"`/`"俯视图"` captions); avoid redundant isometric views, duplicate tilt-posture copies (use `05_细双点画线_假想` phantom lines if motion limits are shown), or text-heavy mini-section walls.
   - **Preferred Scale & 2∶1 Hierarchy**: Select a preferred GB/T 14690 scale (`1:1`, `1:2`, `1:5`, `1:10`) for 55–75% balanced sheet utilization; place authentic 3D-projected or authored view geometry on `01_粗实线_轮廓` (NEVER Layer `0`) with strict `2∶1` (`0.50 / 0.25 mm`) lineweights.
   - **Standard `180×56 mm` Title Block + Bottom-Up `180 mm` BOM**: Strictly follow `GB/T 10609.1-2008` and `GB/T 10609.2-2009` (`bom_table_gb10609(..., mode="6col"|"7col")`, single `GB_FS` Long-FangSong `0.707` font, zero YaHei, includes `材料` column, thin top border on BOM, zero duplicate floating index tables). Keep all views and dimensions strictly OUTSIDE the Title Block and BOM zone!
   - **Item Balloons (`GB/T 4458.2-2003`)**: Strict 1-to-1 BOM parity, filled dots (`•`) inside solid contours (arrows ONLY on thin parts/gaskets), zero leader crossings, clockwise aligned shelves, numeral height **1–2 GB grades larger** than dim text (`5.0/7.0 mm` vs `3.5 mm`), and `item_leader_common_gb4458()` common leaders (`公共指引线`) for stacked fastener groups.
   - **Four-Category Dimensions**: Include real Overall Envelope (`外形总尺寸`), Installation (`安装尺寸`), verified Mating/Positioning (`装配尺寸`, using `fmt_fit("%%c20", "H7", "k6")`), and Performance/Spec (`性能规格尺寸`) dimensions — verify all four categories manually against the design brief.

3. **Configure AutoCAD Layers, Fonts, Lineweights & Paper Strictly by GB/T**
   - Use [gb_cad_engine.py](../scripts/gb_cad_engine.py) (`GBDrawing(app, paper="A4"|"A4V"|"A3"|"A2"|"A1"|"A0")`).
   - **Strict 2∶1 Lineweight Ratio (`ByLayer` only, zero entities on Layer `0`)**:
     - Thick solid (`0.50 mm`): `01_粗实线_轮廓`, `11_图框与标题栏_粗`
     - Thin lines (`0.25 mm`): `02_细实线_一般`, `03_细虚线_不可见` (`HIDDEN2`), `04_细点画线_中心` (`CENTER2`), `05_细双点画线_假想` (`PHANTOM2`), `06_剖面线` (`ANSI31`), `07_尺寸标注`, `08_几何公差与基准`, `09_表面结构`, `10_文字与技术要求`, `12_图框与标题栏_细`, `13_装配序号`
   - **Length-Aware Linetype Scaling**: Never leave `HIDDEN2`/`CENTER2`/`PHANTOM2` at default scale on short features (`3–10 mm`) — `gb_cad_engine.py` auto-computes per-entity `LinetypeScale` so hidden dashes and circle center crosshairs (long dashes intersecting at center!) ALWAYS render visibly.
   - **Single Long-FangSong Font (`GB/T 14691-1993`)**:
     - **Default (`font_profile="gbt_shx"`, recommended for AutoCAD ↔ CAXA CAD 2026 Plus)**: Style `GB_FS` uses `gbenor.shx` + `gbcbig.shx` (`WidthFactor = 0.70`), where `%%c` renders as a **true round single-stroke diameter symbol `⌀`** in BOTH `DIMENSION` and `MTEXT` across AutoCAD and CAXA (use caxa_bridge.py status first. Only sync fonts when authorized and confirm the result in the target viewer). Note: `--caxa-compat` checks `GB_FS` SHX pairing (`gbenor[.shx]` + `gbcbig[.shx]`) and `WidthFactor` (`0.70`/`0.707`); formal PDFs checked by `release_gate`/`visible_edges`/`offset_review` must retain PDF OCG layers (export from AutoCAD `DWG To PDF.pc3`, not layerless PDF printers).
     - **Portable TTF fallback (`font_profile="ttf_fangsong"`)**: `FangSong` (`WidthFactor = 0.707`) with `{\fgdt;n}` for diameter so `MTEXT` never degrades `%%c` into Greek vertical-stem `φ`.
     - A4/A4V compact height series: `2.5 mm` / `3.5 mm`; A3/A2/A1/A0 height series: `3.5 mm` / `5.0 mm` / `7.0 mm`.
   - **Symbols & Characters (`GB/T 4458.4` & `GB/T 16675.2-2012`)**:
     - **Standard Counterbore / Countersink / Depth Symbols**: NEVER write Chinese `"沉孔"` or `"锪平"` on hole callouts! Always use `callout_counterbore()` / `callout_countersink()` (defaults to `symbol_mode="vector"` crisp `0.25 mm` vector `⌴`/`⌵`/`↧` symbols — **check symbols after plotting**).
     - **Sectioned Metric Threads (`GB/T 4459.1-1995`)**: ALWAYS use `dim_thread_section()` (double-arrow linear dimension anchored on opposite major-diameter endpoints OUTSIDE the contour) — NEVER a single-arrow callout pointing into a hatched section!
     - **Analytic Contour Intersections**: Always use `line_circle_y()` / `tangent_to_circle()` for ribs, keyways, and cylinder-wall holes so `01_粗实线_轮廓` has **zero protruding stubs** (`audit_gb_drawing.py` automatically rejects dangling stubs!).
     - Always use ASCII `-` (never Unicode `U+2212`) in stacked tolerances.

4. **Title Block & Frame (`GB/T 14689-2008` & `GB/T 10609.1-2008`)**
   - **A4 Landscape (`297×210`, `a=25, c=5`) & A4V Portrait (`210×297`, `a=25, c=5`)**: `180×32 mm` GB-compliant simplified title block (`80/50/50` zones, `0.50` outer / `0.25` inner, ISO 128-3 first-angle symbol).
   - **A3 (`420×297`, `a=25, c=5`), A2 (`594×420`, `a=25, c=10`), A1 (`841×594`, `a=25, c=10`), A0 (`1189×841`, `a=25, c=10`)**: Full `180×56 mm` standard title block (+ optional `180 mm` wide bottom-up BOM for assemblies).
   - Draw centering marks on all 4 frame midpoints (stop at outer border `c` where the title block covers the bottom midpoint).

5. **High-Level Engineering Primitives in `gb_cad_engine.py`**
   - **Dimensions**: `dim_linear(..., ted=False, text_pos=None)`, `dim_aligned(...)`, `dim_angular(..., ted=False, text_pos=None)`, `dim_diametric(...)`, `dim_radial(...)`, `dim_chamfer(...)`, `dim_half_diam(...)`, `dim_small_circle_diam(...)`, `fmt_asym(...)`, `fmt_fit(...)`, `callout(...)`, `callout_circle(...)`, `callout_counterbore(...)`, `callout_countersink(...)`.
   - **Sections & Hatching**: `hatch_polygon(pts, angle_deg, scale, inner_loops=[...])` (supports both polygon loops and `((cx, cy), r)` circular islands!), `section_cut(...)`, `wavy_break(...)`, `detail_circle(...)`, `draw_view_title(...)`.
   - **Mechanical Features**: `draw_ext_thread_stud(...)`, `draw_int_thread_hole(..., through=False)` (blind 120° drill cone or through), `draw_thread_plan(...)` (3/4 thin arc), `draw_counterbore_section(...)`, `pcd_holes(...)`, `slot(...)`, `draw_keyway_section(...)`, `draw_bearing_simplified(...)`, `draw_hex_bolt_head(...)`.
   - **Annotations**: `datum(...)`, `gdt(...)` (all 13 ISO/GB/T 1182 symbols: `straight`, `flat`, `round`, `cylindricity`, `profile_line`, `profile_surface`, `parallel`, `perp`, `angularity`, `runout`, `total_runout`, `position`, `coaxial`/`concentricity`, `sym`), `roughness(..., face="top"|"bottom"|"left"|"right", remove=True|False|None)`, `unified_roughness_corner(..., remove=True|False|None)`, `draw_tech_notes(...)`, `bom_table_gb10609(..., mode="6col"|"7col")`, `item_leader_gb4458(...)`, `item_leader_common_gb4458(...)`.

6. **Mandatory High-Frequency GB/T Geometry Rules (Review + Training Verified)**
   - **Monolithic vs. Welded Hatching (`GB/T 4457.5` / `GB/T 4458.6`)**: A single monolithic part MUST have identical 45° hatch direction & spacing across all cut regions with **zero** internal thick seam lines. **Longitudinal ribs/webs (`肋板`) cut along their symmetry plane are NOT hatched** (`GB/T 4458.6`). Whenever a section cuts through holes or bosses, ALWAYS draw the **visible rear contours** behind the cut plane.
   - **Strict First-Angle Projection & Single-Source 3D-to-2D Visibility (`GB/T 14692-2008`, Rule G1)**: Top view ALWAYS below Front view (`长对正`); Left view ALWAYS to the RIGHT of Front view (`高平齐`) and **ALWAYS views from `-X → +X`** (never accidentally draw a Right View `+X → -X` on the right side!). NEVER hand-code concentric circles or side-view heights independently from memory — use `project_revolved_left_view()` (with `cbore_hidden=True` for far-side counterbores) and share exact analytic heights (`y_join`, `y_min_top`, `y_maj_top`) across Front & Left views and verify hidden-line choices against the view intent. Never label standard projected views `"主视图"`/`"俯视图"`/`"左视图"`.
   - **Solid Shafts & Local Breakout Sections (`GB/T 4458.6-2002`)**: Never longitudinally section solid shafts, studs, bolts, pins, keys, or standard motors. Keep wavy break lines strictly inside solid material; verify CCW winding order (`make_wavy_pts(a, b)` runs `a → b`).
   - 完整圆按直接直径标注时，采用过圆心的双箭头。需旁注的孔型另查适用表达，避免用固定半径阈值自动换成单引线。
   - **External & Internal Metric Threads (`GB/T 4459.1-1995`)**: **Coarse threads (`M3..M30`) MUST omit pitch** (`M8-6g`, `M10-6H`); **fine threads MUST retain pitch** (`M20×1.5-6g`). Use `draw_ext_thread_stud()` and `draw_int_thread_hole()` / `draw_thread_plan()`.
   - **Surface Texture Orientation (`GB/T 131-2006` Clause 11.2.1)**: ONLY canonical `0°` (`top`) and `+90°` CCW (`left`) direct-on-surface V-hooks are permitted. `face="bottom"` and `face="right"` automatically draw an arrowed leader + horizontal shelf + canonical upright `0°` symbol. Use `remove=False` (inscribed circle) for non-machined cast/forged surfaces (`Ra 12.5`). Upper-right `其余` mark is `1.4×` view height.
   - **Datums & GD&T (`GB/T 1182-2018` / `GB/T 17851-2022`)**: Filled equilateral datum triangle **BASE sits flush** on feature outline or collinear dimension line; GD&T arrows strictly orthogonal (`0°/90°`) and routed **outside** hatched sections and extension lines.

7. **Annotation Layout, Clear-Zone & Alignment Playbook (Rules L1–L10, layout heuristics)**
   - **L1 — Centerline Exclusion Zone**: Keep `≥ 2.5–3.0 mm` clear margin between centerlines and roughness/GD&T boxes.
   - **L2 — Outer Extension-Line Clearance**: Route external GD&T frames `≥ 3.0 mm` OUTSIDE the outermost linear dimension extension line, while keeping `≥ 5 mm` inside the inner frame border `(a, c, W-c, H-c)`.
   - **L3 — Shelf-Attached GD&T Placement**: Never shoot a GD&T leader through callout text; hang below or extend the shelf past the text.
   - **L4 — Arrowhead Keep-Out Radius**: Keep `≥ 4.0 mm` between section-cut arrows, datum triangles, GD&T arrows, and roughness leaders.
   - **L5 — Single-Source Geometric Reference Variables**: Bind extension lines and anchors to exact Python geometry variables (`y_int`, not hardcoded numbers).
   - **L6 — Zero Line-Through-Number & Datum-Letter Clearance (`GB/T 4458.4` 4.4.4)**: Explicitly set `text_pos` whenever AutoCAD pushes narrow-span text onto a line.
   - **L7 — Datum-Box Clearance & Stacked-Tolerance Breathing Room**: Keep `dim_half_diam` `≥ 2.0 mm` clear of datum boxes (`[B]`).
   - **L8 — Detail-View Break-Line Exclusion**: Pull detail-view dimensions outside wavy break lines.
   - **L9 — Roughness Top-Bar & Extension-Line Clearance**: Keep `≥ 1.0 mm` white gap from adjacent walls/extension lines; for internal keyway bottoms, pull a thin extension line OUTSIDE the hatched cross-section before placing `Ra`.
   - **L10 — Title-Block & BOM Exclusion Zone**: Reserve `(W - c - 180, c)` to `(W - c, bom_top_y + 10)` strictly for Title Block + BOM; never let view outlines, dimensions, or callouts invade this zone!

8. **Rule G2 · 多视图交叉复核**。遇肋、凸台、盲孔，记录观察方向、剖切深度和前后遮挡。先查源投影，或以 verify_3d_projection.py 生成体素采样，再用解析截面核对薄壁、交线、孔口和关键尺寸。训练样件曾把立柱画至任意高度，必须从母体和圆柱求相贯位置，依据视向判断交线。黑、蓝提示线不必逐条描摹。把实际打印图与初始设计依据并排检查，查看 render_inspection.py --proj-guides 辅助线。
    - **Legacy note**: sheets authored with the old `FangSong` + `ISO-25` setup are correctly flagged by the current audit (TTF `%%c`, DIMSTYLE font mismatch); do not edit delivered sheets just to silence this — re-author only on user request.

9. **Mandatory Triple-Layer Self-Audit (Run After EVERY Drawing Generation)**
   - **Layer 1 (DXF + Topology + PDF Vector + CAXA-Compat Audit)**:
     ```powershell
     # $s 指向本 Skill 根目录（见 SKILL.md）
     python -B "$s/scripts/audit_gb_drawing.py" <dxf_or_dir> [--paper auto|A4|A4V|A3|A2|A1|A0] [--mode auto|part|assembly] [--caxa-compat] --no-write --strict
     ```
     批量验收使用 --strict，核对输入数量与出图清单。--caxa-compat 核验主字体和大字体配对，不代表已在 CAXA 实机打开。
     简化绘制筛孔、散热孔等阵列时，先从同版本的完整孔表或圆柱面清单取样，再反算 DXF 示例的板上坐标，核对每个孔心和孔径。记录视向、原点、比例、取整精度、去重孔数与外缘净距。避让区会使局部孔位缺失，不能只验证节距与角度。图面引用孔表时，应随图附表并检查读回。
     总装序号须在最终打印图中放大检查实心点填充、箭头落点与遮挡关系。孔位、紧固件在多个视图中重叠时，选择有可见轮廓的视图。序号调整须同步明细栏并提供新旧对应。
     对有遮挡的实心轴端，按近远关系拆分后方棱线。与轴端圆的交点为 y = cy ± √(R² − (x − cx)²)，圆内段改虚线或按表达需要省略。可加 --opaque-disks masks.json，格式为 {"图纸文件名不含扩展名":[[圆心X,圆心Y,纸面半径]]}，单位 mm。只用于已确认前方整个圆面遮挡后方直棱的情况。检查粗实线 LINE 和直边 LWPOLYLINE，排除带凸度的弧段场景。通孔、端面带槽或内部可见台阶不能套用。
     投影检查结果为空时应逐项另查。INSERT 要核对块变换与原投影边界，变比例局部放大图需还原比例。体素图仅用于抽样比较，薄壁和相切处以解析交点和原几何为准。保留首轮疑点及复检结果，不能只依赖计数。
   - **Layer 2 (Visual Render Inspection & Optional CAXA Open)**:
     ```powershell
     python -B "$s/scripts/render_inspection.py" <drawing.pdf> --out-dir <scratch> [--dpi 300] [--crop name:x0,y0,x1,y1]
     python -B "$s/scripts/caxa_bridge.py" open <drawing.dwg>
     ```
     核对整页以及关键放大区，记录尚未确认的遮挡、文字交叠、断线和标题栏侵入。指定 --out-dir 到试排目录，避免写入定稿。

## 轴向剖切和标注

绘制沉孔、复核轴向剖面或排布多条水平与垂直线性尺寸时，按[源几何、断面材料和禁入框](sections_and_layout.md)先做计算，再调用引擎，最后读回原生尺寸和打印图。

按独立端点绘制圆心十字时，检查打印后两向交点处的实际长划。按圆心与半径作图优先选用 circle_centerlines。新建孔板训练可复用[原生出图流程](paired_exercise.md)。

新绘完整圆直接标直径时，优先用原生 dim_diametric。输出后按[直径与剖面复查](view_decisions.md)查实际贯穿线、两端箭头和数值。移动尺寸文字后再查。
