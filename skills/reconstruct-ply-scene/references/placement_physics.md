# 摆放穿透检查与重力落稳

`simready_pass` 证明逐资产的结构合同通过，不证明实例摆放无穿透，也不证明物体会落在预期支撑面。第一阶段可以运行只读穿透检查；第四阶段在正式入场后执行落稳、接触及交互验证。早期原型的诊断结果不能升级为 SimReady 通过。

## 只读穿透检查

常驻服务加载本版工具后运行：

```bash
python -m ply_scene_reconstructor check-scene-placement \
  --socket /work/runtime/og.sock --output /work/physics/placement_v01
```

工具不推进物理、不移动对象，读取当前刚体位姿与碰撞几何，先做物体 AABB 粗筛，再逐凸部件执行分离轴检查。支持：

- `convexHull`、`convexDecomposition`：调用 PhysX cooking 接口获取碰撞表示的各凸部件，逐个检查，保留空腔。不会把整张凹网格或整件家具强行当成一个凸包。
- `boundingCube` 和 USD Cube：按实际局部盒及变换检查。
- SDF、三角网格、球/胶囊等当前未支持的表示，以及缺少有效碰撞几何的物体：记录 `coverage_issues`，不会作为“无穿透”通过。需要支持时扩展对应几何算法，不允许静默改成包围盒精检。

使用实时 link 位姿更新碰撞部件的位置；无渲染的物理步可能尚未刷新 Fabric 世界矩阵，不能直接拿缓存矩阵判定落稳后的接触。

输出：

- `collision_snapshot.json`：逐物体、link、碰撞部件及世界坐标顶点，记录常驻 session/revision 和已加载 manifest 来源；仅作诊断，不成为场景可见几何。
- `report.json`：物体对、碰撞部件、各凸对穿透深度和分离方向、近似位置，以及覆盖缺口。`location_world_m` 是重叠 AABB 中心，**不是 PhysX 接触点**；`max_piece_penetration_m` 不是整个复合物体的全局最小移动距离。

默认容差 `--tolerance-m 0.003` 米。小于容差的轻微穿透和间隙标为 `within_tolerance`，超过容差标为 `penetrating`；保留具体数值。容差用于接触数值误差，不能为了掩盖穿模反复放宽。正常相邻接触不等同穿模，物体完全陷入实心碰撞体仍须检出。

独立 CPU 复核无需启动模拟器，使用 NumPy / SciPy：

```bash
python -m ply_scene_reconstructor check-scene-placement \
  --snapshot /work/physics/placement_v01/collision_snapshot.json --output /work/physics/replay_v01
```

只检查不同物体之间的碰撞代理，不检查同物体 link 自碰撞，也不验证可见网格。检查几何重叠时不采用仿真碰撞过滤；被过滤的物体对仍可能发生视觉穿模。建筑有意交接等例外可用 `--exclusions exclusions.json`，列表每项必须包含两个物体 ID 和具体理由：

```json
[{"objects": ["wall_east", "wall_north"], "reason": "独立墙体在已测量的建筑角点交接；不涉及通道或家具"}]
```

例外在报告中显式列出，不能自动忽略“固定—固定”物体对或家具与支撑面的严重穿透。`collision_proxy_check_pass` 仅覆盖当前支持的碰撞代理、物体范围和明确例外；不替代全场物理、导航或图像验收。未知表示或未检查对象保留为未完成。

## 有界落稳预览

可以把杯子、书、箱子等动态刚体放在目标支撑面上方一小段距离，再通过重力落稳。先确认水平位置、朝向与目标支撑面；重力不会替你纠正桌子左右位置，也可能让物体倾倒或滑落。布料形变、门铰链和抽屉运动不适用此刚体落稳工具。

查询明确选择物体及预期支撑对象，并限制下落/上移、水平偏移和旋转：

```json
{
  "schema_version": 1,
  "objects": [{"id": "cup_01", "support_id": "desk_01", "max_drop_m": 0.10,
               "max_horizontal_m": 0.03, "max_rotation_deg": 10}],
  "settings": {"max_seconds": 3, "stable_seconds": 0.4, "min_seconds": 0.5,
               "linear_speed_m_s": 0.01, "angular_speed_rad_s": 0.02,
               "penetration_tolerance_m": 0.003}
}
```

```bash
python -m ply_scene_reconstructor settle-scene --socket /work/runtime/og.sock \
  --query /work/physics/settle_query.json --output /work/physics/settle_v01
```

- 选择对象必须已是未固定、无运动关节、启用重力的动态刚体；工具不会自动解除固定基座、改变碰撞或重写质量。动态支撑对象也须纳入选择列表，避免只采用上层物体位姿却遗漏下层移动。
- 初始穿透检查失败或碰撞覆盖不完整时，不推进物理，保存拒绝原因。可用查询中的 `exclusions` 显式记录建筑交接等例外，格式同上。
- 最多模拟指定时长，上限 30 秒；逐步记录速度、位移与转角，越界立即停止。需要持续低速、最终支撑接触且无超容差穿透；最终支撑是碰撞几何的向上接触证据，不是接触力或承载能力测量。
- 预览推进整个物理场景，结束时恢复全部对象状态，包含位姿、速度和关节；模拟时钟仍有推进，不用于回滚时间相关任务。未选择物体发生超过 3 毫米、0.1 度或关节位置变化时记录并拒绝落稳通过，避免采用局部结果破坏相邻关系。
- 输出前后碰撞快照/报告、逐步轨迹、原位姿与 `proposed_poses.json`。候选位姿是 **root 世界位置和 xyzw 四元数，不是包围盒中心**；即使未通过也保存结果用于定位。失败结果不能直接采用。
- `settling_pass` 仅表示选择对象在本次约束下通过落稳预览，不表示逐资产 admission、完整动态稳定性、关节或导航通过。物理错误抛出，恢复失败时终止服务，不能继续从未知状态渲染。

确认通过后，将候选位姿写入新版本 manifest，通过常驻 `update` 加载并重新检查；工具不自动覆盖原布局。需要 bbox-center 的原型入口须根据 root 位姿与该资产的中心偏移转换，不能直接复制字段。重新捕获受影响区域的 PLY / 重建同相机对照，并保留本轮全新随机 10 视角及 RGB/SAM 评估。姿态变化若破坏参考布局，优先修正初始摆放或碰撞代理，不把“物理会处理”作为放置错误的理由。

## 验证与接口依据

普通测试运行 `python -m unittest discover -s tests -p 'test_scene_placement.py' -v`。在现有 OmniGibson / Isaac Sim 环境显式执行 `python tests/placement_runtime_smoke.py /work/new_smoke_output`，验证碰撞快照、真实重力下落、场景恢复、初始穿模拒绝和固定物体拒绝；该合成夹具不是场景的 SimReady 入场报告。

实现依据本机 OmniGibson 实时刚体接口及 [PhysX cooking / scene-query API](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/107.3/extensions/runtime/source/omni.physx/docs/api/python.html)。普通 `overlap_mesh` 会对输入网格使用凸近似，因此不直接把其结果用作凹物体内腔的确定穿透证据。
