# 结构表达、装配概览和独立盲测

三段以上平行剖切、局部剖或实体螺纹先查 [多平面剖视与螺旋实测](advanced_sections.md)。仅在符合该模板时启用。

## 先锁定证据

- 使用单独工作目录。对来源、螺纹设计单和每个输出核对 SHA256，JOB 只引用 STEP。新输出必须采用从未用过的 run 数字目录。只读复查用 [stage_review.py](../scripts/stage_review.py) 加 JOB 路径。新建训练图才用 [production_native.py](../scripts/production_native.py) 加 JOB。需要 OCP、Shapely、PyMuPDF，实绘另需 Windows、pywin32 和空闲的 AutoCAD 2026。
- JOB 示例中的哈希仅为占位。先核实来源并填入当前指纹。旧图保持原位，发现 REVIEW 后修订依据或布局，换新 run 再查。
```json
{"run":"run12","sources":{"N30":{"family":"standard","file":"shaft.step","sha256":"STEP的SHA256","evidence":"同名json的SHA256"}}}
```

[cad_session.py](../scripts/cad_session.py) 只在 AutoCAD 空闲时启动独占隐藏实例，成功读取 PDFSHX 后才占用输出目录。启动超时只对本次启动的隐藏实例尝试清理，保留可见、已命名、非空或已修改的文档。清理异常附在原报错后，检查异常备注和进程状态，勿批量结束 acad.exe。若已有部分输出，留存后另用新目录。

## 有设计依据的轴和螺套

1. [form_solids.py](../scripts/form_solids.py) 的 make_cases(Path) 可在新目录写出两件合成 STEP 和同名 JSON。设计单格式如下，长度单位为 mm。source 需能追溯到实际设计依据，示例只用于训练。脚本可检查绑定关系，无法判断来源的真实性或选型是否合理。
```json
{"step":"源文件SHA256","thread":{"kind":"external","major":16,"minor":14,"pitch":1.5,"start":71,"end":96,"source":"Synthetic design shaft"}}
```
2. [standard_forms.py](../scripts/standard_forms.py) 面向轴线沿 X、左端 x=0 的单实体。支持直通内螺纹套，以及有一个封闭圆头键槽、轴肩圆角、矩形退刀槽和端部等边倒角的轴。圆柱特征拟合后重建实体，用布尔交集检查未解释体积，超过约 0.003 mm³ 暂停。图幅范围由 sheet 控制。弯轴、偏心孔、多段螺纹、其他槽型转人工。真实螺旋内螺纹用专用 helical 流程。
3. [thread_evidence.py](../scripts/thread_evidence.py) 核对外圆大径或孔的小径和含倒角的轴向范围，默认 0.01 mm。光滑圆柱不能给出螺距、牙型、公差或旋向。只在明确指定普通右旋单线公制螺纹时使用。小径用于画法，禁止据此反推加工底孔。图纸为复核用途，需另核尺寸系列、装配配合、加工与技术要求。
4. 基本尺寸训练模板仅放行 M16 的 P=1.5、2 及 M18 的 P=1.5、2、2.5。其他组合报告 UNVERIFIED_METRIC_PAIR，待查系列。内螺纹按 60° 基本牙型 D₁ = D − 5√3 P/8 取至 0.001 mm，分别核对设计单和简化 STEP。M16×2 为 13.835 mm，M18×1.5 为 16.376 mm。0.0005 mm 只用于约整比较。BASIC_D1_REVIEW 要求查清是否使用了公差尺寸、底孔或其他简化约定。历史图可带疑点复查，新训练出图在启动 CAD 前暂停，保留原始证据。外螺纹仅核对大径包络、系列和设计单，不自动判定外螺纹牙底。参见 [GB/T 196—2025](https://std.samr.gov.cn/gb/search/gbDetailedCNF?id=31DA5F377C388F08E06397BE0A0A4CFB)。
5. 内螺纹轴向全剖时，小径牙顶为粗实线，大径牙底为细实线。剖面线穿过细实线并止于牙顶，按实体区域逐带检查，禁止只比总面积。通孔两端保留可见后缘，不在孔内填充（参见 GB/T 4459.1—1995 螺纹规定画法）。
6. 端视图检查粗圆和 270° 细圆弧，内外螺纹粗细关系相反。轴向螺纹尺寸两端落在大径，打印页逐端检查箭头。完整圆另用原生过心直径，查匿名块与打印箭头。键槽移出断面按观察方向排布，回读宽与剩余高度。比较断面解析面积、DXF 填充与 DWG 重开面积，另行目视复查倒角、圆角、引线和相切过渡。

## 从三维可见边核对二维轮廓

轴肩外缘、圆角和切线要分开判断。沿轴向标到肩部的尺寸不能证明该处已经画线。外缘在投影中可见时，粗实线须覆盖其完整投影，圆角保留各自可见的轮廓。轴肩与圆角相接处不能简单按相切关系删线。先查 [visible_edges.py](../scripts/visible_edges.py) 的三维投影，再查绘图代码。

- `standard` 作业由 [stage_review.py](../scripts/stage_review.py) 自动检查。带键槽轴核对沿 +Z 侧观察的主视图和键槽移出断面。螺套核对端视图和轴向全剖视图。全剖先移除观察者一侧实体，再用 Open CASCADE 对保留实体消隐，核查截交轮廓及后方仍可见的孔口、沉孔和台阶边。移出断面只取剖切面和实体的交线。螺纹约定画法的轴端视图不与原始倒角投影硬比，仍检查螺纹粗圆、细弧和直接直径。详见回执 `verification.visible_edges` 中的 `excluded`。
- [edge_coverage.py](../scripts/edge_coverage.py) 双向比较整段覆盖，允许分段接续和反向绘制。缺线见 `missing`，多线见 `extra`。重合线按并集计算，不能据此认定没有重复绘图。坐标和距离均为纸面 mm，原点在左下。报告长度是扣除相邻线容差带后的残段，圆角处可能分段，不等于实际删去的整段长度。
- 训练模板使用 01_粗实线_轮廓、连续线型和 0.50 mm 线宽。投影离散目标 0.002 mm。DXF 支持带宽 0.035 mm，残段达到 0.08 mm 报告。PDF 矢量带宽 0.14 mm，残段达到 0.15 mm 报告。另按 360 dpi 在预计轮廓上每隔至多 0.10 mm 检查一次黑色墨迹。这是本模板的检查参数，不能替代公差要求。任一视图有缺线、多线或缺墨均转 REVIEW。缺图层、无矢量轮廓、旋转页或不支持的图元必须停止核查。
- 单独核对其他单实体的普通正投影时，需提供可靠的投影方向、比例和世界原点在纸面上的坐标。禁止按待测轮廓拟合比例或平移。top 从 +Z 看，front 从 −Y 看，left 从 −X 看，right 从 +X 看。仅检查期望包围框外扩 `--margin` 内的图元，默认 1 mm，避开邻视图和剖切符号。确认 DXF 与同名 PDF 来自同一出图批次，先检查图框和文件身份。该入口不对局部剖、断裂视图、嵌套块、简化装配、无图层 PDF 或任意样式作通用放行。

```powershell
# 示例仅适用于 N30 的主视布置。按实测任务替换 $step 和 $dxf
& $py -B "$s/scripts/visible_edges.py" $step $dxf --view top --offset 126 184 --scale 2
```

等比例完整单平面剖视可加 `--cut-at`，数值为剖切面沿观察侧单位法向 n 的有符号位置（模型 mm）。保留 n·p ≤ cut-at 的实体。纸上偏移仍以世界原点为准。不得用于移出断面、局部剖、阶梯剖或断裂缩短图。该命令只查粗轮廓，螺纹符号、剖面线和尺寸还须用完整 JOB 复查。

```powershell
# N31、N35 轴向全剖，观察者位于 +Z，切面 z=0
& $py -B "$s/scripts/visible_edges.py" $step $dxf --view top --offset 166 118 --scale 2 --cut-at 0
```

## 大装配概览

JOB 的 family 改为 overview，只需 STEP 文件与其哈希。由 [overview_fit.py](../scripts/overview_fit.py) 依图幅及预留区选择 A1/A0、比例、主视与左视或俯视。先查 [large_layout.py](../scripts/large_layout.py) 的实例路径与定义计数，再检查按完整实体消隐的两幅投影。限 13 至 300 个单实体叶节点，明细最多 40 行。纸面近似相对已采样的曲线逐段检查，偏差限 0.04 mm。明细按定义号归组，显示名相同仍需分开。

每个序号回读图元、落点和对应实例，按中心和圆周八个方向检查第一命中。未找到可靠落点时保留“仅列明细”，整体维持 REVIEW。运行 [assembly_locator.py](../scripts/assembly_locator.py) JOB 新文件.html 查找全部实例。橙色为透视式叠加提示，不能用来判定遮挡、干涉或接触。概览未出装配尺寸，不能直接发布。

## 独立规划盲测

[plan_score.py](../scripts/plan_score.py) 的独立答案、题面、规则及源数据预先冻结。两个 CLI 分别在空目录答相同合成题，仅给任务与规则。保留原答，格式错误不给分。用 [plan_guard.py](../scripts/plan_guard.py) 从绑定的 STEP、设计单与输入约束独立计算纠错值，最多一次修复，再次执行须无差异。无依据、类型错误、未知字段或未通过复查时保留待核。用 [plan_trial.py](../scripts/plan_trial.py) 加试验根目录复算本组 A 至 H 专用题及注错对照。检查模型首答和注错恢复时分开记录。相同合格方案共用原生绘图器。此测试衡量受约束的规划与证据检查，不代表模型可以独立完成自由出图。
