---
name: gb-mechanical-drawing
description: >-
  用 AutoCAD COM 绘制 GB/T 机械零件图与装配图，提取并校验 STEP 三视图、剖视及可见边，执行 DWG/DXF/PDF 国标审图、第三方 CAD 图层自动识别、红框视觉复核与批量交付预检。
---

# 机械制图与复核 v8.3.5

按任务路由按需读文档，禁止预读无关说明。问及某线意义时，先定图号、页码、视图与跨视图对应再解释；未经要求保留原图。

## 任务路由与禁读表

| 任务 | 必读（仅读本行） | 明确不读 |
|---|---|---|
| 单零件出图（含通用 STEP） | [authoring.md](references/authoring.md) + [gb_standards_and_pitfalls.md](references/gb_standards_and_pitfalls.md) | `README.md`、`pitfalls_archive.md`、题库、装配、窄模板 |
| 第三方单图 / 批量审图 | [综合审图与模板](references/review_sheet.md) 或 [sheet_review.md](references/sheet_review.md)（有清单加 [release_preflight.md](references/release_preflight.md)） | `README.md`、`pitfalls_archive.md`、出图原语、题库 |
| 装配图 / 明细 / 引线孔阵 | 对应入口 + [assembly_drawing_gbt.md](references/assembly_drawing_gbt.md)（引线加 [projection_probes.md](references/projection_probes.md)） | `pitfalls_archive.md`、题库 |
| 螺纹 / 键槽 / 大装配 / 窄模板 | 按特征单读 [production_workflow.md](references/production_workflow.md)、[feature_workflow.md](references/feature_workflow.md)、[step_workflow.md](references/step_workflow.md) 或 [feature_checks.md](references/feature_checks.md) | 未命中模板文档 |
| 复杂剖 / 选视图 / 排布 | 单读 [folded_sections.md](references/folded_sections.md)、[advanced_sections.md](references/advanced_sections.md)、[view_decisions.md](references/view_decisions.md)、[sections_and_layout.md](references/sections_and_layout.md)、[oblique_and_visibility.md](references/oblique_and_visibility.md) 或 [native_sheet.md](references/native_sheet.md) | 未命中专项文档 |
| 训练与盲测 | 仅明确要求时读 [drawing_training.md](references/drawing_training.md) / [paired_exercise.md](references/paired_exercise.md) | 日常出图/审图禁读 |

## 核心工作流与审图口径

- **通用 STEP vs 窄模板**：任意单实体走 `step_atlas.py` → `brep_summary.py` → `hlr_dump.py`（第一角右手系 `line`/`circle`/`arc` 与精确内孔剖切环）→ `gb_cad_engine.py` → `visible_edges.py`；窄模板不匹配时转通用路径。`bore_probe.py` 的 review 项须人工核对孔底。
- **语义 Profile 与归一化**：8 大审图脚本（`audit_gb_drawing`、`sheet_scan`、`visible_edges`、`direct_diameter`、`hole_projection`、`leader_check`、`pattern_projection`、`release_gate`）支持 `--profile <gb_skill|solidworks|caxa|autocad_iso|auto>` 与 `--map <profile.json>`（[drawing_profile.py](scripts/drawing_profile.py)，默认 `gb_skill`）。`auto` 无关图层名推断，低置信度降级 `PARTIAL_AUTO_PROFILE` 并报 `unaudited_roles`。[sheet_normalize.py](scripts/sheet_normalize.py) 自动归一化 Paper Space(`67=1`)+`VIEWPORT`、嵌套 `INSERT` 与放大图框至 1∶1 mm。多布局用 `--layout-name` 选页，遇 `UNVERIFIED` 先处理覆盖缺口。
- **PDF 与剖视**：自绘交付 PDF 推荐 AutoCAD `DWG To PDF.pc3` 留 OCG 层；第三方扁平 PDF 自动切入 `pdf_mode: "stroke_style_fallback"` 并上报。混合图层按路径判别并标记 `mixed_ocg`。全剖必查后方可见轮廓，移出断面只查截交轮廓。
- **先定依据再绘制**：确定版本、mm（左下原点）、图幅、第一角、剖面与 100% 打印；图模冲突列两边数值不伪覆盖；同源驱动多视图，复杂特征用 [verify_3d_projection.py](scripts/verify_3d_projection.py) 预判并解析核薄壁/相切；仅空闲目录跑 [gb_cad_engine.py](scripts/gb_cad_engine.py)（保存会覆盖），离线检查不启 CAD，勿导未审阅构建脚本。

- **矩形通孔板**：双视图定位、孔径和板厚需显式请求 [plate_complete](references/plate_intent.md)，默认不检查。

- **孔与盘件**：[特征编号、法兰孔阵及盘件标注](references/feature_catalog.md)用 `--catalog` 与 `round_dimensions` 显式启用。[联合排版](references/round_layout.md)。

## 环境初始化与高频入口速查表

`$s` / `SKILL_DIR` 须指向**本 Skill 根目录**（非图纸目录）。需 Python 3.11+、PyMuPDF、Shapely 2、Pillow、NumPy、SciPy；STEP 另需 `cadquery-ocp`；COM 另需 Windows、`pywin32` 与空闲 AutoCAD。

```powershell
$s = if ($env:GB_SKILL_DIR) { $env:GB_SKILL_DIR } else { '<path-to-this-skill>' }
$py = if ($env:GB_PYTHON) { $env:GB_PYTHON } else { 'python' }
if ($env:GB_OCP_DIR) { $env:PYTHONPATH = $env:GB_OCP_DIR }
```

```bash
SKILL_DIR="${GB_SKILL_DIR:-<path-to-this-skill>}"
PY="${GB_PYTHON:-python3}"
[ -n "${GB_OCP_DIR:-}" ] && export PYTHONPATH="$GB_OCP_DIR"
```

用 `& $py -B "$s/scripts/..."` 或 `"$PY" -B "$SKILL_DIR/scripts/..."` 运行：

| 任务 | 入口脚本与常用参数 | 依赖 |
|---|---|---|
| 综合审图 | `review_sheet.py <dxf> [--step <step> --checks <json>] [--out <new.json>] [--html <new.html>]` | 基础/可选 OCP |
| 单图审图 | `audit_gb_drawing.py <dxf> --strict --caxa-compat --no-write [--profile <p\|auto> \| --map <m.json>]` | 基础 |
| 批量门禁 | `release_gate.py <dir> <manifest.json> --summary --caxa-compat [--sheet <no>] [--profile <p\|auto> \| --map <m.json>]` | 基础 |
| 碰撞扫描 | `sheet_scan.py <dxf_or_dir> --summary [--html <new.html>] [--profile <p\|auto> \| --map <m.json>]` | 基础 |
| 归一化预检 | `sheet_normalize.py <dxf> [--expand-all-inserts]` | 基础 |
| 红框渲染 | `render_inspection.py <pdf> --out-dir <dir> --proj-guides --findings <scan.json>`（兼容 BOM） | 基础 |
| 关键尺寸 | `critical_dimensions.py <root> <spec.json>` | 基础 |
| 直接标径 | `direct_diameter.py <dxf> '[[cx,cy,d(,count)]]' --scale <k> [--profile <p> \| --map <m.json>]` | 基础 |
| 专项探针 | `hole_projection.py` / `leader_check.py` / `pattern_projection.py`（支持 `--profile`/`--map`） | 基础 |
| 通用 STEP | `brep_summary.py <part.step>` / `hlr_dump.py <part.step> --view <dir> [--cut-at <mm>]` | OCP |
| 速览/分类 | `step_atlas.py <step_dir> <out.pdf>` / `feature_inventory.py <part.step>` | OCP |
| 可见边比对 | `visible_edges.py <step> <dxf> --view <dir> --offset <x> <y> --scale <k> [--cut-at <mm>] [--profile <p> \| --map <m.json>]` | OCP |
| 复杂剖/螺旋 | `section_sheet.py <step> --check` / `offset_review.py <step> --dxf <dxf>` / `stage_review.py <job.json>` | OCP |
| 总装遮挡 | `assembly_visibility.py <root> --manifest <json> --projection-manifest <json> --pose <json> --targets <json> --mesh-dir <dir> --sheet <no> --summary` | 基础/OCP |
| CAXA 互通 | `caxa_bridge.py status` / `caxa_bridge.py open <dwg>` | Windows |
| 离线回归 | `run_regressions.py --no-ocp`（OCP 用 `--all`，单项 `--only <group>`） | 基础/OCP |

## 交付取证三条铁律

1. 单张通过仅 `PARTIAL_2D_ONLY`，整批 `PASS_2D_PREFLIGHT` 仅覆盖已实现二维规则；另跑 `sheet_scan.py`，优先查 `findings`、未测投影、未验指纹、`unaudited_roles` 与空覆盖项，严禁重算覆盖审批指纹。
2. 新出或改图必用 [render_inspection.py](scripts/render_inspection.py) 查整页与放大区，脚本成功或缩略图不替代目检。
3. 交付前独立重开原生图核引用与可编辑性，并查关键尺寸与总装落点；CAXA 预检、实机打开、实尺打印与制造验收分别报告，单列残余项、证据路径与未覆盖范围。
