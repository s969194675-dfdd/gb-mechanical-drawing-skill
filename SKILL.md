---
name: gb-mechanical-drawing
description: >-
  用 AutoCAD COM 绘制或复核 GB/T 机械零件图、装配图，检查 DWG/DXF/PDF 的尺寸、
  剖视后缘、内螺纹基本小径、孔位、投影、明细栏、图幅及打印。支持三维可见边与二维轮廓完整性核对、螺纹、键槽、大装配简化、STEP 装配树、明细和遮挡复核、回转件、混合孔系、实体三视图、复杂断面、尺寸完整性和重复标注核对、选视图、旋转剖、组合剖、多平面阶梯剖、任意边界局部剖、真实螺旋内螺纹、直径双箭头复核、受控修图、合成训练、单张复查和批量交付预检。
---

# 机械制图与复核 v8.0.0

先辨别任务，只读对应资料。问及某条线意义时，先定位图号、页码、视图和同一特征在其他视图中的表达，说明依据及可选画法。未经要求保留图纸。

## ① 出图与改图

用 [绘图流程和原语](references/authoring.md)（含最小 `GBDrawing` 可运行示例）确认模板与接口，再按 [图层、符号与易错点](references/gb_standards_and_pitfalls.md) 复核。装配另查 [明细栏与序号](references/assembly_drawing_gbt.md)。自动找点、联合避让或回读原生剖切用 [图面排布](references/native_sheet.md)。

## ② STEP、三维几何与选视图（区分通用路径 vs 窄模板）

- **任意单实体通用零件（支架、箱体、异形板等）**：先用 `step_atlas.py` 速览，再用 **`brep_summary.py`** 提取全部平面/站位/外圆弧/通孔与局部圆柱壁（明确 `radius_mm`/`diameter_mm`/`sweep_deg`），用 **`hlr_dump.py`** 按第一角右手系导出原生 `line`/`circle`/`arc` 与单平面布尔剖切填充环，直接进入 `gb_cad_engine.py` 出图，最后用 `visible_edges.py` 校验可见边。
- **窄族模板自动出图**（仅覆盖对应拓扑；不匹配时 CLI 返回结构化 JSON 引导转通用路径）：
  - 通孔板/直槽导轨见 [实体投影与尺寸链](references/step_workflow.md)；回转件/混合孔/小装配见 [特征提取](references/feature_workflow.md)；螺纹/键槽/大装配见 [结构表达与概览](references/production_workflow.md)。
  - 选视图、阶梯剖、直接标径用 [视图决策](references/view_decisions.md)；轴向孔和线性排布用 [截面与排布](references/sections_and_layout.md)；相贯/斜孔用 [解析求交](references/oblique_and_visibility.md)；旋转剖/组合剖/任意边界局部剖见 [复杂剖视](references/folded_sections.md)；多平面剖视与真实螺旋见 [多平面剖视与螺旋实测](references/advanced_sections.md)。

## ③ 成图审计与交付门禁（支持自定义与自动推断 Profile）

- 核心审图链（`audit_gb_drawing`、`sheet_scan`、`visible_edges`、`direct_diameter`、`hole_projection`、`leader_check`、`pattern_projection`、`release_gate`）统一接入 **`--profile <gb_skill|solidworks|caxa|autocad_iso|auto>`** 与 **`--map <profile.json>`**（[drawing_profile.py](scripts/drawing_profile.py)），默认 `gb_skill` 保持向后兼容。`--profile auto` 不依赖图层名自动推断（兼容 ByLayer/ByEntity），低置信度自动降级 `PARTIAL_AUTO_PROFILE`；无 OCG 扁平 PDF 自动切入显式 `pdf_mode: "stroke_style_fallback"`；Paper Space+`VIEWPORT`、嵌套 `INSERT` 与放大图框由 [sheet_normalize.py](scripts/sheet_normalize.py) 自动归一化至 1:1 纸面 mm。未命中实体的角色显式上报 `unaudited_roles`，绝不静默通过。
- 全剖须查剖切后方可见轮廓，移出断面只查截交轮廓。怀疑漏线/多线先查 [三维可见边与二维轮廓](references/production_workflow.md)；单条虚线/孔壁用 [特征复核](references/feature_checks.md)；整图冲突与自定义 Profile 映射见 [识别和冲突复核](references/sheet_review.md)；孔阵列与装配引线见 [投影探针](references/projection_probes.md)；整批清单核对见 [发布检查](references/release_preflight.md)。

## ④ 独立训练与盲测

训练用 [题库流程](references/drawing_training.md)，历史孔板题用 [跨视图排布与评分](references/paired_exercise.md)，跨模型规划见 [独立盲测](references/production_workflow.md)。题面、独立依据、首稿和纠错分开保存。日常交付无需训练。

## 先固定依据，再绘制

- 确定版本、单位、图幅、第一角投影方向、剖切面及视图比例。纸面坐标以左下为原点，单位 mm。模型值、图上标注值、打印实测值分开记录。图纸按 100% 原幅打印，不改变图示比例。
- 以获确认的源模型、设计数据或任务书决定几何。遇图模冲突，列两边数值、允差来源与受影响部位，保留已审定原件。不要擅改配合、工艺、选件或用文字覆盖掩盖几何错误。本仓库的模板、布图留白及脚本阈值仅在其适用范围内采用，引用国标条款前核对适用版次。
- 让同一特征驱动各视图。在绘制前从**独立来源或独立算法**写下预期量，例如孔心、孔径、投影跨度、避让区、剖面剩余壁厚。勿由待验图反推唯一判据。肋、凸台、盲孔等复杂多视图先用源投影或 [体素抽样](scripts/verify_3d_projection.py) 预判，再用解析截面或原生几何核对关键处。细槽、薄壁、相切边尤其不能只凭采样判定。
- 按授权在未占用的工作目录出图。[绘图引擎](scripts/gb_cad_engine.py) 保存时会替换目标文件。仅 CAD 操作需要本机应用会话，脚本检查无需启动 CAD。勿导入未经审阅的项目构建脚本。

## 按任务取证

在待审图纸目录或仓库目录中运行均可，但须将 **`$s`（PowerShell）或 `SKILL_DIR`（bash）指向本 Skill 根目录**（包含本 `SKILL.md` 的目录，例如 `~/.codex/skills/gb-mechanical-drawing`、`~/.claude/skills/gb-mechanical-drawing`、`~/.gemini/antigravity/skills/gb-mechanical-drawing` 或 `.agents/skills/gb-mechanical-drawing`），**不要**设为待审图纸目录。需要 Python 3.11+；DXF 与 PDF 审查用 PyMuPDF，几何和采样依赖 Shapely 2、Pillow、NumPy；`sheet_scan.py` 的 B 样条和 `solid_probe.py` 需要 SciPy（`scipy`）；STEP 用 OCP（`cadquery-ocp`，本机验证为 Python 3.12 和 `cadquery-ocp-novtk 7.9.3.1.1`）；AutoCAD COM 另需 Windows、pywin32 和空闲的 AutoCAD。

```powershell
# $s 指向本 Skill 根目录（而非待审图纸目录）；隔离安装 OCP 时设置 GB_OCP_DIR
$s = if ($env:GB_SKILL_DIR) { $env:GB_SKILL_DIR } else { '<path-to-this-skill>' }
$py = if ($env:GB_PYTHON) { $env:GB_PYTHON } else { 'python' }
if ($env:GB_OCP_DIR) { $env:PYTHONPATH = $env:GB_OCP_DIR }

# 离线自检回归（--no-ocp 跳过 step、step-feature、production、advanced、folded 五组）
& $py -B "$s/scripts/run_regressions.py" --all
# --only session 模拟 CAD 故障，--only blocks 测试 DXF 节识别，均可离线执行
# --only part-features 复核通孔与特征，--only step-feature 复核 STEP 几何

# 单张 DXF 与同名分层 PDF 严格审图（只读，不写目录）
& $py -B "$s/scripts/audit_gb_drawing.py" $dxf --strict --caxa-compat --no-write
# 有清单时只查改动图号（使用完整 drawing_no），仍按清单核对该张三种文件
& $py -B "$s/scripts/release_gate.py" $dir $manifest --sheet $drawingNo --summary --caxa-compat
# 交付前去掉 --sheet，对整个批次重查
& $py -B "$s/scripts/release_gate.py" $dir $manifest --summary --caxa-compat
```

```bash
# macOS / Linux / Git Bash（SKILL_DIR 指向本 Skill 根目录，离线审图与 STEP 校验均跨平台支持）
SKILL_DIR="${GB_SKILL_DIR:-<path-to-this-skill>}"
PY="${GB_PYTHON:-python3}"
[ -n "${GB_OCP_DIR:-}" ] && export PYTHONPATH="$GB_OCP_DIR"

"$PY" -B "$SKILL_DIR/scripts/run_regressions.py" --no-ocp
"$PY" -B "$SKILL_DIR/scripts/audit_gb_drawing.py" "$DXF" --strict --caxa-compat --no-write
"$PY" -B "$SKILL_DIR/scripts/release_gate.py" "$DIR" "$MANIFEST" --summary --caxa-compat
"$PY" -B "$SKILL_DIR/scripts/sheet_scan.py" "$DIR" --summary
```

1. 单张成功仅为 PARTIAL_2D_ONLY。整批 PASS_2D_PREFLIGHT 也只覆盖已实现的二维规则。另跑 `sheet_scan.py` 检查图面冲突。先看 findings、未测投影、未验证指纹和各专项的覆盖数（空对象表示未查该类），定位异常再查完整 JSON。严禁为通过检查重算并覆盖审批指纹。
2. 新出或改动的图均用 [渲染工具](scripts/render_inspection.py) 查看整页和关键放大区。逐项复核标注、表格、线型和引线落点。缩略图、元数据或程序返回成功都不能代替实际目检。
3. 交付时独立重开原生图，核查引用、文件身份与可编辑性。另查关键图模尺寸、总装序号落点和参数来源。总装可见性复核可按场景 JSON 运行 `assembly_visibility.py <scene.json> --summary`，单列争议项。CAXA 字体预检、实机打开、实尺打印和制造验收分别说明。残余问题、证据路径和未覆盖范围一并报告。

## 高频入口速查表

以下命令均以 `$s` 指向本 Skill 根目录（bash 下用 `$SKILL_DIR`）：

| 常见任务 | 入口脚本与常用参数 | 依赖 |
|---|---|---|
| 单张 DXF/PDF 严格审图 | `$s/scripts/audit_gb_drawing.py <dxf> --strict --caxa-compat --no-write [--profile <p\|auto> \| --map <m.json>]` | 基础 |
| 批量发布门禁复核 | `$s/scripts/release_gate.py <dir> <manifest.json> --summary --caxa-compat [--sheet <no>] [--profile <p\|auto> \| --map <m.json>]` | 基础 |
| 全图文字压线与碰撞扫描 | `$s/scripts/sheet_scan.py <dxf_or_dir> --summary [--html <new.html>] [--profile <p\|auto> \| --map <m.json>]`（支持多段图号） | 基础 |
| 第三方 DXF 结构归一化预检 | `$s/scripts/sheet_normalize.py <dxf> [--expand-all-inserts]`（Paper Space+`VIEWPORT` / 嵌套 `INSERT` / 放大图框） | 基础 |
| 整页与局部放大渲染（红框定位） | `$s/scripts/render_inspection.py <pdf> --out-dir <dir> --proj-guides --findings <scan.json>`（兼容 UTF-8 BOM） | 基础 |
| 关键尺寸图模交叉校验 | `$s/scripts/critical_dimensions.py <root> <spec.json>` | 基础 |
| 完整圆直接标径双箭头与压线核对 | `$s/scripts/direct_diameter.py <dxf> '[[cx,cy,d(,count)]]' --scale <k> [--profile <p> \| --map <m.json>]` | 基础 |
| 通用单实体 STEP 特征与 HLR/剖切提取 | `$s/scripts/brep_summary.py <part.step>` / `$s/scripts/hlr_dump.py <part.step> --view <dir> [--cut-at <mm>]` | OCP |
| STEP 三视图速览 / 窄模板分流 | `$s/scripts/step_atlas.py <step_dir> <out.pdf>` / `$s/scripts/feature_inventory.py <part.step>` | OCP |
| 三维可见边与二维轮廓比对 | `$s/scripts/visible_edges.py <step> <dxf> --view <dir> --offset <x> <y> --scale <k> [--cut-at <mm>] [--profile <p> \| --map <m.json>]` | OCP |
| 旋转剖 / 组合剖 / 自定义局部剖 | `$s/scripts/section_sheet.py <step> --check` 或 `--dxf <dxf> --native <receipt>` | OCP |
| 阶梯剖 / 局部剖 / 螺旋内螺纹复核 | `$s/scripts/offset_review.py <step> --dxf <dxf>` / `$s/scripts/stage_review.py <job.json>` | OCP |
| CAXA 字体状态检查与打开 | `$s/scripts/caxa_bridge.py status` / `$s/scripts/caxa_bridge.py open <dwg>` | Windows |
| 全离线回归测试 | `$s/scripts/run_regressions.py --no-ocp`（启用 OCP 用 `--all`） | 基础 / OCP |

