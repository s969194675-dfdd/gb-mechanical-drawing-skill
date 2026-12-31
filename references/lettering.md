# 字体与工程符号（按需）

同一张图以主样式 GB_FS 控制尺寸和普通文字。未指定时使用 `gbt_shx`（gbenor.shx、gbcbig.shx，宽 0.70）。可显式选 `ttf_fangsong`（FangSong、simfang.ttf，宽 0.707）。先确认字库可用，缺失或读回不符停止并丢弃工作副本。工具不分发字体。

## 出图

```python
from gb_cad_engine import GBDrawing

# app 为已连接的独立 AutoCAD 实例。每次新图只选一个配置。
drawing = GBDrawing(app, paper="A3", font_profile="gbt_shx")
# 定制普通图的示例参数
options = dict(
    font_profile=dict(primary="simkai.ttf", family="KaiTi", width=.8, dimension=3.5),
    font_roles=dict(title="ttf_fangsong", notes=dict(
        primary="gbenor.shx", big="gbcbig.shx", width=.70, note=5)))
# drawing = GBDrawing(app, paper="A3", **options)
```

- 自定义主字体填写单个 TTF 文件名和系统字体族名，或配对的两个 SHX 文件名。禁止路径、混搭和隐式回退。TTF 按中文字符集设置常规体，需 CAD 实际支持。宽度系数 0.5～1.5。可选尺寸字高 dimension 为 2.5、3.5、5、7、10、14、20 mm，普通文字 note 从 3.5 起。显式文字高度优先。notes 供技术要求，title 供图名与图号并沿用模板字高。角色不设置 dimension。
- [联合排版](round_layout.md) 仅接受 A3 单一内建配置、3.5 mm 尺寸文字、1 mm 间隙。换字体需重新出图、核对标注位置和 PDF。自定义宽度和角色可能触发严格审查 REVIEW。
- 工程标注中 Φ、φ、Ø、∅、⌀ 与 %%c 按直径处理，勿用于需要希腊字母或空集的正文。原生直径自动加前缀，数量覆盖用 `8×<>`。仿宋用 GDT 斜杠直径，双 SHX 用 %%c。支持 ±、°、⌴、⌵、↧，后三项需 GDT 字体。逐项放大核对。

## 复核

在 review_sheet 的检查 JSON 中增加 `"lettering":{"font_profile":"gbt_shx"}` 或写入与出图相同的 options 对象。该项只查原生模型空间 DXF 样式、引用、尺寸块文字及部分内嵌替换。字体绑定通过不证明逐字字形、角色语义、完整字高或字库来源。平盘专项另核打印直径，SHX 需保留分层和检索文本，其他导出方式须复核。

用 `caxa_bridge.py status` 检查两端字库，非默认位置显式指定 `--caxa-exe` 与 `--autocad-fonts`。文件指纹一致只说明对应文件字节一致。另用 CAXA 打开隔离 DWG 副本核对中文、数量、外径、中心孔、节圆和特殊符号。屏幕核对不能替代 CAXA 回存、再生成与打印验证。

## 限定的交换与打印诊断

仅支持可信 DXF 原图对应的 A3 横向 1∶1 平盘，三条直径、一条厚度及一条水平或垂直节圆尺寸，GB_FS 与 GB_DIM，3.5 mm 字高。仅使用可信本地合成图和全新输出目录，关闭其他 AutoCAD 实例。预先独立保存原图 SHA256。示例中的 $s 指技能目录，$py 指具备 CAD 依赖的 Python。

~~~powershell
& $py -B "$s/scripts/restore_exchange.py" original.dxf original.dwg transit --profile gbt_shx --reference-sha256 $hash --prepare
& $py -B "$s/scripts/restore_exchange.py" original.dxf returned.dwg recovered --profile gbt_shx --reference-sha256 $hash
& $py -B "$s/scripts/exchange_print.py" original.dxf plotted.pdf --profile gbt_shx
~~~

第一步可选，仅 SHX 使用。将 transit/transfer.dwg 交 CAXA 另存为 returned.dwg。实测局部同字体声明可保留乘号字段，回存的显示块仍可能指定宋体。仿宋使用 ttf_fangsong，跳过准备步骤。仅当明确接受孔组尾注时传 --suffix RT 等大写字母数字串。工具以原图匹配几何、定义点、位置与显示值，仅在副本上恢复已知乘号、直径写法、仿宋文件绑定与尺寸缓存。失败时保留现场，须有 exchange.json 且 fields_verified 为真才能使用对应候选继续审核。重开实测值正确仍需核实几何关联、布局、字形和整图。

打印诊断只比对 PDF 页面、内图框和黑色 0.5 mm 矢量圆，不补偿缩放。边界与跨度偏差阈值 0.10 mm 用于诊断，非制造公差。退出码 0 仅表示该范围 CLEAR_SCOPED，1 为 REVIEW，2 为 UNVERIFIED。遮挡、裁剪蒙版、图层可见性和其余内容另行核对。

## 原生关联与匿名块比对

仅对上述平盘的可信本地原生 DWG 副本使用。关联需 Windows、空闲 AutoCAD、可信安装目录的 Core Console、独立留存的源 DWG 指纹和全新的纯英文数字路径。仿宋另启完整 AutoCAD 更新 GDT 字形。两处工具均独立于默认出图路径。

~~~powershell
& $py -B "$s/scripts/native_association.py" disk.dwg $newDir --console $coreExe --profile gbt_shx --source-sha256 $dwgHash
& $py -B "$s/scripts/exchange_blocks.py" original.dxf returned.dxf --profile gbt_shx --reference-sha256 $dxfHash --reference-pdf-sha256 $pdfHash
~~~

关联后只在 association.json 的 links_verified 为真且指纹匹配时取 candidate.dwg 继续审图。核对实体引用、字典和反应器，另在试验副本分别变更外径、中心孔、代表孔，保存重开后比较真实圆径、定义跨度和缓存。仅覆盖三个既有直径，固定拾取位置可能因其他图元或视图设置失败。孔数、其余孔、节圆与厚度均未自动联动。probe 系列为破坏性测试副本，禁止交付。

匿名块核对使用两组同名 DXF 与 PDF，原图须可信且经过审核。回存件先恢复字段，必要时显式传入 --suffix RT。核对图块所有权、唯一引用、可见性、属性、图元、纸面箭头与线段及 300 dpi 全页栅格一致性。额外线段、箭头翻向、元数据或字形差异仍须复核。工具只给出本项比对结论，不改变常规审图的块名限制。

打印诊断如出现 media_hypothesis，表示所有边界与 1190 × 841 pt 页面按高度居中缩放的预测偏差均不超过 0.01 mm。仅供排查，原结果仍为 REVIEW，不自动补偿。
