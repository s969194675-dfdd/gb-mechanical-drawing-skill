---
name: gb-mechanical-drawing
description: >-
  用 AutoCAD COM 绘制或复核 GB/T 机械零件图、装配图，检查 DWG/DXF/PDF 的尺寸、
  剖视后缘、内螺纹基本小径、孔位、投影、明细栏、图幅及打印。支持三维可见边与二维轮廓完整性核对、螺纹、键槽、大装配简化、STEP 装配树、明细和遮挡复核、回转件、混合孔系、实体三视图、复杂断面、尺寸完整性和重复标注核对、选视图、旋转剖、组合剖、多平面阶梯剖、任意边界局部剖、真实螺旋内螺纹、直径双箭头复核、受控修图、合成训练、单张复查和批量交付预检。
---

# 机械制图与复核 v7.9.0

先辨别任务，只读对应资料。用户问某条线的意义时，先定位图号、页码、视图和同一特征在其他视图中的表达，说明依据及可选画法。未经要求保留图纸。

## ① 出图与改图

用 [绘图流程和原语](references/authoring.md) 确认模板和任务，再按 [图层、符号与易错点](references/gb_standards_and_pitfalls.md) 复核。装配另查 [明细栏与序号](references/assembly_drawing_gbt.md)。自动找点、联合避让或回读原生剖切用 [图面排布](references/native_sheet.md)。

## ② STEP、三维几何与选视图

- 先用 [实体投影与尺寸链](references/step_workflow.md) 分流。轴、混合孔、小装配进入 [特征提取](references/feature_workflow.md)。螺纹、键槽、大装配进入 [结构表达与概览](references/production_workflow.md)。
- 选视图、阶梯剖、完整圆过心双箭头及新图修复用 [视图决策](references/view_decisions.md)。轴向孔和剖面后缘用 [截面与排布](references/sections_and_layout.md)，相贯、斜孔和遮挡用 [解析求交](references/oblique_and_visibility.md)。
- 圆盘旋转剖、组合剖和自定义边界局部剖见[复杂剖视](references/folded_sections.md)。用 STEP 和同名 JSON 固定剖切角、偏移段或局部窗口，先验证几何，再实绘和回读。
- 多个平行剖切面、双波浪线局部剖或真实螺旋牙型用 [多平面剖视与螺旋实测](references/advanced_sections.md)。先核对剖切顺序和材料区域，真螺纹先测牙侧、螺距和旋向，再核对约定画法。孔板、标准轴套和真实螺纹须同时检查图面冲突、严格审计和几何结果。

## ③ 成图审计与交付门禁

全剖视图须检查剖切面后方仍可见的孔口和台阶边，移出断面只查截交轮廓。内螺纹分开核对设计单、小径粗线、大径细线、剖面线终点和尺寸落点。怀疑漏线、多线或圆角过渡有误时，先查 [三维可见边与二维轮廓](references/production_workflow.md) 的投影覆盖、断面和打印墨迹。查单条虚线或孔壁用 [特征复核](references/feature_checks.md)。整图用 [识别和冲突复核](references/sheet_review.md)。孔阵列和装配引线用 [投影探针](references/projection_probes.md)。有清单时执行 [发布检查](references/release_preflight.md) 核对声明的图号、指纹与源证据。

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
| 单张 DXF/PDF 严格审图 | `$s/scripts/audit_gb_drawing.py <dxf> --strict --caxa-compat --no-write` | 基础 |
| 批量发布门禁复核 | `$s/scripts/release_gate.py <dir> <manifest.json> --summary --caxa-compat`（单图加 `--sheet <drawing_no>`） | 基础 |
| 全图文字压线与碰撞扫描 | `$s/scripts/sheet_scan.py <dxf_or_dir> --summary`（审图页加 `--html <new.html>`） | 基础 |
| 整页与局部放大渲染（目检 / 红框定位） | `$s/scripts/render_inspection.py <pdf> --out-dir <dir> --proj-guides --findings <scan.json>` | 基础 |
| 关键尺寸图模交叉校验 | `$s/scripts/critical_dimensions.py <root> <spec.json>` | 基础 |
| 完整圆直接标径双箭头核对 | `$s/scripts/direct_diameter.py <dxf> '[[cx,cy,d]]' --scale <k>` | 基础 |
| STEP 三视图速览 / 特征分流 | `$s/scripts/step_atlas.py <step_dir> <out.pdf>` / `$s/scripts/feature_inventory.py <part.step>` | OCP |
| 三维可见边与二维轮廓比对 | `$s/scripts/visible_edges.py <step> <dxf> --view <dir> --offset <x> <y> --scale <k>` | OCP |
| 旋转剖 / 组合剖 / 自定义局部剖 | `$s/scripts/section_sheet.py <step> --check` 或 `--dxf <dxf> --native <receipt>` | OCP |
| 阶梯剖 / 局部剖 / 螺旋内螺纹复核 | `$s/scripts/offset_review.py <step> --dxf <dxf>` / `$s/scripts/stage_review.py <job.json>` | OCP |
| CAXA 字体状态检查与打开 | `$s/scripts/caxa_bridge.py status` / `$s/scripts/caxa_bridge.py open <dwg>` | Windows |
| 全离线回归测试 | `$s/scripts/run_regressions.py --no-ocp`（启用 OCP 用 `--all`） | 基础 / OCP |

