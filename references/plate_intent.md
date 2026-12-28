# 通孔矩形板的单面线性尺寸

仅用于本模板、原生模型空间、孤立的一张孔面视图。要求单实体矩形直板、沿 Z（俯视）或 Y（主视）的 1–4 个等径贯穿圆孔，完整矩阵最多两行两列。外轮廓为四条直线或闭合直边多段线，孔为圆，均在 01 轮廓层。尺寸为 07 层的原生转角线性尺寸（两根尺寸界线、连续尺寸线、两个实心箭头，字高与样式一致且至少 2.5 mm），文字锚点在两端之间，位于尺寸线上方或左侧半个至一个字高内。块内图层须明确可打印，显示纯数值（仅 MTEXT 允许一个前导对齐码），名义值最多两位小数。额外标注（包括直径、参考尺寸及其他视图）、块参照、其他基准方案及归一化变换不在模板内，请另行审核。

## 输入与核验

安装 OCP，进入 scripts 目录执行以下示例。origin 取孔面左下角的纸面毫米位置。scale_denom 为实际长度除以纸面长度。先确认视向、原点与比例。

```powershell
python -B plate_intent.py plate.step --origin 100 110 --scale-denom 1
python -B plate_intent.py plate.step --origin 100 110 --dxf plate.dxf
python -B review_sheet.py plate.dxf --profile gb_skill --step plate.step --checks checks.json --out report.json --html report.html
```

下例假设俯视、世界坐标最小 X/Y 均为零。views 的 offset 取世界原点在纸面的位置，scale 为 scale_denom 的倒数。

```json
{"plate_linear":{"origin":[100,110],"scale_denom":1},"views":[{"view":"top","offset":[100,110],"scale":1}]}
```

- 从 STEP 建立轴向、局部孔心和半径标识。每轴核对总长 size、低侧至首排孔心 low，有两排时再核对末排孔心至高侧 high。孔心端点选正交方向最小坐标的那一行或列。按实际端点、比例、测量值（缺少可选的组码 42 时从端点和比例计算）、可见性、匿名块文字及锚点重建独立约束，拒绝重复、改写、未绑定与缺失。验图无需提供布局计划。
- 未显式请求 plate_linear 时不检查该专项。请求后查看 checks.plate_linear.result、missing、observations、network。缺证据时为 UNVERIFIED 或输入错误，检出问题为 REVIEW。单独命令退出码依次为 0 成功、1 需复核、2 无法核验。综合命令仍需同名 PDF 和独立 views 做投影检查。
- CLEAR_SCOPED 只覆盖 PLATE_FACE_LINEAR_ONLY。孔径标注、厚度、形位与公差、可制造性、实际打印字形及全图布局均须另审。不能依此签发。

## 外侧排布

在新建 GBDrawing 工作图中先绘制匹配轮廓，再调用下例。frame 为可用矩形，obstacles 应覆盖图框内其他内容、符号与禁入区，均按左下及右上坐标输入。保留已登记的剖面禁区。

```python
result = drawing.place_plate_dimensions(step, [100,110], [60,70,290,202],
                                        [[150,189,170,191]], scale_denom=1)
if result["status"] != "OK":
    raise RuntimeError(result["status"])
```

原生模式测量同文字样式的临时 MTEXT，删除探针，按估算下限取包络。离线 plate_layout.plan 默认仅估算。偏移优先 10、20、30 mm，在原范围内根据障碍和边框补选可用轨道。先逐项尝试，冲突时在剩余节点预算内搜索。预算限制组合搜索，候选生成另计。NO_LAYOUT 或 BUDGET 时不发出尺寸。写入中途 COM 失败应放弃工作图。保存后用 dimension_layout.check_readback 校对计划与实际轨道，再用上述独立命令和综合审查核对尺寸与图面。实际打印复核仍需查看 PDF。

## 多视图中的孔面证据

综合审图可在原有 plate_linear 中加 `bind_view`。示例中 STEP 的 X、Y、Z 最小坐标均为 0。俯视为孔面，主视为厚度方向的外形。两视图均须与实际投影位置相符。

```json
{"plate_linear":{"origin":[100,110],"scale_denom":1,"bind_view":"top"},
 "views":[{"view":"top","offset":[100,110],"scale":1},
          {"view":"front","offset":[100,210],"scale":1}]}
```

- 原单面结果保留在 checks.plate_linear。只有显式请求时才另列 checks.plate_binding。以该检查的 status 判断绑定范围，不能用 network 的秩或单条 observation 签发整图。其他视图尺寸、孔径、厚度及未请求的专项仍须另审。
- 只接受本模板的未剖 top、front，每个方向最多一次，视域不得相交。复用同次 STEP、DXF、单页 PDF 投影核验和文件指纹。origin 等于 offset 加 scale 乘 STEP 的下界坐标，俯视取 X/Y，主视取 X/Z。scale × scale_denom 须为 1。缺证据或投影矛盾返回 UNVERIFIED。
- 根据轮廓及原生尺寸两个定义点确定归属。未声明的图元、跨视图端点或尺寸网络缺项要求 REVIEW。result.assignments 记录句柄、视图和纸面坐标，excluded_dimensions 列出未计入的尺寸。
- 除既有端点规则外，可识别同一矩形另一条完整外边的总长，以及从板边经可打印中心线唯一引至模板目标孔的定位尺寸。中心线限 04 层的平面 LINE，线型为 CENTER、CENTER2 或 CENTERX2，每个方向至多两段端点相接。两条十字线均须跨过圆孔。引出路径必须只对应一个目标中心。多解、断线和仅数值相等均不能补齐尺寸。保留实际定义点核对尺寸块、箭头、文字和测量值，读回证据见 observations 中的 equivalence。
- 中心线依据 DXF 的图层、可见性、线型和几何连续性判定。PDF 投影主要验证外形，不能据此确认每段中心线的实际打印效果、关联约束或制造合规性。
