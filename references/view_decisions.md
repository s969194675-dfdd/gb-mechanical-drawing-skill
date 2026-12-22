# 选视图、剖视与原生图修复

三段以上平行剖切、局部剖或实体螺纹先查 [多平面剖视与螺旋实测](advanced_sections.md)。仅在符合该模板时启用。

成组直径动态覆盖、真实 STEP 自动出图及尺寸闭环检测另见 [实体流程](step_workflow.md)。原生直径对象可能自带直径符号，先核对匿名块实际显示，防止手动前缀叠加。

## 先确认圆径表达

在完整圆上直接给直径时，优先用与中心线错开的细实线穿过圆心，在两端圆周处画箭头，数值前有直径符号（参见 GB/T 4458.4—2003 第 4.2.3 条图 12 及第 5.2 条）。空间紧时先换角度、引出数字，复核图 16 的狭小部位注法；区分圆弧半径、半幅对称视图及沉孔等结构的简化注法。禁止把所有单箭头一律补成双箭头。

1. 用 GBDrawing.dim_diametric(center, radius, angle_deg, 0, scale_denom)。角度可先试 35° 或 145°，分母为实长除以纸面长。先留给原生尺寸自行排字。直接改 TextPosition 可能改变箭头数量。即使测量值与端点正确，也须查看尺寸块和打印图。
2. 同心孔如果交叉过密，可将其中一径放到轴剖视图，在两侧真实孔壁间标原生线性尺寸并保留动态数值，如本轮 N14 的内径。盲孔深度、沉孔深度与孔口直径各按设计表达，避免重复。单独孔注、引线说明与直接直径分别检查。旧版孔板训练仅作历史回放。
3. [direct_diameter.py](../scripts/direct_diameter.py) 检查直接标径的全部目标，输入来自独立设计。依次查圆、DXF 第 10 和 15 组定义点、中心、测量值、符号和文字、匿名块直线及两个实心箭头，另查打印 PDF 对应三角形和直径贯穿线。仅支持项目模型空间、完整直径线和未截断的矢量打印。采用纸面 0.01 mm、打印 0.20 mm 的测试阈值。线段分割、文字中断、替代箭头、非标准字码或光栅 PDF 应转人工。不要用全图无碰撞代替检查。

```powershell
$s = "<path-to-this-skill>"
$b = "<your-view-trial-dir>"
$p = (Get-Item "$b/pass1/*N13*.dxf").FullName
python -B "$s/scripts/direct_diameter.py" $p '[[120,144,24]]' --scale 1
```

数组为纸面圆心 X、Y 与真实直径。此命令 scale 为纸面长除以实长。只将选在圆上直接标注的直径列入数组，剖面上的线性尺寸另查。输入应列全该图的直接直径。

## 选视图及剖切面

- [projection_choice.py](../scripts/projection_choice.py) 使用[设计参数](fixtures/view_trials.json)的正交毛坯、全厚台阶和同向法向圆柱孔。stock 按 XYZ，entry 为三维孔口，axis 表示从入口向材料内看的方向，depth 从入口量起，seat 为柱形沉孔的直径与深度。沿 +X、+Y、+Z 看时纸面右上分别对应 ZY、XZ、YX，负方向反转纸面横轴。notch 为该面右上角切掉的宽及高。
- 检查六向投影和俯、侧两个辅视方向。这个孔板族优先正对设计入口，辅助视图与该朝向绑定。普通贯穿孔可用外形与虚线表达。需要看清底面或台肩时，比较共面全剖、错排平行阶梯剖及另一视向。半径包络不足 2 mm 净距时禁用相应转折。这是算法留量。剖切端短线应平行于相应剖切面，不能把不同高度的两端直接连成斜线。转折置于孔间实体处，不在剖视中额外画转折分界。
- [view_rank.py](../scripts/view_rank.py) 筛选唯一主视、互斥位置、前置视图、面积和特征覆盖。按张内视图数、惩罚、面积及编号排序。面积仅供粗筛。NO_PLAN、LIMIT 时无可用解。不能用省掉未表达特征的方法压缩图面。
- 更复杂的长方体减圆柱、槽、球窝用 [solid_views.py](../scripts/solid_views.py)。它从六个面采样开口，逐截面用解析实体校验已有原生剖切证据，检查圆柱轴线或球心所在的平面，并核对实际两侧材料。输出为独立复核清单，含候选方向和轴向证据。每项开口要求至少四个独占采样点。多档网格复验，小孔、相切和共用入口可能漏检。复核切面数不等于正式图纸所需视图数。

```powershell
python -B "$s/scripts/projection_choice.py" "$s/references/fixtures/view_trials.json"
$n = "<your-native-3d.json>"
python -B "$s/scripts/solid_views.py" "$s/references/fixtures/n05_solid.json" $n --grid 96
python -B "$s/scripts/panel_loop.py" $b --verify
python -B "$s/scripts/regression_views.py"
```

## 受控重绘

[panel_loop.py](../scripts/panel_loop.py) 默认模式会启动 CAD。仅验证既有记录用 --verify。离线分析已有首轮用 --resume --dry。脚本需要 Python 3.11+、NumPy、Shapely 2 和 PyMuPDF。原生绘图另需 Windows、AutoCAD 2026 与 pywin32。

1. 新建空批次，放入 parts.json 和 checks.json，分别参照[题本](fixtures/view_trials.json)与[独立定值](fixtures/view_checks.json)。先独立写下方向、外形、尺寸、孔心、俯视孔壁、去除区域矩形和材料面积。校验入参来源，严禁用出图结果更新定值。每次换批次须重新检查独立几何和定位坐标。
2. 仅针对本次 A4 横图 1∶1 的普通视图、全剖和阶梯剖版式运行。主视原点 (76,116)，俯视 (76,58)，单排或错排一至两孔。模型外包范围、台阶和视向还受 [panel_drawing.py](../scripts/panel_drawing.py) 限制。多向孔、复杂斜孔或要求侧剖的方案只供复核，不直接发给该出图器。混合版式和不支持结构交人工。不准将归档目录作为新批次。
3. 执行 python -B "$s/scripts/panel_loop.py" $newBatch。若已有 AutoCAD 进程则退出。作业按轮次另存，正常图保留原轮次。--demo 仅对三个试件注入拖移文字和漏填故障。默认不注入故障。--resume 读首轮后对缺箭头、尺寸冲突、缺少剖面填充、端标和共轴表达作有限重建。每次用同一模型与校验键重新出图，既有轮次不得覆盖。
4. [原生接口](../scripts/panel_native.py) 独立重开并记录测量值、文字框、填充面积、指纹及 PDFSHX 恢复状态。[校验器](../scripts/panel_review.py) 要求动态尺寸、圆口、孔壁、区域及打印证据吻合。尺寸多重集吻合仍需人工看定位基准。来源变化、错误填充侵入孔、几何缺失、陌生错误或重复失败均停止自动修复。最多两次。查看 outcome.json 里 latest 的实际路径，重新检查整页及关键放大部位。PASS_SCOPED 只覆盖已实现的规则，不能据此签发或覆盖定稿。

