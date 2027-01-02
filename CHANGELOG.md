# Changelog

All notable changes to **`gb-mechanical-drawing-skill`** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [8.4.0] - 2027-01-02

- [Drawing Job](references/drawing_job.md) 支持从单实体 STEP 自动识别 A3 平盘、法兰和矩形通孔板，规划、原生出图、只读回读和独立复审。保留分步命令及离线预演。
- 支持平盘方向约束、视图换位、倾斜节圆标注和两种内置字体。矩形板完整孔阵最多 4×4，支持双孔径分组、非等距定位和限定的板外直径引出。
- 校验独立截面、尺寸块、图框和打印证据。报告孔心线可读性风险。限定审核不替代目检与签审。
- 改善专用 AutoCAD 会话冷启动保护，不重试不确定的创建、打开、保存或打印操作。

## [8.3.7] - 2026-12-31

- Plan native, exchange, PDF and offline checks from the task and delivery target. Report static CAD, session and font evidence separately from acceptance.
- Connect review_sheet to explicit lettering and dual SHX requests. Preserve strict section template checks and report missing native dimension labels.

## [8.3.6] - 2026-12-31

- 默认双 SHX，平盘可选仿宋。新增三处直径关联、交换副本与匿名块核对。实际往返存在字体、箭头及打印差异，须按限定范围复核。

- Add opt-in, edit-tested association of three disk diameters, paired dimension-block comparison, and a diagnostic for integer-point PDF media.

- Add opt-in exchange copies and guarded AutoCAD readback for paired A3 disk samples. Check PDF frame and circular spans independently of lettering. Keep repaired candidates under review.

- Keep paired GB SHX as the default. Support both native SHX and FangSong TTF in A3 round layouts with separate pitch offsets and printed diameter checks.
- Validate drawing-local fonts and note/title styles, unify engineering symbols, and check explicit DXF lettering requests. Custom styles remain subject to strict review.
- Compare shared SHX file hashes in the optional CAXA bridge. Cross-CAD rendering and font availability still require local checks.

## [8.3.5] - 2026-12-30

- 平盘节圆外置尺寸增加转向和斜界线候选。检查孔组十字中心线、线宽、尺寸界线净距及打印证据。
- Add rotated and oblique native pitch witnesses and check their clearance to printed bolt-hole centre marks.

- 平盘模板统一使用原生动态尺寸和 GDT 直径前缀，核查标注块与打印文字。旧图的仿宋竖杆符号需复核。仅凭字体名不能保证跨软件还原。
- Check native prefixes, FangSong numbers and printed GDT diameter symbols in the round template. Verify ambiguous PDF dimension paths against both native geometry and actual layer visibility.

### Included from 8.3.4

- A3 平盘联合排版、禁布区避让与外置节圆直径核验。
- Joint disk dimension search and native external pitch diameter checks.

### Included from 8.3.3

- 新增同源三维孔标识、相交孔壁与斜孔证据、法兰孔阵和显式平盘双视图尺寸检查。保留旧版孔清单和独立布局审核。
- Add opt-in feature identities, cylinder junctions, flange patterns and two-view disk dimension checks.

## [8.3.2] - 2026-12-29

- 联合绘制通孔板孔面十字中心线、投影孔壁和共享轴线。专项检查原生中心线和打印点画线，缺失、偏移、线型错误或无打印证据均不得通过。
- Draw one projected axis per column of through holes and verify native centerlines and printed chain strokes in both views.

- 增加独立的 `plate_complete`。按 STEP、两个同尺度投影、原生尺寸及 PDF 笔画复核矩形通孔板的定位、孔组直径和板厚。保留原有单面专项的审核范围和结果。
- Add scoped checks for aligned top/front plate dimensions, including grouped diameter and edge thickness. No change to the default review scope.

## [8.3.1] - 2026-12-28

- Distinguish tangency from penetration at inset rectangular text and zone corners for straight segments.
- Bound AutoCAD readiness probes to the dedicated hidden process and window. Check and close only a pristine startup drawing before readback, and report the failed session stage.

- Reject ambiguous or null receipt files in both review tools. Compare model-space MTEXT content before writing a new native receipt.
- Reconcile untagged pairs of filled linear-dimension arrows in mixed-layer prints with native blocks. Preserve raw counts and warn on ambiguous or unmatched strokes.

- Check the designated drawing number field consistently in default template audits and scans. Reject unrelated receipt suffixes. Preserve Unicode in redirected JSON from review_sheet, sheet_scan and direct_diameter.

- Added optional `plate_linear.bind_view` for projected plate-face dimensions. Full single-face diagnostics remain available alongside the scoped binding evidence.
- Added `native_receipt.py` for read-only native MTEXT bounds from an existing single-sheet drawing. It checks the native title, dimension handles and file identities before publishing a new receipt. The receipt supplies layout evidence only.

## [8.3.0] - 2026-12-28

- Retry transient ModelSpace lookup failures on the newly created AutoCAD document and attempt cleanup if initialization fails.
- Added opt-in single-view rectangular plate linear checks from STEP and native DXF, with scoped missing, duplicate and override diagnostics in review_sheet.
- Added measured text envelopes and bounded outside placement for the same template. Diameter, thickness and tolerance dimensions remain outside the check.
- Fixed repeated failed STEP loads, missing fallback layout diagnostics, native curve preflight and local classifier failure isolation.

## [8.2.0] - 2026-12-27

- Shares DXF, PDF and STEP work within a single review. Adds conservative bore rays, clear hidden arcs, an explicit manual rib hatch plan, and a recording canvas for 21 portable macros.

### Included fixes from the 8.1.2 development milestone

- Adds conservative cross-bore checks, native MTEXT receipt validation, short-gap arc and arrow controls, and 24 isolated rule mutations.

## [8.1.1] - 2026-12-27

- Reject damaged DXF pairs, ambiguous dimensions, unsupported explicit units and external references. Read declared legacy code pages.
- Report unmapped active layers, unprintable outlines and sampled DXF/PDF registration and ink gaps. Preserve scoped coverage in batch summaries.
- Correct rotated PDF coordinates, viewport dimensions, clipped ends, coincident text, nominal checks, leader presets and plotted arrow directions.
- Avoid duplicate diameter glyphs in native TTF output. Compare declared spans with observed dimension chains.
- Match ByEntity OCG paths only to observed DXF roles, including separate contour and hidden layers. Exclude title frames from fallback print evidence.
- Guard uncertain bore terminations, check thin section regions at multiple offsets and improve CLI diagnostics.
- Add isolated integrity, rotation, chain and solid regression cases.

## [8.1.0] - 2026-12-26

- Added single-sheet JSON and interactive HTML reports with scoped checks, input fingerprints, and explicit evidence gaps.
- Added draft layer maps, comparison against sample DXFs, and manually confirmed export.
- Added hash-pinned local CAD corpus replay and a regression group for the review workflow.
- Shared normalized sheet data and PDF handles across the individual checks. Existing standalone commands remain available.

## [8.0.2] - 2026-12-26

- 阵列超限、递归深度超限和全局实体预算耗尽时中止核验，普通块也计入非零基点。
- 通孔检查与发布预检使用归一化几何。孔阵列、引线和通孔保留自动识别降级信息。
- 增加 `--layout-name`、矩形视口圆弧及折线裁剪、PDF 混合图层识别和未分类描边统计。
- AutoCAD 无法确认 PDFSHX 原值时禁止写入，设置或恢复失败会抛出异常。
- 零页 PDF 返回明确审核问题及零条未分类描边，修复异常退出。新增 21 项独立回归，包括块内孔圆的命令行与发布预检对照。

## [8.0.1] - 2026-12-25

纯提示词与文档体系精简重构版本，**底层 `scripts/*.py` 业务代码与回归测试逻辑零行为变更**。

### Changed
- **常规单零件出图上下文减负 56.3%**：默认必读组合（`SKILL.md` + `references/authoring.md` + `references/gb_standards_and_pitfalls.md`）总字节由 `48,317 B` 降至 `21,100 B`。
- **精简 `SKILL.md`**（`11,426 B` → `6,926 B`，`-39.4%`）：
  - YAML `description` 压缩至 `103` 字，聚焦核心触发场景；
  - 顶部新增 6 行「任务路由与禁读表」，避免日常单零件任务加载无关装配/题库/归档文档；
  - 合并重复的 PowerShell / Bash 长命令块为环境初始化 + 单张高频入口速查表与 3 条交付取证铁律。
- **重写 `references/gb_standards_and_pitfalls.md`**（`22,170 B` → `4,943 B`，`-77.7%`，保留原文件名确保跨文档链接 100% 兼容）：提炼为 9 领域生效国标/引擎参数速查表与 15 条模型必须主动决策的核心红线。
- **优化 `references/authoring.md`**（`14,721 B` → `9,231 B`，`-37.3%`）：补充 3 条实战高频执行纪律（标准两轮成图节奏、等轴测/参考草图独立细线层隔离、Windows 沙箱边界），并新增经 `hlr_dump.py` 源码核实的原生 JSON 消费示例（`p1`/`p2`、`center`/`radius`、`start_deg`/`end_deg`、`points` 与 `section["regions"]` → `d.hatch_polygon(...)`）。

### Added
- **新增按需归档 `references/pitfalls_archive.md`**：完整迁入原 53 条历史试绘排错记录（`#1`–`#53`），首行显式标注禁止日常出图/审图主动加载，仅在引擎维护或排查罕见异常时查阅。

### Fixed
- **消除三处内部文档规则冲突**：
  1. **统一字体与直径符口径**：全文档明确默认 `font_profile="gbt_shx"`（`GB_FS` = `gbenor.shx` + `gbcbig.shx`，`WidthFactor = 0.70`，`DIMENSION`/`MTEXT` 统一用 `%%c` 输出标准圆斜直径符 `⌀`），`font_profile="ttf_fangsong"`（`FangSong`，`WidthFactor = 0.707`，`MTEXT` 直径 `{\fgdt;n}`）仅作无 SHX 环境下的便携回退；同步对齐 `assembly_drawing_gbt.md` 与 `pitfalls_archive.md`。
  2. **对齐 `references/sheet_review.md` 归一化能力与剩余边界**：明确区分 `sheet_normalize.py` 自动处理的 Paper Space (`67=1`) + `VIEWPORT`、递归嵌套 `INSERT` 与 Model Space 放大图框，以及归一化后仍列入 `unhandled` 需另查的剩余边界（XREF、隐藏/冻结图层实体、未支持线型、带凸度多段线/复杂不可展开块、自定义字体样式）。
  3. **区分自绘交付 PDF 与第三方扁平 PDF 审图**：同步更新 `SKILL.md`、`authoring.md`、`sheet_review.md` 与 `release_preflight.md`——本引擎自绘正式交付 PDF 推荐由 AutoCAD `DWG To PDF.pc3` 保留 OCG 分层；审核第三方无 OCG 扁平 PDF 自动切入 `pdf_mode: "stroke_style_fallback"` 并显式上报。

---

## [8.0.0] - 2026-12-25

重大架构演进：将二维审图与交付门禁升级为**中立语义 Profile 驱动、支持 `--profile auto` 与第三方图纸自动归一化**的工程预检引擎，同时补齐任意单实体通用 STEP 提取链路，保持默认 `gb_skill` 预设 100% 向后兼容。

### Added
- **中立语义角色与自动推断（`scripts/drawing_profile.py`）**：
  - 定义 13 项规范语义角色，内置 `gb_skill`（默认）、`solidworks`、`caxa`、`autocad_iso` 预设与 `--map <profile.json>` 自定义映射；
  - 审图链 8 大脚本（`audit_gb_drawing.py`、`sheet_scan.py`、`visible_edges.py`、`direct_diameter.py`、`hole_projection.py`、`leader_check.py`、`pattern_projection.py`、`release_gate.py`）统一接入 `--profile` 与 `--map`；
  - 不依赖图层名的 `--profile auto` 启发式推断（兼容 `ByLayer`/`ByEntity`），低置信度自动降级 `PARTIAL_AUTO_PROFILE`，未命中角色显式上报 `unaudited_roles`。
- **无 OCG 扁平 PDF 回退（`pdf_mode: "stroke_style_fallback"`）**：在 `visible_edges.py`、`hole_projection.py`、`release_gate.py`、`section_review.py`、`audit_gb_drawing.py` 中自动区分分层与扁平 PDF，按线宽聚类与原生 PDF 虚线数组展开分离轮廓/虚线并排除图框边框。
- **第三方 CAD 结构归一化（`scripts/sheet_normalize.py`）**：纯标准库实现 Paper Space (`67=1`) + `VIEWPORT` 视口拼接裁剪、递归嵌套 `INSERT` 块展开（含镜像 `ARC` 修正、`DIMENSION` 匿名块更新与环路保护）及 Model Space 放大/平移图框归一化（消歧 `2×` A3 与 `1:1` A1）。
- **通用单实体 STEP 解析器（`scripts/brep_summary.py`、`scripts/hlr_dump.py`）**：
  - `brep_summary.py` 提取平面/站位/外圆弧/通孔与斜圆柱精确轴长，输出自描述 `radius_mm`/`diameter_mm`/`sweep_deg` 及 1:1 优先图幅比例建议；
  - `hlr_dump.py` 按第一角右手系导出原生 `line`/`circle`/`arc`/`polyline` 与双半空间布尔空腔剖面环（`kept_2d ∩ disc_2d`）。
- **新增 2 组离线回归（`regression_profile.py`、`regression_m2.py`）**：总回归扩展至 **18/18 组（403 项测试）**，无 OCP 核心回归 **13/13 组（211 项测试）**。

### Fixed
- 打通 DXF/PDF 文字压圆弧/孔圆/虚线/样条/块实体双重拦截，兼容 `PDFSHX=2` 不可见文字层与 PyMuPDF 1.x/2.x 大尺寸三次贝塞尔曲线隔离；
- 修复剖切短墙孤岛导致的“宽相等”误报、支持多段图号并与材料牌号（`Q235-A`/`QT450-10`）消歧；
- `gb_cad_engine.py`：`unified_roughness_corner()` 动态内缩防 A3 `Ra 12.5` 越框、`dim_diametric()` 朝向修正、全生命周期自动捕获与异常安全恢复 `PDFSHX`、兼容 `str | Path`；
- `dimension_layout.py`：`NO_LAYOUT` 输出结构化冲突明细；`render_inspection.py` 原生 `utf-8-sig` 兼容 Windows PowerShell 5.1 UTF-8 BOM；
- `step_views.py`/`turned_step.py`/`bore_probe.py` 对非模板实体输出结构化 JSON 指引。

---

## [7.9.0] - 2026-12-24

### Added
- **旋转剖、组合剖与自定义边界局部剖**（详见 [references/folded_sections.md](references/folded_sections.md)）：
  - 新增 `scripts/folded_sections.py`、`scripts/section_samples.py`、`scripts/section_sheet.py`、`scripts/section_print.py` 与 `scripts/regression_folded.py`；
  - 支持带轴向孔圆盘的旋转剖/组合剖与矩形板件任意简单边界局部剖，先用 STEP 校核剖面再按需通过 AutoCAD 生成原生 DWG/DXF/分层 PDF。
  - 快速试用命令（在仓库根目录安装 OCP 后于未占用目录执行，前两条无需 CAD）：
    ```bash
    python -B scripts/section_samples.py scratch/trial79
    python -B scripts/section_sheet.py scratch/trial79/N40.step --check
    # 仅在 Windows 且 AutoCAD 空闲时执行
    python -B scripts/section_sheet.py scratch/trial79/N40.step --draw scratch/trial79/run1 --code N40
    ```

### Fixed
- 收紧 PDF 纸面墨迹与矢量、`ANSI31` 剖面线、孔心点画线、箭头文字与粗轮廓一致性检查。

---

## [7.8.2] - 2026-12-23

### Added
- 开源初始发布：完整提供渐进式 `SKILL.md` 规范体系、AutoCAD COM 国标绘图引擎（`gb_cad_engine.py`）、二维审图与交付门禁（`audit_gb_drawing.py`、`release_gate.py`、`sheet_scan.py`）、STEP 投影与螺旋内螺纹校验、CAXA 字体互通（`caxa_bridge.py`）及全离线合成回归测试套件；
- 新增跨视图“宽相等”校验、`render_inspection.py --findings` 红框冲突总览与局部放大图、`install_skill.py` 跨平台安装器、`validate_repo.py` 静态校验器、延迟 COM 导入及 GitHub Actions 双平台 CI。

### Fixed
- 修复 Windows 8.3 短路径环境下路径解析与临时目录测试兼容问题；
- 固定 Open CASCADE 可选依赖版本区间 `cadquery-ocp-novtk>=7.9,<8.0`。
