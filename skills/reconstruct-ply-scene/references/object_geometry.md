# 查询物体位置、尺寸与空间关系

`inspect_object_geometry.py` 从已保存的相机 Z 深度、alpha、关键点、ROI 或已有 SAM mask 提取几何证据，比较候选包围盒与运行时 AABB。适合复核相邻、前后、支撑高度、可见尺寸及摆放冲突。它只在 CPU 使用 NumPy、SciPy、Pillow，不启动模拟器或新的 SAM 推理，也不修改场景。

## 输入与坐标合同

查询 JSON 必须包含 `schema_version: 1`、`depth_convention: "camera_z_m"`、显式 `world_to_scene` 和 `sources`。所有文件路径相对查询文件所在目录解析，也可使用绝对路径。`world_to_scene` 把参考相机的世界坐标变到当前场景坐标；即使两者一致，也要写出单位矩阵。只接受有限的 4×4 刚体变换，不接受缩放、剪切或反射。

每个 source 提供 `cameras`、`reference`、`view_id`：

- `reference/cameras.json` 必须与所选相机文件逐字节一致；相机 `units` 为 `meters`，`up_axis` 为 `Z`，并有 `intrinsics`、宽高及所选视角的 `camera_to_world_opencv`。
- `reference/render_info.json` 必须声明 `depth: "Expected camera-space Z, meters"`；同目录有原始分辨率的 `<view_id>.depth.npy` 和 `<view_id>.alpha.npy`。alpha 的有限值必须在 `[0,1]`，不能传入 `0/255` 灰度图。
- 深度是相机 Z 米值，不能传入欧氏距离或归一化深度。工具使用 `(x + 0.5, y + 0.5)` 像素中心反投影，再应用 `world_to_scene`。
- 关键点与 ROI 坐标取自未经缩放的参考原图，使用整数像素索引。配对图的标题、留白、左右列偏移必须先明确扣除；不能直接把配对图坐标当成原图坐标。

输出 `provenance` 保存查询、工具及可见几何模块、manifest、运行时 AABB、相机、渲染元数据、深度、alpha 和所用 mask 的路径及 SHA-256，并记录相机内参、原始 `camera_to_world_opencv` 和组合后的 `camera_to_scene_opencv`。它记录读取来源；group 中的物体身份仍由调用者核实。

## 查询示例

下面的路径、ID 和像素仅示范格式，运行前替换为项目中已核实的值。输出父目录须存在，输出文件须不存在。

```bash
python skills/reconstruct-ply-scene/scripts/inspect_object_geometry.py \
  --query /work/measurements/geometry_query.json \
  --output /work/measurements/geometry_report.json
```

```json
{
  "schema_version": 1,
  "depth_convention": "camera_z_m",
  "world_to_scene": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
  "sources": {
    "front": {"cameras": "/work/views/front/cameras.json", "reference": "/work/views/front/reference", "view_id": "front_000"},
    "side": {"cameras": "/work/views/side/cameras.json", "reference": "/work/views/side/reference", "view_id": "side_000"}
  },
  "manifest": "/work/layout/scene_manifest.json",
  "runtime_objects": "/work/layout/runtime_objects.json",
  "selections": [
    {"id": "corners", "view": "front", "keypoints": {"left": [120, 160], "right": [260, 160], "top": [190, 100]}},
    {"id": "side_corner", "view": "side", "keypoints": {"same_top": [175, 90]}},
    {"id": "front_surface", "view": "front", "roi_xyxy": [130, 110, 250, 150], "fit_plane": true},
    {"id": "side_surface", "view": "side", "mask": "/work/segmentation/masks/side_surface.png"}
  ],
  "groups": [
    {"id": "observed_object", "selections": ["front_surface", "side_surface"], "scene_object_id": "cabinet_1"}
  ],
  "relations": [
    {"id": "edge_width", "from": ["corners", "left"], "to": ["corners", "right"]}
  ],
  "correspondences": [
    {"id": "top_across_views", "points": [["corners", "top"], ["side_corner", "same_top"]], "tolerance_m": 0.05}
  ],
  "box_checks": [
    {"id": "placement", "scene_object_id": "cabinet_1", "views": ["front", "side"], "entry_scene_z_range_m": [0.3, 1.1]}
  ]
}
```

`sources` 的键是查询内视角别名，`view_id` 是相机文件中的原始 ID；`selection.view` 和 `box_checks.views` 使用别名。查询至少包含非空 `sources`，以及一个 selection 或 box check。`selections`、`groups`、`relations`、`correspondences`、`box_checks` 可按需要省略，各列表内的 `id` 须唯一。只测量点或面时可省略 manifest 和运行时文件；候选比较及 box check 需要 manifest 中对应物体。

## 关键点、表面、合并与关系

每个 selection 必须恰好选择一种输入：`keypoints`、`roi_xyxy` 或 `mask`。关键点是名称到 `[x,y]` 的映射；ROI 是 `[x0,y0,x1,y1]`，右、下界不包含在内。mask 使用已有 SAM 或人工核实的同分辨率二值 `.npy` 或灰度 PNG，只接受值 `0/1/255`。mask 默认收缩 2 像素；ROI 与 mask 默认隔 2 像素采样，并过滤无效深度及 alpha < 0.95 的点。

关键点默认检查半径 1 的局部 patch：中心像素自身必须有效，有效比例至少 0.8，patch 深度最大值减最小值不超过 0.05 米，中位数与中心深度相差不超过 0.02 米。合格点使用 patch 深度中位数；报告保留 `central_camera_z_m`、`median_minus_center_m` 和深度跨度。缺少支持返回 `insufficient_depth`，跨度或中心偏差过大返回 `unstable_depth`，二者均不输出三维点。不要把物体边缘或遮挡交界的失败点当作可靠尺寸。

ROI/mask 不足 32 个有效点时记录 `insufficient_depth`；达到 32 点但有效比例低于 `surface_valid_fraction: 0.8` 时为 `low_support`。比例分母是收缩及步长采样后选中的像素数。非 `ok` selection 保留有效样本的部分几何，但 `eligible_for_group_measurement: false`，拒绝平面拟合并从 group 测量中排除。几何汇总不足 3 点也不估计范围；`geometry.status: ok` 不表示 selection 通过深度支持检查。

`geometry` 返回可见点的中位中心、2%–98% 分位 AABB、XY 主轴下的可见 OBB 尺寸和方向轴；始终保留 `partial_geometry: true`。表面点中位数不是完整物体的 `bbox_center`，可见范围也不是完整尺寸。`yaw_axis_deg` 有 180° 歧义；`yaw_axis_reliable: false` 时不要据此设置物体朝向。

`fit_plane: true` 对选中点拟合平面；至少需要 32 点，第二主轴标准差至少 0.02 米。点近似共线时返回 `degenerate`；95% 残差超过 0.02 米或最小/次小特征值比大于 0.1 时返回 `nonplanar`。仅 `status: ok` 提供平面中心和法向；法向正负仍有歧义，法向的 XY 朝向也不是物体正面朝向。不同面的混合点不应共拟合一个平面。

group 合并指定 selection 中通过检查的有效点，可增加视角覆盖；`point_counts_by_selection` 和 `excluded_selections` 分别记录各 selection 的点数及被排除原因。合并不按视角均衡加权，大 ROI 可能主导结果。`association: "user_asserted_not_automatically_verified"` 表明这是调用者断言的同一物体，不做自动身份关联。

`relations.from/to` 引用 `[selection_id, keypoint_name]`，输出后者减前者的 `delta_scene_xyz_m`、三维距离与水平距离。任一端点无效则关系返回 `insufficient_depth`。数值距离需要结合物体表面与遮挡解释，不能单独证明支撑或接触。

`correspondences.points` 用同样的引用格式声明跨视角的同一个物理特征点；至少两个不同关键点，来自至少两个 source 视角，且必须显式提供正有限值 `tolerance_m`。它记录 `identity: "user_asserted_same_physical_point"` 和 `maximum_pairwise_distance_m`：最大两两距离不超过容差为 `consistent`，否则 `inconsistent`；任一点深度无效则为 `insufficient_depth`。只有一致时提供 `mean_point_scene_m`。一致性检验帮助发现坐标、像素或深度矛盾，不能自动证明调用者认定的身份。

## 比较候选盒与运行时 AABB

manifest 从 `objects` 和 `visual_prototypes` 中按 `id` 查找候选。参与比较的条目必须明确提供盒中心、沿物体局部轴的尺寸和旋转，例如：

```json
{"id": "cabinet_1", "bbox_center": [1.2, 2.3, 0.7], "size_xyz_m": [0.7, 0.45, 1.2], "yaw_deg": 90}
```

`bbox_center` 是场景坐标中的包围盒中心，`position` 是资产/root 位姿，二者不能互换。`size_xyz_m` 是旋转前局部 XYZ 轴的完整盒尺寸，不是旋转后的世界 AABB 尺寸。提供单位四元数 `orientation_xyzw` 时它优先于 `yaw_deg`；否则必须提供绕场景 Z 轴的 `yaw_deg`。

group 的 `scene_object_id` 启用 `candidate_comparison`，输出可见点落入候选 OBB 的比例、到盒的有符号距离分位数（内部为负）及沿候选局部轴的观测跨度。盒内容纳点只表示位置兼容，不证明物体身份、完整尺寸或表面吻合。

`runtime_objects` 是 JSON 列表，每项包含 `id`、`aabb_min`、`aabb_max`。它须已使用当前场景坐标；通常是相同 scene frame 下的 OmniGibson 世界 AABB。工具不再对它应用 `world_to_scene`，不能把不同坐标系的运行时世界值直接混用。group 返回最近的 5 个 `runtime_aabb_neighbors`，按可见点到 AABB 的距离中位数排序；包围盒重叠不能确认身份。

`box_checks` 从指定视角采样射线，与候选 OBB 求入口/出口并对照参考深度。可选 `entry_scene_z_range_m` 筛选**射线进入盒时**的场景 Z 高度，用于聚焦局部高度段；它不是相机深度区间，也不是在整个射线上裁剪盒体。

| 结果 | 可解释的证据 |
| --- | --- |
| `foreground` / `foreground_occluded` | 深度在盒入口之前，可能有前景遮挡；不能据此否定被遮物体。 |
| `in_volume` / `depth_compatible_with_candidate_volume` | 深度在盒内或容差内，与候选体积兼容；不确认身份或表面。 |
| `behind` / `depth_contradicts_candidate_volume` | 深度在盒出口之后，挑战该处实心体积的摆放；先审查空隙、空腔、透明性和混合深度。 |
| `invalid` / `insufficient_depth` | alpha 或深度不足，或有效射线数量/比例不足，无法判断。 |
| `mixed_depth_evidence` | 多类证据混合，需逐视角核实；不是通过状态。 |

所有 box check 保留 `review_required: true` 和视角间状态分歧，不能自动据此删除物体或宣称区域为空。Gaussian 的期望深度可能混合多个表面，即使 alpha 很高也不是经校准的置信度；玻璃与镜面反射尤其不能直接提供实体表面或隐藏完整尺寸。

## 参数与结果保存

可在查询中用 `parameters` 覆盖以下默认值；未知键直接报错。

| 参数 | 默认值 |
| --- | --- |
| `alpha_min` / `patch_valid_fraction` | `0.95` / `0.8` |
| `patch_radius_px` / `patch_depth_spread_max_m` | `1` / `0.05` |
| `patch_center_difference_max_m` / `surface_valid_fraction` | `0.02` / `0.8` |
| `stride_px` / `mask_erode_px` | `2` / `2` |
| `plane_residual_max_m` / `plane_min_span_m` | `0.02` / `0.02` |
| `box_stride_px` / `box_tolerance_m` | `4` / `0.1` |
| `box_min_valid_rays` / `box_min_valid_fraction` | `32` / `0.8` |
| `box_contradiction_fraction` | `0.9` |

`box_contradiction_fraction` 同时用于多数 behind、foreground 或 in_volume 的分类门槛。像素半径和收缩次数可为 0，采样步长及最少射线数须为正整数；比例参数在 `(0,1]`，米制容差为正有限值。所有采样网格从原图 `(0,0)` 开始；改变步长会改变射线计数。

结果保存 `selections`、`groups`、`relations`、`correspondences`、`box_checks`、实际参数与来源哈希。只把经过配对图和其他视角核实的结论写回场景 manifest；保留不完整几何、失败点、遮挡和未知区域的记录。这个查询补充 [SAM 3 测量](segmentation.md)，原有双侧评估、配对审查和新随机 10 视角仍按 [评估流程](evaluation.md) 执行。
