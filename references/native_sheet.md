# 可见轮廓、联合排布及原生剖切

用于有可信几何依据的任务。先记录目标零件、视向、单位与剖切位置。模型的实体边界、纸面箭尖和引线文字分别核对。已有定稿和提交包按原指纹保留。

## 只读命令

将 $s 设为本 Skill 根目录（见 SKILL.md），用 Python 3.11+、NumPy、Shapely 2、PyMuPDF。仅采集和实际出图需要 Windows 上的 AutoCAD 与 pywin32。常规单图先跑相关专项，不需要每次启动 CAD。

```powershell
$s = "<path-to-this-skill>"
python -B "$s/scripts/visible_contacts.py" <scene.json>
python -B "$s/scripts/sheet_layout.py" "$s/references/fixtures/n05_layout.json"
python -B "$s/scripts/regression_sheet.py"
```

## 选引线落点

1. 先用 [原落点复核](oblique_and_visibility.md) 单独报告原图。再用 [候选搜索](../scripts/visible_contacts.py) 复查有争议的装配序号。原图判据不随候选改变。只读搜索使用原图号、原视图和目标映射。预存的 proposal 坐标不参与搜索。
2. 点标记按纸面 0.25 mm 网格搜索，候选中心离投影直线至少 0.95 mm，另测半径 0.45、0.90 mm 的两圈各 16 点。33 点均须稳定命中同一预期实例。仅为局部抽样，不能证明整圆内处处可见。
3. 箭头取投影 DXF 的可见直线段。检查内侧 0.002、0.08、0.20、0.32 mm 及沿线正负 0.12 mm 的 12 个点。外侧 0.002 mm 处须已离开同一实例。方向不明、实例不一致、深度近似相同或缺网格时跳过。靠近两条相交轮廓时再看放大图。
4. 原视图搜索半径 2.5 mm。2 号优先主视，局部失败时转俯视，在保留 X 且偏离视图中轴 10 mm 的区域搜索 3 mm。每处至多试 60 个位置，未穷举所有视图。视图切换后需要重新布置引线。没有把透明件、曲线轮廓及所有断开视图纳入。CANDIDATES_ONLY 仅代表可供试排，不能改写原图的 REVIEW。
5. 新项目可调用 `contacts(lines, center, reach, dot=False)` 生成候选，再用对应视图变换、实际装配实例和网格检查 `samples`。确定杆身从目标外侧接近，不能把目标内部采样位置当成箭尖。不要套用示例的视图索引、文件路径或局部搜索策略。

## 同时安排尺寸与引线

- 参见 [输入样例](fixtures/n05_layout.json)。frame 为可绘区，obstacles 为整条标注不得进入的矩形区，需显式登记图框、技术要求、表格、既有文字和剖切标记。views 保护各视图内的文字、水平引出线和尺寸线，允许指引线和尺寸界线接触视图。图内有其他孔、线或敏感特征时，补充局部禁入区或另作核查。
- requests 复用[线性尺寸配置](sections_and_layout.md)。callouts 每项声明唯一 id、单行 text、预计占宽 text_width、按优先级排列的 routes。每条路径为 [箭尖 x, 箭尖 y, 转折 x, 转折 y, 有符号水平长度]，向左取负。圆孔指引线沿半径方向，斜孔断面的椭圆不能直接用长轴当孔径。尺寸和符号来自独立设计参数。
- [排布器](../scripts/sheet_layout.py)先用纸面直线段、字框及箭头范围过滤，再联立求解。只放行共享同一已登记角点的正交尺寸界线接触。默认间隙 0.8 mm 和 20000 次候选尝试是本机试排设置。NO_LAYOUT 和 LIMIT 都不出部分答案。优先找到一组可行解，不保证全局最优。
- 新建空白工作图后用 `drawing.place_sheet_annotations(**cfg, scale_denom=1)`，返回 OK 才能继续。工作图失败时丢弃该次未交付副本。样例按 A4 紧凑模板，其他图幅干跑传 compact=false。实际出图从 drawing 取模板。DXF 解析后用 `sheet_layout.readback(entities, cfg["requests"], result, scale_denom)` 复查。核对默认 SHX 直径写法，人工另查箭头方向、实体接触和实际字体范围。

## 从原生实体生成断面

1. 在独立工作副本上取得明确的 AutoCAD AcDb3dSolid。调用 [采集器](../scripts/cad_section.py) 的 `extract(solid, origin, right, up)`。后三项为世界坐标 mm 的平面原点、正交单位右向量和上向量。会创建并清理临时面域及边，不在签发原件上运行。嵌套区域递归展开。读取异常直接退出，不自动补线或保存工作副本。
2. 每条回执增加唯一 label，保存到 JSON 的 sections 数组。对单独回执运行 `python -B "$s/scripts/section_paths.py" $receipt`。若有基于设计原始参数的[独立实体](fixtures/n05_solid.json)，加 `--solid $solid`。RECONSTRUCTED 仅表示完成重建，CHECKED_SAMPLES 才包括沿局部右向的材料区间比对。每截面测 72 条线，相切或共面须单独复核。脚本不从截面反推输入实体。
3. [断面重建](../scripts/section_paths.py)支持直线、圆、圆弧、椭圆及椭圆弧。端点以 0.000001 mm 容差一对一配接，拒绝断链、分支、自交和不支持的曲线。默认弦高上限 0.0002 mm，面积差限值为弦高乘原生周长加 0.000001 mm²，周长差上限 0.02 mm，采样位置差上限 0.01 mm。仅用于当前计算校验，不是制造公差。
4. 在新工作图调用 `drawing.draw_section_from_cut(cut, [x0,y0], scale_denom=1)`。返回分区面积和填充句柄。输出为折线轮廓与原生剖面填充，保留内孔和分离区域。该接口只画剖切材料，剖视另行判定后方可见边。样条、任意自由曲面和自动选取剖切位置尚未覆盖。
5. 可结合 `section_paths.py` 与 `regression_sheet.py` 按指纹核对采集的截面证据、独立设计表达、二维图和打印 PDF，检查断面材料的对称差面积、尺寸回读、箭尖距离、原生文字范围以及算法重放。其他项目须另建独立证据。

## 图面自动识别与独立评分

对已绘图纸另做[全图冲突检查](sheet_review.md)。自动提取候选视图、文字和标注线，单列未覆盖对象。保留原专项判据。

有尺寸基准与目标孔时，可用[自动生成候选](paired_exercise.md)从留白和相邻视图计算尺寸位置与径向引线。现有草图只做追加方案试排。

对多排孔先判断平行剖切面和孔间转折留量，见[选视图与受控重绘](view_decisions.md)。阶梯剖不能用一个斜向起止向量代替两端局部方向。
