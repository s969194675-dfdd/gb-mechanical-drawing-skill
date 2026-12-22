# 由文字任务到原生图纸

按任务选用下面的三个入口。训练样题采用毫米、纸面左下原点、第一角投影、紧凑 A4 横图。所有样题与答案均已公开，只能用于回归。

## 跨视图复核

[paired_views.py](../scripts/paired_views.py) 适合主视为矩形、俯视在其下方的孔板。只处理正对主视、贯穿或平底的圆柱孔，且俯视中孔壁区间彼此分离。主视和俯视外框用各自闭合的四角直段 LWPOLYLINE。要求轮廓、孔壁、中心线分别在项目 01、03、04 层，并符合 Continuous、HIDDEN2、CENTER2 有效线型。逐条读模型空间实体，按图号和独立设计参数匹配。镜像、断开图、共享长轴线、分段孔壁、剖视和相贯孔另用[特征专项](feature_checks.md)。不从待验图反推标准答案。

```powershell
$s = "<path-to-this-skill>"
$b = "<your-exercise-dir>"
$p = (Get-Item "$b/replay/native/*N10*.dxf").FullName
python -B "$s/scripts/paired_views.py" $p "$b/key.json" N10
```

- 设计键是数组，每项含 code（不带图号前缀，默认 `GB-`，可用环境变量 `GB_DRAWING_PREFIX` 覆盖）、scale（纸面长除以实长）、views（主视、俯视的左下右上）和 bores。每孔按从左到右给出 [主视圆心 X、Y、纸面半径、俯视孔底 Y、引线文字]。通孔将孔底 Y 写为俯视上边，盲孔须有对应横向虚线。文字及 sizes 由整图评分另验。此处统一纸面容差 0.01 mm，仅为训练比较阈值。
- 先查圆心、半径、矩形及可见性，再从实际圆口边界找左右孔壁，按独立孔深判末端和底线。主视十字和俯视孔轴各外伸 3 mm。每根线只可消费一次，反向线段等价，重复或缺失均记录。返回 links 可直接按句柄定位。MATCH_PAIRED 只覆盖上述三层的指定特征。
- 打印时，整圆优先调用 GBDrawing.circle_centerlines。若按提交的独立端点作图，保留两端坐标，检查交点处是长划还是短划。线型比例、打印比例和名义尺寸比例分别核对。只看 DXF 坐标无法排除虚实节奏错误。

## 自动生成避让候选

[auto_routes.py](../scripts/auto_routes.py) 的 expand(views, dims, holes) 返回 requests、callouts，直接接入[多视图联合排布](native_sheet.md)。每条尺寸用 id、view（视图下标）、a、b、vertical、text_size、side。side 取 -1 为左或下，1 为右或上。允许换侧时额外给 flip=true。圆孔引线给 id、view、center、radius、text、text_width、side。坐标、半径和文字包络都用纸面 mm。文字给设计值，待标注的孔表应完整。

- 在 9、17、25、33 mm 四档外移量生成尺寸线。排除界线碰到其他视图的方案。圆孔沿半径双侧搜索，过滤经过其他已登记孔和视图区的路线。联合检查箭头、字框、视图、表格和禁入框。默认间隙 0.8 mm，数值为项目试排设置。
- 新图用 sheet_layout.plan(**cfg) 试排，成功后用 drawing.place_sheet_annotations(**cfg, scale_denom=实长除以纸面长) 输出。无解或超预算时返回空解或输入错误，先调整留白和候选，不能改尺寸值和基准。保存后用 sheet_layout.readback 核查实体，另用 [sheet_scan](sheet_review.md) 复核打印。
- 向已有草图追加标注可调用 from_draft(dxf, dims, holes, native=回执或None, extra=附加禁入框)。仅返回配置与试排，不写源图。先确认扫描的 views 顺序。自动保留现有文字、标题栏及标注线包围框，不把已有标注当作可删除对象。保守的包围框可能排除实际可行解。支持通过本模板图面预检的 A4 草图，任意不规则轮廓、留白、美观及工艺合理性需人工检查。

```powershell
$n = (Get-Item "<your-draft-dir>/*N06*.dxf").FullName
python -B "$s/scripts/auto_routes.py" $n "$s/references/spacing_example.json"
```

## 从零绘制及整图评分

1. 评分方独立写 public/题号.txt、key.json 和 criteria.txt。示例见上面 $b 和 $b/fresh。固定六项判据 A 外形孔口、B 跨视图、C 尺寸、D 引线、E 图面、F 原生及打印。seal.json 记录这三类文件的相对路径和 SHA256，另行保管 seal.json 自身的 SHA256。测试前不要把答案或旧样图给作答方。
2. 空工作目录内的新会话只接收单份文字题与接口，输出几何和基准 JSON，原样保存到 answers/题号.txt。禁止执行答卷里的代码。[blank_sheet.py](../scripts/blank_sheet.py) 限定字段与数值，按答卷出图。引擎负责图框、固定文字和自动避让。零件限一至两同高孔，基准及主俯原点按题面约定。题号形如 N12。答卷无效或缺失计整题未通过，其他题可单独试排。
3. 只在独立训练目录运行 [plot_exercise.py](../scripts/plot_exercise.py)。Windows、AutoCAD 2026、pywin32，使用新建的 native 目录。若已有 CAD 会话或同名目录则停止。用公开题面和首份答案即可出图，不需要 key。需对照修正效果时用新目录，仅复用 public 和 answers，不覆盖首稿。
4. 逐页看打印 PDF，核对尺寸、公差、箭尖、线型和图号。每个 native/visual.json 应为题号到对象的映射，含 sha256（该份 PDF）、accepted（布尔值）、notes（依据）。保持首印与重印证据分离。评分脚本检查哈希匹配，无法鉴别人工意见的真实性。量取圆心处两向的实际打印划长，均须在各自轴长 20% 至 60% 之间。只适用本组矢量打印设置，其他输出应重新校准。无法读到对应笔画则复查。
5. [score_exercise.py](../scripts/score_exercise.py) 检查题本封存、答卷与回执关联、原生尺寸、比例、文字替代、DXF 几何、引线实体、自动避让重放及打印。六项全过才计一张。缺图或不可读照计分母。执行后检查 issues 或 error，已用试题的复验成绩不能并入新题首测。

```powershell
python -B "$s/scripts/blank_sheet.py" "$b/answers/N10.txt"
# 仅对尚未出图的独立新批次启动原生应用
# python -B "$s/scripts/plot_exercise.py" $newBatch N13 N14
python -B "$s/scripts/score_exercise.py" $b "$b/replay/native" --seal e5c8cf945222950f48f371d140f5e9a846452f612c5c965951ead5c9d9a93d19
python -B "$s/scripts/score_exercise.py" "$b/fresh" "$b/fresh/native" --seal 5b3e4660f1c3d248c3b24fcb53c41826c983b8d1a63ea8941f3f85b6e25358bd
python -B "$s/scripts/regression_exercise.py"
```

回放无需启动 CAD。使用 Python 3.11+、Shapely 2、PyMuPDF、NumPy。本训练不覆盖自由布图、斜孔、钻尖、装配、三维制造验证或实体打印。


本页的单箭头孔注和评分限定在 v7.0 历史题。新出直接直径图改用[双箭头实测及受控重绘](view_decisions.md)。不得把原题的引线通过当作直径线合格。
