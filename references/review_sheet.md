# 单图综合复核与图层草案

把 `$s` 设为本技能根目录，在样本目录运行。默认使用 `auto`。输入为 DXF 和同目录同名的单页 PDF。报告会带有图纸预览、图层名与原始诊断，按原图保密范围保存。目标须为新文件。

```powershell
python -B "$s/scripts/review_sheet.py" part.dxf --out result.json --html result.html
python -B "$s/scripts/review_sheet.py" part.dxf --profile gb_skill --step ring.step --checks checks.json
```

- 退出码 0 表示 `CLEAR_SCOPED`，仅限实际检查的范围。1 表示有问题 `REVIEW` 或证据不完整 `PARTIAL`。2 表示输入配置、解析或输出错误。未指定输出文件时向标准输出写 JSON，错误写标准错误。
- `checks` 分列严格审核、打印轮廓落墨、图面冲突及专项结果。未选择的项目为 `NOT_TESTED`。已请求但无法核验的项目为 `UNVERIFIED`。已检出的问题优先保留。`unaudited_roles` 列出没有核实的角色，某一角色也可能不适用于当前零件。不能用单图结果代替 [发布预检](release_preflight.md)。
- `findings` 保留来源、规则、严重程度、原因和建议。HTML 支持按来源和严重程度筛选，点击有坐标的项可定位。坐标按纸面左下角、毫米计。旋转 PDF 不叠加定位框。PDF 缺失时仍可生成证据不足报告。
- 多布局使用 `--layout-name`。只有 STEP 时提取模型摘要，投影仍未核验。检查指定视图需安装 OCP，提供模型世界原点在纸面的位置和比例，不做最佳拟合。`view` 可用 `front/top/left/right`，可选 `margin` 和剖切位置 `cut_at`。下面的示例仅适用于相同的几何与排布。

```json
{
  "views": [
    {"view":"front","offset":[140,223],"scale":1},
    {"view":"top","offset":[140,110],"scale":1}
  ],
  "diameters":[[140,110,80],[140,110,32]],
  "scale":1
}
```

`diameters` 列出全部直接直径标注，每项为纸面圆心 x、y、实际直径和可选数量。顶层 `scale` 仅用于直径。可单独或合并传入发布清单单张图中的 `through_holes`、`leaders`、`patterns`。不要把整份发布清单作为 `--checks` 传入。原始模块的证据保存在 `checks.<模块>.result`。

单面矩形板的线性尺寸完整性须显式配置 [plate_linear](plate_intent.md)。默认检查未覆盖此项。多视图可在该配置中加 `bind_view` 并同时提供 views，另查 checks.plate_binding。需要同时核验孔径与板厚时，单独请求 [plate_complete](plate_intent.md)，查看同名检查。

## 团队图层模板

```powershell
python -B "$s/scripts/review_sheet.py" --init-profile sample.dxf --out draft.json
python -B "$s/scripts/profile_setup.py" validate draft.json --sample sample.dxf
python -B "$s/scripts/profile_setup.py" compare draft.json --sample second.dxf
python -B "$s/scripts/profile_setup.py" export draft.json --sample sample.dxf --confirm-reviewed --out company.json
python -B "$s/scripts/review_sheet.py" part.dxf --map company.json
```

1. 查看 `evidence.inference` 的整体置信度、推断依据与 `coverage`。只编辑 `map`，保留 13 个角色键，核对图层、图号规则、标题栏和打印线宽。草案含样图图层信息，勿直接公开。
2. 在相同模板的不同零件上比较实际命中数量。角色减少、同层多义、轮廓缺失或依赖实体分类时停止导出。混合图层保留 `auto` 或在 CAD 中分层后再建草案。低置信度草案停止导出。导出须使用原样图和原布局，工具重新推断并核对证据，跨样图仅比较。`DRAFT` 不能直接用于 `--map`。
3. 人工确认后显式导出普通映射。`COMPARED` 只说明当前样图的映射比较未发现阻断项，不证明角色含义正确。`export` 不修改原草案。

## 真实 CAD 回放

`python -B "$s/scripts/cad_corpus.py" corpus.json` 在本机读取已固定指纹的样本。清单中路径相对于清单目录，所有输入均须指定实际 SHA256。`pdf` 必须是同名文件，缺失用例不填。另可绑定 `step`、`checks`、`mapping`。下面的占位符须替换为本地指纹。

```json
{"schema":1,"cases":[{"id":"collision",
 "inputs":{"dxf":{"path":"collision.dxf","sha256":"DXF_SHA256"},
           "pdf":{"path":"collision.pdf","sha256":"PDF_SHA256"}},
 "expect":{"status":"REVIEW","checks":{"strict":"REVIEW","print":"CLEAR_SCOPED","layout":"REVIEW"},
 "rules":["BASE_AUDIT","TEXT_LINE","UNAUDITED_ROLES"]}}]}
```

用人工已知的几何、错误和审核范围定义 `expect`。须列出全部已请求模块的状态和实际规则集合，回放执行精确比对，可增加 `profile_status`。退出码 0 表示符合预期，1 表示裁决有差异，2 表示输入或指纹错误。负例回放成功意味着预期问题被发现。

本轮验证使用外径 80、内径 32、厚 30 mm 的独立圆环。模型坐标 z 为 −30 至 0 mm。样本覆盖 AutoCAD 正常输出、圆心压字、原点错位、SolidWorks 默认模板混层，另用派生样本检查仅 DXF 改层名、并层、去 PDF 图层标记、PDF 缺失、空白页和纯栅格页。原始 CAD 文件和模板留在本机，不随技能分发。未覆盖的厂商模板仍需独立验证。

## v8.1.1 检查边界

- 输入采用纸面毫米。显式非毫米单位、畸形组码、未解析外部参照等按输入错误处理。未声明或无单位图按本工具毫米约定读取，使用前请确认。旧版文本 DXF 按声明的 ANSI 代码页解码。
- 严格检查的 registration 对长度至少 2 mm 的受支持轮廓各抽 5 点，在纸面 0.55 mm 内查矢量位置，并验证实际打印墨迹。矢量整体命中不足 70%、整条受测轮廓无矢量命中、墨迹整体命中不足 70% 或无可核样本会报告问题。阈值用于发现整体错位与大面积缺失，不能证明每条线正确。局部视图和隐藏线仍需专项验证。
- 核对未映射活跃层、不可打印轮廓和未使用角色的差别。视口尺度与源标注分开，裁剪只豁免实际截断端点。视图关系异常应结合局部放大与投影方式复核。
- 原生直径由 CAD 为 `<>` 生成直径符号。孔组可写 `4×<>`。盲孔终止有疑点时，查看模型结果的 `bore_review`，不得按通孔下结论。观察到远端材料时，局部孔口需要侧向通向外部的证据。封闭腔或曲折腔可能仅保留实测孔段并转人工复核。孔数、剖面面积及抽样通过均不能代替设计审核。

## 图号与命令行输出

- 默认 `gb_skill` 的图号取自图框右下角的专用栏。文件名、零件名称、视图名及检查配置不指定图号。该栏须有唯一完整编号，DXF 与 PDF 必须一致。编号以英文字母开头，各段由英文字母和数字构成，每段最多 16 位，至少有一个数字和一个半角连字符。保留前导零。例 `GB-P01`、`K42-01`、`AB-C-01`。不要把件号 `K42` 擅自改成另一个图号。若组织确实使用其他规则，按已确认编号配置自定义 drawing_no_pattern。
- 使用原生文字回执时写完整图号。旧练习键如 `P01` 仅在按当前 GB_DRAWING_PREFIX 补全后与图号完全相同时兼容。仅数字尾段或另一个完整编号不能作为别名。改文件名后应重新采集带新文件名的回执。
- review_sheet、sheet_scan 和 direct_diameter 的 JSON 标准输出在 UTF-8 下保留原字符，重定向到 GBK 等编码时使用 JSON 转义。用 JSON 解析器读取即可还原直径符号等字符。review_sheet 的 `--out` 文件始终为 UTF-8，源 DXF 和 PDF 不转码。

## 既有图纸的原生文字回执

在 Windows 安装 pywin32、AutoCAD 及本项目的核心依赖。仅处理可信的本模板原生模型空间图纸，三文件须同名同目录，图号使用标题栏内完整、可见的普通 MTEXT。采集前先保存工作并退出 AutoCAD。检测到已有进程时工具会拒绝启动。仅在同一隐藏窗口和进程中有限重试只读状态查询。启动文档须为空，或仅有一张已确认未命名、未修改、没有模型图元的默认新图。采集器关闭该空白图后才打开目标图纸。分别核对 Open 返回对象与活动文档的只读属性及规范化路径。成功输出中的 session 给出本次进程、窗口、启动文档数量与打开文件名，回执格式不变。若会话状态异常，请查错误中的阶段及清理提示，确认进程已退出后再试。已有匹配回执时可跳过第一条命令，按需选择综合复核或单独扫描。

```powershell
python -B "$s/scripts/native_receipt.py" part.dxf --out readback.json
python -B "$s/scripts/review_sheet.py" part.dxf --profile gb_skill --native-receipt readback.json --out reviewed.json
python -B "$s/scripts/sheet_scan.py" part.dxf --profile gb_skill --native-receipt readback.json
```

1. 首条命令从 DXF 与 PDF 核对图号，在独占隐藏实例只读打开 DWG。核对标题文字及句柄、尺寸句柄集合、顶层 MTEXT 内容和边界、插入点和三个原件的前后 SHA256。采集时按顺序拼接 DXF 的组码 3 与末尾组码 1，须与原生 TextString 逐字一致。即使显示相似，格式编码不同也会保留 UNVERIFIED。无需重画、重新打印或提供 STEP。输出目录须存在，回执路径须全新。
2. 退出码 0 与 `COLLECTED` 仅说明采集了 `MODEL_SPACE_MTEXT` 证据。采集失败返回 2 和 `UNVERIFIED`，先按原因处理，勿把原有文件当成本次结果。回执包含图号、指纹及文字位置，随图保密。只接受来自可信流程的记录，哈希不能证明采集者身份。
3. 回执只影响布局模块，不核实所有图元、尺寸块内文字、PDF 印刷完整性或 STEP 尺寸意图。即使有匹配的回执，其他专项的 `REVIEW`、`PARTIAL` 和未覆盖项仍然保留。单面尺寸核验须另外提供 STEP 和 `plate_linear` 配置。

两个入口均拒绝显式提供的 null、重复键或非有限数值回执。旧版可信回执仍按记录中的图号、文件指纹、句柄和边界核验，无法追溯原生字符串。

综合报告的 `text_bounds` 在匹配时为 `NATIVE_MTEXT`，未提供回执时为 `ESTIMATED`。显式提供的回执未通过核验时为 `UNVERIFIED`，估算结果不会替代原生证据。

## v8.1.2 孔道连通性与变异测试

bore_connections 的 candidate_junctions 是候选交点，不能单独用作通孔断言。只有两端均有证据、内接圆柱无实体干涉的正交交叉孔才合并。封闭腔、退刀槽、内部支路和不确定斜孔保留复核，射线观察无法证明全部空间连通。孔的直径和端点均为模型毫米。

完整安装并启用 OCP 后进入技能的 scripts 目录运行 `python -B regression_mutations.py`。每个变异仅在临时副本上改动一条规则。仅受试断言失败计为检出，请单列未命中目标、语法错误和执行错误。

## v8.2.0 单次审图与证据边界

一次 review_sheet 调用内，SheetSnapshot 持有规范化 DXF、绑定角色、图层和输入指纹。PDF 路径按打开的文档与页号复用，多个投影视图共用一个 STEP 实体。内部记录只读借用，调用结束复核输入哈希。检测到输入变化必须重新审图。签发、独立 CLI 和下次审图重新读取。coverage_gaps 汇集部分覆盖、未核验和提示，未请求的项目仍在 checks 内标记 NOT_TESTED。空列表不代表整图通过。

DXF 图面与 PDF 配准坐标为纸面毫米。HLR 局部坐标为模型毫米，纸面点等于 offset + scale × (u,v)。前视、俯视、左视、右视沿用各自右手基。孔壁射线只复用顺序出入且远离边界的交点，空射线、切触和歧义回到实体分类。遮挡区域仍按弦差裁切，完全无遮挡的隐藏圆弧保留解析表达。

| 剖视 | 本版本范围 |
| --- | --- |
| 单平面全剖 | hlr_dump.extract_view 的 cut_at，保留真实材料面积 |
| 半剖、阶梯剖 | 沿用既有专用路径，无通用自动选面 |
| 旋转剖、组合剖 | 保留既有展开与拼接约束，无任意曲面推断 |
| 局部剖 | 沿用显式边界与深度，无自动选区 |
| 纵向筋板 | 人工核对方向与边界后调用 hlr_dump.manual_hatch_plan(view, [loop], confirmed=True)。loop 为同一视图模型毫米坐标。仅返回单独填充区，不改材料轮廓，不自动识别筋板或签发 |

写侧 DrawingCanvas 约定六个图元操作。GBDraftingMixin 另需图幅设置。RecordingCanvas 只记录操作供回归，不能生成原生尺寸、DWG 或打印 PDF。GBDrawing 保留 COM 文档管理和原生写入。

若显式请求的原生回执未通过核验，layout 仍为 UNVERIFIED。可用的估算布局另存 estimated_layout，冲突标明 ESTIMATED，不代替原生证据。同一次审图只尝试加载一次 STEP，失败原因保留在各视图。

## 打印路径的归属

严格审核的 `unclassified_strokes` 保留原始未分类数量。综合审图与发布预检有配套 DXF 时，打印模块可进一步核实部分缺少图层名的实心尺寸箭头。匹配成功时，打印结果另列 `raw_unclassified_strokes` 和 `linear_dimension_pairs`，后者给出尺寸句柄、匿名块、块记录句柄、SOLID 句柄、PDF 路径下标及纸面毫米坐标。打印模块的 `unclassified_strokes` 为剩余数量，综合审图对余项保留告警。

限本模板原生 1:1 模型空间、未旋转且部分路径有图层标记的 PDF。仅核对水平、垂直原生线性尺寸，两个内向 3 × 1 mm 实心箭头、两条界线和一条尺寸线须共同唯一匹配。纸面顶点差上限 0.08 mm，属此类导出文件的比较阈值。原生块成员的所有者须与同名的唯一 BLOCK_RECORD 对应。缺块、遮挡导致取样无墨、重复或重叠等未能核实的路径继续保留。单独读取 PDF 不推断原生归属。此项不判断尺寸值的工程合理性，也不代替打印实物检查。
