# 从 STEP 到受检样图

## 先选出口

本页为原三视图与通孔板路径。遇到轴类、六角头、盲孔、阶梯孔、开口圆弧或装配时，按 [特征提取和小装配](feature_workflow.md) 继续处理。此页的 MANUAL 与 PROJECTION_ONLY 只表示当前模板未覆盖。

- 只需快速看实体或方向不明时，用 [step_atlas.py](../scripts/step_atlas.py) 一次生成三视图 PDF 和同名 JSON。每个有效单实体按第一角投影摆放，主视沿 +Y，俯视沿 −Z，左视沿 +X。各件各自缩放，保留原文件名、SHA256、视图外包误差、页号和格号。隐藏线按可见线去重。曲线离散弦差目标取 0.01 mm 与最长边的万分之一两者中较小者。预览不供量图或制造使用。
- JSON 的 CANDIDATE 表示几何和版面符合当前模板，可继续尝试标注。PROJECTION_ONLY 仅供核对方向和遮挡。MANUAL 跳转人工复核。多实体先核对装配结构与视图需求，不自动拆开。单件遇到新孔型、圆角、外圆、未知拓扑或非轴对齐特征时，保留投影并记录原因。
- 只抽查一个模型，用 [step_views.py](../scripts/step_views.py)。此入口输出拟标注的几何，不写图。确认 STEP 单位换算后的毫米值和坐标轴。按圆柱轴线、半径与轴向范围合并半圆面，另核对 HLR 完整圆、孔壁遮挡、真实体积。隐藏轮廓需同时查 HCompound 和 OutLineHCompound。没有全部通过则不给该件套用自动尺寸。
- 本轮支持的自动出图为矩形单排等径通孔板、单孔水平安装片和带四孔法兰的直槽导轨。图幅及尺寸范围见 [solid_sheets.py](../scripts/solid_sheets.py)。训练图纸选 A4 或 A3、1∶1 或 2∶1。所有图框都按纸面 1∶1 打印。零件名、材料、公差、表面要求、基准与工艺必须另向设计依据核对。
- 现有任意来源图，先走 [图纸识别](sheet_review.md) 和 [特征复核](feature_checks.md)。下述尺寸绑定只适用于已登记坐标和受支持基准集，缺来源或缺注册条件时不给完整性结论。

## 本机用法

本机 Python 3.12 依赖 PyMuPDF、Shapely、NumPy，操作 AutoCAD 另需 pywin32。STEP 依赖及解释器见 [环境说明](../SKILL.md)。仅在当前进程加入专用目录，不要求修改系统配置。下面先将 $s 设为本 Skill 根目录，在空闲的训练目录选择新文件名。

```powershell
# 先按 SKILL.md 的环境说明设置 $py 和可选的 GB_OCP_DIR
$s = '<path-to-this-skill>'; $src = "$s/scripts"
$in = '<your-step-dir>'
& $py -B "$src/step_atlas.py" $in './runs/projection_preview.pdf'
$part = Join-Path $in '<part>.STEP'
& $py -B "$src/step_views.py" $part
& $py -B "$src/regression_step.py"
```

## 受控重绘与复核

[solid_native.py](../scripts/solid_native.py) 只在无其他 AutoCAD 进程时运行，需要本机 AutoCAD 2026。使用新的独立训练目录。先确定来源、图号、当前 SHA256，用实际文件生成任务。已有输出目录会拒绝运行。N18 保留给原生断面练习，N19 保留给故障注入，常规制图不用这两个号。

```powershell
$run = New-Item -ItemType Directory -Path './runs/solid_trial' -ErrorAction Stop
$inputFile = (Resolve-Path -LiteralPath $part).Path
$hash = (Get-FileHash -LiteralPath $inputFile -Algorithm SHA256).Hash.ToLowerInvariant()
$job = @{run='run1'; sources=@{N30=@{file=$inputFile; sha256=$hash}}}
$job | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$run/job.json" -Encoding utf8
& $py -B "$src/solid_native.py" "$run/job.json"
& $py -B "$src/solid_readback.py" "$run/run1" N30 $inputFile
```

作业在新目录生成 DWG、DXF、PDF、模型提取 JSON、只读回执和复核结果。每次创建空白文档，保存后重新只读打开，恢复 PDFSHX。若出现异常，先检查本轮回执和实际打开的文档，不结束已有会话。修订先保留失败件，再用新的 run 编号。只读复查可单独运行 [solid_readback.py](../scripts/solid_readback.py)。返回码 0 表示指定范围通过，1 表示需复核，2 表示依据或解析不足。其他异常也按未验证处理。

## 切面和后方轮廓分开核对

1. 导轨由孔排确定剖切位置。先做真实平面求交，闭合后用三维点分类确定填充区。独立保留背向实体并消隐投影。材料面积同时和布尔截面、截面特征尺寸复算值核对，另查投影是否包含全部剖切边。实体后方可见边仍画实线，孔隙不填。切面只支持当前方向的直线边界，不能用弦代替未知弧。
2. N18 是原生三维断面练习。仅对已核指纹的副本执行 SectionSolid。按斜孔和横孔相交轴求两张断面，另取倾斜面及过球心的断面。每张断面含材料与孔洞，另按独立解析实体求交 72 条线，比较端点、周长、面积和实际填充。标为 PASS_SECTION 的范围限于这些断面，不含剖切后方可见边和尺寸。
3. 对照图使用 DXF 填充环对比位置与对称差，DWG 原生 Area 复读，PDF 查看孔内空白、相贯位置和后缘。采样和离散弦差均是验证参数，不能当成零件公差。遇未覆盖的肋、阶梯转折或圆弧切面，参阅 [剖视决策](view_decisions.md) 和 [截面重建](sections_and_layout.md)。

## 尺寸检查的含义

[dimension_network.py](../scripts/dimension_network.py) 接收独立的设计约束和量取记录。每个记录有 id、axis、a、b、value。value 为从 a 到 b 的有符号距离，实测记录还必须给出布尔 reference。每个轴向独立建图，基准对跨视图共享。不同孔组应分配不同的直径轴名。二维图纸不明时，不把近似等值当成相同基准。

- 保持所有必要节点可沿有效尺寸链连接。缺边导致不可解即 missing。允许改用等效基准链，另核对设计指定的直接尺寸及公差链。
- 同一基准对重复或反测归 duplicates。已有链可以推出的新闭环归 redundant。顺序决定标出哪个闭环尺寸，删改前检查整条链。不同基准上的同数值不算重复。带括号的参考尺寸校值但不贡献秩。
- 错值、未知轴、断开的来源、重写文字、缺匿名块、实际锚点悬空或 DWG 与 DXF 不符均拦截。按 0.01 mm 作本轮数值比对，另查 PDF 箭头及线段的纸面 0.20 mm 容差。图面复核核对图层、可见边和孔壁，不将标题栏文字或说明计为制造尺寸。
- 直接标同径孔组时，当前 AutoCAD 样式的直径对象自动加直径符号。原生动态覆盖用 `4×<>`，检查匿名块必须恰有一个直径符号。示例目标 `[154,161,6.6,4]` 代表纸面孔心、真实直径和组内数量。再看 [直径检查器](../scripts/direct_diameter.py) 的实体、匿名块和打印双箭头。孔组数由实际孔口数量核对。
- PASS_GEOMETRY 仅说明已声明的几何关系、选定的版面检查和直接标径通过。仍需审查工艺、加工基准、功能配合、形位公差、粗糙度及装配可制造性。
