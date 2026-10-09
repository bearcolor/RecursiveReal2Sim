# PLY Scene Reconstructor

用于 Codex 的 `reconstruct-ply-scene` skill：以 PLY / 3DGS 为参考，逐物体重建可交互的 OmniGibson 场景，并通过随机视角比较反复修正。

按四个阶段执行，阶段检查通过后自动推进：

1. **先打开复用初版**：建立基本墙体、地面和门窗洞口，再尽量用已有 OmniGibson 模型摆出大件布局；近似模型明确标为临时占位。实际打开场景，检查查看/移动、碰撞和主要通道，保存入口与画面，暂不为家具定制建模。
2. **对照后决定是否重建**：比较 PLY 与初版的随机 10 视角，逐对象决定保留、调整、换资产或 Blender 重建。先处理建筑结构与大件的主要差异，每次修改后保持场景可运行。
3. **小件**：逐区域补齐物件、细节、支撑关系和遮挡，同样先复用放入场景，再对照判断是否需要建模。
4. **持续比较修补**：每轮随机 10 视角，定位差异并修复，直到完整视觉、导航和交互验收通过；不以一轮测试或“大致相似”收尾。

初版先以能打开、能查看为里程碑，随后保存诊断分数与修改决策；不因模型外观不完全匹配而迟迟不打开场景。临时占位不算最终合格，最后一阶段须解决全部占位差异，完成严格验收，并用全新随机批次复验。

工具与约束：

- 索引本地 BEHAVIOR 资产：`reuse` 严格筛选尺寸，`prototype` 返回近似占位候选及真实尺寸误差，`design-reference` 提供建模参照；不强行拉伸模型。
- 初版打开后，只有对照确认现有资产无法满足要求时才用 Blender 建模，检索相似物体作为关节设计参照。
- 材质优先复用 OmniGibson 库中最相似的原生材质，包括其自带贴图；禁止把 PLY 颜色或参考画面烘焙、投射为场景贴图，也禁止整体扫描背景替代逐物体重建。
- 按需使用本地 `omnigibson.key` 解码选中资产，检查关节类型、轴、局部坐标、限位和父子 link。
- 使用本地 SAM 3 权重分割 PLY 视角，结合深度生成可见尺寸、朝向轴及跨视角关联候选，辅助物体清点和资产检索；人工核实遮挡和完整尺寸后再使用。
- 每轮随机 10 视角；原始 PLY 与重建共用相机，逐张比较 PSNR、SSIM、LPIPS、局部差异，输出差分图。
- **所有供审查的视角都提供同相机对比图**：左 PLY、右 OmniGibson，位姿、内参和分辨率一致。初版、进度更新、局部检查及最终报告均使用配对图，不单独提供重建截图。
- 最终在 OmniGibson 重新渲染，用新随机批次复验，并检查导航和真实关节交互。

这是 Codex 驱动的测量、检索、建模和验证工作流，不是运行一次便自动把任意 PLY 转成完整交互场景的模型。尚未证明能把整个采集场重建到“人眼无法分辨”；工具通过测试与场景达到质量目标是两回事。

## 安装与使用

将 [skills/reconstruct-ply-scene](skills/reconstruct-ply-scene) 放入 `~/.codex/skills/reconstruct-ply-scene`，或设置了 `CODEX_HOME` 时放入其 `skills` 子目录。已有同名 skill 时先检查差异。

在新会话中调用：

```text
使用 $reconstruct-ply-scene，把这个 PLY 重建成 OmniGibson 场景。
先搭基本硬装修，尽量复用已有模型放入大件，先打开一个能查看的初版。
下一阶段再对照 PLY，决定哪些要调整、换资产或用 Blender 重建；不要一上来就定制建模。
之后补小件，持续比较修补直到达标；材质优先复用 OmniGibson 原生材质。
每轮随机 10 个视角比较，柜门和抽屉需要真实关节；未达标继续修补。
供我审查的每个视角都同时展示同一相机下的 PLY 和 OmniGibson 画面。
```

入口：[SKILL.md](skills/reconstruct-ply-scene/SKILL.md)。详细用法：[资产索引](skills/reconstruct-ply-scene/references/assets.md)、[SAM 3 分割与测量](skills/reconstruct-ply-scene/references/segmentation.md)、[关节设计](skills/reconstruct-ply-scene/references/articulation.md)、[随机视角与评分](skills/reconstruct-ply-scene/references/evaluation.md)。

[采集场复用初版](examples/collection-site-1/rebuild/README.md)提供当前独立建筑、原生材质、家具占位、场景加载和渲染脚本；已能打开，仍在修补，尚未验收。[采集场首轮失败记录](examples/collection-site-1/README.md)保留更早的历史实验。旧实验使用扫描背景与 PLY 颜色烘焙，**重建方式已被否决，不符合本 skill 要求**；其门的物理测试也不能使整场景合格。

## 工具与运行环境

| 工具 | 用途 | 环境 |
|---|---|---|
| `asset_index.py` | 建索引、查类别、严格尺寸匹配、初版占位和设计参照 | Python 标准库 |
| `decode_asset.py` | 本地解码选中的 USD 和关节报告 | `uv run` / cryptography + usd-core |
| `inspect_articulation.py` | 检查已有或新建 USD 关节 | `uv run` / usd-core |
| `sample_views.py` | 按 free-space 地图随机采样相机 | `uv run` / NumPy + SciPy + Pillow |
| `render_ply_views.py` | 3DGS 配对参考图、alpha、深度 | 已配置 CUDA 的 torch + gsplat + plyfile |
| `render_blender_views.py` | Blender 建模预览 | Blender 的 Python |
| `render_og_views.py` | OmniGibson 最终配对渲染 | 当前项目 OmniGibson 环境 |
| `make_review_pairs.py` | 核对相机与来源，生成左 PLY / 右 OmniGibson 的审查图 | `uv run` / Pillow |
| `segment_ply_views.py` | SAM 3 分割、深度测量、跨视角关联候选和配对标注图 | 独立 Python 3.12 / CUDA / SAM 3，见分割说明 |
| `checkpoint_parts.py` | 无损拆分 / 校验还原 Git LFS checkpoint 分片 | Python 标准库 |
| `compare_views.py` | 逐张严格评分和对照图 | `uv run` / torch + torchvision + LPIPS + scikit-image |

渲染脚本不会替用户安装或重配 CUDA / OmniGibson。LPIPS 首次使用可能下载 torchvision 的 AlexNet 权重。没有 Blender skill 时可以直接使用本机 Blender CLI。

默认验收标准是每张 PSNR ≥ 35 dB、SSIM ≥ 0.98、LPIPS ≤ 0.03，外加局部误差和参考覆盖率门槛。它们是严格工程阈值，不是人眼不可分辨的数学保证；还需要人工逐图检查和冻结后的新视角复验。未通过不得自行降低门槛。

## 测试

在已有 NumPy、SciPy、Pillow、scikit-image、torch、torchvision、LPIPS 的环境中：

```bash
python -m unittest discover -s tests -v
```

测试使用合成夹具，检查尺寸与方向匹配、禁止强行缩放、临时占位与严格复用/设计参照分离、随机相机复现、相机坐标系、审查图两侧像素与来源、相同图像通过、单视角局部缺陷被拒绝，以及相机不一致被拒绝。还检查深度反投影、可见尺寸标记、跨视角关联冲突，以及权重分片还原和损坏拒绝。不需要原始数据集、SAM 3 权重或 key。

已在本地验证 8,635 个资产的索引、单个授权资产的解码与关节检查，以及 3DGS、Blender、OmniGibson 三个后端各 10 帧的渲染。OmniGibson 渲染验证使用简单物理场景及实际内参检查，不代表采集场已完成重建。

SAM 3 已用采集场当前复用初版的同相机 10 视角实测：[运行记录](examples/collection-site-1/sam3_trial.json)。默认提示得到 15 条床、19 条柜子观测，洗衣机未命中；产生的 24 组跨视角候选不是已确认的物体数量，存在漏检和上下铺重复分割。已核验全部原始配对图的两侧像素，以及全部标注图中未修改的 OmniGibson 一侧。模型可运行不代表分割完整或场景达标；本地渲染、mask 和提取点不入库。

仓库包含 skill、脚本、测试，以及通过 **Git LFS** 管理的 SAM 3 权重无损分片；[权重来源、许可与还原方法](models/sam3/README.md)。原始 PLY、BEHAVIOR 资产、解码文件和密钥不入库。使用资产时沿用相应项目的许可与既有授权。
