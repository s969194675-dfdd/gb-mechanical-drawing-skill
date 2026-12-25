# 回转件、混合孔和小装配

先读取原模型，确认单位、设计坐标系及任务目的。全目录先用 [三视图入口](step_workflow.md) 了解方向，再按以下条件决定要不要自动标注。所有训练图都在新的工作目录中生成。旧定稿、装配、提交包和原始 STEP 只读。

## 入口与范围

| 任务 | 入口 | 可下结论的范围 |
|---|---|---|
| 通用单实体全特征/投影 | [brep_summary.py](../scripts/brep_summary.py)、[hlr_dump.py](../scripts/hlr_dump.py) | 任意单实体平面/站位/外圆弧/通孔/局部圆柱壁与原生 `line`/`circle`/`arc` 投影及单平面剖切 |
| 单实体特征分流 | [feature_inventory.py](../scripts/feature_inventory.py) | 单件或目录的几何检查，缺支持的特征保留在 review 中。多实体改用下方装配入口 |
| 阶梯轴、平垫圈及六角端 | [turned_step.py](../scripts/turned_step.py)（支持 CLI）、[axis_profile.py](../scripts/axis_profile.py) | 正交轴向的完整圆柱内外壁、相邻台阶和过轴截面；非回转件返回结构化 JSON |
| 交错孔、盲孔和阶梯孔 | [bore_probe.py](../scripts/bore_probe.py)、[bore_stack.py](../scripts/bore_stack.py) | 局部孔壁、开口端、截面和相邻轴段（含自描述 `diameter_mm`/`stage_details`/`angle_deg`） |
| 圆弧开口和局部剖切 | [curved_cut.py](../scripts/curved_cut.py)、[mixed_step.py](../scripts/mixed_step.py)、[bore_details.py](../scripts/bore_details.py) | 在支持的模板中生成圆弧剖面、孔位和孔型断面。任意曲面或筋板仍要专项检查 |
| 实例、代号和数量 | [product_tree.py](../scripts/product_tree.py)、[instance_bom.py](../scripts/instance_bom.py) | 读取单根产品树，将局部坐标逐级变换到装配坐标。叶节点应各含一个实体。代号为本次 STEP 导入的定义标识 |
| 装配遮挡和接口 | [group_step.py](../scripts/group_step.py)、[interface_probe.py](../scripts/interface_probe.py) | 小装配的可见边、序号落点和几何接触。距离与共轴圆柱差仅为候选关系。装配规则见[原生模板](assembly_drawing_gbt.md) |

### 检查命令

先将 $s 设为本 Skill 根目录（见 SKILL.md），使用 Python 3.12，Open CASCADE、PyMuPDF、Shapely、NumPy 和 AutoCAD COM 依赖与 [实体流程](step_workflow.md) 相同。命令行的 PYTHONPATH 只用于当前进程。下列查询均不写入原件。

```powershell
# 先按 SKILL.md 的环境说明设置 $py 和可选的 GB_OCP_DIR
$s = '<path-to-this-skill>'; $src = "$s/scripts"
$base = '<your-step-dir>'
$part = Join-Path $base '<part>.STEP'
& $py -B "$src/feature_inventory.py" $part
& $py -B "$src/bore_probe.py" $part
& $py -B "$src/product_tree.py" (Join-Path $base '<assembly>.STEP') --contacts
& $py -B "$src/regression_feature.py"
```

对数十至数百实例的装配，先只查产品树。加 --contacts 会对每一对实例求最小距离，在接近零距离时再求共同体积，计算量随实例数平方增加。不要把候选的近轴孔、接触或简单包络面当成装配约束、螺纹配合、公差合格或运动保证。

## 原生训练图

[feature_native.py](../scripts/feature_native.py) 在本机无其他 AutoCAD 进程时启动专用隐藏会话，要求全新的 run 编号。选定模板后运行，生成 DWG、DXF、PDF 和 readback 回执。重新复核只需 [feature_review.py](../scripts/feature_review.py)。无匹配模板时中止自动落图，保留几何信息供人工排图。把未验证与已知不符分开报告。

```powershell
$dir = New-Item -ItemType Directory -Path './runs/feature_trial' -ErrorAction Stop
$p = (Resolve-Path -LiteralPath $part).Path
$sha = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant()
$job = @{run='run1'; sources=@{N31=@{file=$p;sha256=$sha;family='bores'}}}
$job | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath "$dir/job.json" -Encoding utf8
& $py -B "$src/feature_native.py" "$dir/job.json"
& $py -B "$src/feature_review.py" "$dir/job.json"
```

- axis 适用于当前图幅能排下的单段环及最多三段外圆轴。先校验同轴和完整角跨度，再用圆环体积及独立切面比对。等径重复段合并标径，长度与直径使用不同基准。六角头、交叉钻孔或键槽必须额外表达。
- bores 适用于双肋三孔板、两安装孔拱形上盖。先看观察方向，再从完整圆口与隐藏孔壁交叉验证。上盖的内外圆弧保留原生 ARC 和 R 标注，断面填充采用 0.0004 mm 弦差目标离散轮廓，并保留切面之外的可见后缘。高密度填充遇原生面积不可读时，先重生成，再核对原生面积和 DXF 环，失败则不签发。
- details 从正 Y 端开口的轴向盲孔及低端扩孔的阶梯通孔取局部断面。当前样式为两类盲孔加一种阶梯孔。各类型逐孔比较局部截面面积，检查左右两侧，再取一处展示。窗口切边不能用来推断零件实际外形。原始孔位、轴段和开口方向以单图模型记录为准。
- assembly 使用第一角投影、可见轮廓、A1 图幅和 2∶1 比例。只在当前包络、最多 12 个实例且不超过 7 行明细时尝试。多实体投影仅作几何复核，曲线离散目标 0.002 mm。按定义分组，不合并仅同名的不同件。每个序号用一个代表实例，必须能从该方向看到目标。落点中心和圆周各方向共九次射线求交，检查明细单元格、数量、引线、圆点及图上序号。共轴候选仍需核实角域、轴向范围、配合性质和设计意图。

## 后续复查

用实际回执核对每张图，不把未检测的孔组、剖视、接触或图面规则记为合格。除实体几何外，需另核尺寸完整性、形位和加工要求。试验材料中的未定材料与导入代号不能直接用于正式签发。脚本产生 PASS_SCOPED 后还需查看 PDF 局部，特别是曲面遮挡、相邻明细文字、细长件和小垫片。回放 [verify_inventory.py](../scripts/verify_inventory.py) 可用两个参数指定当时的 STEP 目录与同批证据目录，不覆盖原图。
