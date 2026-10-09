# 采集场第一轮实测：已否决的历史实验

**本例的重建方式已被否决：扫描网格加 PLY 颜色烘焙不符合 skill 要求，即使图像评分通过也不能验收。** 文件与下列命令仅保留为历史失败证据，不得作为后续重建的执行流程。后续须逐物体复用或建模，优先选择最相似的 OmniGibson 原生材质，并实现对应物理结构；扫描只作测量与对照。

[首轮结果](RESULTS.md)：OmniGibson 加载、两扇门的力矩开合及限位测试完成；随机 10 视角视觉验收为 **0/10**。完整数值见 [first_test_report.json](first_test_report.json)。

输入采用 tinyforge 的 `demo/navigation/CollectionSite_1`：5,194,328 个 Gaussian、同坐标系 OBJ，以及原 MJCF 的米制 Z-up 坐标。导航地面暂沿用原 MJCF 的 -0.19 m。扫描西侧有约 0.15 m 的地面偏差，不能假定全部扫描地面都在这个平面。

本轮用 OBJ 拓扑和 PLY 的局部颜色重建静态背景，挖掉一组叠放洗衣设备，再用 Blender 创建独立机身、门和把手。背景中大部分床、柜子、桌子和杂物尚未拆分；柜门和抽屉仍是静态扫描表面。颜色包含采集时的光照，暂以发光材质表示捕获的辐射，不代表已恢复材质或灯光。整个流程不使用评估相机的图像生成重建纹理。

尺寸筛选找到 `washer/xusefg`、`mrgspe`、`ynwamu`、`ziomqg`、`omeuop` 五个候选。查看其漫反射预览后，门圈、机身颜色、面板等存在差别，因此没有直接复用。自建模型参照 `washer/mrgspe` 的 `/mrgspe/joints/j_link_0`：两个刚性 link、Z 轴、两端 wxyz=[0,0,1,0] 的关节坐标系、约 0–90° 限位；枢轴按新尺寸重算。柜体/滚筒碰撞采用分片，保留空腔。有界外力矩开关门测试与 `Open` / `Inside` 谓词、机器人操作分别记录，不混为一个“交互已通过”。

## 历史实验复现记录（非当前重建流程）

需要已有 CUDA/gsplat Python、Blender、usd-core 和可运行的 OmniGibson。Python 预处理还用到 trimesh、xatlas、SciPy、Pillow、plyfile、matplotlib。使用仓库根目录作为工作目录，设置本机路径：

```bash
export SOURCE=/path/to/tinyforge/demo/navigation/CollectionSite_1
export PYTHON=/path/to/existing/cuda/python
export SKILL="$PWD/skills/reconstruct-ply-scene"
export CASE="$PWD/examples/collection-site-1"
export RUN="$PWD/outputs/collection-site-1-new-run"

"$PYTHON" "$CASE/prepare_scan.py" --source "$SOURCE" --output "$RUN/prepared"
blender --background --threads 6 --python "$CASE/model_blender.py" -- --prepared "$RUN/prepared" --output "$RUN/model"
"$PYTHON" "$CASE/author_usd.py" --prepared "$RUN/prepared" --model "$RUN/model"
"$PYTHON" "$SKILL/scripts/inspect_articulation.py" --usd "$RUN/model/washer.usd" --output "$RUN/model/washer_joints.json"
"$PYTHON" "$SKILL/scripts/sample_views.py" --free-space "$RUN/prepared/free_space.png" \
  --origin -7 -5 --resolution .05 --floor-z -.19 --height 1.2 1.6 --clearance .30 \
  --count 10 --seed 6101 --output "$RUN/batch_6101/cameras.json"
"$PYTHON" "$SKILL/scripts/render_ply_views.py" --ply "$SOURCE/3dgs/point_cloud.ply" \
  --cameras "$RUN/batch_6101/cameras.json" --output "$RUN/batch_6101/reference"
```

采样地图只保留观察到的地面区域，并按从地面以上 0.2 m 到世界高度 2.2 m 的点云占用剔除障碍。0.1 m 内的采样缝隙作闭运算，随后保留 0.30 m 相机净空。地图比较保守且存在不连通区域；相机位置有效不等于机器人能够走遍所有位置。应检查地图、相机和参考画面，再开始比较。

在 OmniGibson 环境执行，容器内变量应使用容器内路径；数据集照常挂载，本例不需要 key：

```bash
export COLLECTION_SITE_MODEL_DIR="$RUN/model"
export COLLECTION_SITE_VERIFY_DIR="$RUN/joints"
export TORCHDYNAMO_DISABLE=1
export OMP_NUM_THREADS=4
export MKL_NUM_THREADS=4
OMNIGIBSON_HEADLESS=1 python "$SKILL/scripts/render_og_views.py" \
  --scene-builder "$CASE/build_scene.py" --cameras "$RUN/batch_6101/cameras.json" \
  --output "$RUN/batch_6101/omnigibson"
"$PYTHON" "$SKILL/scripts/compare_views.py" --cameras "$RUN/batch_6101/cameras.json" \
  --reference "$RUN/batch_6101/reference" --candidate "$RUN/batch_6101/omnigibson" \
  --output "$RUN/batch_6101/comparison" --device cpu
```

比较器退出码 1 表示指标未通过；查看 `report.json`，不要改阈值。修改模型后保留旧产物，在新输出目录重测同一批相机，接近达标后再冻结模型并取新 seed。原始 10 视角与新一批均须逐张通过。

`TORCHDYNAMO_DISABLE=1` 是本例短批次运行的显式设置，避免首次 Torch 编译占用额外内存；不修改物理参数。当前测试环境是 `b1k-evaluator:isaac51-og393`、Isaac Sim 5.1 / OmniGibson 3.9.3。该加载器不接受 `.usdc` 文件名，所以导出为二进制 `.usd`。

预处理用 xatlas 展开原始三角网格，逐纹理像素在网格表面查询邻近 Gaussian 的颜色，再扩展 UV 边缘以防接缝。模型采用 4096² 纹理和约 5.4 万三角面。首个实验用密集细分顶点色产生了约 290 万面，OmniGibson 导入时触及本次容器 15 GiB 内存上限；已改为上述 UV 方案，保留旧日志，不靠降低比较图像分辨率规避问题。

设备替换区域采用三角面与包围盒的精确裁切，保留盒外柱面与地面，避免因一个顶点落入设备区域便删掉整面墙。被动门测试使用 ±4 N·m 外力矩，分别检测闭合、中间、接近上限、尝试超限、返回闭合；闭合返回使用较长仿真时长以适应运行时速度限制。关节测试期间保留相机原始分辨率，防止重建 render product 使该版本的物理视图失效；完成物理测试后，配对捕获器再设置严格的 960×640 内参。

查看场景时，在有显示环境的 OmniGibson Python 中运行 `python "$CASE/build_scene.py"`，关闭 headless，取消设置 `COLLECTION_SITE_VERIFY_DIR`；使用 OmniGibson 查看器移动相机。当前未提供机器人控制器、全场寻路或 BEHAVIOR 任务定义。

所有输入、生成的 `.blend` / USD、候选解码文件、渲染图和完整本机日志保留在被忽略的 `outputs/` 内；仓库只发布建模配方、测量清单与测试结论。
