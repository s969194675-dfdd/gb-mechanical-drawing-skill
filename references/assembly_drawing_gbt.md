# GB/T Mechanical Assembly Drawing (`装配图`) Specification & DRC Playbook

> 本仓库模板与历史试绘经验。下文中的标准编号用于检索。区分标准原文、项目约定、设计假设及脚本参数。未经核对的版本、布局间距、字体方案、填充比例和建议选件不得表述为国标强制要求。发布范围见 [发布预检](release_preflight.md)。

## 1. Core GB/T Assembly Drawing Rules

### 1.1 View Selection, Simplification & Special Conventions (`GB/T 4458.1` / `GB/T 4458.6-2002`)
- **Minimal Sufficient Views (Anti-Clutter Rule)**: Express working principle, primary assembly relationships, and overall envelope using the **cleanest possible orthographic views** (typically Front + Top + Left in strict **First-Angle projection**: Top below Front, Left to the RIGHT of Front).
  - **NEVER** clutter an assembly sheet with redundant isometric views, multiple full-machine posture copies, or text-heavy mini-section subplots unless a specific hidden mating interface genuinely requires a local section.
  - **NEVER** label standard projected views with `"主视图"` / `"俯视图"` / `"左视图"` captions (`GB/T 4458.1`).
- **Contact & Clearance Surfaces**: Two contacting/mating parts share **one single thick contour line**; non-contacting parallel surfaces with clearance show **two distinct lines**.
- **Adjacent-Part Hatching (`GB/T 4457.5-2013`)**:
  - Adjacent cut parts MUST have **opposite 45° hatch directions** (`+45°` vs `-45°`) or distinctly different spacing.
  - The **same part** keeps identical hatch angle & spacing across all views.
- **Solid Shafts & Standard Fasteners Unsectioned**: Longitudinal sections through axes of solid shafts, pins, keys, bolts, nuts, washers, rolling balls, and standard motors/actuators MUST remain **unsectioned** (show outer silhouette, zero hatch).
- **Phantom Motion Limits (`GB/T 4458.1`)**: Express extreme motion positions (e.g., `15°` tilt limit) or adjacent external interfaces using **`05_细双点画线_假想` (`PHANTOM2`)** overlaid cleanly on the working-position view—not separate full-machine duplicate views.
- **Preferred Scale & Sheet Utilization (`GB/T 14690-1993`)**: Choose a preferred reduction scale (`1:2`, `1:5`, `1:10`, `1:20`) so the assembly views occupy **~55–75%** of the usable drawing area with balanced margins for dimensions, item balloons, BOM, title block, and technical notes.

### 1.2 Item Numbers & Leaders (`GB/T 4458.2-2003`)
- **Strict 1-to-1 BOM Parity**: Every numbered part/sub-assembly on the drawing MUST match an entry in `明细栏` (`BOM`), and every `明细栏` row MUST be called out at least once on the drawing (zero orphan balloons, zero uncalled BOM rows). Identical parts share one item number.
- **Uniform Style & Larger Font Size**:
  - Choose **ONE** style across the whole sheet: either **horizontal thin reference shelf (`水平细实线基准线`)** with item number above it (recommended for clean industrial drawings) OR thin circle (`Ø8–10 mm` on A0/A1).
  - **Mandatory Height Rule**: Item number text height MUST be **1–2 GB font grades LARGER** than dimension text height (e.g., A0/A1 dimensions `3.5 mm` → item numbers **`5.0 mm` or `7.0 mm`**; NEVER equal to dimension height!).
- **Leader Terminations**:
  - **Filled dot (`•`, `Ø1.2–1.5 mm`)** placed strictly **inside** the visible contour of solid/normal parts.
  - **Arrowhead** ONLY when pointing to thin sheets, gaskets, seals, or blackened thin sections where a dot cannot fit inside.
- **Routing & Arrangement**:
  - Leaders **MUST NEVER intersect** each other, may bend **at most once**, and must NOT run parallel to hatch lines.
  - Arrange item numbers neatly along **horizontal and/or vertical alignment lines** around the views in **clockwise (or counter-clockwise) sequential order** (`1, 2, 3, ...`).
  - Use a **common leader (`公共指引线`)** for stacked fastener groups (bolt + washer + nut) to keep the sheet uncluttered.

### 1.3 Standard Title Block (`GB/T 10609.1-2008`) & Parts List / BOM (`GB/T 10609.2-2009`)
- **A0 / A1 / A2 Standard Title Block (`180 × 56 mm`)**:
  - Fixed total width **`180 mm`**, total height **`56 mm`**, anchored flush at bottom-right inner frame corner (`(1179, 10)` on A0; `(831, 10)` on A1).
  - Outer border & main zone dividers = thick `0.50 mm` (`11_图框与标题栏_粗`); interior grid lines = thin `0.25 mm` (`12_图框与标题栏_细`).
  - Standard layout (left to right):
    - Revision & sign-off zone (`10 + 10 + 12 + 18 + 16 + 16 = 82 mm` or standard `80 mm` sign-off grid: `标记/处数/分区/更改文件号/签名/年月日` + `设计/校对/审核/工艺/标准化/批准`)
    - Technical metadata zone (`50 mm`: `材料标记`, `阶段标记`, `重量`, `比例`, `共 X 张 / 第 X 张`, ISO 128-3 first-angle projection symbol)
    - Identification zone (`50 mm`: `单位/项目名称`, `图样名称`, `图样代号`)
  - **100% Single `GB_FS` Long-FangSong Font** (default `gbt_shx`: `gbenor.shx` + `gbcbig.shx`, `WidthFactor = 0.70`; portable fallback `ttf_fangsong`: `FangSong`, `WidthFactor = 0.707`) — ZERO `Microsoft YaHei`, ZERO `TXT`, ZERO floating text outside the title block border!
- **Standard Parts List / BOM (`明细栏`, `GB/T 10609.2-2009`)**:
  - Fixed total width **`180 mm`**, seated directly on top of the `180×56 mm` title block (exact flush left/right alignment). If too tall vertically, continue in an adjacent `180 mm` column immediately to the LEFT of the title block.
  - **Filled Bottom-Up**: Column header sits at the bottom right above the title block; Item `#1` starts immediately above the header and increments upward (`#1, #2, #3, ...`).
  - **Lineweights**: Outer left border & bottom divider = thick `0.50 mm`; **top horizontal border and all internal dividers = thin `0.25 mm`** (so rows can be appended upward).
  - **Standard Columns (Total = `180 mm`, Row height = `7 mm` or `8 mm`)**:
    - Full 7-column form: `序号(8) | 代号(42) | 名称(42) | 数量(10) | 材料(26) | 单重/质量(14) | 备注(38)` = `180 mm`
    - Clean 6-column form (when mass is TBD/assembly-level): `序号(10) | 代号(40) | 名称(48) | 数量(10) | 材料(28) | 备注(44)` = `180 mm`
  - **NO Duplicate Side-Tables**: Never stack a second unformatted "index table" above the BOM. Standard/purchased parts and custom parts belong cleanly in the single unified `明细栏` (distinguished by `代号` = drawing no. vs standard/model no., and `备注` = `自制`/`外购`/`标准件`).

### 1.4 Four-Category Assembly Dimensions (`装配图四大尺寸`)
Unlike part drawings, an assembly drawing MUST NOT repeat every machining dimension; instead it MUST clearly state the **four engineering dimension categories**:
1. **外形总尺寸 (Overall Envelope)**: Real solid dimensions (NOT all wrapped in reference parentheses!) giving total length × total width × total height (plus major rotating envelope diameter).
2. **安装尺寸 (Installation / Mounting)**: Footprint mounting hole spacing, anchor bolt pattern, or interface mounting height required to install the machine onto its foundation/frame.
3. **装配尺寸 (Assembly / Mating & Positioning)**: Key shaft/hole mating fits (e.g., `φ12 H7/h8`, `φ15 H7/k6`), drive center distances (e.g., belt center distance), and critical working clearances — **ONLY** when verified against authoritative 3D/part-drawing data (never fabricated!).
4. **性能/规格尺寸 (Performance / Specification)**: Core functional parameters (e.g., sieve aperture/diameter, tilt stroke angle `0°–15°`, indexing stations), placed on the view or concisely in `技术要求`.

### 1.5 Technical Requirements (`技术要求`)
- Placed cleanly in open whitespace (typically top-right above BOM or bottom-left beside views) using standard GB/T height (`5.0 mm` title / `3.5 mm` body on A0/A1).
- Concise numbered engineering clauses ONLY: (1) assembly cleaning & deburring, (2) bearing/drive alignment & belt tension check, (3) fastener torque & anti-loosening, (4) motion/limit-switch/interlock functional test, (5) painting/anti-rust & food-grade stainless handling.
- **BANNED**: Colloquial project notes, internal CAD/display disclaimers (`"轮廓按展示装配只读投影"`, `"展示用安装区"`), obsolete part lists, or paragraphs duplicated under subplots.

---

## 2. Gate-Based Assembly DRC Checklist (Adopted from `mechanical-drafting-gbt`)

装配序号按[引线链和视图块](projection_probes.md)复核，带源几何证据时另查紧固件投影落点，其余序号逐项确认实际归属。

以下是人工和脚本共同检查的项目。自动检查只覆盖其中部分，逐项记录依据及缺项。
1. **Gate 0 — Authority & Scope (`DELIVERABLE_SCOPE_IDENTITY`)**: Confirm exact authoritative 3D projection source (`projection_manifest.json`), active part drawing revision (e.g., `GB-P01`–`P12`), and paper/scale choice (`A0 1:5` or `A1 1:10`).
2. **Gate 1 — Representation & Layer/Font Purity (`GBT_CHINESE_TEXT_RENDER` / `GBT_TITLE_BLOCK_LAYOUT`)**:
   - **Zero entities on Layer `0`** (including `INSERT` view blocks — place view blocks on `01_粗实线_轮廓` and enforce strict **2∶1** `0.50 / 0.25 mm` lineweights!).
   - **Single `GB_FS` Long-FangSong font** (default `gbt_shx` `WidthFactor = 0.70`, `%%c` in both `DIMENSION` and `MTEXT`; portable fallback `ttf_fangsong` `0.707` + `{\fgdt;n}`), standard GB/T heights (`{3.5, 5.0, 7.0, 10.0}` on A0/A1), zero Latin `Ø`, ASCII `-`.
3. **Gate 2 — View Source & Projection Consistency (`VIEW_SOURCE_CONSISTENCY` / `GBT_PROJECTION_METHOD`)**:
   - Front, Top, Left views originate from the exact same authoritative 3D CAD projection set, scaled identically (`1:5` or `1:10`), strictly aligned in First-Angle projection, matching the ISO first-angle symbol in the title block.
4. **Gate 3 — Balloon & BOM Parity (`GB/T 4458.2-2003` / `GB/T 10609.2-2009`)**:
   - Automated in `audit_gb_drawing.py` (`--mode assembly` or auto-detected): verifies exact 1-to-1 bijection between `13_装配序号` item numbers and BOM rows, `材料` column header presence, balloon text height `≥ 5.0 mm` (1–2 grades larger than `3.5 mm` dims), zero interior leader-segment crossings, and zero view/dimension/annotation invasion into the Title Block or BOM zone. Use `item_leader_common_gb4458()` for stacked fastener groups (`公共指引线`).
5. **Gate 4 — Four-Category Dimensions & Zero Occlusion (`GB/T 4458.4` 4.4.4)**:
   - Manually verify applicability of the four assembly dimension categories against real geometry (`PLOT_SCALE_CONSISTENCY`, using `fmt_fit()` for mating fits); combine printed inspection with PDF vector checks and aim for **0 line-through-digit**, **0 line-through-letter**, **0 text-vs-text overlap**, and **0 inner-frame border overflows**.
6. **Gate 5 — Full-Sheet + Zoomed Visual Sign-Off (`FINAL_VISUAL_INTEGRITY`)**:
   - Export 1∶1 monochrome PDF (`monochrome.ctb`), verify MediaBox (`A0/A1/A2/A3`), run `scripts/render_inspection.py <drawing.pdf>` to render full sheet + zoomed crops (title block, BOM, balloon clusters, tight view corners) and visually inspect every image via `read_file`.
