# PLY Scene Reconstructor

以 PLY / 3DGS 为参考，逐物体重建可交互场景的 Python 程序。提供统一的 `ply-scene` CLI 和 Python API，支持测量、资产检索、渲染、分割、物理检查与搭建过程录制；Codex 通过 `reconstruct-ply-scene` skill 调用同一套程序。

本仓库发布程序、skill、测试及其 SAM 3 依赖。具体场景的建模脚本、布局配置、资产、检查点、对比图和实测记录保存在本地项目工作区，不提交到本仓库。本地 `examples/`、`scenes/`、`outputs/` 和 `artifacts/` 均已忽略。

```text
src/ply_scene_reconstructor/       程序实现、CLI、配置与页面模板
skills/reconstruct-ply-scene/      Codex 操作指南及旧命令的薄转发入口
tests/                           程序、协议与安装兼容性测试
models/sam3/                     独立管理的模型权重与许可
```

核心实现不依赖 skill 或 Codex。常驻模拟器负责场景执行，录制器作为客户端按步骤记录；各场景工作区保存自己的版本和日志。模块边界和兼容方式见 [架构说明](docs/architecture.md)。

按四级优先级推进：

1. **物体存在、姿态、尺寸**：先复用已有模型打开视觉原型，按区域补齐对应的大件和小件，校准数量、位置、朝向、开合姿态及尺寸。基本可用的物体先保留，转向其他缺项。
2. **颜色**：全场物体及姿态、尺寸基本正确后，保持当前几何稳定，集中调整主要颜色。
3. **形状**：主要颜色基本对齐后，再按配对证据决定换模型、Blender 编辑或独立建模；先重要整体形状，之后再处理必要装饰和材质细节。
4. **SimReady 正确性**：最后集中检查、转换和修复碰撞、质量/惯量、关节、接触与稳定性，完成正式物理入场、导航/交互及最终视觉验收。

这是全场的迭代顺序，不是做完一个物体的全部细节才放下一个。早期保留已有原生材质与物理结构，未验证的交互记录为待办；只做能加载、观察和保持目标姿态所需的最小修复。视觉原型不等于物理就绪，正式交付前所有资产仍须通过 SimReady 协议。

基本可用的物体记录 `good_enough_for_stage: true` 和证据；颜色、形状、材质及物理问题按对应优先级处理。早期不因为 RGB 或细边界低分反复微调同几个物体。阶段决策不改写评分结果或最终验收阈值，最终仍需完整检查和冻结后的新随机视角复验。

工具与约束：

- [常驻 OmniGibson](skills/reconstruct-ply-scene/references/resident_runtime.md)：启动一次，复用已加载场景处理连续渲染；位置、关节和颜色直接更新，模型/尺寸变化只重载相关物体，保留进程与场景版本来源。
- [搭建过程日志与延时回放](skills/reconstruct-ply-scene/references/scene_recording.md)：默认按一次有意义的修改批次记录差异、清单与固定机位配对图；可选细粒度值差异和完整 USD 检查点，导出离线交互时间线、动态 WebP 或 MP4，支持按真实保存的版本补录历史。
- 索引本地 BEHAVIOR 资产：`reuse` 严格筛选尺寸，`prototype` 返回近似占位候选及真实尺寸误差，`design-reference` 提供建模参照；不强行拉伸模型。
- 进入形状阶段后，只有对照确认现有模型不合适时才用 Blender 建模或编辑，并参考相似物体的真实关节结构。
- 第一阶段无可用模型时用逐物体简单几何明确占位；形状阶段简单物体用 Blender 绘制，复杂对象优先编辑原生模型。第四阶段经 SimReady 检查/转换后正式物理入场；仍无法解决的对象生成可填写 OBJ / Sketchfab 映射的[采购清单](skills/reconstruct-ply-scene/references/simready.md)。
- 第一阶段保留已有 OmniGibson 原生材质，第二阶段调色；第三阶段的重要形状问题处理后再精确匹配材质，包括其自带贴图。禁止把 PLY 颜色或参考画面烘焙、投射为场景贴图，也禁止整体扫描背景替代逐物体重建。
- [材质调色](skills/reconstruct-ply-scene/references/materials.md)：第二优先级检查真实材质槽并按物体实例调整颜色乘数和亮度；重要形状问题处理后再迭代粗糙度等表面参数。保存可重放配置，保留原生纹理与物理结构；共用槽的部件一起变化，不自动按分割拆面。
- 按需使用本地 `omnigibson.key` 解码选中资产，检查关节类型、轴、局部坐标、限位和父子 link。
- 使用本地 SAM 3 权重分割 PLY 视角，结合深度生成可见尺寸、朝向轴及跨视角关联候选，辅助物体清点和资产检索；人工核实遮挡和完整尺寸后再使用。
- 初次清点使用[无模型三维粗分割](skills/reconstruct-ply-scene/references/coarse_segmentation.md)：直接从 PLY 生成未知类别的平面和物体候选，无需相机或 SAM，再确认类别并粗摆资产；候选可导入编辑器合并、拆分和关联清单。
- [可编辑点实例](skills/reconstruct-ply-scene/references/point_instances.md)：将已有 mask 和深度映射回原始 PLY/Gaussian 索引，跨轮保留稳定 ID；浏览器点选、框选、排除、拆分、合并并关联重建清单，保留冲突点和部分几何。
- [物体几何查询](skills/reconstruct-ply-scene/references/object_geometry.md)：在 CPU 读取已有深度、关键点/ROI/SAM mask，复核可见尺寸、空间关系和候选盒摆放，保留坐标转换与来源哈希。
- [物体问题台账](skills/reconstruct-ply-scene/references/object_issues.md)：把已确认的 SAM 差异关联到稳定物体 ID，跨轮保留待核实、待修复和阶段保留记录；新视角未检测到不能自动关闭问题。
- [目标诊断相机](skills/reconstruct-ply-scene/references/object_views.md)：为目标区域生成近景候选，再用已有参考深度与 alpha 核验视域和可见支持；固定近景不替代随机批次。
- [版本回归与颜色诊断](skills/reconstruct-ply-scene/references/version_regression.md)：在同相机、同参考与一致渲染设置下，比较修改前后的逐视角和固定物体区域误差，记录版本与输入哈希。
- 每轮用 SAM 3 分别分割 PLY 和 OmniGibson 的同相机画面，逐物体比较数量、IoU、边界、位置和面积，输出修补清单；扩展并核实所有可见类别的覆盖，未通过持续修改和复测。
- 每轮随机 10 视角；原始 PLY 与重建共用相机，逐张比较 PSNR、SSIM、LPIPS、局部差异，输出差分图。
- **所有供审查的视角都提供同相机对比图**：左 PLY、右 OmniGibson，位姿、内参和分辨率一致。初版、进度更新、局部检查及最终报告均使用配对图，不单独提供重建截图。
- 最终在约定的交付运行时重新渲染，用新随机批次复验，并检查导航和真实关节交互；只需要 Isaac Sim 时交付独立场景包。

这是 Codex 驱动的测量、检索、建模和验证工作流，不是运行一次便自动把任意 PLY 转成完整交互场景的模型。工具通过测试与具体场景达到质量目标是两回事。

## 安装与使用

在仓库根目录将程序安装到实际使用的 Python 环境。已有依赖时使用 editable 安装，共享这一份源码：

```bash
uv pip install --python /path/to/python --no-deps -e .
/path/to/python -m ply_scene_reconstructor --help
/path/to/python -m ply_scene_reconstructor scene-recorder --help
```

激活该环境后也可以直接使用 `ply-scene`。新建 CPU 环境按需安装 `.[geometry,recording,usd]`；RGB 评分需要 `evaluation` extra。SAM、gsplat、Blender、OG / Isaac Sim 继续使用各自已配置的环境，在每个环境安装基础包或挂载源码；具体见 [运行环境与迁移](skills/reconstruct-ply-scene/references/program.md)。基础包没有第三方依赖，查询索引和发送运行时请求不会加载模拟器。

需要 Codex 工作流时，再将 [skills/reconstruct-ply-scene](skills/reconstruct-ply-scene) 链接到 `~/.codex/skills/reconstruct-ply-scene`，或设置了 `CODEX_HOME` 时链接到其 `skills` 子目录。已有同名目录先检查差异并保存备份；新安装可执行：

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/skills/reconstruct-ply-scene" "${CODEX_HOME:-$HOME/.codex}/skills/reconstruct-ply-scene"
```

skill 只提供流程与调用说明；单独复制 skill 不会安装程序。旧 `scripts/<tool>.py` 暂时转发到已安装包，新代码使用 CLI 或 `from ply_scene_reconstructor...`。

在新会话中调用：

```text
使用 $reconstruct-ply-scene，把这个 PLY 重建成 OmniGibson / Isaac Sim 场景。
第一优先级是物体存在、姿态、尺寸：先复用模型打开原型并补齐全场，基本可用的先保留。
第二优先级颜色，第三优先级形状，第四优先级 SimReady 正确性；不要提前反复细扣。
每轮新随机 10 个视角；供审查的画面必须是同相机 PLY / 重建配对图。
最终完成物理入场、真实关节及导航验证，再按原有标准验收。
```

入口：[SKILL.md](skills/reconstruct-ply-scene/SKILL.md)。详细用法：[资产索引](skills/reconstruct-ply-scene/references/assets.md)、[SAM 3 分割与测量](skills/reconstruct-ply-scene/references/segmentation.md)、[关节设计](skills/reconstruct-ply-scene/references/articulation.md)、[随机视角与评分](skills/reconstruct-ply-scene/references/evaluation.md)。

## 工具与运行环境

| 工具 | 用途 | 环境 |
|---|---|---|
| `ply-scene asset-index` | 建索引、查类别、严格尺寸匹配、初版占位和设计参照 | Python 标准库 |
| `ply-scene decode-asset` | 本地解码选中的 USD 和关节报告 | cryptography + usd-core |
| `ply-scene inspect-articulation` | 检查已有或新建 USD 关节 | usd-core |
| `ply-scene simready` / `ply-scene admit-scene` | 物理检查、转换、估计记录及逐资产入场门槛 | NumPy + usd-core |
| `ply-scene check-scene-placement` / `ply-scene settle-scene` | 实时碰撞部件穿透检查、有界重力落稳预览与场景恢复；[用法](skills/reconstruct-ply-scene/references/placement_physics.md) | 常驻 OG / PhysX；快照复核仅 NumPy + SciPy |
| `ply-scene procurement` / `ply-scene import-obj-blender` | 缺失资产清单、ID → 文件/链接映射、米制 OBJ 导入 | Python 标准库 / Blender |
| `ply-scene tune-materials` | 检查原生材质槽、实例调色及 OmniPBR 粗糙度；CLI 覆盖文件和运行时 API | usd-core；真实渲染在 OmniGibson 内 |
| `ply-scene sample-views` | 按 free-space 地图随机采样相机 | NumPy + SciPy + Pillow |
| `ply-scene render-ply-views` | 3DGS 配对参考图、alpha、深度 | 已配置 CUDA 的 torch + gsplat + plyfile |
| `ply-scene render-blender-views` | Blender 建模预览 | Blender 的 Python |
| `ply-scene og-scene-service` / `og_scene_manifest.py` | 常驻服务、增量加载、状态与检查点导出 | 服务使用 OG；请求客户端仅标准库 |
| `ply-scene render-og-views` | 默认向常驻服务请求配对渲染；保留一次性兼容入口 | 客户端仅标准库；捕获在 OG 中 |
| `export_isaac_scene.py` / `ply-scene render-isaac-views` | 导出真实位姿及依赖，在独立 Isaac Sim 中验证和渲染 | 构建时 OG，交付运行时 Isaac Sim |
| `ply-scene make-review-pairs` | 核对相机与来源，生成左 PLY / 右重建的审查图，标注后端和 seed | Pillow |
| `ply-scene scene-recorder` | 搭建步骤记录、版本差异、可选 USD 检查点、历史导入及离线时间线/延时动画 | Pillow；实时捕获用常驻 OG，MP4 另需 FFmpeg |
| `ply-scene segment-ply-views` | SAM 3 分割、深度测量、跨视角关联候选和配对标注图 | 独立 Python 3.12 / CUDA / SAM 3，见分割说明 |
| `ply-scene segment-point-instances` | 原始点/Gaussian 索引、稳定实例 ID、浏览器修正、可见包围盒与清单关联 | CPU / NumPy + SciPy + Pillow + plyfile，无需新的 SAM 推理 |
| `ply-scene coarse-segment-ply` | 无模型三维粗分割、平面保留、几何/颜色图分块、原始点索引和粗包围盒 | CPU / NumPy + SciPy + Pillow + plyfile，无需相机或模型 |
| `ply-scene inspect-object-geometry` | 已有深度与关键点/ROI/mask 的几何查询、空间关系及候选盒/AABB 对照 | CPU / NumPy + SciPy + Pillow，无需新的 SAM 推理 |
| `ply-scene track-object-issues` | 已确认物体身份的 SAM 问题聚合、跨轮台账与明确证据关闭 | CPU / Python 标准库 |
| `ply-scene plan-object-views` | 目标近景相机候选生成及已有参考深度的视域/可见支持核验 | CPU / NumPy + SciPy + Pillow |
| `ply-scene compare-scene-versions` | 同相机版本回归、固定物体区域误差及渲染颜色统计 | CPU / NumPy + SciPy + Pillow + scikit-image |
| `ply-scene evaluate-sam3-views` | 两侧独立分割、一对一匹配、实例评分、修补清单和覆盖核对 | 同一 SAM 3 环境，见[评估用法](skills/reconstruct-ply-scene/references/segmentation_evaluation.md) |
| `ply-scene checkpoint-parts` | 无损拆分 / 校验还原 Git LFS checkpoint 分片 | Python 标准库 |
| `ply-scene compare-views` | 逐张严格评分和对照图 | torch + torchvision + LPIPS + scikit-image |

渲染脚本不会替用户安装或重配 CUDA / OmniGibson。LPIPS 首次使用可能下载 torchvision 的 AlexNet 权重。没有 Blender skill 时可以直接使用本机 Blender CLI。

默认验收标准是每张 PSNR ≥ 35 dB、SSIM ≥ 0.98、LPIPS ≤ 0.03，外加局部误差和参考覆盖率门槛。它们是严格工程阈值，不是人眼不可分辨的数学保证；还需要人工逐图检查和冻结后的新视角复验。未通过不得自行降低门槛。

分割门槛是逐实例 IoU ≥ 0.90、边界 F1 ≥ 0.90、中心偏移 ≤ 图像对角线 1%、面积误差 ≤ 10%，没有未匹配实例。每轮显式传入 `--stage` 和 `--granularity`：第一阶段从大件 `coarse` 扩展到小件 `fine`，颜色阶段保留覆盖，形状与最终阶段用 `all`。脚本的历史默认映射保留兼容，但不代表当前开发顺序；详见 [分割评估](skills/reconstruct-ply-scene/references/segmentation_evaluation.md)。最终须按场景扩充全部可见对象，只有阶段 4 + `all`、10 视角逐一通过并完成覆盖核对才有 `segmentation_pass`。早期保留真实失败结果，不能用阶段“基本可用”冒充数值或物理通过。

## 测试

在已有 NumPy、SciPy、Pillow、scikit-image、torch、torchvision、LPIPS、usd-core 的环境中：

```bash
python -m unittest discover -s tests -v
```

测试使用合成夹具，检查尺寸与方向匹配、禁止强行缩放、临时占位与严格复用/设计参照分离、随机相机复现、相机坐标系、审查图两侧像素与来源、相同图像通过、单视角局部缺陷被拒绝，以及相机不一致被拒绝。还检查深度反投影、可见尺寸标记、跨视角关联冲突，以及权重分片还原和损坏拒绝。材质测试使用真实 USD 引用组合，验证同模型实例隔离、原生纹理/UV/关节保持、共享槽与非法参数拒绝、覆盖文件重载。不需要原始数据集、SAM 3 权重或 key。

SimReady 测试验证缺失物理参数的转换、原有关节保留、缺关节拒绝、空腔保护、材质绑定、资源或合同变更使旧报告失效，以及用户提供来源后仍须检查。这是项目入场协议，不是 NVIDIA 官方认证；落地/关节运动与最终视觉验收须另行验证。

仓库包含程序、skill、测试，以及通过 **Git LFS** 管理的 SAM 3 权重无损分片；[权重来源、许可与还原方法](models/sam3/README.md)。原始 PLY、BEHAVIOR 资产、解码文件和密钥不入库。使用资产时沿用相应项目的许可与既有授权。
