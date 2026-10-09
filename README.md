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
- 简单缺失物体先在 Blender 绘制；复杂对象优先编辑最接近的原生模型。所有资产经 SimReady 检查/转换后才能入场；仍无法解决的对象生成可填写 OBJ / Sketchfab 映射的[采购清单](skills/reconstruct-ply-scene/references/simready.md)。
- 材质优先复用 OmniGibson 库中最相似的原生材质，包括其自带贴图；禁止把 PLY 颜色或参考画面烘焙、投射为场景贴图，也禁止整体扫描背景替代逐物体重建。
- [材质调色](skills/reconstruct-ply-scene/references/materials.md)：检查真实材质槽，按物体实例调整颜色乘数和亮度，OmniPBR 另支持粗糙度；保存可重放配置，保留原生纹理与物理结构。共用槽的部件一起变化，不自动按分割拆面。
- 按需使用本地 `omnigibson.key` 解码选中资产，检查关节类型、轴、局部坐标、限位和父子 link。
- 使用本地 SAM 3 权重分割 PLY 视角，结合深度生成可见尺寸、朝向轴及跨视角关联候选，辅助物体清点和资产检索；人工核实遮挡和完整尺寸后再使用。
- 每轮用 SAM 3 分别分割 PLY 和 OmniGibson 的同相机画面，逐物体比较数量、IoU、边界、位置和面积，输出修补清单；扩展并核实所有可见类别的覆盖，未通过持续修改和复测。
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
| `simready.py` / `admit_scene.py` | 物理检查、转换、估计记录及逐资产入场门槛 | NumPy + usd-core |
| `procurement.py` / `import_obj_blender.py` | 缺失资产清单、ID → 文件/链接映射、米制 OBJ 导入 | Python 标准库 / Blender |
| `tune_materials.py` | 检查原生材质槽、实例调色及 OmniPBR 粗糙度；CLI 覆盖文件和运行时 API | `uv run` / usd-core；真实渲染在 OmniGibson 内 |
| `sample_views.py` | 按 free-space 地图随机采样相机 | `uv run` / NumPy + SciPy + Pillow |
| `render_ply_views.py` | 3DGS 配对参考图、alpha、深度 | 已配置 CUDA 的 torch + gsplat + plyfile |
| `render_blender_views.py` | Blender 建模预览 | Blender 的 Python |
| `render_og_views.py` | OmniGibson 配对渲染 | 当前项目 OmniGibson 环境 |
| `export_isaac_scene.py` / `render_isaac_views.py` | 导出真实位姿及依赖，在独立 Isaac Sim 中验证和渲染 | 构建时 OG，交付运行时 Isaac Sim |
| `make_review_pairs.py` | 核对相机与来源，生成左 PLY / 右重建的审查图，标注后端和 seed | `uv run` / Pillow |
| `segment_ply_views.py` | SAM 3 分割、深度测量、跨视角关联候选和配对标注图 | 独立 Python 3.12 / CUDA / SAM 3，见分割说明 |
| `evaluate_sam3_views.py` | 两侧独立分割、一对一匹配、实例评分、修补清单和覆盖核对 | 同一 SAM 3 环境，见[评估用法](skills/reconstruct-ply-scene/references/segmentation_evaluation.md) |
| `checkpoint_parts.py` | 无损拆分 / 校验还原 Git LFS checkpoint 分片 | Python 标准库 |
| `compare_views.py` | 逐张严格评分和对照图 | `uv run` / torch + torchvision + LPIPS + scikit-image |

渲染脚本不会替用户安装或重配 CUDA / OmniGibson。LPIPS 首次使用可能下载 torchvision 的 AlexNet 权重。没有 Blender skill 时可以直接使用本机 Blender CLI。

默认验收标准是每张 PSNR ≥ 35 dB、SSIM ≥ 0.98、LPIPS ≤ 0.03，外加局部误差和参考覆盖率门槛。它们是严格工程阈值，不是人眼不可分辨的数学保证；还需要人工逐图检查和冻结后的新视角复验。未通过不得自行降低门槛。

新增的分割门槛是逐实例 IoU ≥ 0.90、边界 F1 ≥ 0.90、中心偏移 ≤ 图像对角线 1%、可见面积误差 ≤ 10%，没有未匹配实例。`--stage` 默认控制粒度：阶段 1/2 为 `coarse`（22 类建筑和大件），阶段 3 为 `fine`（49 类，加入小件），阶段 4 为 `all`（77 类，加入细小物体和部件）；也可用 `--granularity` 显式指定。细粒度保留粗粒度类别，最终须按场景扩充到全部可见对象。只有阶段 4 + `all`、10 视角逐一通过且全物体覆盖核对完成才记为 `segmentation_pass`，早期只记录阶段通过。两边都漏检不计满分；分割指标与 RGB 指标共同驱动修补，均不代替导航或交互验证。

## 测试

在已有 NumPy、SciPy、Pillow、scikit-image、torch、torchvision、LPIPS、usd-core 的环境中：

```bash
python -m unittest discover -s tests -v
```

测试使用合成夹具，检查尺寸与方向匹配、禁止强行缩放、临时占位与严格复用/设计参照分离、随机相机复现、相机坐标系、审查图两侧像素与来源、相同图像通过、单视角局部缺陷被拒绝，以及相机不一致被拒绝。还检查深度反投影、可见尺寸标记、跨视角关联冲突，以及权重分片还原和损坏拒绝。材质测试使用真实 USD 引用组合，验证同模型实例隔离、原生纹理/UV/关节保持、共享槽与非法参数拒绝、覆盖文件重载。不需要原始数据集、SAM 3 权重或 key。

SimReady 测试验证缺失物理参数的转换、原有关节保留、缺关节拒绝、空腔保护、材质绑定、资源或合同变更使旧报告失效，以及用户提供来源后仍须检查。这是项目入场协议，不是 NVIDIA 官方认证；落地/关节运动与最终视觉验收须另行验证。

[SimReady 实测记录](examples/collection-site-1/simready_trial.json)：独立上下铺、衣架和原生双门衣柜完成转换及真实加载，地面接触通过；衣柜移到无阻挡位置后，两门物理开合通过。当前整场景迁移中 60/64 个资产通过结构检查，4 个柜体候选未满足关节合同，场景入口拒绝入场；尚未因这些可继续修复的缺口向用户索要资产。

已在本地验证 8,635 个资产的索引、单个授权资产的解码与关节检查，以及 3DGS、Blender、OmniGibson 三个后端各 10 帧的渲染。OmniGibson 渲染验证使用简单物理场景及实际内参检查，不代表采集场已完成重建。

SAM 3 已用采集场当前复用初版的同相机 10 视角实测：[初次三类测量记录](examples/collection-site-1/sam3_trial.json)。当时使用床、柜子、洗衣机三类提示，得到 15 条床、19 条柜子观测，洗衣机未命中；产生的 24 组跨视角候选不是已确认的物体数量，存在漏检和上下铺重复分割。已核验全部原始配对图的两侧像素，以及全部标注图中未修改的 OmniGibson 一侧。

[双侧分割评估实测](examples/collection-site-1/sam3_evaluation_trial.json)分别运行了阶段 2 / `coarse` 与阶段 4 / `all` 的完整 10 视角。当前原型两批均为 0/10，通过差异清单可以定位衣架缺失、椅子偏移及柜门/把手轮廓差异；同时仍有 SAM 3 漏检和重复分割。模型可运行不代表分割完整或场景达标；本地渲染、mask 和提取点不入库。

仓库包含 skill、脚本、测试，以及通过 **Git LFS** 管理的 SAM 3 权重无损分片；[权重来源、许可与还原方法](models/sam3/README.md)。原始 PLY、BEHAVIOR 资产、解码文件和密钥不入库。使用资产时沿用相应项目的许可与既有授权。
