# Drawing Job · 单张平盘、法兰与矩形板

Agent 把 STEP 放到新的独立任务目录，调用固定入口。禁止在任务中塞代码、布局坐标、命令、输出路径或关闭检查。无需编写绘图 Python、COM 或几何原语。以下沿用 SKILL.md 的 $s 与 $py。

## 从 STEP 直接开始

在**独立可写的工作目录**执行一条命令。仅需源文件、图号和名称，无需选择模板、编写 JSON 或绘图代码。

```powershell
& $py "$s/scripts/drawing_job.py" draw .\part.step --number GB-001 --name 定位板
```

- 按几何识别，不用文件名或标题猜测。每次在当前目录新建 drawing- 开头的目录，包含 STEP 副本、任务、原生出图及复审证据。原文件不改动。出现歧义或不支持的几何时停止，禁止改模板强行通过。
- 仿宋加 `--font ttf_fangsong`。指定方向用下表的 `--view-policy`。只有离线规划需求时加 `--plan-only`，预演不启动 CAD，查看 preview。两种方式均需 OCP。
- 查看 status、stage、reason、workspace。只有原生回读通过、重新规划一致、文件复审通过后，才会给出 files 中的 DWG、DXF、PDF 路径和 review.directory。复审使用同一次原生回读凭据。交付边界见下文。

- `draw` 查看 `review.quality`，单独运行 `review` 查看顶层 `quality`。退出码 0 仍须核对质量子项和目检状态。质量报告提供图框与对中标记净距。板件按原生尺寸块核对文字锚点、尺寸位置和界线。单排或单列四孔允许两条界线从同一孔心反向引出，禁止重叠。等径四孔的孔距界线从十字线末端起画，尺寸起点仍为孔心。复审核对原生偏移和孔距侧半轴的 PDF 留白，visible_gap_samples 为该侧连续空白采样数，间隔 0.1 mm。边距侧的界线可能覆盖点划线间隙。孔距侧通过时仍按端孔给出 CHECK_MARGIN_AXIS，未采样时保留 CHECK_SHARED_AXES，两者均使 quality.status 为 REVIEW。对 opposite_witnesses 列出的端孔，须放大核对相反半轴并报告遮挡，不能据单侧通过宣称整条轴线清晰。密集单孔径阵列在板内无解时可向下或向左直接标径，文字须完整位于板外。estimate 为规划估算，outside 中的 block_gap_mm 依据 DXF 线段和预留文字包络计算。
- 盘件的 PITCH_TANGENCY 标出节圆与孔心线相切的孔位。quality.status 为 REVIEW 时应放大对应局部目检，即便文件限定检查已通过，也不能据此签发。

## 已有任务及分步入口

已有 job.json 时可沿用原任务。需显式建任务时用 `init`，在 STEP 同级新建 job.json，已有文件拒绝覆盖。只有 init 成功后才运行新任务。示例为矩形板。

```powershell
$entry = Join-Path $s 'scripts/drawing_job.py'
& $py $entry init .\part.step --template plate --number GB-001 --name 定位板
if ($LASTEXITCODE -eq 0) { & $py $entry run .\job.json }
```

法兰用 --template round。仿宋加 --font ttf_fangsong。若用户指定方向，按下表加 --view-policy。输入也可直接提供最小 JSON。

```json
{
  "schema_version": 1,
  "job_id": "FLANGE-001",
  "task": "author",
  "source": {"step": "part.step"},
  "drawing": {"number": "FL-001", "name": "连接法兰"}
}
```

- 默认国标 SHX。仿宋需显式增加顶层 `"lettering":{"profile":"ttf_fangsong"}`。缺资源时查看预检原因，不私换字体。图号采用大写字母数字两段、中间短横线，至少一位数字，避开装配图号。名称限 20 字符。输入用任务目录内相对路径，子目录用正斜线。
- 手写任务未指定模板时，默认 round 选择单实体 Z 轴等厚平盘，可含同心通孔和一圈等径均布通孔。固定 A3 横向、第一角、毫米、1:1，原生目标 AutoCAD，输出 DWG、DXF、PDF。阶梯孔、非均布、异形板、装配和自动工艺设计不在此入口范围内。
- 下列命令按需单独执行。validate 只校验任务和文件路径。plan 需要 OCP，离线计算视图、联合排版和截面证据。run 内部重算计划，只有环境预检就绪才打开独占会话。Windows 需已配置 AutoCAD、字体、打印资源和 Python 依赖。

```powershell
$entry = Join-Path $s 'scripts/drawing_job.py'
& $py $entry capabilities
& $py $entry example --template round
& $py $entry example --template plate
& $py $entry validate .\job.json
& $py $entry plan .\job.json
& $py $entry run .\job.json
```

run 启动原生出图时在任务旁新建 job- 开头的目录。查看返回的 directory、review.json、sheet.json、inspection、native 和 manifest.json。独立复审使用原始输入和完整目录，以下目录名须换成实际值。

```powershell
& $py $entry review .\job.json --run-dir .\job-xxxxxxxx
```

复审重读 STEP、检查指纹、重新规划并审核 DXF 和 PDF，沿用原生回读凭据，另存 review- 目录。指纹用于发现变动，不证明文件来源可信。不得以外部计划驱动 CAD。若文件已改动，保留原目录并从可信输入重跑。

READY 仅代表预演可行。NO_LAYOUT 表示高度不符或限定候选内无解，LIMIT 表示搜索预算耗尽。出现 BLOCKED、REVIEW 或缺项时查原因，禁止自动补画或跳过校验。CLEAR_SCOPED 仅指本模板已有证据通过；程序保留交付 PARTIAL 和目检 UNVERIFIED。须另看整页和局部，复核工程要求、材料、公差、基准、粗糙度及签审。动态尺寸回读不能证明实体编辑关联、第三方回存或实物打印。


## 矩形通孔板和观察方向

手写板件任务在顶层增加 `"template":"plate"`。只支持单实体 Z 向等厚直板，完整阵列最多 4×4，允许非等距和非对称边距。缺角、对角双孔限 2×2 内。同列孔径必须一致，全板最多两种孔径。孔面在下，厚度视图在上。程序从 STEP 读取孔心和孔径，按实际孔心定位，各孔径独立标注数量，单孔省略数量。盲孔、同列异径、截面或投影不符、无引出空间时停止并报告原因。三个及以上站位时，内侧孔由相邻外侧孔定位，尺寸界线在另一侧排布。合格引线组合按估计净距优先、总引线长度次优选择。A3 打印网格估算只用于规划，实测仍以 PDF 审核为准。通用板面专项仍按原范围执行。

| view_policy | 圆盘俯视图的 STEP 方向 |
|---|---|
| auto 或未填 | 先保留原方向。有冲突或无解时允许整体绕 Z 转向 |
| fixed | 保持原方向，+Y 朝上 |
| x_up | +X 朝上 |
| x_down | −X 朝上 |
| y_down | −Y 朝上 |

板件仅可省略该字段或选择 fixed。指定方向只允许在该方向内重新排布。两视图共用同一坐标变换，源文件不动。非零转量见 plan.json 和 checks.json 的 rotation_z。此处只约束 STEP 坐标轴，不能推断设计基准。用户有基准要求但未提供 STEP 对应关系时，先确认，禁止自行改为 auto。禁止通过任务输入转角数值或布局坐标。

任务目录仅供本地使用，失败记录和回读信息可能含本机路径。对外分享前请另存脱敏副本。
