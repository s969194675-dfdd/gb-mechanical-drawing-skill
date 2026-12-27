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

单面矩形板的线性尺寸完整性须显式配置 [plate_linear](plate_intent.md)。默认检查未覆盖此项。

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

## v8.1.2

综合入口可选 `--native-receipt readback.json`。仅用可信的只读重开记录，按图号、DWG/DXF/PDF 三文件哈希、完整 MTEXT 句柄及插入点核对。JSON 的 text_bounds 区分 ESTIMATED、NATIVE_MTEXT 和 UNVERIFIED。无回执时用近似文字框，回执不匹配时不回退放行。原生范围只供排版模块使用，不能证明文件来源或覆盖全部文字类型。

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
