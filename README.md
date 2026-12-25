# gb-mechanical-drawing-skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Offline Regressions](https://img.shields.io/badge/Regressions-18%2F18%20groups%20(403%20tests)-brightgreen.svg)](scripts/run_regressions.py)
[![CI](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/s969194675-dfdd/gb-mechanical-drawing-skill/actions/workflows/ci.yml)

## English Overview

**`gb-mechanical-drawing-skill`** is an open-source **Agent Skill + deterministic Python toolkit** for GB/T mechanical drawing authoring (AutoCAD COM & CAXA CAD interop), STEP 3D projection/section verification (Open CASCADE), and automated DXF/PDF design-rule checking (DRC).

Key capabilities:
- **Progressive `SKILL.md` knowledge base**: Task-routed playbooks covering GB/T part drawings, assembly drawings, BOMs, GD&T, threads, sections, and 53 documented drafting pitfalls.
- **Neutral profile-driven DXF/PDF audit & release gate (`v8.0.0`)**: Semantic 13-role layer mapping (`--profile gb_skill|solidworks|caxa|autocad_iso|auto` & `--map <profile.json>`), name-independent heuristic inference with honest `PARTIAL_AUTO_PROFILE` downgrade, explicit non-OCG PDF `stroke_style_fallback`, and third-party structural normalization (`sheet_normalize.py`: Paper Space + `VIEWPORT`, nested `INSERT` recursion, and enlarged Model Space frames).
- **3D STEP projection & generic B-Rep/HLR pipeline**: Open CASCADE (`cadquery-ocp`) arbitrary single-solid B-Rep summary (`brep_summary.py`) & analytical HLR / exact hollow-section extractor (`hlr_dump.py`), HLR edge coverage, coaxial/bore/keyway/thread extraction, stepped/rotated/combined/local sections, helical thread ray-probing, and triangular-mesh assembly visibility replay.
- **Self-contained offline regression suite**: **13/13 core groups (211 tests)** run without OCP or CAD; **18/18 groups (403 tests)** run with `cadquery-ocp`. All fixtures are synthetic — zero external CAD files or private project dependencies required.

> **Disclaimer**: This toolkit is an engineering-aid and verification assistant. Automated checks (`PASS_2D_PREFLIGHT`, `PARTIAL_2D_ONLY`, `PASS_SCOPED`) cover only implemented rules and sample parameters — they do **not** replace qualified engineer review, official GB/T standard compliance sign-off, native CAD reopening, full-scale plotting checks, or manufacturing inspection.

---

## 中文说明

**`gb-mechanical-drawing-skill`** 是一套面向 **GB/T 机械制图** 的开源 Agent Skill 与 Python 工具集，用来解决工程图自动化绘制、三维模型与二维图纸一致性核对，以及成图批量复查问题。整体包含 **按需加载的制图规范库（`SKILL.md`）、国标绘图与审图脚本、STEP 三维投影校验、CAXA 字体互通工具**，以及一套可完全离线运行的回归测试。

### 主要特性

1. **按需加载的 `SKILL.md` 规范体系**
   根据当前任务类型分流读取 `references/` 中的专项文档（零件图画法、装配图与明细栏、53 条常见画错记录、阶梯剖/局部剖/螺旋内螺纹、批量交付复核等），既减少上下文占用，也避免不同场景下的规则互相干扰。
2. **国标绘图与二维自动审图**
   - `gb_cad_engine.py`（基于 AutoCAD COM）：严格按 2∶1 线宽分层（粗线 `0.50 mm` / 细线 `0.25 mm`），统一 `GB_FS` 长仿宋样式（优先 `gbenor`/`gbcbig` SHX 组合，同时支持仿宋 TTF 兼容模式）；能根据线段长度自动调整虚线和点画线的线型比例，避免短边虚线缩成实线；内置第一角投影辅助、矢量沉孔/锪平/深度符号，以及尺寸与指引线的自动避让排布。
   - `audit_gb_drawing.py` 与 `release_gate.py`：支持 `--strict --caxa-compat` 单图及批量复核，可基于分层矢量 PDF 检查“线条压字/压字母”，并通过 SHA-256 核对图纸版本一致性，同时覆盖孔阵、通孔跨视图投影、总装序号与明细栏对应关系，以及关键尺寸的图模交叉复核。
3. **STEP 三维投影与特征核对**
   基于 Open CASCADE（`cadquery-ocp`），实现三维消隐投影（HLR）与二维轮廓的一致性比对、单零件特征自动分类、阶梯轴/键槽/螺纹设计单核验、多平面阶梯剖与局部剖重建、真实螺旋内螺纹射线检测，以及基于三维三角网格的装配序号遮挡核查。
4. **CAXA 字体互通与调用（Windows）**
   `caxa_bridge.py` 用于检查 AutoCAD 与 CAXA CAD 的国标字体配置、按需同步字体并安全调用 CAXA 打开图纸。所有本机软件路径均已改为环境变量或命令行参数（支持 `CAXA_EXE` / `AUTOCAD_FONT_DIR`），不含写死路径。
5. **不依赖外部文件的全离线回归测试**
   内置合成样例生成器 `_synthetic_fixtures.py`，可现场生成 DXF/PDF/DWG 测试样本，不依赖任何私有项目或外部 CAD 文件。离线模式下 `--no-ocp` 通过 **13/13 组（211 项测试）**，安装 OCP 后通过 **18/18 组（403 项测试）**。

---

## v8.0.1 文档精简与规则统一

本次为纯提示词与参考文档减脂重构（底层 `scripts/*.py` 代码与回归行为零变化）：

1. **拆分历史排错归档**：将原 `references/gb_standards_and_pitfalls.md` 中的 53 条历史试绘排错案例迁入按需查阅的 [references/pitfalls_archive.md](references/pitfalls_archive.md)，原文件保留高密度国标速查表与 15 条核心红线，文件名保持不变以保证跨文档链接 100% 兼容。
2. **消除三处内部规则冲突**：统一全文档字体与直径符口径（默认 `font_profile="gbt_shx"` 统一用 `%%c`，无 SHX 环境回退 `ttf_fangsong` + `{\fgdt;n}`）；明确区分 `sheet_normalize.py` 自动归一化对象与仍列入 `unhandled` 的剩余边界；明确区分自绘正式交付 PDF（推荐 AutoCAD OCG 分层）与第三方扁平 PDF 审图（自动回退 `stroke_style_fallback`）。
3. **首屏瘦身与实战闭环**：精简 `SKILL.md`（新增“任务路由与禁读表”，合并重复命令块），并在 `references/authoring.md` 补齐 `hlr_dump.py` → `gb_cad_engine.py` 最小消费示例与两轮成图执行纪律，常规单零件出图默认必读上下文体积压降超 50%。

## v8.0.0 核心演进：中立预检架构、自动推断与通用 STEP 提取

1. **语义角色映射与 `--profile auto` 自动推断（`drawing_profile.py`）**：审图链 8 大脚本统一面向 13 个规范语义角色工作，内置 `gb_skill`（默认，100% 向后兼容）、`solidworks`、`caxa`、`autocad_iso` 及自定义 `--map <profile.json>`；新增 **`--profile auto`** 不依赖图层名，按实体类型/线型（兼容 ByLayer 与 ByEntity）/线宽聚类与几何图框探测自动推断，低置信度诚实降级 `PARTIAL_AUTO_PROFILE`，绝不静默假通过。
2. **无 OCG 扁平 PDF 回退（`pdf_mode: "stroke_style_fallback"`）**：在 `visible_edges.py`、`hole_projection.py`、`release_gate.py`、`section_review.py` 中自动区分分层 PDF（`ocg_layers`）与扁平 PDF（`stroke_style_fallback`），按矢量线宽与虚线数组分离轮廓/隐藏线/剖面线并显式上报模式。
3. **第三方 CAD 结构归一化（`sheet_normalize.py`）**：自动归一化 **Paper Space（`67=1`）+ `VIEWPORT`**、**嵌套 `INSERT` 块**（平移/旋转/镜像/缩放/阵列/块基点/循环保护）及 **Model Space 放大图框**（精准区分 `2×` 放大 A3 与真实 `1:1` A1）至统一 1∶1 纸面 mm 坐标。
4. **通用单实体 STEP 提取（`brep_summary.py`、`hlr_dump.py`）**：填补窄模板与任意支架/箱体之间的断层，输出全量平面/站位/外圆弧/通孔/斜圆柱精确参数及第一角右手系原生 `line`/`circle`/`arc` 与双侧半空间精确内孔剖切环；统一强化 DXF 文字压圆弧/压孔圆/压虚线、短墙剖面聚类、`dim_diametric` 引出方向、`PDFSHX` 自动保护与 PowerShell UTF-8 BOM 兼容。

## v7.9.0 复杂剖视

[旋转剖、组合剖与自定义边界局部剖](references/folded_sections.md)支持带轴向孔的圆盘和正面为矩形的板件。先用 STEP 校核剖面，再按需用 AutoCAD 生成原生 DWG、DXF 和分层 PDF。示例只标毛坯总尺寸。

在仓库根目录安装三维依赖后，用未占用的试验目录运行以下命令。前两条无需启动 CAD。

```powershell
python -B scripts/section_samples.py scratch/trial79
python -B scripts/section_sheet.py scratch/trial79/N40.step --check
# 仅在 Windows 上且 AutoCAD 空闲时执行
python -B scripts/section_sheet.py scratch/trial79/N40.step --draw scratch/trial79/run1 --code N40
```

## 效果预览

以下样图均由仓库内置的 `_synthetic_fixtures.py`、`sheet_scan.py` 与 `render_inspection.py` 完全离线生成，不含任何私有项目或外部图纸。

### 1. 三视图投影对齐辅助线（`--proj-guides`）

红线为水平「高平齐」参考线，蓝线为竖直「长对正」参考线，配合 `audit_gb_drawing.py` 中的「宽相等」（俯视图纵深 vs 左视图宽度）校验，可直接目检多视图对齐误差。

![三视图投影对齐辅助线示例](assets/demo_proj_guides.png)

### 2. 全图冲突自动定位（`sheet_scan.py` + `render_inspection.py --findings`）

自动检出 6 类图面冲突（`CROSS` 标注线交叉、`FRAME` 越出内图框、`OVERLAP` 标注线重合、`TEXT_LINE` 线压字、`TEXT_TEXT` 文字重叠、`ZONE` 侵入标题栏），在整页图上用红框和编号标记，方便逐项核查。

![全图冲突红框编号总览示例](assets/demo_findings_overview.png)

### 3. 单点放大复核图（按编号自动裁切）

每处冲突同步导出带规则名称的高清局部放大图（以下为 `#4 TEXT_LINE` 线穿过尺寸数字 `28.5`），便于直接交给人工或视觉模型确认，避免在大图中漏看细节。

![TEXT_LINE 冲突局部放大复核示例](assets/demo_finding_zoom.png)

---

## 整体架构

```mermaid
flowchart TD
    A["SKILL.md（任务分流入口）"] --> B["references/（19 份专项文档 + 2 份参数示例 + 9 份测试样例）"]
    A --> N["适配与归一化层：drawing_profile.py / sheet_normalize.py（--profile auto / --map / Paper Space / INSERT / 放大图框 / 无OCG回退）"]
    N --> C["第一层：公共工具与中立二维审图（离线，无需 OCP）"]
    A --> D["第二层：解析几何 / 自动避让 / 题库训练（离线，无需 OCP）"]
    N --> E["第三层：通用 STEP B-Rep & HLR / 模板提取 / 复杂剖视 / 螺旋实测（需 OCP）"]
    A --> F["第四层：AutoCAD 绘图与 CAXA 互通（需 Windows + AutoCAD）"]

    C --> C1["audit_gb_drawing.py / release_gate.py / sheet_scan.py / direct_diameter.py"]
    C --> C2["critical_dimensions.py / hole_projection.py / leader_check.py / pattern_projection.py"]
    D --> D1["sheet_layout.py / dimension_layout.py / auto_routes.py / solid_intervals.py"]
    D --> D2["mesh_visibility.py / assembly_visibility.py / drawing_training.py"]
    E --> E1["brep_summary.py / hlr_dump.py / step_atlas.py / step_views.py / visible_edges.py / edge_coverage.py"]
    E --> E2["feature_inventory.py / bore_probe.py / folded_sections.py / helical_review.py / offset_review.py"]
    F --> F1["gb_cad_engine.py / cad_session.py / caxa_bridge.py"]
    F --> F2["production_native.py / solid_native.py / feature_native.py / native_section_lab.py"]
```

---

## 核心模块一览

> 本仓库保留平铺的 `scripts/` 目录结构（共 116 个脚本），确保 `SKILL.md` 中的调用命令与模块间的直接导入稳定兼容。

| 模块分组 | 主要脚本 | 作用说明 | 运行依赖 |
|---|---|---|---|
| **公共模块与工程工具** | `_common.py`, `_synthetic_fixtures.py`, `drawing_io.py`, `drawing_profile.py`, `sheet_normalize.py`, `install_skill.py`, `validate_repo.py` | JSON/SHA-256 读写、13 角色语义 Profile 与 `--profile auto`、无 OCG PDF 回退、第三方 DXF 结构归一化、合成样例生成、一键跨平台安装与仓库静态校验 | 仅标准库 / 基础依赖 |
| **二维审图与交付检查** | `audit_gb_drawing.py`, `release_gate.py`, `sheet_scan.py`, `collision_index.py`, `render_inspection.py` | DXF/PDF 双层国标审图、批量版本指纹复核、全图碰撞扫描、局部放大图渲染（兼容 UTF-8 BOM） | 基础依赖 |
| **特征与尺寸专项核对** | `critical_dimensions.py`, `hole_projection.py`, `pattern_projection.py`, `leader_check.py`, `direct_diameter.py`, `axial_sections.py`, `recognize_bores.py`, `revolved_edges.py`, `dimension_network.py` | 关键尺寸图模比对、通孔跨视图虚线、孔阵投影、总装序号链、过圆心双箭头标径与压线校验、尺寸链完整性检查 | 基础依赖 |
| **标注避让与解析几何** | `dimension_layout.py`, `sheet_layout.py`, `sheet_solver.py`, `auto_routes.py`, `solid_intervals.py`, `solid_probe.py`, `solid_views.py`, `section_paths.py`, `projection_choice.py`, `view_rank.py` | 线性尺寸与指引线联合避让（含冲突诊断）、CSG 解析求交、选视图与阶梯剖方案决策、断面轮廓重建 | 基础依赖 |
| **装配遮挡核查** | `mesh_visibility.py`, `assembly_visibility.py`, `visible_contacts.py`, `assembly_locator.py` | 三角网格射线遮挡校验、指引线落点候选搜索、HTML 装配实例定位页 | 基础依赖 / OCP |
| **STEP 与三维检验** | `brep_summary.py`, `hlr_dump.py`, `step_atlas.py`, `step_views.py`, `visible_edges.py`, `edge_coverage.py`, `feature_inventory.py`, `bore_probe.py`, `bore_stack.py`, `axis_profile.py`, `curved_cut.py`, `product_tree.py`, `instance_bom.py`, `interface_probe.py`, `standard_forms.py`, `thread_evidence.py`, `offset_plate.py`, `offset_review.py`, `folded_sections.py`, `section_sheet.py`, `section_print.py`, `section_samples.py`, `helical_sample.py`, `helical_review.py`, `overview_fit.py`, `large_layout.py` | 任意单实体 B-Rep 特征与原生 HLR/精确内孔剖切提取、STEP 三视图图集、消隐轮廓覆盖比对、轴/孔/小装配特征提取、阶梯剖/旋转剖/组合剖/局部剖校验、真实螺旋内螺纹检测、大装配概览 | OCP |
| **原生绘图与 CAXA 互通** | `gb_cad_engine.py`, `cad_session.py`, `caxa_bridge.py`, `cad_section.py`, `production_native.py`, `solid_native.py`, `feature_native.py`, `panel_native.py`, `native_section_lab.py` | AutoCAD COM 绘图引擎（含 `PDFSHX` 自动保护与恢复）、独占隐藏会话管理、CAXA 字体同步与打开、原生 `SectionSolid` 断面采集 | Windows + pywin32 |
| **题库训练与评测** | `drawing_training.py`, `blind_review.py`, `blank_sheet.py`, `score_exercise.py`, `paired_views.py`, `plan_score.py`, `plan_guard.py`, `plan_trial.py` | 合成制图题库、冲突判断盲测评分、孔板跨视图练习与规划纠错 | 基础依赖 |
| **回归测试** | `run_regressions.py` + `regression_*.py`（18 组） | 覆盖审图、Profile/自动推断、无 OCG PDF、结构归一化、发布复核、特征投影、剖切、排布、选视图、STEP、螺旋螺纹、CAD 会话异常模拟等 | 基础依赖 / OCP |

---

## 安装与配置

### 1. 安装依赖

最低要求 **Python 3.11+**（三维 OCP 相关测试已在 Python 3.12 环境验证）。

```powershell
# 基础安装（含 PyMuPDF / Shapely / NumPy / SciPy / Pillow；支持二维审图、自动避让、解析几何及 13 组离线回归）
pip install -r requirements.txt

# 可选：启用 STEP 三维投影与螺旋内螺纹校验（全部 18 组回归）
pip install "cadquery-ocp-novtk>=7.9,<8.0"

# 可选：Windows 下驱动本机 AutoCAD / CAXA（COM 接口）
pip install "pywin32>=306"
```

### 2. 可选环境变量

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `GB_SKILL_DIR` | 空 | 可选：指定本 Skill 安装目录，便于在任意图纸目录中引用脚本 |
| `GB_DRAWING_PREFIX` | `GB` | 默认图号前缀（例如设为 `ACME` 时生成 `ACME-N10`） |
| `GB_PYTHON` | `python` | 指定运行脚本与回归测试的 Python 解释器路径 |
| `GB_OCP_DIR` | 空 | 独立存放 OCP 包的目录（运行时自动加入 `PYTHONPATH`） |
| `CAXA_EXE` | 自动查找 | 指定 CAXA CAD 主程序路径（也可通过 `--caxa-exe` 传入） |
| `AUTOCAD_FONT_DIR` | 自动查找 | 指定 AutoCAD `Fonts` 目录（也可通过 `--autocad-fonts` 传入） |

---

## 接入各类 Coding Agent

### 方式一：一键安装脚本（推荐，零第三方依赖）

`--dry-run` 可预览安装范围。复制安装使用文件清单。`--minimal` 省去回归脚本和合成回归生成器，默认省去预览图片，保留训练题库 JSON。

```powershell
# 预览将安装的文件与目标目录（不写入磁盘）
python -B scripts/install_skill.py --target codex --dry-run

# 安装到用户级 Skills 目录（可选 codex / claude-user / antigravity-user）
python -B scripts/install_skill.py --target codex
python -B scripts/install_skill.py --target claude-user
python -B scripts/install_skill.py --target antigravity-user

# 安装到指定项目目录（可选 codex-project / claude-project / antigravity-project）
python -B scripts/install_skill.py --target antigravity-project --project path/to/your-project

# 精简安装（不含回归测试脚本）或安全卸载（仅删除托管文件，保留自定义文件）
python -B scripts/install_skill.py --target codex --minimal --force
python -B scripts/install_skill.py --target codex --uninstall
```

### 方式二：手动克隆/复制

将本仓库克隆或复制到对应工具的 Skills 目录，即可自动识别 `SKILL.md`：

- **Codex CLI**：放到 `~/.codex/skills/gb-mechanical-drawing` 或项目目录 `.codex/skills/gb-mechanical-drawing`
- **Claude Code**：放到 `~/.claude/skills/gb-mechanical-drawing` 或项目目录 `.claude/skills/gb-mechanical-drawing`
- **Antigravity**：放到 `~/.gemini/antigravity/skills/gb-mechanical-drawing` 或项目目录 `.agents/skills/gb-mechanical-drawing`

---

## 常用命令示例

```powershell
# 1. 运行离线核心回归（13/13 组，211 项测试，无需 OCP 和 CAD）
python -B scripts/run_regressions.py --no-ocp

# 2. 已安装 cadquery-ocp 时，运行完整回归（18/18 组，403 项测试）
python -B scripts/run_regressions.py --all

# 3. 运行合成题库自检并生成矢量样图
python -B scripts/drawing_training.py selftest
python -B scripts/drawing_training.py --batch section selftest
python -B scripts/drawing_training.py specimens

# 4. 单张 DXF 与同名 PDF 审图（支持默认 gb_skill / --profile auto / --map，只读不写文件）
python -B scripts/audit_gb_drawing.py path/to/drawing.dxf --strict --caxa-compat --no-write
python -B scripts/audit_gb_drawing.py path/to/third_party.dxf --profile auto --no-write

# 5. 按清单批量做出图前复核（格式参见 examples/release_manifest.example.json）
python -B scripts/release_gate.py path/to/drawings examples/release_manifest.example.json --summary --caxa-compat

# 6. 全图文字与线条冲突扫描 + 生成带红框与编号的复核图
python -B scripts/sheet_scan.py path/to/drawing.dxf --profile auto | Set-Content -Encoding utf8 scan.json
python -B scripts/render_inspection.py path/to/drawing.pdf --out-dir inspect_png --findings scan.json

# 7. 第三方 DXF 结构归一化预检 / 通用单实体 STEP 提取
python -B scripts/sheet_normalize.py path/to/paperspace_or_scaled.dxf
python -B scripts/brep_summary.py path/to/part.step
python -B scripts/hlr_dump.py path/to/part.step --view front --cut-at 0

# 8. 检查本机 CAXA 安装与国标字体状态（Windows）
python -B scripts/caxa_bridge.py status
```

---

## 目录结构

```text
gb-mechanical-drawing-skill/
├── SKILL.md                 # Skill 入口与任务分流指引
├── README.md                # 中英双语项目说明
├── LICENSE                  # MIT 开源协议
├── pyproject.toml           # Python 项目与可选依赖声明
├── requirements.txt         # 依赖清单
├── .gitignore
├── .gitattributes
├── .github/workflows/ci.yml # GitHub Actions CI（静态校验 + 双平台离线回归 + OCP 全量回归）
├── assets/                  # 离线合成示例截图（投影辅助线 / 红框总览 / 局部放大）
├── examples/                # 通用示例清单（批量复核 / 关键尺寸 / 装配可见性）
├── references/              # 19 份专项文档 + 2 份参数示例 + fixtures/（9 份合成测试样例）
└── scripts/                 # 116 个 Python 工具脚本与 18 组离线回归测试
```

---

## 致谢与合规说明

- 审图规则的组织方式（将规则编号、适用条件、阈值来源、实测结果与缺证状态分开记录）参考了开源项目 [beiming183-cloud/AutoCAD-skills](https://github.com/beiming183-cloud/AutoCAD-skills) 中的 `mechanical-drafting-gbt` 审阅实践。
- 文档中列出的 GB/T 标准编号仅用于规则检索和要点提示，**本仓库不包含任何受版权保护的国家标准全文 PDF 或逐字摘录**；正式工程出图请以合同约定的官方正版标准为准。

## 免责声明与人工复核要求

1. 本仓库中的所有脚本与规范均为**制图辅助与自动检查工具**，并非经过认证的计量检测或合规签审软件。
2. 输出结果中的 `PASS_2D_PREFLIGHT`、`PARTIAL_2D_ONLY`、`PASS_SCOPED`、`CHECKED_SAMPLES` 等状态，仅说明**已编写的有限规则和采样条件检查通过**，不代表整张图纸零缺陷、图模完全一致、满足制造公差或可直接投产。
3. 正式发图与加工交付前，仍须由专业工程人员独立完成：设计依据与标准版本核对、原生 CAD 重开检查、关键尺寸与配合公差复算、实尺打印目检以及工艺与质检会签。

## License

[MIT](LICENSE) © 2026 [s969194675-dfdd](https://github.com/s969194675-dfdd)
