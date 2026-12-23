# 多平面阶梯剖、局部剖和真实螺旋内螺纹

## 先选入口

[GB/T 4458.6](https://std.samr.gov.cn/gb/search/gbDetailed?id=71F772D79582D3A7E05397BE0A0AB82A) 涵盖剖视与断面。先区分移出断面、单平面全剖、平行多平面剖与局部剖。只看同一张平面交线图，无法同时确定可见后缘和剖面材料。单平面全剖继续用 [结构表达](production_workflow.md)。不同版式、斜剖、旋转剖、跨视图比例不一致时不要套用以下坐标。

### 图面与几何共同复核

- 对孔板、standard 与 helical 样件，检查报告的 strict_audit（轴套在 verification 下）。直接调用与 `audit_gb_drawing.py --strict --caxa-compat` 同源的 audit_pair，按模板固定图幅及零件图模式。图面冲突、严格审计、专项几何任一失败都不能放行。历史 PASS_SCOPED 需要按新规则重查。
- 阶梯剖在 section_cut 中显式给出平行剖切段的切向，不用两端点连线代替。转折记号用成对粗短线，单独核对位置与完整性。模板的两端字母 A 用 2.5 或 3.5 mm。标题用 draw_view_title 输出 A—A，允许 3.5 或 5 mm。局部剖不强制加剖切字母或标题。字高参照 [GB/T 14691—1993](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=44F8A8E5B9D37004AB8445B42992B1BC)，标题与字母组合为模板约定。

### 1. 错排孔的阶梯剖

[几何识别与出图](../scripts/offset_plate.py) 接受原点为毛坯最小角的单实体矩形孔板。单位 mm，X 为宽，Y 为纵深，Z 为高。孔从 +Z 面进入，允许向下连续缩径的平底盲孔、通孔和多级沉孔。按同轴圆柱面重建，验证两实体体积对称差小于 0.003 mm³。遇倒角、交叉孔、斜轴、侧开口、退刀槽或非直边解析截面应转专项复核。

- 主视从 −Y 看向 +Y，按 X 升序过孔轴。相邻孔同深时合并剖切面。孔的 X 包络间距须至少 4 mm，转折取中间位置，保证左右各 2 mm 余量。该数值为程序留量。转折只在俯视图标记，不在剖视图中画分隔线。若多个孔轴共面只用普通全剖。
- [复核器](../scripts/offset_review.py) 独立对每个深度调用 cut_y，按分段区间裁剪保留实体的消隐投影和截面材料。禁止把裁剪边框当成可见边。分别查俯视图粗线与转折短线、主视图台肩与后缘、DXF 填充对称差、PDF 分区剖面线和印迹。箭头方向、字母与轴线仍须目视检查。
- 受控 A4 横图为 1:1，主视原点 (78,140)，俯视原点 (78,57)。实绘宽 100～148、纵深 44～58、高 20～32。模板只标毛坯三个总尺寸，仅用于结构表达验证，未覆盖加工尺寸、孔位公差及工艺要求。

### 2. 局部剖

指定单个目标孔的序号，按 X 递增从 0 开始计数。剖切深度取其轴线所在的 Y 平面。两条细波浪线置于目标孔最大半径外 5 mm，振幅 0.85 mm，边界留在实体内，邻孔过近即停。仅适用上下贯通的局部窗口。自定义开口或封闭边界使用[复杂剖视](folded_sections.md)的点列窗口。多级局部剖另审。

- 窗内用截交材料填充，核对保留侧可见边。窗外保留普通投影和不可见孔壁。波浪线不能穿过孔洞、与轮廓重合或超出实体。查 DXF 波浪线与 HIDDEN2 图层、PDF 细线印迹及各段虚线覆盖；重叠台肩按同一投影支撑段核查。可见模型空间细线图元必须能转为有效非空曲线。遇到 unsupported thin entity 要查具体图层和实体类型，不能忽略后继续放行。
- 打印虚线的覆盖率 28%～96%、最长单划 3 mm 为该 AutoCAD 模板的检测参数。缺失、不透明遮盖或其他样式应先检查渲染，再做判断。

```powershell
# 只读。须有与 DXF 同名的单页分层 PDF。原生回执可用 --native 指定
& $py -B "$s/scripts/offset_review.py" $step --dxf $dxf --native $receipt
& $py -B "$s/scripts/offset_review.py" $step --local 2 --dxf $dxf --native $receipt
# 新绘。每次提供尚不存在的 run 数字目录，AutoCAD 须空闲
& $py -B "$s/scripts/offset_review.py" $step --draw "$trial/run1" --code N36
& $py -B "$s/scripts/offset_review.py" $step --local 2 --draw "$trial/run2" --code N37
```

### 3. 真实螺旋内螺纹

明确指定 JOB 的 family 为 helical，按 [JOB 示例](production_workflow.md) 固定 STEP 与同名设计单的 SHA256。只支持 X 轴、起点 0、通长单线右旋、理想 60° 基本牙型的等径螺套。M16 和 M18 螺距组合沿用基本小径入口。实绘长度 20～42、外半径 12～19。无牙光孔用 standard。外螺纹、左旋、多线、盲端、倒角、收尾、不完整牙、圆弧牙底、偏置公差及实物检测均需另行核实。

```json
{"step":"替换为STEP的SHA256","hand":"RH","starts":1,"thread":{"kind":"internal","major":16,"minor":13.835,"pitch":2,"start":0,"end":24,"source":"替换为设计依据"}}
```

- [样件生成器](../scripts/helical_sample.py) 用柱面螺旋导线构造刀具体并作布尔切除。基本牙型参考 [GB/T 192](https://std.samr.gov.cn/gb/search/gbDetailed?id=36DE96AA3F72CD71E06397BE0A0A23D9) 和 [ISO 68-1 图 1](https://cdn.standards.iteh.ai/samples/85107/2562fb7b223244f5a95c287e78f257a6/ISO-68-1-2023.pdf#page=6)。样件只作回归验证。
- [实测模块](../scripts/helical_review.py) 从 STEP 实体发射四组相隔 90° 的径向射线，每螺距约 24 点。按中高交点间距、相位推进和两侧斜率测量螺距、旋向和牙型角，另以非等分角的射线抽查相位混淆。samples 只计四组主测点。理论积分复核体积。周期、相位与轮廓残差阈值 0.002 mm、牙型角偏差 0.3°、体积差 0.01 mm³ 均为理想模型试验阈值，不能用作加工验收。有限射线可能漏掉局部缺陷。
- 四组主射线和辅助射线统一验证内外壁，按 W 参数排序，复核最外壁、重合交点和内部径向拓扑。只在图面按本库规则简写粗牙（例如 M16），设计单和实测仍保留完整螺距。细牙保留螺距。
- 测量通过后才生成约定画法，用等效小径圆柱包络比对粗线，独立检查大径细线、端面细弧、剖面线和标注。不要把螺旋牙侧逐牙投影成普通零件图的粗实线。用 stage_review.py 复查已有 JOB；用 production_native.py 在新目录实绘。真牙型复核与二维表达分别报告。
- 回归命令为 `python -B "$s/scripts/run_regressions.py" --only advanced`。需 OCP，合成回归不启动 CAD。缺少适用输入或失败应保留证据并转人工。
