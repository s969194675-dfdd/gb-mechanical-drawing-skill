# 特征标识、孔壁证据与盘件尺寸

在 scripts 目录执行 `python -B feature_inventory.py part.step --catalog`，需要 OCP。默认输出保持原格式。启用后另查 catalog 与 round_intent。坐标均为 STEP 世界坐标，单位 mm。

## 特征与证据

- 同一文件内容、角色和规范化几何生成同一 id。孔按三维有向分段起止点和直径区分。同轴分离孔各自编号，coaxial_ids 表示同轴关系。正交孔沿坐标增大方向排列。换名、换视图和改变纸面比例不改变孔号。STEP 重新导出会改变文件指纹，不提供跨版本的永久编号。
- plate_complete.result.feature_ids 将板件原有局部编号映射到同源三维孔号。round_dimensions.result.dimensions 的 members 和 anchor 关联原生标注句柄。外径与厚度共用盘件号，节圆引用孔阵号。每次核对先确认 source_sha256。
- catalog.bores 沿用 bore_probe 的测量，另外核对贯通包围盒相对外平面的部分斜孔和中断孔。附加判定要求圆柱面、两端环带采样和略缩 0.00001 mm 半径的实体布尔相交检查。EXTERIOR_RIMS_AND_CLEAR_CORE 表示这些有限几何证据成立。环带采样不能证明任意微小缺口均已排除。
- junctions 按非平行内圆柱面共用的真实非退化拓扑边记录相接壁面。wall_junctions 关联轴线与直径匹配的相接证据，同轴同径不同深段仍须复核。不得从相接推断钻削顺序、流通能力、功能或盲孔加工深度。
- candidates 为未确认的圆柱面或分段，可能包括圆角、开槽和环腔。墙面跨度、轴线到相交面的距离和钻削深度不可互换。clear_core 为真而 supported_rims 为假时仍为 UNVERIFIED。INTERNAL_ENLARGEMENT 表示中间扩大，不能仅据此判定油槽。MEASURED 不代表整图合格。

## 圆盘与法兰

round_intent 适用于 Z 轴单实体、平端面、同轴圆柱外形、完整轴向直孔或台阶通孔。列出外径、总厚、外形台阶、中心孔及孔阵。按分段直径、轴向起止和节圆半径分组，至少三孔并逐项校验角间距，列出实际相位。额外偏置孔保留 unassigned 和 REVIEW。带颈法兰及沉孔组只给测量与分组。非本模板返回 UNVERIFIED。

平盘或单一均布直通孔阵的平法兰可在 [综合审图](review_sheet.md) 的 checks 中显式启用。下例为圆心位于世界原点、底面 Z=0 的盘件，偏移是世界零点在各视图的纸面位置。

```json
{"round_dimensions":true,"views":[
  {"view":"top","offset":[156,120],"scale":1},
  {"view":"front","offset":[156,215],"scale":1}
]}
```

要求 gb_skill 原生模板、同源 STEP、模型空间 DXF、单页矢量 PDF。俯视圆面在下，主视厚度在上，同尺度横向对齐。轮廓直径使用唯一原生直径尺寸，孔组以数量乘号前缀标在任一成员上。节圆为中心层细点画圆，PDF 需保留对应图层和足够的分段笔画。板厚用完整外侧边及外置尺寸线。查看 checks.round_dimensions 中的 status 和 result。

CLEAR_SCOPED 仅覆盖 FLAT_DISK_NOMINAL。仅核对几何角间距，不验角向基准标注、全部中心线、孔壁虚线、公差、PDF 每个字形和制造要求。其他检查单独计入总评。节圆直径线与其他直径线在圆心相交仍可能触发布局 CROSS，须人工复核。[联合排版](round_layout.md)还支持对径点外置的原生节圆直径。
