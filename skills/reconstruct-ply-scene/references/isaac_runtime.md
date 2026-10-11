# 独立 Isaac Sim 运行时

OmniGibson 继续作为资产来源和构建工具。纯查看、导航及物理交互场景可以交付标准 USD 和原生材质依赖，不依赖 BEHAVIOR 任务评测。粒子、加热、湿润等 OG Python 状态效果不因导出 USD 自动获得支持；用户若需要这些行为，单独实现并验证。

构建与迭代优先使用 [常驻 OmniGibson 服务](resident_runtime.md)，保持场景已加载并增量修改。使用服务的 `export` 命令，或在已初始化、完成当前阶段摆放与材质配置的 OmniGibson 环境中调用：

```python
from ply_scene_reconstructor.export_isaac_scene import export_scene
export_scene(env, output_directory)
```

输出目录必须不存在。导出读取 Fabric 中的当前物体与 link 位姿，保留关节、刚体和碰撞，复制所需原生贴图及 OG MDL，并去掉只能属于当前进程的渲染图。`scene_package.json` 保存物体、资源摘要及渲染设置。数据集和 key 只供构建阶段使用；场景包仍含有授权资产，不默认提交到 Git 或公开分发。

仅保存 link 位姿不足以保留开门状态：PhysX 初始化 articulation 时可能把关节重置到零。当前 `standalone-isaac-scene-v2` 同时写入真实关节位置和速度的 `PhysicsJointStateAPI`，旋转从运行时弧度转换为 USD 的度，滑动使用米；不修改关节枢轴或增加驱动来固定画面。旧 v1 场景包须用当前工具重新导出。

用目标 Isaac Sim Python 运行：

```bash
python -m ply_scene_reconstructor render-isaac-views --scene-dir /path/to/package \
  --cameras /path/to/cameras.json --output /path/to/new_render
```

该工具实际打开 USD、运行地面接触探针、逐相机渲染，并检查本进程没有导入 OmniGibson。构建阶段需有已稳定落地的球体 `floor_contact_probe`；导出记录其位置、半径和稳定高度，独立运行时从高处释放同尺寸球体并检查落点误差。用容器验证时只挂载场景包、工具和相机，不挂载数据集或 key。

物理推进后还会逐关节核对导出状态，保存 `joint_initialization_check.json`。位置变化超出行程 2% 时停止渲染；无界转轴使用 1°、无界滑轨使用 1 cm。检查失败要区分导出状态丢失和原场景仍在运动/碰撞，先修复并重新导出，不能跳过门槛。初始化状态保留不等于关节开合或全场交互通过。

渲染使用 [Isaac Sim 5.1 Replicator 的零时间步捕获](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/replicator_tutorials/tutorial_replicator_getting_started.html)，物理状态在一批相机之间保持不变。相机内参与 PLY 一致，结果交给 `ply-scene make-review-pairs`、`ply-scene compare-views` 和 `ply-scene evaluate-sam3-views`；这些报告写明实际后端。独立运行通过和视觉、导航、关节通过是不同检查，分别记录。首次导出还须用同一批相机对比 OG 与 Isaac Sim 的输出，发现光照、材质或位姿差异先修导出或运行设置，再继续场景评分。
