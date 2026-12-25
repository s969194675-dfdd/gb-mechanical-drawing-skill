# 发布前二维预检

常规草图和单张试排用 audit_gb_drawing.py --strict --no-write 和人工放大审图；有正式清单的图纸再走发布门禁。本工具不操作 CAD，只向标准输出打印 JSON，不写图纸或证据目录。

1. 先审定图号、图幅、图种和发布批次，再声明清单。参照 [release_manifest.example.json](../examples/release_manifest.example.json)。schema 为 1，release 为批次说明，sheets 每行含 stem（文件名不带扩展名）、drawing_no（标题栏图号）、paper、mode（part 或 assembly，不用 auto），以及可选的 opaque_disks（纸面 mm）。每行应有同名 DWG/DXF/PDF，图纸目录不能夹杂未申报的其他图纸。
2. 已定稿时，在 sha256 中固定三份已审定文件的指纹（.dwg/.dxf/.pdf）。不从待验证文件重新算指纹覆盖清单。未提供指纹显示 NOT_TESTED；同号不代表同版。DXF 和单页 PDF 的身份从标题栏读取；PDF 支持原生文本、SHX 注释与页面旋转，不把合订本当成单图。
3. 使用声明的图种检查；缺序号的总装不能降级。核对 DXF 原生尺寸缓存、可复算线性端点及覆盖名义值；圆括号内参考尺寸按显示精度容许舍入，公差栈、占位符、螺纹名义直径分开。未知表达报 REVIEW，人工核实，不直接更改尺寸文字或公差。
4. PASS_2D_PREFLIGHT 只表示上述规则通过。零投影配对为 NOT_TESTED；非零也只是 PARTIAL_GEOMETRIC_CHECK。关键孔深、相贯轮廓、薄壁、剖切须用原生模型或同源解析截面核对。PDF 各尺寸读回、原生 DWG 重开、实尺打印及 CAXA 实机是独立验收；--caxa-compat 仅核验 `GB_FS` SHX 配对（`gbenor[.shx]` + `gbcbig[.shx]`）与长仿宋字宽比（`0.70`/`0.707`）。用本引擎自绘正式交付 PDF 推荐由 AutoCAD `DWG To PDF.pc3` 输出以保留 OCG 分层获得最高精度校验；审核第三方无 OCG 扁平 PDF 时，脚本会自动切入 `pdf_mode: "stroke_style_fallback"` 并显式上报。

## 轴向剖切

提供独立源几何证据和 `sections` 参数时，可增加[源材料、轮廓和剖面线复核](sections_and_layout.md)。读取 `axial_sections` 中的模型范围、分层数量及各区打印样本。缺少源文件、依赖或打印证据时检查失败。通用视图配对的范围保持原样。

## 孔阵列和装配引线

有对应声明时自动检查 DXF 圆阵列、PDF 可见圆采样、明细与引线链、视图块位置。详见[命令、清单字段和覆盖边界](projection_probes.md)。整批二维通过仍须单独检查关键尺寸。

## 复检策略

- 封存清单固定图纸指纹，并可按需增加[通孔跨视图检查](feature_checks.md)。所有图纸先校验声明格式，不允许重复 JSON 键、图号冲突、未知 sheet 字段或空指纹对象。缺省 sha256 只适合试排，预检会明确未核对。审定清单独立保存，不能将删掉验收项目的清单当封存基准。
- DWG 预检增加 AC10xx 文件头及最小载荷存在性检查。它可以拦截空文件和明显误命名，不能证明文件可打开、未截断或与 DXF 同版。
- 单图用 --sheet 加完整图号。仍核对所选图的三件文件和已声明指纹，跳过未选图和目录多余项，成功状态为 PARTIAL_2D_ONLY。原封存清单用于查变更。若进行下一版试排，另建工作清单并保留旧基准，切勿在原清单消除不匹配。
- --summary 只压缩输出。看 findings 和 unreadable_or_missing，再查 projection_not_tested、fingerprints_unverified 及 through_holes_checked。通孔字段只列实际检查的图号和数量。未列出的特征未获验证。需要细节时去掉 --summary。退出码 0 为本次范围内通过，1 为发现问题，2 为输入错误。
- 检查脚本仅在单张调用中共用一次 DXF 解析，无跨版本缓存。使用 audit_gb_drawing.py 时加 --no-write 可防止默认在输入目录生成 audit_result.json。要保存报告请指定工作目录下的新 --json-out 路径。

## 运行发布门禁与自包含回归

将 $skill 设为本 Skill 根目录（见 SKILL.md），Python 3.11+ 需 PyMuPDF（fitz）和 Shapely 2。回归脚本使用内置合成样图，完全离线只读。

```powershell
$skill = "<path-to-this-skill>"
$drawings = "<your-drawings-dir>"
$spec = "$skill/examples/release_manifest.example.json"
python -B "$skill/scripts/release_gate.py" $drawings $spec --sheet GB-P02 --caxa-compat --summary
python -B "$skill/scripts/release_gate.py" $drawings $spec --caxa-compat --summary
python -B "$skill/scripts/regression_release_gate.py"
python -B "$skill/scripts/regression_features.py"
```

回归覆盖合成 A3/A4 样图、SHX/原生文字、错配 PDF、同号旧版指纹、去总装序号、覆盖错值与伪占位、合法参考舍入、螺纹名义直径、缺尺寸缓存但端点可恢复、缺图及错误图种配置。非零退出表示阻断或输入不合格。

## 确认图形已实际输出

二维预检优先读取 PDF 中的 AutoCAD 分层（`pdf_mode: "ocg_layers"`，含轮廓层如 `01_粗实线_轮廓`），并从关闭注释后的渲染读取至少两个轮廓附近的有墨样点；审核第三方无 OCG 扁平 PDF 时自动切入显式 `pdf_mode: "stroke_style_fallback"`（按矢量线宽聚类识别轮廓并排除图框/标题栏）。只含文本、图框、被遮住的轮廓或无法识别任何矢量轮廓的 PDF（如纯扫描件）仍报 `NOT_EVALUATED` 并阻断发布检查，不能拿文字可提取代替。报告列出渲染 DPI、样点搜索范围、灰度和轮廓区间阈值。这是本工具的出图存在性检查参数，不是 GB/T 或实体加工公差，不证明全部线条完整。

## 关键尺寸交叉证据（单独运行）

使用与上述回归相同的 Python 和 $skill 路径运行：

    python -B "$skill/scripts/critical_dimensions.py" <project-root> "$skill/examples/critical_dimensions.example.json"

如需锁定预期实体映射防止替换，可追加 `--pinned-locators <pinned.json>`。该工具核对几何快照与对应源模型指纹，重算选定面/圆柱的尺寸；按 DXF 句柄、尺寸界线原点、方向与局部比例读回；用封存 PDF 的固定坐标检查 SHX 正文和局部墨迹。PDF 不是独立的字形 OCR，源模型未重新打开。图纸允差来自标注，数值读回精度不放宽名义比较的区间边界。指纹、句柄或位置变化后，重新建立证据，不沿用旧测点。

本命令的 0/1/2 分别表示通过、发现图模区间冲突、证据不足或输入不合格。退出 1 表示检测到图模区间冲突，不影响独立的二维预检结果，也不等于判定实物不合格。正式决定改图还是改模型前仍须复核功能配合。

规则结构参考 [mechanical-drafting-gbt 的 DRC 审阅方法](https://github.com/beiming183-cloud/AutoCAD-skills/blob/main/skills/mechanical-drafting-gbt/references/drc-review.md)：规则 ID、适用条件、阈值来源、测量和缺证状态分开；未从该文档套用通用工艺公差。

## 回归修复

- PDF 图号抽取必须在对应文字框内也看见关掉注释后的印刷墨迹。轮廓要求每个候选样点沿向量切线前后也有墨迹，不把恰好横穿的无关线当作遮蔽轮廓。此处仍只是局部渲染取样，不做 OCR 或全图逐线一致性验证。
- 关键尺寸清单配合 `--pinned-locators` 固定已审核的实体映射，替换为同文件其它孔/台阶、删项或复制项不能增加覆盖。对定位的 DXF 重新读取名义值及上下偏差，用原始符号和小数位拼合 SHX 标注，与 PDF 对应区域交叉校验。清单类型错误报告为输入不合格。

## 装配可见性专项

二维序号链和投影包围盒不能判定前后遮挡。复查总装时另跑[可见性核对](oblique_and_visibility.md)，按原始落点单列 REVIEW，备选点另附。

## 图面自动识别与独立评分

对已绘图纸另做[全图冲突检查](sheet_review.md)。自动提取候选视图、文字和标注线，单列未覆盖对象。保留原专项判据。

对新图中明确直接标注的完整圆直径，追加[双箭头及打印复核](view_decisions.md)。整批二维检查不验证每个直径块的箭头个数。
