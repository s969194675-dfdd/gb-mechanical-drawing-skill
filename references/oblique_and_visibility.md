# 斜孔相贯、球面切口和装配可见性

## 选用哪条路径

- 已知毛坯、切削工具、起终点和组合顺序时，用 [CSG 解析求交](../scripts/solid_intervals.py)。若只有二维线稿或截短的圆柱面，先索取或读回独立几何。不能从画好的剖面反推唯一的待验实体。
- 有原生 CAD 时先在副本或隔离试件上求原生断面，再比面积、位置、孔内留白和打印效果。面积相同的孔仍可能错位。轴向完整圆柱的自动识别仍用[轴向截面](sections_and_layout.md)。
- 装配引线先核对图号、视图、明细栏和纸面端点，再看沿视线首先遇到哪个实体。包围盒只筛选候选。总成可指定完整子装配路径，零件按源文件和配置匹配。多个同名实例若有指定位置，还须限定实例路径。

## 只读命令

以下示例中 $s 指向本 Skill 根目录（见 SKILL.md）。单线求交仅用 Python 3.11+ 标准库。装配可见性需要 NumPy、PyMuPDF 和场景源证据。解析对照另需 SciPy、Shapely 2。先查单线或单图，完整复测单独执行。

```powershell
$s = "<path-to-this-skill>"
python -B "$s/scripts/solid_probe.py" --solid "$s/references/fixtures/n04_solid.json" --origin 0 0 20 --direction 1 0 0
python -B "$s/scripts/assembly_visibility.py" <scene.json> --summary
python -B "$s/scripts/regression_solids.py"
```

- [N04 输入](fixtures/n04_solid.json)是二叉树。box 用 lo、hi，sphere 用 center、radius，cylinder 用两端圆心 a、b 和 radius。布尔节点 union、intersection、difference 使用 left、right，差集扣右侧。各坐标与半径均以 mm 计。方向不必归一。输出为整条直线 `origin + t * direction` 上的有符号参数区间，单位方向才使 t 直接表示 mm。示例返回 [0,39] 与 [55,96]。
- 一棵树多次查询时复用 `probe = compile_solid(node)`。相切或共面返回 AMBIGUOUS，另取两侧有明确依据的剖切位置或交由原生 CAD 判断。不能把不确定当成空白。浮点求交以 1e-8 mm 为数值分辨尺度，适用于常规机械尺寸。
- N04 为指定样件的校核流程。七个断面按 X 方向材料区间积分，与 AutoCAD 的 SectionSolid 面积比对。另从原生 DWG 重开回执核对填充环和尺寸，从 DXF 重读外环、内环，用 96 条独立采样线核对断面端点。数值阈值依次为面积 0.001 mm²、折线填充面积 0.03 mm²、端点 0.005 mm。曲线每象限 80 段。仅用于该练习件，不作制造公差。
- 这套方法支持任意倾角的平端圆柱、相贯孔、球面和轴对齐长方体。没有自动识别任意 B-rep、圆角面、螺纹、自由曲面，七面验证也不能证明全体积一致。

## 装配复核

1. [装配可见性专项](../scripts/assembly_visibility.py)先检查场景清单中的原落点、三种文件、投影矩阵、姿态和模型指纹。使用实测装配变换及只读提取的三角面，按部件文件复用局部网格。回放不需要启动原生 CAD。更换源、配置、姿态、视图或改动图纸时应保留旧证据，另行重新采集并复核映射。
2. [通用射线](../scripts/mesh_visibility.py)使用 `MeshScene({实例路径: 世界坐标三角面数组})`，数组形状为 (N,3,3)。调用 `probe(origin, direction, right, up, radius=0.5, depth_tol=0.05)`。视线指向模型，纸面右、上两向与视线正交。先在所有可信候选中找最近表面，再单查目标及深度。截面、局部拆除或透明表达需按实际显示状态重建候选，不能直接套用不透明实体。
3. [目标映射示例](../examples/assembly_visibility_targets.example.json)给出脱敏后的结构，proposal 只是备选点。去掉 --summary 查看原样本和候选的 first、target_only、四个偏置点。中心与上下左右 0.5 mm 模型偏移全部命中同一预期实例才计 MATCH。深度相差不超过 0.05 mm、跨边缘或局部落空记 AMBIGUOUS。箭头指在轮廓上本就可能跨界，须单看落点接触和箭头方向。OCCLUDED 表示前方另有实体，MISS 表示五点都落空，OTHER 表示命中其他实例。近似网格不用于量取设计公差。
4. 原落点存在争议时返回 REVIEW 和退出码 1。备选点通过不抵消原问题。证据不足返回 UNVERIFIED 和 2。专项与二维发布检查分别报告，不能单凭预检通过签发。候选还需复核端标、轮廓接触、引线交叉、文字避让和打印清晰度。


复核原落点后，可另做[自动候选搜索、标注排布和原生断面提取](native_sheet.md)。保留原状态和候选状态。
