# 工程图合成训练 · 第 01 批

这是项目 skill 的专项练习和留出评测，不改模型权重，也不替代生产发布检查。先跑发布预检指南中的两套回归确认底层，训练只使用合成题，不覆盖任何历史图纸。

## 题面和评分依据

- 制图题用 [drawing_training_tasks.json](fixtures/drawing_training_tasks.json)，评分时读取 [drawing_training_key.json](fixtures/drawing_training_key.json)。
- 剖切题用 [section_tasks.json](fixtures/section_tasks.json)，评分时读取 [section_key.json](fixtures/section_key.json)。

## 使用顺序

1. 用 questions 输出练习（practice）或留出题（holdout）。发给作答者的只有题面和题目提供的输入，不能在作答前读取答案文件、评分报告或样图的正误页判据。要求提供图号/视图/实体位置、单位、计算或读取依据；未给材料、公差、工艺时保留待确认。
2. 作答者先交 JSON：顶层为题号，每题为字段对象；遇到证据不足填 null。评估者在独立回合运行 grade。默认不打印答案，需要教学反馈才使用 --reveal。以案例和字段分别统计，Pass、Fail、Not evaluated 不合并；不允许把漏答记通过。
3. 每轮先在练习组验证规则，再用留出组测试是否能迁移。留出组看过答案或被用于调规则后，标为已暴露，后续用不同几何类型和未知样例重新留出，不能当成新的盲测。
4. 样例 PDF 只训练局部几何读回。绘图任务另需独立回读能编辑的原生 CAD、模型引用、视图、图层和标注；纸面比例、GD&T 实际可检性、空白/遮挡及发布权限分开验收。

## 运行方式

先将 $s 设为本 Skill 根目录（见 SKILL.md），specimens 需要 PyMuPDF。questions 默认不读答案键。

    $s = "<path-to-this-skill>"
    python -B "$s/scripts/drawing_training.py" questions --split holdout
    python -B "$s/scripts/drawing_training.py" grade ".\你的作答.json" --split holdout
    python -B "$s/scripts/drawing_training.py" selftest
    python -B "$s/scripts/drawing_training.py" specimens

## 这一批

9 道练习、6 道首次留出题，涉及第一角、剖视、盲孔/盲螺纹、位置度、尺寸链、槽拓扑、BOM、出图缩放和跨格式冲突。样图为盲孔 H01 和折转剖视 H02，各有两张未标正误的矢量 PDF（可由 `specimens` 命令离线生成）；评估者使用的解析答案留在独立 JSON。题内数值是合成输入，不声称是 GB/T 通用阈值。

参考口径：[GB/T 14692 投影法目录](https://std.samr.gov.cn/gb/search/gbDetailedCNF?id=71F772D774EED3A7E05397BE0A0AB82A)；[GB/T 4458.6 剖视图和断面图目录](https://std.samr.gov.cn/gb/search/gbDetailed?id=71F772D78FA4D3A7E05397BE0A0AB82A)；[GB/T 1182 几何公差标注目录](https://std.samr.gov.cn/gb/search/gbDetailed?id=7643B2F25130267CE05397BE0A0AAF6A)。实际工程按图纸合同所指定标准版本及全文执行。

## 第 02 批：AutoCAD 原生二维样件

在独立工作目录中保存留出输入 N01 阶梯隔套、N02 定位板的可编辑 DWG、同名 DXF 和矢量 PDF。验证分三步：只读重开原件并复核原生尺寸；独立按 DXF 几何核对端环、剖切区、孔位和槽闭合；从 PDF 实际线条回读纸面尺度，不以标题栏代替。

训练教训：AutoCAD 原生直径尺寸默认有直径符号，不能再把 %%c 与占位符叠加；线性尺寸表达直径时是另一个语义。只看误报标签不够，要回读实际尺寸块及绘图。N02 原稿的直径线也穿过槽端，调整方向后，以线段到槽端圆心距离重新核实。

## 第 03 批 · 轴向截面与线性尺寸

12 道合成题归为练习。答题前只发送题面，交卷后再评分。分值按完整题目和字段分别记录。已经看过的题不能再作为独立留出题。

    python -B "$s/scripts/drawing_training.py" --batch section questions
    python -B "$s/scripts/drawing_training.py" --batch section grade answers.json
    python -B "$s/scripts/drawing_training.py" --batch section selftest
    python -B "$s/scripts/regression_sections.py"

最后一项使用自包含合成样图和模拟对象验证模板参数、排布失败和实体改动，需安装 Shapely 2 及 PyMuPDF（pywin32 仅原生绘图需要）。不会启动 CAD。

## 图面自动识别与独立评分

给定几何对象后判断冲突时，使用[独立封存和评分流程](sheet_review.md)。不得复用已公开的首测成绩作为新一轮盲测。

若需考查从文字任务到实际图纸，使用[空白图纸盲测](paired_exercise.md)。首稿、修正后重放和新题首测分别计分，保留原生回执和打印证据。
