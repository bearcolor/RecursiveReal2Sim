# 目标物体的补充诊断相机

`ply-scene plan-object-views` 为已指定的目标盒生成正面、左右斜视和较高俯视四个候选，再用已保存的原始 PLY 深度、alpha 验证投影大小和可见几何支持。工具只读场景数据，不启动渲染器、SAM 或模拟器，不修改物体。这些固定近景补充每轮随机 10 视角，不能替代随机验收。

先准备实测的 free-space 灰度 PNG：纯白是已知可用位置，其他像素是障碍或未知；第 0 行对应最大 Y，`origin_xy` 是地图左下角，分辨率为米/像素。地图必须说明它检查过的场景高度范围，不能把地面空闲当作高处无障碍。所有目标盒、地图和三维障碍都使用米制、Z-up **scene 坐标**；`scene_to_world` 是把 scene 坐标变到参考 PLY 相机世界的显式刚体变换，禁止缩放、反射或剪切。

保存 `/work/object_views/query.json`：

```json
{
  "schema_version": 1,
  "units": "meters",
  "up_axis": "Z",
  "scene_to_world": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],
  "target": {"id": "cabinet_1", "bbox_center": [1.2, 2.0, 0.7], "size_xyz_m": [0.8, 0.5, 1.4], "yaw_deg": 90},
  "free_space": {
    "path": "free_space.png",
    "origin_xy": [-4, -4],
    "resolution_m": 0.05,
    "measured_height_range_scene_m": [0.5, 3.5]
  },
  "obstacle_evidence": "obstacles.json",
  "parameters": {"width": 960, "height": 640, "clearance_m": 0.35}
}
```

`bbox_center` 是盒中心，不能使用资产 root 的 `position` 代替；`size_xyz_m` 是旋转前局部轴上的完整盒尺寸。这里仅接受直立目标的 `yaw_deg`，不用四元数。**目标局部 -Y 约定为名义正面**，工具不推断家具的真实正面；如果盒朝向尚未核实，生成的正面也只是待确认候选。路径相对于 query 文件解析，也可使用绝对路径。

保存同目录 `obstacles.json`，填写实测的三维障碍盒：

```json
{
  "schema_version": 1,
  "units": "meters",
  "up_axis": "Z",
  "coordinate_frame": "scene",
  "coverage": "partial",
  "boxes": [
    {"id": "measured_shelf", "bbox_center": [0.0, 1.0, 1.0], "size_xyz_m": [0.4, 0.6, 2.0], "yaw_deg": 0}
  ]
}
```

障碍盒可用 `yaw_deg`，也可用单位 `orientation_xyzw`。没有实测三维障碍时填写 `boxes: []`，仍必须声明 `coverage: "partial"`，未知空间不会因此变成无障碍空间。工具按相机位置到这些盒的距离检查净空，也检查目标盒；不能用少量盒替代整个参考和重建的三维碰撞检查。

生成相机：

```bash
python -m ply_scene_reconstructor plan-object-views plan \
  --query /work/object_views/query.json --output /work/object_views/plan_01
```

输出目录必须不存在，包含通用 `cameras.json` 和 `plan.json`。相机使用现有 OpenCV camera-to-world、OpenGL xyzw、原始内参和分辨率约定，生成位姿属于原始 PLY 的参考 world。只有 OmniGibson/Isaac Sim 场景也已对齐到这个共同 world，才能把同一文件交给两侧现有渲染器；`scene_to_world` 只转换输入测量与相机，不会自动变换重建场景。非单位变换下，仍在 scene 坐标的 manifest 不能直接使用这些 world 相机作双侧比较。

固定机位没有随机 seed。距离按目标包围球、相机视场和 `framing_margin` 计算；默认方向为正面、左右 35° 斜视、较高 55° 俯视。低机位朝向目标时使用 15° 仰角位置。

`plan.json` 保留四个候选及拒绝原因：地图外、地图未知/占用、地图净空不足、超过实测高度范围、实测三维障碍过近、目标入镜不足或像素太小。地图净空从像素中心距离中扣除障碍像素的半个对角线，以及相机到所在自由像素中心的实际 XY 偏移，作为保守下界。只有未被拒绝的候选进入 `cameras.json`，状态仍为 `candidate_requires_capture`；所有候选都保留 `collision_free_confirmed: false`。全部被拒绝时报告 `no_candidates`，相机列表为空，应核对测量证据与目标参数再生成新计划。

按已有流程实际渲染 PLY 和当前模拟场景，双方共用生成的相机文件。例如已有本地 3DGS 环境时：

```bash
python -m ply_scene_reconstructor render-ply-views \
  --ply /data/scene.ply --cameras /work/object_views/plan_01/cameras.json --output /work/object_views/reference_01

python -m ply_scene_reconstructor plan-object-views validate \
  --plan /work/object_views/plan_01/plan.json --reference /work/object_views/reference_01 \
  --output /work/object_views/capture_01.json
```

`validate` 本身不需要 GPU。它拒绝被修改的计划相机，要求参考目录的 `cameras.json` 与计划逐字节一致、`render_info.json` 声明原始 `.ply` 来源及 `Expected camera-space Z, meters`，并读取各视角原始分辨率的 `.depth.npy` 与 `.alpha.npy`。深度按 camera-Z 参数与目标 OBB 射线区间比较，复用 [物体几何核验](object_geometry.md) 的相交和分类方法。

验证结果逐视角记录：

- `reference_depth_supported`：投影画幅和像素大小满足参数，且有效参考深度足够、达到指定比例的射线深度在目标盒内。
- `foreground_occluded`：至少 80% 有效射线落在盒前，目标方向存在前景遮挡。
- `no_volume_depth_support`：至少 80% 有效射线落在盒后，此目标盒缺少相应深度支持；不表示对象不存在。
- `low_support`：有效深度或 alpha 支持不足。
- `mixed_depth_unconfirmed` / `target_not_framed`：证据混合，或目标画幅/像素检查未满足。

默认参数：`framing_margin: 1.25`、`vertical_fov_deg: 65`、`min_projected_side_px: 64`、`min_in_frame_fraction: 0.95`、`stride_px: 4`、`alpha_min: 0.95`、`depth_tolerance_m: 0.1`、`min_valid_rays: 32`、`min_valid_fraction: 0.8`、`min_in_volume_fraction: 0.5`。这些值可以在 query 的 `parameters` 中显式修改。入镜比例是投影包围矩形的比例，不是 SAM 物体掩码覆盖率。容差会扩大深度兼容区间，应按目标尺度核实，不能把很小的物体和大容差组合当成身份确认。

报告保存查询、地图、障碍证据、相机、计划、深度、alpha、渲染元数据与工具源码的 SHA-256。`numeric_diagnostic_checks_pass` 只表示上述数值检查，所有视角仍标 `semantic_identity_confirmed: false`、`collision_free_confirmed: false`、`review_required: true`；镜面、玻璃、空心盒和 Gaussian 混合深度需要其他视角与同相机配对原图核实。可见深度不能证明完整尺寸或语义身份，也不能证明当前重建侧没有额外遮挡。继续用 `ply-scene make-review-pairs` 生成两侧配对审查图，并按原有随机批次流程验收。
