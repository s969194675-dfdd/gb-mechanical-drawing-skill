# gb-mechanical-drawing-skill

用 `drawing_job.py draw` 从 STEP 自动识别 A3 平盘、法兰和矩形通孔板，一次完成出图和复审，见 [Drawing Job](references/drawing_job.md)。

中文 | [English](README_EN.md) | [更新日志](CHANGELOG.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/Version-v8.4.0-informational.svg)](pyproject.toml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Platforms](https://img.shields.io/badge/Platforms-macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-lightgrey.svg)](pyproject.toml)
[![Offline Regressions](https://img.shields.io/badge/Regressions-34%2F34%20groups%20(1273%20tests)-brightgreen.svg)](scripts/run_regressions.py)
[![CI](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml)

**`gb-mechanical-drawing-skill`** 是面向 **GB/T 机械制图** 的开源 **Agent Skill + 确定性 Python 校验工具集**，覆盖「AutoCAD COM 出图 + STEP 三维校验 + 第三方 CAD 中立审图」全链路。核心审图与 34 组回归完全离线，支持 Codex CLI、Claude Code 与 Antigravity。

| 使用场景 | 环境与依赖 | 核心能力 |
|---|---|---|
| **零 CAD 跨平台审图** | macOS / Linux / Windows<br>`requirements.txt` | 审核 AutoCAD / SolidWorks / CAXA 导出的 DXF/PDF：`--profile auto` 图层自动识别、扁平 PDF 回退（`stroke_style_fallback`）、Paper Space/嵌套块/放大图框归一化、国标检查与红框定位 |
| **STEP 三维提取校验** | 跨平台<br>+ `cadquery-ocp-novtk` | 任意单实体 B-Rep 汇总（`brep_summary.py`）、第一角 HLR 与精确内孔剖切环（`hlr_dump.py`），及三维可见边、剖视后缘与螺旋内螺纹比对 |
| **原生出图与 CAXA 互通** | Windows<br>AutoCAD + `pywin32` | 按 2∶1 线宽、`gbt_shx` 长仿宋与 `GB_DIM` 自动输出 DWG/DXF/分层 PDF 零件与装配图，自动保护恢复 `PDFSHX`，支持 CAXA 字体检测与打开 |

> **适用边界**：适合常规 L1/L2 单零件出图、课设/毕设制图与发图前自动门禁复核；不含通用 OCR，不替代复杂 L3 总装/焊接/铸锻工艺设计及人工签审。

---

## 效果预览

以下样图均由无版权合成几何生成，不含任何私有项目或外部图纸。

### 1. A3 全功能国标零件样图（STEP → HLR 全剖 → AutoCAD → 零缺陷校验）

由合成轴承座 STEP 经 `hlr_dump.py` + `gb_cad_engine.py` 绘制，通过 `audit_gb_drawing.py --strict --caxa-compat`（`issues=0`）、`sheet_scan.py`（`CLEAR_SCOPED`）与三视图 `visible_edges.py` 校验，含全剖 `ANSI31`、后方可见边、`gbt_shx` `⌀` 双箭头标径、基准+正交形位公差、正置 `Ra` 与 `180×56` 中文标题栏。

![A3 全功能国标零件样图示例](assets/demo_part_a3.png)

### 2. 三视图投影对齐辅助线（`--proj-guides`）

红线核「高平齐」、蓝线核「长对正」，配合 `audit_gb_drawing.py`「宽相等」校验目检视图错位。

![三视图投影对齐辅助线示例](assets/demo_proj_guides.png)

### 3. 全图 6 类冲突红框总览与单点放大复核

`sheet_scan.py` + `render_inspection.py --findings` 定位 `CROSS`/`FRAME`/`OVERLAP`/`TEXT_LINE`/`TEXT_TEXT`/`ZONE` 并导出局部放大图（下图为 `#4 TEXT_LINE` 线压 `28.5`）。

![全图冲突红框编号总览示例](assets/demo_findings_overview.png)

![TEXT_LINE 冲突局部放大复核示例](assets/demo_finding_zoom.png)

---

## 30 秒快速开始

### 第一步：安装依赖与接入 Agent

需 **Python 3.11+**（OCP 已在 Python 3.12 验证）：

```bash
pip install -r requirements.txt                 # 基础依赖（跨平台二维审图 + 27 组离线回归）
pip install "cadquery-ocp-novtk>=7.9,<8.0"      # 可选：STEP 三维校验（34 组全量回归）
pip install "pywin32>=306"                      # 可选：Windows AutoCAD COM / CAXA

# 一键安装（支持 codex / claude-user / antigravity-user，或 *-project --project <dir>）
python -B scripts/install_skill.py --target codex --dry-run
python -B scripts/install_skill.py --target codex
```

也可直接复制到 `~/.codex/skills/gb-mechanical-drawing`、`~/.claude/skills/gb-mechanical-drawing` 或 `~/.gemini/antigravity/skills/gb-mechanical-drawing`；精简版用 `--minimal --force`，卸载用 `--uninstall`。

### 第二步：装好 Skill 后，直接这样对 Agent 说

Agent 会按 [SKILL.md](SKILL.md) 任务路由自动串联脚本：

1. **第三方 DXF/PDF 国标审图**
   > “按 GB/T 规范审核 `drawings/part.dxf` 和同名 PDF，自动识别第三方图层并标出压字、越框和碰撞问题，输出红框放大图。”
   - 自动链路：`sheet_normalize.py` → `audit_gb_drawing.py --profile auto --no-write` → `sheet_scan.py --profile auto` → `render_inspection.py --findings`。
2. **从 STEP 自动出 A3 零件图**
   > “读取 `models/part.step`，用第一角投影加全剖出 A3 1:1 零件图（含基准、形位公差、粗糙度与中文标题栏），并校验三维可见边。”
   - 自动链路：`brep_summary.py` → `hlr_dump.py` → `gb_cad_engine.py` 两轮成图 → `audit_gb_drawing.py` + `visible_edges.py` + `render_inspection.py`。
3. **按清单做批量交付预检**
   > “按 `examples/release_manifest.example.json` 复核 `release_pack/`，汇总指纹异常、`unaudited_roles` 与待人工确认项。”
   - 自动链路：`release_gate.py --summary` 输出门禁摘要与覆盖范围。

### 第三步：直接命令行使用（跨平台）

以下用 `bash` 编写（Windows PowerShell 5.1 导出的 UTF-8 BOM 已由 `render_inspection.py` 原生兼容）：

```bash
# 1. 离线核心回归（27/27 组，975 项）；启用 OCP 改 --all（34/34 组，1273 项）
python -B scripts/run_regressions.py --no-ocp

# 2. 单图只读审图（默认 gb_skill，第三方图用 --profile auto 或 --map <profile.json>）
python -B scripts/audit_gb_drawing.py path/to/drawing.dxf --profile auto --no-write

# 3. 碰撞扫描 + 红框总览与局部放大 PNG
python -B scripts/sheet_scan.py path/to/drawing.dxf --profile auto > scan.json
python -B scripts/render_inspection.py path/to/drawing.pdf --out-dir inspect_png --findings scan.json

# 4. 批量门禁 / DXF 归一化 / 通用 STEP 提取（STEP 需 OCP）
python -B scripts/release_gate.py path/to/drawings examples/release_manifest.example.json --summary
python -B scripts/sheet_normalize.py path/to/third_party.dxf
python -B scripts/brep_summary.py path/to/part.step && python -B scripts/hlr_dump.py path/to/part.step --view front --cut-at 0
```

---

## 最新动态（v8.4.0 / v8.3.7 / v8.3.6 / v8.3.5 / v8.3.4 / v8.3.3 / v8.3.2 / v8.3.1 / v8.3.0 / v8.2.0 / v8.1.2 / v8.1.1 / v8.1.0 / v8.0.2 / v8.0.1 / v8.0.0）

- **v8.4.0** [Drawing Job 自动出图与独立复审](references/drawing_job.md)。
- **v8.3.7** [只读环境与字体预检、交付策略](references/delivery.md)。
- **v8.3.6** [统一字体、双字体联合排版、原生直径关联与交换审核](references/lettering.md)。
- **v8.3.5** [密集孔阵排版、十字线净距与直径字形核验](references/round_layout.md)。
- **v8.3.4** [A3 平盘五类尺寸联合排版和禁布区避让](references/round_layout.md)。
- **v8.3.3** [同源特征编号、相交孔和法兰盘件尺寸](references/feature_catalog.md)。
- **v8.3.2** 双视图矩形通孔板可显式检查[孔面定位、孔径与板厚](references/plate_intent.md)。
- **v8.3.1** 用 `native_receipt.py` 从已有三件套[采集原生文字回执](references/review_sheet.md)，供布局审查使用。需要 Windows 和空闲的 AutoCAD。支持在综合审图中显式[绑定孔面视图](references/plate_intent.md)。
- **v8.3.0** 新增[矩形通孔板单面线性尺寸专项](references/plate_intent.md)，按 STEP 核对漏标与假标，支持实测字宽和有限轨道避让。
- **v8.2.0** 单次审图复用解析结果，补充孔壁射线判定、无遮挡隐藏弧与人工确认的筋板剖面线方案，抽离 21 个绘图宏。
- **v8.1.2** 补充相交孔连通证据、原生文字回执和 24 个隔离规则变异。
- **v8.1.1** 核查 DXF 输入、活跃图层、PDF 配准与尺寸真值。补充盲孔终止保护与薄壁剖切复核。
- **v8.1.0** 合并单图检查，生成可定位的离线 HTML 与 JSON，支持图层草案、人工确认和真实 CAD 样本回放。 [review_sheet.py](references/review_sheet.md)
- **v8.0.2** 修复阵列超限、块基点与专项审核入口差异。多布局用 `--layout-name` 选页。混合 PDF 按路径分类，低置信度结果须复核。
- **上下文减负 56.3%（v8.0.1）**：`SKILL.md` 新增任务路由与禁读表，`references/gb_standards_and_pitfalls.md` 提炼为「速查表 + 15 条核心红线」，53 例历史排错迁入 [references/pitfalls_archive.md](references/pitfalls_archive.md)，统一字体、PDF 与归一化口径（零 `.py` 行为变化）。
- **中立审图与 `--profile auto`（v8.0.0）**：8 大审图脚本消费 13 语义角色，低置信度降级 `PARTIAL_AUTO_PROFILE` 并报 `unaudited_roles`。
- **无 OCG 回退与归一化（v8.0.0）**：扁平 PDF 自动切入 `stroke_style_fallback`；`sheet_normalize.py` 自动归一化 Paper Space + `VIEWPORT`、嵌套 `INSERT` 与放大图框。
- **通用 STEP 提取（v8.0.0）**：`brep_summary.py` 与 `hlr_dump.py` 输出原生 `line`/`circle`/`arc` 与精确内孔剖切环。

完整版本演进与历史命令见 [CHANGELOG.md](CHANGELOG.md)。

---

## 高层架构

```mermaid
flowchart TD
    IN["输入源<br/>STEP · 第三方 DXF/PDF · 清单"] --> R["SKILL.md 任务路由<br/>按需加载 20 份规范"]
    R --> L1["L1 适配与归一化<br/>Profile 推断 · 归一化 · 无 OCG 回退"]
    L1 --> L2["L2 二维中立审图<br/>国标 DRC · 碰撞 · 批量门禁"]
    L1 --> L3["L3 STEP 三维校验<br/>B-Rep/HLR · 剖视 · 螺旋 (OCP)"]
    R --> L4["L4 排布与原生出图<br/>避让 · AutoCAD COM · CAXA"]
    L2 --> OUT["交付与证据<br/>DWG/DXF/PDF · JSON · 红框图"]
    L3 --> OUT
    L4 --> OUT
```

---

## 详细参考（点击展开）

<details>
<summary>核心模块一览（180 个脚本，平铺于 scripts/）</summary>

| 分组 | 代表脚本 | 依赖 |
|---|---|---|
| **公共与归一化** | `_common.py`, `_synthetic_fixtures.py`, `drawing_profile.py`, `sheet_normalize.py`, `install_skill.py`, `validate_repo.py` | 基础 |
| **二维审图门禁** | `audit_gb_drawing.py`, `release_gate.py`, `sheet_scan.py`, `render_inspection.py` | 基础 |
| **特征与尺寸** | `critical_dimensions.py`, `hole_projection.py`, `pattern_projection.py`, `leader_check.py`, `direct_diameter.py` | 基础 |
| **排布与可见性** | `dimension_layout.py`, `sheet_layout.py`, `solid_probe.py`, `assembly_visibility.py` | 基础 / OCP |
| **STEP 三维校验** | `brep_summary.py`, `hlr_dump.py`, `step_atlas.py`, `visible_edges.py`, `folded_sections.py`, `offset_review.py`, `helical_review.py` | OCP |
| **原生 CAD/CAXA** | `gb_cad_engine.py`, `cad_session.py`, `caxa_bridge.py`, `section_sheet.py` | Windows + `pywin32` |
| **训练与回归** | `drawing_training.py`, `blind_review.py`, `run_regressions.py`, `regression_*.py`（34 组） | 基础 / OCP |

</details>

<details>
<summary>可选环境变量</summary>

| 变量 | 默认 | 说明 |
|---|---|---|
| `GB_SKILL_DIR` | 空 | Skill 安装根目录 |
| `GB_DRAWING_PREFIX` | `GB` | 默认图号前缀（如 `ACME` → `ACME-N10`） |
| `GB_PYTHON` | `python` | Python 解释器路径 |
| `GB_OCP_DIR` | 空 | 独立 `cadquery-ocp` 目录 |
| `CAXA_EXE` / `AUTOCAD_FONT_DIR` | 自动 | 覆盖 CAXA 主程序或 AutoCAD `Fonts` 目录 |

</details>

<details>
<summary>完整目录结构</summary>

```text
gb-mechanical-drawing-skill/
├── SKILL.md / README.md / README_EN.md / CHANGELOG.md / LICENSE
├── pyproject.toml / requirements.txt / .github/workflows/ci.yml
├── assets/       # 合成样图（A3 零件图 / 辅助线 / 红框总览 / 放大图）
├── examples/     # 批量复核、关键尺寸与装配可见性示例清单
├── references/   # 20 份专项文档（含 pitfalls_archive.md）+ fixtures/
└── scripts/      # 180 个 Python 工具脚本与 34 组离线回归
```

</details>

---

## 致谢、合规与免责声明

- 审图规则结构参考开源项目 [beiming183-cloud/AutoCAD-skills](https://github.com/beiming183-cloud/AutoCAD-skills) 的 `mechanical-drafting-gbt` 实践；GB/T 编号仅作检索，**本仓库不含受版权保护的国家标准全文 PDF 或逐字摘录**。
- 本仓库脚本与规范为**制图辅助与自动预检工具**，`PASS_2D_PREFLIGHT`、`PARTIAL_2D_ONLY`、`PASS_SCOPED` 仅说明已实现规则通过，不代表整图零缺陷或可直接投产；正式发图前须由工程师完成设计核对、原生 CAD 重开、实尺打印目检与制造签审。

## License

[MIT](LICENSE) © 2026 [s969194675-dfdd](https://github.com/s969194675-dfdd)
