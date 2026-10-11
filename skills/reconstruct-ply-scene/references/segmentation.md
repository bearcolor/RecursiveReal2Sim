# 用 SAM 3 辅助物体测量

这个工具只从参考视角提供待核对的物体信息，不自动生成模型，也不判断场景已重建完成。先按重建阶段选择提示词，用同一批相机的 PLY 和 OmniGibson 渲染建立审查证据，再核实物体清单与尺寸、检索原生资产。

需要量化两侧重建差异时，运行 [SAM 3 双侧实例分割评估器](segmentation_evaluation.md)。它在两侧独立推理并进行一对一匹配、逐实例评分与覆盖核对；下文的单侧测量不提供这些评估结果。

已有参考深度和 SAM mask 时，可按 [物体几何查询](object_geometry.md) 使用 `ply-scene inspect-object-geometry` 复核关键点、ROI、可见范围、空间关系和候选包围盒。它在 CPU 读取保存的证据，无需新的 SAM 推理；要求原图像素、相机 Z 深度和显式 `world_to_scene`，不自动确认跨视角物体身份或完整尺寸。

需要把这些观测落到原始 PLY 顶点索引、保留跨轮 ID 或人工修正时，使用 [可编辑点实例](point_instances.md) 的 `ply-scene segment-point-instances`。它读取本工具的 `objects.json` 和 mask，生成浏览器配对编辑页，支持点选/框选、排除、拆分、合并与清单关联；不修改本工具的原始报告，也不把点标签当成完整几何或验收结果。

## 安装与本地权重

在仓库根目录创建独立 Python 3.12 环境，避免修改 OmniGibson 的 torch / NumPy 环境：

```bash
uv venv --python 3.12 .venv-sam3
uv pip install --python .venv-sam3/bin/python -r requirements-sam3.txt
uv pip install --python .venv-sam3/bin/python --no-deps -e .
git lfs install --local
git lfs pull --include='models/sam3/sam3.pt.part-*'
.venv-sam3/bin/python -m ply_scene_reconstructor checkpoint-parts restore \
  --manifest models/sam3/manifest.json --output models/sam3/sam3.pt
```

运行环境使用 CUDA 12.8 的 PyTorch 2.7.1，需要兼容的 NVIDIA 驱动。SAM 3 源码固定到 `8f0b7f4d4e7eda2ed606ebde6702c93359ad01da`。完整 checkpoint 约 3.45 GB，原始参数无损分成四片，通过 Git LFS 保存；还原检查每片与整文件 SHA-256，拒绝覆盖已有文件。许可与来源见仓库的 `models/sam3/README.md` 和 `models/sam3/LICENSE`。

已有本地 `sam3.pt` 时直接传入，不必拉取和还原分片。推理指定 `load_from_HF=False`，关闭 Hub 在线访问；安装依赖需要网络。只复制 skill 时仍需单独配置此环境与权重，不要在 skill 目录复制一份大权重。

测量工具与双侧评估器共用 `--model-dtype float32|bfloat16`，默认 `float32`。显存紧张时显式用 `bfloat16`，在 CPU 转换权重后上传 GPU；原生 decoder 中关闭 autocast 的各层 `linear1` / `linear2` 保留原始 FP32 权重，其余为 BF16。SAM 位置编码初始化仍使用 CUDA 缓存。工具保持原有 BF16 autocast、编码分辨率和阈值，记录实际混合策略、FP32 模块路径及加载器哈希，不自动回退或重试。精度改变可能影响检测，切换后重新核对；双侧评估须使用一致策略，并按 [评估说明](segmentation_evaluation.md) 建立新基线。

## 分割一批参考视角

`reference/` 必须包含 `ply-scene render-ply-views` 生成的 RGB、alpha、相机 Z 深度与元数据；`candidate/` 必须有同相机的 OmniGibson / Isaac Sim RGB 和真实后端元数据。两目录中的 `cameras.json` 必须与输入逐字节相同。工具核对相机、来源和分辨率后，先生成未标注的审查配对图。

```bash
.venv-sam3/bin/python -m ply_scene_reconstructor segment-ply-views \
  --checkpoint models/sam3/sam3.pt \
  --cameras outputs/round_01/cameras.json \
  --reference outputs/round_01/reference \
  --candidate outputs/round_01/omnigibson \
  --output outputs/round_01/segmentation \
  --stage 1 --granularity fine
```

输出目录必须不存在。与评估器共用 `evaluation_prompts.json`（用 `ply-scene resource evaluation_prompts.json` 定位） 和 `--stage` / `--granularity`：为兼容已有调用，测量工具省略粒度时默认阶段 1 / `coarse`（22 类），阶段 3 为 `fine`（49 类），阶段 4 为 `all`（77 类含部件）。当前工作流显式指定粒度：第一阶段清点从大件 `coarse` 扩展到小件 `fine`，颜色阶段保留覆盖范围，形状及最终阶段用 `all`；不等物理阶段才补小件。粒度累积增加类别，不降低阈值；按场景继续扩充提示词。原 `segmentation_prompts.json`（用 `ply-scene resource segmentation_prompts.json` 定位） 的床、柜子、洗衣机三类仍可用 `--prompts` 显式传入做专项测量，不能当成全场覆盖。提示文件为 JSON：

```json
{"cabinet": {"text": "cabinet", "min_granularity": "coarse", "asset_categories": ["wardrobe", "bottom_cabinet", "top_cabinet"]}}
```

`text` 是 SAM 3 的英文文本提示；可选 `asset_categories` 是下一步索引的建议类别，并不保证资产库有该类别。未提供映射时输出空列表，再用资产索引核实真实类别；部件无需虚构成独立资产类别。`--score` 默认 0.5；`--merge-distance` 默认 0.12 米；`--merge-overlap` 默认 0.2。记录所用阈值；调节分割阈值不能改变场景验收阈值。

## 输出与解释

- `objects.json`：checkpoint / 相机哈希、提示词及阈值；逐视角观测、可见三维范围、候选物体、跨视角合并冲突。
- `masks/`：逐观测二值 mask；`surfaces/`：经 alpha、深度、边界过滤和体素采样的世界坐标点，仅用于测量。
- `review/`：未标注的 PLY / OmniGibson 配对图及 `review_manifest.json`。评分仍读取原始渲染目录，不读取任何标注图。
- `annotated_review/`：左侧 PLY 叠加 mask / 候选 ID，右侧保留同相机 OmniGibson 画面。仅用于解释分割，不替代原始配对审查。

深度按相机 Z 值还原，使用像素中心和 OpenCV `camera_to_world`，输出为米制 Z-up 世界坐标。边界收缩、alpha ≥ 0.95 和深度裁剪能减少部分污染，但 Gaussian 混合深度和遮挡仍可能造成错误。

镜子和玻璃中的反射可能把深度落到反射场景，不能据镜内点估计镜面位置或完整尺寸。先从边框、邻近实体墙或其他视角确定承载平面，再将二维边界射线与该平面相交测量，并保留平面误差；没有可靠平面时保持尺寸未确认。

`visible_aabb_*` 和 `visible_obb_size_xyz_m` 只描述被观测的表面；`center_world_m` 是表面点的中位数，不是完整物体的中心；`yaw_axis_deg` 来自 XY 主轴，存在 180° 歧义，近方形或少量可见面时方向不稳定。`geometry: null` 表示深度支持不足，不能凭二维框编造尺寸。

跨视角仅按同类别表面的双向近邻覆盖关联，并禁止同一视角的两个实例进入同一组。结果仍可能把同一物体拆开或误合并相邻物体；`provisional_multiview` 不表示身份已确认。ID 只在本次运行内有效；没有检测到物体也不证明该区域为空。

审查后把确认的类别、完整尺寸、位姿与证据写入 `scene_manifest.json`，再按 skill 的原有流程检索、先复用、打开、比较、决定是否建模。不要直接把自动结果导入为正式物体清单。分割结果不检测关节结构，仍须检索并检查原生资产的真实关节。
