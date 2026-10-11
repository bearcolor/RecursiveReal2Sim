# 无模型的三维粗分割

重建开始时，需要快速得到物体候选和初始空间范围，先运行 `ply-scene coarse-segment-ply`。直接使用 PLY 的三维点和可选颜色，不需要 SAM、模型权重、相机、参考深度或已有重建。用于粗清点和摆放原型，之后结合视角确认类别、合并碎片、拆分粘连。

它输出的是**未知类别的几何候选**，不保证一块对应一个完整物体。相邻/接触物体可能合并，同物体可能按颜色、棱边、遮挡分成几块。不能自动把候选数写成真实物体总数，不能用可见包围盒代替完整尺寸，也不将候选扫描点导出为重建几何或贴图。

## 独立运行

使用 CPU 环境中的 NumPy、SciPy、Pillow、plyfile，或安装程序的 `geometry` extra。在项目工作区创建 `coarse.query.json`，路径相对该文件；先核验米制和 Z-up。`world_to_scene` 只允许保持 Z-up 的刚体变换，不能隐式猜测尺度。

```json
{
  "ply": "source/scene.ply",
  "frame": {
    "units": "meters",
    "up_axis": "Z",
    "scale_evidence": "已由相机/数据集元数据核验，见 measurements/scale_verification.json",
    "world_to_scene": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
  },
  "parameters": {"voxel_size_m": 0.02, "graph_scale": 4.0, "seed": 0}
}
```

在 skill 根目录运行，输出目录必须不存在：

```bash
python -m ply_scene_reconstructor coarse-segment-ply --query /path/to/project/coarse.query.json --output /path/to/project/coarse/v001
```

普通 PLY 使用 XYZ，可选 `red/green/blue`（整数 0–255 或浮点 0–1）。标准未压缩 3DGS 使用 Gaussian 中心，先按 sigmoid opacity 和 exp(scale) 筛选；颜色取裁剪到 0–1 的 SH DC 近似，只用于分块。它不是精确表面，也不使用完整视角相关 SH。压缩 PLY 应先解码，不能当作普通点云。

## 算法与粒度

1. **体素汇总**：默认 2 厘米体素，保留原始点索引映射，避免高密度 Gaussian 区域支配聚类。
2. **孤立点过滤与局部 PCA**：在体素中心估计法向和曲率；支持不足、近共线的区域不编造法向。
3. **平面候选**：固定 seed 的法向引导 RANSAC、平面重拟合及空间连通块检查。平面单独保留；平面不自动等于墙或地板，桌面、柜面也可能进入此类。
4. **其余区域分块**：构造距离、法向和颜色约束的邻接图，在最小生成森林上按边界代价和分块大小切分，再沿允许的边吸收小碎片。此步骤减轻纯距离连通导致的整场粘连，但不保证物体边界正确。

关键参数均写入输出报告，改变参数时生成新目录，不改旧报告：

| 参数 | 默认 | 用途 |
|---|---:|---|
| `voxel_size_m` | 0.02 | 计算分辨率；过大会丢失小件和窄间隙 |
| `cluster_radius_m` | 0.045 | 邻接距离；过大会跨越物体间隙 |
| `normal_radius_m` | 0.08 | 法向估计邻域半径 |
| `normal_angle_deg` | 55 | 邻接边允许的无向法向夹角 |
| `color_distance` | 0.3 | 归一化 RGB 的欧式距离上限；0 禁用颜色条件 |
| `graph_scale` | 4.0 | 越小越倾向细分，越大越倾向合并；密集杂物可试 2.0 |
| `min_cluster_voxels` | 24 | 最小保留块；不宜为了减少数量而抹掉小件 |
| `plane_distance_m` | 0.012 | 平面距离容差 |
| `plane_min_span_m` | 0.35 | 平面在两个平面内轴上的最小跨度 |
| `max_planes` | 8 | 平面拟合轮数，0 禁用；同一平面可有多个不相连候选 |
| `opacity_min` / `max_gaussian_scale_m` | 0.5 / 0.1 | 3DGS 的透明度与最大标准差筛选 |

其余参数见脚本 `DEFAULTS`。尺寸参数以米为单位；固定输入、seed、参数和执行环境可复现候选标签。不同参数或不同 PLY 之间不承诺候选 ID 自动对应，后续持久身份通过编辑器的版本链维护。

## 输出与接入重建

- `proposals.json`：输入/工具/查询哈希、参数、CPU 用时、平面与物体候选、可见包围盒/主方向。类别统一为 `unknown`，身份待核对。
- `labels.npy`：与原始 PLY vertex 行数完全相同，正整数为候选标签，0 表示被过滤或尚未分配的点。
- `points/coarse_*.npy`：每个候选的原始顶点索引；不重写源 PLY。
- `voxel_centers_world.npy` / `voxel_labels.npy`：算法用的降采样点及其标签，仅供测量诊断。

候选包围盒按体素中心的 2%–98% 分位范围估计；Z-up OBB 的水平主轴有 180° 歧义。大平面和正方形表面的方向尤其不能直接当成物体正面。

原型打开并获得配对捕获后，在 [可编辑点实例](point_instances.md) 的新查询中增加：

```json
"proposals": "coarse/v001/proposals.json"
```

其余 `ply`、`frame`、`sources`、可选 `scene_manifest` 按编辑器契约填写，省略 `sources` 中的 `segmentation` 即可完全不用 SAM 导入。工具核对 PLY 哈希、坐标系和点索引哈希，沿用 `coarse_*` ID；重复导入同一报告不会重复创建。通过 `category` 修正类别，再按需 `merge`、`split`、`bind`、`confirm`。若同时导入已有 SAM 实例，不自动宣称二者身份一致；重叠点会成为需核对的冲突。

初次清点可先用候选范围定位主要物体，再由 Codex 查看 PLY 参考确认类别，检索近似资产并摆放。尚不确定的候选保持未知，不为减少碎片而强行合并。无需每轮重新全场分割，后续沿用人工修正后的稳定 ID。供用户审查的重建画面仍使用同相机 PLY / 重建配对图；粗分割不替代每轮 RGB、SAM 双侧评估或最终物理验收。
