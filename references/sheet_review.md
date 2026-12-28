# 图面识别、全图冲突和独立评分

## 怎样选入口

- 拿到项目 DXF 与同名打印 PDF，先用 [sheet_scan.py](../scripts/sheet_scan.py) 识别图号（支持多段图号如 `AB-C-01`）、纸张、图框、标题栏、明细栏和候选视图区。默认 `--profile gb_skill` 对应本引擎 13 层；第三方图纸可用 `--profile auto`（不依赖图层名，按实体类型/线型/线宽与图框几何自动推断，低置信度降级 `PARTIAL_AUTO_PROFILE`）、预置 `solidworks|caxa|autocad_iso` 或 `--map <profile.json>` 映射至 13 个规范语义角色（见 [drawing_profile.py](../scripts/drawing_profile.py)）。自绘正式交付 PDF 推荐由 AutoCAD `DWG To PDF.pc3` 保留 OCG 分层；审核第三方无 OCG 扁平 PDF 时自动切入显式回退（`pdf_mode: "stroke_style_fallback"`）。第三方结构由 [sheet_normalize.py](../scripts/sheet_normalize.py) 自动归一化（详见下方“归一化范围与剩余边界”）。未命中实体的角色显式列于 `unaudited_roles`，绝不静默通过。纯扫描件另行处理。
- 执行已有版本的交付核对，继续用 [原发布预检](release_preflight.md)（同样支持 `--profile`/`--map`）。全图几何扫描不替代引线归属与人工目检。
- 改图前用 `--layout` 读取候选视图框和既有文字区，确认后再送入 [联合排布](native_sheet.md)。`render_inspection.py --findings` 使用 `utf-8-sig` 原生兼容 PowerShell 5.1 UTF-8 BOM。

## 命令

将 $s 设为本 Skill 根目录（见 SKILL.md），Python 3.11+，需要 PyMuPDF、Shapely 2、NumPy。含普通 B 样条时另需 SciPy。回放检查不启动 AutoCAD。

```powershell
$s = "<path-to-this-skill>"
$d = "<your-drawings-dir>"
$n = "<your-native-samples-dir>"
python -B "$s/scripts/sheet_scan.py" $d --summary [--profile gb_skill|solidworks|caxa|autocad_iso|auto | --map custom.json]
python -B "$s/scripts/sheet_normalize.py" $dxf
# 已有单张原生三件套时可先用 native_receipt.py 采集，详见 review_sheet.md
python -B "$s/scripts/sheet_scan.py" $n --native-receipt "$n/native_readback.json"
python -B "$s/scripts/sheet_scan.py" $dxf --layout --html $newHtml
# 导出带红框与编号的整页及局部放大 PNG（原生兼容 UTF-8 BOM）
python -B "$s/scripts/sheet_scan.py" $dxf | Set-Content -Encoding utf8 "$outDir/scan.json"
python -B "$s/scripts/render_inspection.py" $pdf --out-dir "$outDir/png" --findings "$outDir/scan.json"
python -B "$s/scripts/regression_scan.py"
python -B "$s/scripts/regression_profile.py"
python -B "$s/scripts/regression_m2.py"
```

$newHtml 指向一个不存在的 HTML 文件。非零退出也可能已正常出具报告。退出 0 表示本次规则未命中，1 表示需要复核或有未覆盖对象，2 表示缺证或输入错误。先看 states、unhandled、findings，再看坐标、文字和实体句柄。句柄中斜线前为原标注或插入块，斜线后为内部实体。重合线应结合 segments_mm 和 overlap_mm 复查，打印图中可能只看见一根线。

## 检查了什么

| 规则 | 依据 |
|---|---|
| TEXT_TEXT | 文字范围内缩后内部重叠 |
| TEXT_LINE | 文字内部有可见线段通过，包括尺寸界线及视图轮廓 |
| CROSS | 不同标注的尺寸线或引线在内部相交，不把端点相接当交叉 |
| OVERLAP | 不同标注线共线重叠超过 0.15 mm |
| ZONE | 标注、文字或视图线侵入标题栏、明细栏。栏内模板字段仍参加文字互检 |
| FRAME | 所查标注、文字或视图线越出内图框 |

按纸面左下角坐标定位。文字和栏区检查默认内缩 0.15 mm，是项目诊断阈值。调用[几何内核](../scripts/collision_index.py)可调整。点划线、虚线按完整路径检查，线宽与实际笔画间隙须对照打印局部。PDF 核对图幅和标题栏图号，报告截取关闭批注的实际打印局部，不据此宣称逐笔画一致。

- **归一化范围与剩余边界**：
  - 多个纸空间布局须传 `--layout-name "布局名"`，组码 410 用于区分图页。核对同名 PDF 对应所选页。`sheet_scan --layout` 只输出图面区域，两选项可并用。
  - 矩形视口裁剪直线、直段轻量多段线、圆及圆弧。非矩形裁剪、透视、非正向视口、按视口冻结图层或无法可靠裁剪的对象需另行核验。阵列超过 256 单元、嵌套超过 16 层或展开实体超过 100000 时停止，保留原因，不得按已通过处理。
  - `mixed_ocg` 对有层描边使用语义映射，对无层描边使用线宽和虚线规则。基础审核和发布预检的 `unclassified_strokes` 统计未分类描边，需结合图面判断。孔阵、引线、通孔检查在 `PARTIAL_AUTO_PROFILE` 下返回非零，补充映射后复查。
  - **已由 `sheet_normalize.py` 自动归一化处理**：Paper Space（`67=1`）+ `VIEWPORT` 视口拼接与裁剪、递归嵌套 `INSERT` 块展开（含平移/旋转/镜像/缩放/阵列/块基点/层-0 与 `BYBLOCK` 继承）以及 Model Space 放大/平移图框归一化至 1∶1 纸面 mm，归一化后与模型空间 `MTEXT`、直线、圆、圆弧、直段轻量多段线、直角或角度尺寸匿名块及普通非有理样条一同进入检测。标题栏投影符号须满足同心圆与中心线关系才排除；尺寸界线允许正常交叉，仍查压字与越界；填充内部线、实心箭头三角形、表格模板边线不参加全部两两检测。
  - **归一化后仍列入 `unhandled` 或需另查的剩余边界**：外部参照（XREF）、隐藏/冻结图层及显式不可见实体、未支持线型、带凸度（bulge）多段线或无法展开的特殊块，以及任意自定义字体样式。
- 原生文字范围可用时优先提供可信回执。每个 sheets 项包含 code（如 N06）、readonly_reopen、sha256 文件名映射和 labels 句柄映射。labels 为打开原生图后对模型空间 AcDbMText 调用 GetBoundingBox 得到的 [左,下,右,上]。要求 DWG、DXF、PDF 指纹和文字句柄集合均匹配。匿名尺寸块内文字仍按 SHX 估算。没有回执时按实际附着点、旋转、叠排上下偏差和转义字符估计范围，单独复核临界位置。
- 空间索引减少远隔对象比较。视图框由粗实线轮廓邻接和嵌套关系估计。首选单图复查，复查通过后再整批扫描。遗漏或错分视图的风险在局部图、断开视图和分离细节处更高。

## 新一轮盲测

[blind_review.py](../scripts/blind_review.py) 将生成、作答、评分拆分。每次生成新目录。先在评分端留存 commitment.json 的题面和答案 SHA256，向全新作答会话仅提供 public/cases.json。答案键保留在 private，不能和模型共用可读工作目录。保留第一份完整提交的原文和指纹。不要用试题调整规则后覆盖首测分数。

```powershell
python -B "$s/scripts/blind_review.py" make $newBatch
python -B "$s/scripts/blind_review.py" make $newDenseBatch --dense
python -B "$s/scripts/blind_review.py" predict "$newBatch/public/cases.json" | Set-Content -Encoding utf8 $answers
python -B "$s/scripts/blind_review.py" grade $newBatch $answers
```

- 默认题按预设事件生成，含无冲突对照。--dense 每题七个对象，使用有理数裁剪和整数方向判定生成独立答案，不调用被测的几何内核。生成后由评分方另行保管指纹，避免题面、键和记录一起被修改。
- 逐题答案为 [规则, 实体甲, 实体乙] 列表，FRAME 的乙为空字符串。两实体的顺序不影响评分。规则及对象对均正确且没有额外事件才计整题正确。空列表表示明确判断无冲突。漏答标为 INCOMPLETE，不把漏答的无冲突题计为通过。重复键、未知题号、重复对象对和失配题本拒绝评分。
- 分开报告整题正确数、无冲突题正确数、漏答、事件精确率、召回率及 F1。grade 仅全部答对时返回 0。没有预测事件或没有正例时，对应比率可能无定义。已公开测试材料只作回归。几何题反映给定对象后的判断能力，不能换算为从零绘制整图的正确率。

