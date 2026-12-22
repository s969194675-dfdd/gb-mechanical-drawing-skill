# 图面识别、全图冲突和独立评分

## 怎样选入口

- 拿到项目 DXF 与同名打印 PDF，先用 [sheet_scan.py](../scripts/sheet_scan.py) 识别图号、纸张、图框、标题栏、明细栏和候选视图区。输入可以是一张 DXF 或只含待查图纸的平铺目录。无需事先给出图号清单。适用本模板的模型空间成图、毫米坐标及 GB 图层约定。纯 PDF、扫描件、任意 CAD 模板另行处理。
- 执行已有版本的交付核对，继续用[原发布预检](release_preflight.md)。原落点归属和图模尺寸独立报告。全图几何扫描不会判断一根引线指向哪个零件。
- 改图前用 --layout 读取候选视图框和既有文字区。先确认视图区分组、需要保留的标注和未覆盖对象，再送入[联合排布](native_sheet.md)。不要把将重排的文字当成固定障碍重复加入。自动识别的框不能直接当作投影关系。

## 命令

将 $s 设为本 Skill 根目录（见 SKILL.md），Python 3.11+，需要 PyMuPDF、Shapely 2、NumPy。含普通 B 样条时另需 SciPy。回放检查不启动 AutoCAD。

```powershell
$s = "<path-to-this-skill>"
$d = "<your-drawings-dir>"
$n = "<your-native-samples-dir>"
python -B "$s/scripts/sheet_scan.py" $d --summary
python -B "$s/scripts/sheet_scan.py" $n --native-receipt "$n/native_readback.json"
python -B "$s/scripts/sheet_scan.py" $dxf --layout --html $newHtml
# 需要直接交给视觉模型或人工按编号复核时，导出带红框与编号的整页及局部放大 PNG
python -B "$s/scripts/sheet_scan.py" $dxf | Set-Content -Encoding utf8 "$outDir/scan.json"
python -B "$s/scripts/render_inspection.py" $pdf --out-dir "$outDir/png" --findings "$outDir/scan.json"
python -B "$s/scripts/regression_scan.py"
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

- 解析模型空间 MTEXT、直线、圆、圆弧、直段轻量多段线、直角或角度尺寸的匿名块图形、项目中无旋转单层插入块及普通非有理样条。标题栏投影符号必须满足同心圆和中心线关系才排除。尺寸界线允许正常交叉，仍检查压字与越界。填充内部线、实心箭头三角形、表格模板边线等不参加全部两两检测。隐藏或图纸空间实体、不支持的线型及部分块会列入 unhandled。复杂块基点、嵌套、外部参照、任意字体样式和实体可见性需另查。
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

