# gb-mechanical-drawing-skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![Offline Regressions](https://img.shields.io/badge/Regressions-15%2F15%20groups%20(299%20tests)-brightgreen.svg)](scripts/run_regressions.py)

## English Overview

**`gb-mechanical-drawing-skill`** is an open-source **Agent Skill + deterministic Python toolkit** for GB/T mechanical drawing authoring (AutoCAD COM & CAXA CAD interop), STEP 3D projection/section verification (Open CASCADE), and automated DXF/PDF design-rule checking (DRC).

Key capabilities:
- **Progressive `SKILL.md` knowledge base**: Task-routed playbooks covering GB/T part drawings, assembly drawings, BOMs, GD&T, threads, sections, and 53 documented drafting pitfalls.
- **Deterministic DXF/PDF audit & release gate**: Layer/lineweight (`2:1`), `GB_FS` SHX font pairing (`--caxa-compat`), PDF vector line-through-digit occlusion checks, circle-pattern & balloon/BOM parity probes, SHA-256 manifest gates, and critical-dimension cross-checks.
- **3D STEP projection & feature verification**: Open CASCADE (`cadquery-ocp`) HLR edge coverage, coaxial/bore/keyway/thread extraction, stepped/local sections, helical thread ray-probing, and triangular-mesh assembly leader visibility replay.
- **Self-contained offline regression suite**: **11/11 core groups (178 tests)** run without OCP or CAD; **15/15 groups (299 tests)** run with `cadquery-ocp`. All fixtures are synthetic — zero external CAD files or private project dependencies required.

> **Disclaimer**: This toolkit is an engineering-aid and verification assistant. Automated checks (`PASS_2D_PREFLIGHT`, `PARTIAL_2D_ONLY`, `PASS_SCOPED`) cover only implemented rules and sample parameters — they do **not** replace qualified engineer review, official GB/T standard compliance sign-off, native CAD reopening, full-scale plotting checks, or manufacturing inspection.

---

## 中文详述

**`gb-mechanical-drawing-skill`** 是一个面向 **GB/T 机械制图** 的开源 Agent Skill 与确定性 Python 工具链，覆盖 **渐进式知识路由（`SKILL.md`）+ 确定性国标出图引擎 + STEP 三维投影/剖切校验 + CAXA 字体桥接 + 全离线回归测试体系**。

### 核心卖点

1. **渐进式 `SKILL.md` 路由**：按任务分流读取 `references/` 中对应的专项规范（出图原语、装配明细、53 条高频踩坑、阶梯剖/局部剖/螺旋内螺纹、发布门禁等），节省上下文并降低规则冲突。
2. **确定性国标出图与审图引擎**：
   - `gb_cad_engine.py`（AutoCAD COM）：严格 2∶1 线宽分层（`0.50 / 0.25 mm`）、`GB_FS` 长仿宋（SHX 配对 / TTF 回退）、长度感知虚实线型比例、第一角投影辅助、矢量沉孔/锪平/深度符号、联合尺寸与引线避让。
   - `audit_gb_drawing.py` & `release_gate.py`：支持 `--strict --caxa-compat` 单图/批量审计、PDF OCG 分层矢量“线压字/压字母”检测、SHA-256 指纹锁、圆阵列/通孔投影/总装序号链探针、关键尺寸图模交叉校验。
3. **STEP 3D 投影与特征校验**：基于 Open CASCADE（`cadquery-ocp`）执行 HLR 可见边/隐藏边覆盖比对、单实体特征分流、阶梯轴/键槽/螺纹设计单核验、多平面阶梯剖与局部剖重建、真实螺旋内螺纹射线实测、以及装配三角网格遮挡回放。
4. **CAXA 字体桥接（Windows）**：`caxa_bridge.py` 提供 AutoCAD ↔ CAXA CAD 字体状态检查与受控打开/同步，所有本机安装路径均已参数化（支持 `CAXA_EXE` / `AUTOCAD_FONT_DIR` 或命令行参数）。
5. **100% 自包含离线回归测试**：内建合成 DXF/PDF/DWG 夹具生成器 `_synthetic_fixtures.py`，不依赖任何外部图纸或私有工程文件；`--no-ocp` 离线通过 **11/11 组（178 项）**，启用 OCP 通过 **15/15 组（299 项）**。

---

## 分层架构图

```mermaid
flowchart TD
    A["SKILL.md (渐进式任务路由)"] --> B["references/ (19 份专项规范 + 9 份合成夹具)"]
    A --> C["Layer 1: 通用底座与图面审计 (离线, 无 OCP)"]
    A --> D["Layer 2: 3D 解析 / 排布 / 训练 (离线, 无 OCP)"]
    A --> E["Layer 3: STEP / HLR / 螺旋实测 (需 OCP)"]
    A --> F["Layer 4: 原生出图与 CAXA 桥接 (需 Windows + AutoCAD)"]

    C --> C1["audit_gb_drawing.py / release_gate.py / sheet_scan.py"]
    C --> C2["critical_dimensions.py / hole_projection.py / leader_check.py / pattern_projection.py"]
    D --> D1["sheet_layout.py / dimension_layout.py / auto_routes.py / solid_intervals.py"]
    D --> D2["mesh_visibility.py / assembly_visibility.py / drawing_training.py"]
    E --> E1["step_atlas.py / step_views.py / visible_edges.py / edge_coverage.py"]
    E --> E2["feature_inventory.py / bore_probe.py / helical_review.py / offset_review.py"]
    F --> F1["gb_cad_engine.py / cad_session.py / caxa_bridge.py"]
    F --> F2["production_native.py / solid_native.py / feature_native.py / native_section_lab.py"]
```

---

## 核心模块索引表

> 本仓库采用**扁平 `scripts/` 目录**（共 103 个脚本），确保 `SKILL.md` 命令引用与同级 Python 模块导入链零风险兼容。

| 分类 | 核心脚本 | 功能说明 | 依赖等级 |
|---|---|---|---|
| **底座与配置** | `_common.py`, `_synthetic_fixtures.py` | JSON/SHA256 工具、可配置图号前缀 `GB_DRAWING_PREFIX`、合成夹具生成器 | 核心 |
| **二维审计与门禁** | `audit_gb_drawing.py`, `release_gate.py`, `sheet_scan.py`, `collision_index.py`, `render_inspection.py` | DXF/PDF 双层国标审计、批量 SHA-256 门禁、全图冲突识别、放大渲染图生成 | 核心 |
| **特征与尺寸探针** | `critical_dimensions.py`, `hole_projection.py`, `pattern_projection.py`, `leader_check.py`, `direct_diameter.py`, `axial_sections.py`, `recognize_bores.py`, `revolved_edges.py`, `dimension_network.py` | 关键尺寸交叉校验、通孔跨视图虚线、圆阵列、总装序号链、直接标径双箭头、尺寸链完整性 | 核心 |
| **排布与解析几何** | `dimension_layout.py`, `sheet_layout.py`, `sheet_solver.py`, `auto_routes.py`, `solid_intervals.py`, `solid_probe.py`, `solid_views.py`, `section_paths.py`, `projection_choice.py`, `view_rank.py` | 线性尺寸/引线联合避让求解、CSG 解析求交、选视图与阶梯剖决策、断面环重建 | 核心 |
| **装配可见性** | `mesh_visibility.py`, `assembly_visibility.py`, `visible_contacts.py`, `assembly_locator.py` | 三角网格射线遮挡回放、引线落点候选搜索、HTML 实例定位器 | 核心 / OCP |
| **STEP 与三维检验** | `step_atlas.py`, `step_views.py`, `visible_edges.py`, `edge_coverage.py`, `feature_inventory.py`, `bore_probe.py`, `bore_stack.py`, `axis_profile.py`, `curved_cut.py`, `product_tree.py`, `instance_bom.py`, `interface_probe.py`, `standard_forms.py`, `thread_evidence.py`, `offset_plate.py`, `offset_review.py`, `helical_sample.py`, `helical_review.py`, `overview_fit.py`, `large_layout.py` | STEP 三视图图集、HLR 投影与轮廓覆盖比对、混合孔/轴/小装配特征提取、阶梯剖与局部剖、螺旋内螺纹实测、大装配概览 | OCP |
| **原生出图与桥接** | `gb_cad_engine.py`, `cad_session.py`, `caxa_bridge.py`, `cad_section.py`, `production_native.py`, `solid_native.py`, `feature_native.py`, `panel_native.py`, `native_section_lab.py` | AutoCAD COM 国标绘图引擎、独占隐藏会话管理、CAXA 字体与文件桥接、原生 SectionSolid 采集 | Windows + pywin32 |
| **训练与盲测** | `drawing_training.py`, `blind_review.py`, `blank_sheet.py`, `score_exercise.py`, `paired_views.py`, `plan_score.py`, `plan_guard.py`, `plan_trial.py` | 合成题库、冲突盲测评分器、孔板跨视图练习与规划纠错 | 核心 |
| **回归测试入口** | `run_regressions.py` + `regression_*.py`（15 组） | 覆盖扫描、门禁、特征、投影、剖切、实体、排布、练习、选视图、STEP、螺旋螺纹、会话模拟等 | 核心 / OCP |

---

## 环境安装与环境变量

### 1. 安装依赖

最低 Python 版本：**Python 3.11+**（OCP 验证环境为 Python 3.12）。

```powershell
# 轻量离线模式（审计 / 排布 / 解析几何 / 11 组回归）
pip install -r requirements.txt

# 启用 STEP 三维投影与螺旋螺纹校验（全部 15 组回归）
pip install "cadquery-ocp-novtk>=7.9"

# Windows 原生 AutoCAD / CAXA COM 自动化（可选）
pip install "pywin32>=306"
```

### 2. 支持的环境变量（均为可选）

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `GB_DRAWING_PREFIX` | `GB` | 图号前缀（如设为 `ACME` 则生成 `ACME-N10`） |
| `GB_PYTHON` | `python` | 指定运行回归与工具的 Python 解释器路径 |
| `GB_OCP_DIR` | 空 | 隔离安装的 OCP 目录（运行时注入 `PYTHONPATH`） |
| `CAXA_EXE` | 自动探测 | 指定 CAXA CAD 可执行文件路径（也可用 `--caxa-exe`） |
| `AUTOCAD_FONT_DIR` | 自动探测 | 指定 AutoCAD `Fonts` 目录（也可用 `--autocad-fonts`） |

---

## Agent 接入指南

将本仓库克隆或复制到对应工具的 Skill 目录即可自动识别 `SKILL.md`：

- **Codex CLI**：放入 `~/.codex/skills/gb-mechanical-drawing` 或项目 `.codex/skills/gb-mechanical-drawing`
- **Claude Code**：放入 `~/.claude/skills/gb-mechanical-drawing` 或项目 `.claude/skills/gb-mechanical-drawing`
- **Antigravity**：放入 `~/.gemini/antigravity/skills/gb-mechanical-drawing` 或项目 `.agents/skills/gb-mechanical-drawing`

---

## 快速上手示例

```powershell
# 1. 运行全离线核心回归（11/11 组，178 项测试，无需 OCP / CAD）
python -B scripts/run_regressions.py --no-ocp

# 2. 若已安装 cadquery-ocp，运行完整回归（15/15 组，299 项测试）
python -B scripts/run_regressions.py --all

# 3. 运行合成题库自检与矢量样图生成
python -B scripts/drawing_training.py selftest
python -B scripts/drawing_training.py --batch section selftest
python -B scripts/drawing_training.py specimens

# 4. 单张 DXF + 同名分层 PDF 严格审计（只读，不写目录）
python -B scripts/audit_gb_drawing.py path/to/drawing.dxf --strict --caxa-compat --no-write

# 5. 批量发布门禁检查（参考 examples/release_manifest.example.json）
python -B scripts/release_gate.py path/to/drawings examples/release_manifest.example.json --summary --caxa-compat

# 6. 全图几何冲突扫描
python -B scripts/sheet_scan.py path/to/drawings --summary

# 7. 查看 CAXA 字体与安装状态（Windows）
python -B scripts/caxa_bridge.py status
```

---

## 目录结构

```text
gb-mechanical-drawing-skill/
├── SKILL.md                 # 渐进式 Skill 入口与任务路由
├── README.md                # 中英双语说明文档
├── LICENSE                  # MIT 开源协议
├── pyproject.toml           # PEP 621 包与可选依赖元数据
├── requirements.txt         # 核心与可选依赖清单
├── .gitignore
├── examples/                # 脱敏示例清单（release / critical_dimensions / assembly_visibility）
├── references/              # 19 份专项规范与经验库 + fixtures/（9 份合成测试夹具）
└── scripts/                 # 103 个确定性 Python 模块与 15 组离线回归测试
```

---

## 致谢与参考

- 规则结构（规则 ID、适用条件、阈值来源、测量与缺证状态分离）参考了开源项目 [beiming183-cloud/AutoCAD-skills](https://github.com/beiming183-cloud/AutoCAD-skills) 中的 `mechanical-drafting-gbt` DRC 审阅方法。
- 涉及 GB/T 标准编号均仅作为公开标准检索入口与规则检查要点，**本仓库不包含任何受版权保护的国家标准全文 PDF 或逐字摘录**；正式工程交付请以对应合同指定版本的官方正版标准为准。

## 工程辅助与人工复核免责声明

1. 本项目所有脚本与规范均为**工程辅助检查与自动化试排工具**，不是经认证的计量、检测或合规签发系统。
2. 状态码 `PASS_2D_PREFLIGHT`、`PARTIAL_2D_ONLY`、`PASS_SCOPED`、`CHECKED_SAMPLES` 等仅表示**已实现的有限规则与采样阈值通过**，不代表全图无误、图模完全一致、满足制造公差或可直接投产。
3. 正式出图与制造交付前，必须由具备资质的工程人员独立完成：设计依据与标准版本核对、原生 CAD 重开验证、关键尺寸与公差配合审查、实尺打印目检及工艺/质检签批。

## License

[MIT](LICENSE) © 2026 [s969194675-dfdd](https://github.com/s969194675-dfdd)
