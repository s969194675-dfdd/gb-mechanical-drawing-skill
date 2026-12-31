# 出图与审图预检

先把交付目标和来图来源分别传入。程序只读本机证据，输出包含本机路径，仅在本地保管。它不启动 CAD、不安装依赖、不复制字体。先确认目标和原生操作授权，再使用命令中的隔离副本。

```text
delivery_policy.py plan --task author --target autocad --font auto --json
delivery_policy.py plan --task author --target dual --font fangsong --template round --printing --json
delivery_policy.py plan --task review --target neutral --source solidworks --format dxf --json
delivery_policy.py plan --task review --target caxa --source skill --font fangsong --json
delivery_policy.py plan --task review --target pdf --format pdf --json
```

## 如何使用计划

1. `preflight` 退出码 0 READY 表示可进入计划，1 PARTIAL 仅执行可用部分，2 BLOCKED 先处理阻断。检查 `blockers`、`gaps` 和 `checks`。任何预检的 `acceptance` 和待做专项均为 UNVERIFIED。NOT_APPLICABLE 仅指不在本次要求内。验证后单列结果与证据，沿用原门禁的 REVIEW、PARTIAL 和限定通过范围。
2. `author` 仅以空闲的 Windows AutoCAD 为原生后端。按 [出图说明](authoring.md) 将 `font.options` 原样传给 GBDrawing。重新确认会话空闲及程序可信，另存至新目录，保留 DWG、同名 DXF/PDF 与原生回执。环境变化后重新预检。计划不创建图纸。
3. `review` 输入 DXF 需要同名 PDF。来源 skill、solidworks、autocad、caxa、unknown 分别映射到 gb_skill、solidworks、autocad_iso、caxa、auto。未知或第三方来图没指定字体时先检查原样式，勿套用自绘默认值。角色缺失、低置信度或无图模真值须保留缺口。只有 PDF 时渲染后逐页核对，无法证明原生绑定、实体和可编辑性。DWG 先由可信原生环境另行导出。
4. `commands` 给出脚本名及参数数组，按参数传递，勿拼成命令字符串。脚本位于本技能 scripts，替换花括号占位符并保留字体 JSON 为单个参数。没有计划所需输入时保留未验证。单图严格审核与综合审图均须看结果。添加 `--step` 请求图模核对，另提供对应视图、关键尺寸等检查配置。`--template round` 需要受支持的平盘、STEP、含 views 和 round_dimensions 的检查文件及可信原生回执。已有 checks.lettering 与传入字体冲突时停止。批量审核沿用 release_gate，同一要求下使用对应来源与静态专项参数。
5. `--target autocad` 不探测 CAXA 安装，也不要求其专项。`caxa` 增加交换字段、打开和回存，`dual` 还要求两端改径、重开与动态关联。只有标准双 SHX 的交换任务启用 `--caxa-compat`。历史剖视模板 `--template section_shx` 独立保留同一字体规则。仿宋按 [字体与交换](lettering.md) 核对字体族、GDT、字段、缓存和匿名块。无 CAXA 也应跑静态项，打开命令仅供授权后在独立会话操作，返回 PID 不证明通过。按需加 `--printing` 核验范围、比例、裁切和实尺。`pdf` 专注纸面，`neutral` 只做离线审图，`custom` 需显式字体规范。也接受各模式完整名称。`--format` 为 author 交付格式或 review 可用输入类型。
6. 字体依次取 `--font`、`--standard`、`--project`、默认 gbt_shx。用户与强制规范冲突时保留请求并阻断。指定替代须获用户明确允许后重新传入。内置名 gbt_shx、ttf_fangsong 或传入 [自定义 JSON](lettering.md)。可重复 `--font-dir` 仅核对资源，不注册字体。仅外部找到、同名异指纹或字形不全时核实环境。补充 `--text` 检查目标 TTF 的额外正文字符，勿传入 CAD 代码。加 `--catalog` 查看常用资源。
7. `--autocad-exe`、`--solidworks-exe`、`--caxa-exe` 或对应大写环境变量 AUTOCAD_EXE、SOLIDWORKS_EXE、CAXA_EXE 可指定本地程序。无效覆盖不回退。可用 AUTOCAD_FONT_DIR 提示资源目录。注册、版本信息、当前配置的本地支持目录与模块发现均属静态证据。指定程序与 COM 默认选择不一致时不能保证正确启动。不可据此切换注册或覆盖他人会话。Core Console 只比较同目录产品主次版本。SolidWorks 仅识别与审图。多版本、受限注册表、网络路径、环境替换和未加载配置可能形成缺口。
8. L1 文件与指纹，L2 双 SHX 只验头及角色，TTF/TTC 借可选 fonttools 检查族和样本字符映射。TTC 只盘点，不能作为当前自定义 TTF 出图输入。GDT 的 n/v/w/x 仅为映射证据。L3 必须原生绑定及重开回读，L4 仍需 PDF 字形、文字包络及工程符号实测。字体文件存在、同名、同字节或单次打开均不证明交换无损。
