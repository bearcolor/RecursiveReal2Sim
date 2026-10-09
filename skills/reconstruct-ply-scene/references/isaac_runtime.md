# 独立 Isaac Sim 运行时

OmniGibson 继续作为资产来源和构建工具。纯查看、导航及物理交互场景可以交付标准 USD 和原生材质依赖，不依赖 BEHAVIOR 任务评测。粒子、加热、湿润等 OG Python 状态效果不因导出 USD 自动获得支持；用户若需要这些行为，单独实现并验证。

在已初始化、完成摆放及材质调色的 OmniGibson 环境中调用：

```python
from export_isaac_scene import export_scene
export_scene(env, output_directory)
```

输出目录必须不存在。导出读取 Fabric 中的当前物体与 link 位姿，保留关节、刚体和碰撞，复制所需原生贴图及 OG MDL，并去掉只能属于当前进程的渲染图。`scene_package.json` 保存物体、资源摘要及渲染设置。数据集和 key 只供构建阶段使用；场景包仍含有授权资产，不默认提交到 Git 或公开分发。

用目标 Isaac Sim Python 运行：

```bash
python render_isaac_views.py --scene-dir /path/to/package \
  --cameras /path/to/cameras.json --output /path/to/new_render
```

该工具实际打开 USD、运行地面接触探针、逐相机渲染，并检查本进程没有导入 OmniGibson。构建阶段需有已稳定落地的球体 `floor_contact_probe`；导出记录其位置、半径和稳定高度，独立运行时从高处释放同尺寸球体并检查落点误差。示例 `examples/collection-site-1/rebuild/run_isaac_scene.sh` 只挂载场景包、工具和相机，不挂载数据集或 key。

渲染使用 [Isaac Sim 5.1 Replicator 的零时间步捕获](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/replicator_tutorials/tutorial_replicator_getting_started.html)，物理状态在一批相机之间保持不变。相机内参与 PLY 一致，结果交给 `make_review_pairs.py`、`compare_views.py` 和 `evaluate_sam3_views.py`；这些报告写明实际后端。独立运行通过和视觉、导航、关节通过是不同检查，分别记录。首次导出还须用同一批相机对比 OG 与 Isaac Sim 的输出，发现光照、材质或位姿差异先修导出或运行设置，再继续场景评分。
