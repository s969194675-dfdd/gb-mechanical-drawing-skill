# 轴向剖切与线性尺寸排布

适用于有独立源几何证据的零件。脚本使用 Python 3.11+。识别与排布可单独运行，无需连接 CAD。DXF 和 PDF 剖面交叉核对使用 PyMuPDF 及 Shapely 2，原生试画还需 pywin32。以下命令中 $s 指向本 Skill 根目录（见 SKILL.md）。

## 1. 从源几何确定剖切区

```powershell
$s = "<path-to-this-skill>"
$src = "<your-source-geometry.json>"
python -B "$s/scripts/recognize_bores.py" $src --y 0 --summary
```

先确认几何提取器保留了全部相关面。模型应为单个实体，毛坯绕原点 Z 轴回转，偏心孔互不相交，所有圆柱面完整且与 Z 平行，其余面均为水平平面。输入用项目的面提取 JSON 格式。

- `bodies` 为 1。每个 `cylinders` 项含 `body`、唯一的 `face`、轴上点 `origin_mm`、单位向量 `axis`、半径 `radius_mm` 及三维包围盒 `box_mm`。深度取实际包围盒两端，轴上点的 Z 坐标不一定在实体内。
- `planes` 项含 `body`、前三项为法向的 `parameters`、`box_mm` 和 `area_mm2`。用端面面积和各层面积变化检查明显缺失。面包围盒即使吻合也不能证明无裁剪，仍需可靠的面类型和来源。
- `--y` 指模型坐标的剖切平面。对每个开区间计算交弦，从外部空气开始按穿越次数配对。偏心孔沿局部毛坯的连续材料范围区分通孔、从上端或下端进入的盲孔，并保留孔径变化及对应面号。中心孔和同轴台阶参与截面计算，不计入偏心孔统计。
- 去掉 `--summary` 查看实物坐标、每层材料区间和孔的证据。单独运行时按所给快照计算，不证明文件与当前零件同版。切面相切、相交孔、缺面、截短圆弧、锥面或斜孔应改用原生精确剖切。已有独立实体参数时可加做[斜孔与相贯面求交](oblique_and_visibility.md)。输入未包含的圆角、槽和螺纹不能从包围盒推定。

绘制阶梯孔时先明确用途。引擎 `draw_counterbore_section` 在轴向中心剖切处将两侧台肩分别绘制。默认 `show_rear_edge=True`，用单独图元表示本模板可见的后缘。仅表达断面材料或后缘被遮挡时传 False。严禁把后缘当作材料边界封入剖面线。

## 2. 用独立来源检查剖视图

```powershell
$d = "<your-drawings-dir>"
$m = "$s/examples/release_manifest.example.json"
python -B "$s/scripts/release_gate.py" $d $m --sheet GB-P02 --summary --caxa-compat
python -B "$s/scripts/release_gate.py" $d $m --summary --caxa-compat
```

保留[原有图纸及源文件身份检查](projection_probes.md)。先看 `findings`，再看 `axial_sections`。空对象表示没有完成本项核对。轴向截面检查使用独立固定的剖切坐标和投影比例，检查 DXF 直边 HATCH 的材料区域、可见轮廓和应保留的后缘。PDF 剖面线按图层提取，每段在 25%、50%、75% 处取样，检查各材料区有墨迹并排除线段落入空腔。取样不保证每个像素或所有图层正确。

| 示例场景 | 校验说明 |
|---|---|
| 转盘适配环 A—A | 沿 `y=0` 取径向区域，核对孔所在不同厚度段及台阶 |
| 多孔板局部剖 A—A | 取相邻两孔与孔间桥，只核对所选孔区与两侧材料，不推断外部波浪断边 |

DXF 边界距离与面积差的数值阈值分别为纸面 0.00001 mm 和 0.00001 mm²，PDF 允许印迹位置误差 0.12 mm，短于 0.3 mm 的裁剪残段跳过。这些是项目读回参数。更换视图、剖切位置、图幅或输出驱动时重新取证。正式结论另需查看原生模型和最终印样。

## 3. 排布尺寸并读回

```powershell
python -B "$s/scripts/dimension_layout.py" "$s/references/dimension_example.json"
```

[示例](dimension_example.json)给出两条尺寸的实测端点及模拟禁入框。按纸面左下角为原点填写 mm。给出图框 `frame`、标题栏、文字和符号等禁入矩形 `obstacles`。不要把必须接触的被测端点包含在禁入框中。每条请求含唯一 id、两测量点 a 和 b、纵向开关 vertical、按优先级排列的候选坐标 rails 及未旋转的文字包络 text_size。预留直径符号、上下偏差及字宽余量。

水平尺寸使用候选 y，纵向尺寸使用候选 x。默认匹配紧凑 A4 模板。新建工作图后可先调用 `d.plan_linear_dimensions(requests, frame, obstacles)`，再用 `d.place_linear_dimensions(requests, frame, obstacles, scale_denom)` 生成原生线性尺寸。比例分母为实物长度除以纸面长度。先用 `section_cut` 绘制剖切符号，再调用排布器。绘图实例自动保留两端箭头和字母的禁入框。剖视名称、其他已有文字、图框及引出线须另给禁入框。独立脚本无法看到 CAD 会话，需自行提供所有障碍。自定义文字和公差标注仍由原有原语处理并复查。

- 排布器检查框内空间、文字、箭头端点、尺寸线、尺寸界线与矩形禁入区。优先搜索可选位置少的尺寸，冲突时回退。允许垂直交叉的尺寸界线。结果为第一个可行解，不承诺全局最优。
- `NO_LAYOUT` 表示本次候选无解，`BUDGET` 表示搜索未完成，均不写入尺寸，并在 `diagnostics` 字段列出每条受阻尺寸 ID、失配原因（`span_too_narrow`、`inside_feature_span`、`outside_frame`、`obstacle_collision` 含阻挡障碍索引与包围盒，或 `pairwise_rail_conflict` 冲突尺寸对），据此调整视图间距或候选层级。CAD 写入遇异常请使用独立工作图。
- 保存后以引擎回传的句柄调用 `dimension_layout.check_readback(entities, requests, plan, scale_denom)`，核对线性方向、尺寸线、界线起点、名义值与文字锚点。真实字形、标注覆盖、箭头尖部、非矩形碰撞及工艺合理性仍需检查实际图纸和局部打印放大图。

