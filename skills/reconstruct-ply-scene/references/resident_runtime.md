# 常驻 OmniGibson 渲染与增量加载

迭代默认保持一个 OmniGibson 进程和已加载的场景，避免每次相机请求重启模拟器或重建 Environment。客户端只依赖 Python 标准库，使用本机 Unix socket；所有模拟器操作在服务进程主线程串行执行。空闲和捕获期间不推进物理，也不持续占用 GPU 渲染。

## 启动一次，重复请求

在当前已可工作的 OG 环境中启动服务；容器需要把 socket 目录和项目工作区挂载到客户端使用的同一绝对路径。数据集/key 沿用已有只读挂载，不传进请求或日志。容器以 root 运行时传 `--owner-uid` 为宿主用户 UID，socket 权限为 0600。

```bash
OMNIGIBSON_HEADLESS=1 python -m ply_scene_reconstructor og-scene-service serve \
  --scene-builder /work/build_scene.py --scene-dir /work/reconstruction_v1 \
  --socket /work/runtime/og.sock > /work/runtime/worker.log 2>&1
```

这是持续运行的前台命令，放入项目的持久进程/容器管理方式中。等 `og.ready.json` 出现并且 `status` 返回后再发送任务；ready 文件不是实时健康检查。不要为每个请求再次执行启动命令。

```bash
python -m ply_scene_reconstructor og-scene-service status --socket /work/runtime/og.sock
python -m ply_scene_reconstructor og-scene-service update --socket /work/runtime/og.sock --scene-dir /work/reconstruction_v2
python -m ply_scene_reconstructor render-og-views --socket /work/runtime/og.sock \
  --cameras /work/batch_6102/cameras.json --output /work/batch_6102/omnigibson
python -m ply_scene_reconstructor og-scene-service export --socket /work/runtime/og.sock --output /work/checkpoint_v2
```

`update` 成功才捕获该版本；先把改动持久化到项目 manifest 和版本化资产中，再请求增量加载。结果包含 session ID、进程 PID、revision、已加载 manifest 的 hash、首次加载耗时和增量更新耗时。每次捕获保存这些来源及实际相机位姿/内参；不能把磁盘上新 manifest 的 hash 冒充尚未加载的场景。输出目录必须是新的。

正常搭建过程默认经 [过程录制器](scene_recording.md) 记录：用 `record --scene-dir 新版本 --title 修改说明` 包住一次增量更新与固定机位捕获，按有意义的修改批次保存日志，不逐 API 记录。此入口使用现有 `status/update/render/export` 命令，无需升级或重启 worker；后续随机视角评估仍单独执行。

`ply-scene render-og-views --scene-builder ...` 保留为明确的一次性兼容入口，不再作为迭代默认方式。需要结束时显式发送 `ply-scene og-scene-service shutdown --socket ...`。客户端超时不代表任务没执行，不能自动重放更新或渲染；先查进程、日志和输出。命令失败会使服务退出，禁止从半更新状态继续出图。发现遗留 socket/ready 文件时先核实原进程已退出，再清理并从保存的 manifest 重启。

## 场景加载器接口

项目的 `build_scene.py` 提供三个函数，模块顶层不得进入 UI 循环：

- `build_scene(scene_dir)`：仅在服务启动时创建 Environment，执行该项目当前阶段所需的初始化，返回环境。
- `describe_scene(env)`：返回已加载的 manifest 路径/hash、当前阶段、尚待 SimReady 的原型等来源信息。
- `update_scene(env, scene_dir)`：先检查新输入，再更新受影响物体，成功后更新环境内保存的描述并返回改动报告；不能再次调用 `build_scene()` 或创建整个 Environment。

使用本技能 `objects` / `simready` / `visual_prototypes` 格式的项目可以使用 `og_scene_manifest.py`：

```python
from ply_scene_reconstructor.og_scene_manifest import read_manifest, apply_update

# 首次 build_scene 完成后，保存与实际加载输入一致的快照。
env._reconstruction_manifest = read_manifest(scene_dir / "scene_manifest.json")

def update_scene(env, scene_dir):
    after = read_manifest(scene_dir / "scene_manifest.json")
    report = apply_update(env, env._reconstruction_manifest, after)
    env._reconstruction_manifest = after
    return report
```

该工具继续对正式资产执行 `admit_scene.preflight`，视觉原型必须明确 `simready_status: pending`。位置/朝向/关节姿态变化直接更新；模型、尺度、物理配置变化只重载相关对象。未变化对象保留实例，结构增删初始化后恢复其他对象的状态。正式资产的尺寸来自已通过检查的 USD；原型只允许正的均匀尺度。资产及其依赖必须写入新的不可变版本路径，禁止原地改写已经被 USD 层缓存引用的文件。

材质调整通过 manifest 的 `material_overrides` 文件提交；增加或修改数值直接应用，删除参数时仅重载受影响物体以恢复原生值。这样重启与常驻更新得到同一套配置，不产生只存在于进程内的隐式修补。转换坐标系、全局物理设置、场景类型或服务代码变化需要明确重启；新增对象不应触发全场重启。

增删或替换资产时先保存未变化对象的状态，停止物理时间线，再修改 USD，最后恢复时间线及对象状态。这不重启进程、Environment 或全场资产；可避免原生关节资产加载时重建碰撞体导致 PhysX tensor view 在加载中途失效。仅改位姿、颜色或请求渲染不停止时间线。结构更新可能为初始化推进物理，但捕获时不推进。它不替代第四阶段的物理测试；保留原型及交互待办，不能把渲染成功宣称为动态稳定。导出从当前运行状态读取，独立 Isaac Sim 验证仍按 [isaac_runtime.md](isaac_runtime.md) 执行。

## 显存与成对审查

服务支持 `check_placement` 和 `settle_preview` 请求，分别由 `ply-scene check-scene-placement --socket`、`ply-scene settle-scene --socket` 调用，见 [摆放物理检查](placement_physics.md)。前者只读实时碰撞几何；后者有界推进物理并恢复对象状态，保存待采用位姿，不修改 manifest 或 revision。采用结果仍须新建 manifest 后调用 `update`。旧服务进程未加载新命令时，先保存检查点，再为此次服务代码升级重启一次；不能向旧进程试发未知命令，也不为每次检查重启。

常驻会保留显存。PLY 与 SAM 3 按显存余量安排：可先渲染本轮 PLY，再在常驻进程空闲时运行能容纳的评估；不要求多个 GPU 任务并发。显存确实不足时记录原因并保存检查点后显式关闭服务，为重任务让出显存，再恢复。不能把每轮无条件关闭包装成常驻。

相机随机采样和审查合同保持不变：每轮新 seed 的 10 视角加必要局部诊断，PLY 与 OG 共用相机文件，输出由 `ply-scene make-review-pairs` 配对。服务提速不允许复用过期重建图、减少视角、改分辨率或放宽评分。

验证常驻实现时，至少连续捕获两次并核实 session ID/PID 相同、没有第二次全场加载，再更新一个位姿及一个资产，确认仅预期对象变化。记录实际耗时；不要把省下的启动时间当作 GPU 渲染本身也等比例加速。
