---
name: reconstruct-ply-scene
description: 根据 PLY 点云或 3D Gaussian 场景敏捷重建可交互场景，复用 OmniGibson 资产并支持独立 Isaac Sim 交付。按物体存在/姿态/尺寸、颜色、形状、SimReady 正确性的顺序迭代，基本可用的物体先保留。使用 SAM 3 双侧评估和每轮新随机 10 视角的同相机配对审查，禁止扫描贴图替代重建。
---

# PLY 场景重建

把点云作为空间和外观依据，逐物体交付可在 OmniGibson 加载、查看、导航及操作的场景。几何、材质、刚体、碰撞、关节和所需物体状态均按当前 OmniGibson 的资产结构实现。

## 程序入口与场景工作区

本 skill 是已安装程序 `ply-scene-reconstructor` 的操作指南；工具实现、配置和回放模板由程序包维护，不从 skill 目录复制代码。先用当前环境的 `python -m ply_scene_reconstructor --help` 确认入口，命令等价于 `ply-scene`。环境与安装方式见 [程序运行环境](references/program.md)。

`ply-scene-reconstructor` 仓库发布 Python 包、CLI、skill、测试及相关依赖。具体场景的建模脚本、布局、资产、检查点、配对画面和实测报告保存于本地项目工作区，不提交到程序仓库；本仓库内的本地 `examples/`、`scenes/`、`outputs/`、`artifacts/` 已忽略。场景迭代中提炼出的通用工具或规则可以更新 skill，但提交前检查暂存区，避免带入项目文件。

## 构建工具与交付运行时

OmniGibson 提供资产加载、原生材质、关节结构及构建 API。用户只需要 Isaac Sim 场景、不运行 BEHAVIOR 任务时，继续用它搭建，交付可独立加载的 USD 场景包。使用 `export_isaac_scene.py` 保存实际运行位姿、原生材质依赖、碰撞和关节，再用 `ply-scene render-isaac-views` 在未挂载数据集和 key、未导入 OmniGibson 的环境验证。不能仅因 USD 写出成功就宣称独立运行通过；须检查渲染与构建版的一致性、落地、导航及所需关节。具体流程见 [references/isaac_runtime.md](references/isaac_runtime.md)。

此模式下，本说明中的重建侧画面可以来自 OmniGibson 或 Isaac Sim，标签必须写真实后端；最终验收使用交付运行时 Isaac Sim。物理交互仍需验证；无需附加用户未要求的 BEHAVIOR 任务、评测、谓词或状态机。

## 重建方式的硬性要求

- **迭代默认使用常驻 OmniGibson。** 按 [常驻运行时](references/resident_runtime.md) 启动一次，通过 `ply-scene og-scene-service` 更新已加载场景，使用 `ply-scene render-og-views --socket` 重复捕获；不得每次渲染重新启动进程或加载全场。位置/关节/颜色直接更新，模型与尺度变化只重载相关物体。保留版本化 manifest、资产及 session/revision 来源；常驻不改变配对审查、随机 10 视角和最终物理门槛。

- **默认记录搭建过程，粒度为一次有意义的修改批次。** 按 [过程日志与延时回放](references/scene_recording.md) 用 `ply-scene scene-recorder` 保存初版和后续步骤的说明、物体差异、manifest、运行来源及固定机位配对图；用 `record --scene-dir` 完成一次增量更新并记录。默认不追踪每次 API 调用，细粒度值差异用 `--detail fine`；完整 USD 检查点用可选的 `--checkpoint`。日志存于场景工作区，可导出离线时间线和延时动画。已有过程仅按真实保存的版本补录，不虚构缺失中间状态或历史时间；固定日志机位不替代每轮随机 10 视角。

- PLY、3DGS、扫描网格和参考图只用于测量、识别与对照。禁止把它们作为重建场景的静态背景或可见表面；墙、地板、天花板等也须建立独立几何，最终物理场景配置真实碰撞。
- 禁止从点云颜色、照片或参考渲染生成、烘焙或投射贴图来还原场景。也不能改用扫描顶点色、相机投影、广告牌或捕获光照的发光材质规避此要求。不能把整块扫描网格包装成 USDObject 就称为重建。
- **先复用、先打开、再判断是否重建。** 第一版优先摆放已有 OmniGibson 模型，允许明确标记的近似资产临时占位；尺寸或外观不符不自动触发 Blender 建模。保存并实际打开初版后，才根据对照证据决定保留、调整、换资产或逐物体重建。
- 最终复用资产须满足类别、尺寸、外观及交互要求；需要自建时使用独立几何。最终门、抽屉具有真实 link、碰撞与关节。早期保留原生物理结构，未实现的交互明确标为待办，静态展示不能冒充真实关节。
- **SimReady 正确性属于第四优先级，最终逐资产通过才可作为物理交付。** 早期视觉原型只做加载、观察与保持目标姿态所需的最小检查，记录 `simready_status: pending`；已有检查通过的资产保留其记录。正式物理入口使用 `ply-scene simready` 和 `ply-scene admit-scene`，不得伪造或绕过其检查结果。协议见 [references/simready.md](references/simready.md)。
- **材质来源优先 OmniGibson 原生资产。** 物体与尺寸迭代时保留已有材质，自建占位先绑定已有同类材质以正常显示；颜色阶段再调色，重要形状问题处理后才精确匹配材质。原生自带贴图可以保留，禁止扫描贴图。没有合适材质就记录缺口。
- 早期材质只修复缺失、全黑或错误透明性等妨碍观察的问题。颜色阶段使用 `ply-scene tune-materials` 查看实际槽并保存颜色乘数/亮度配置；纹理、粗糙度和灯光微调延期。共用槽会一起变化，不能凭 SAM 分割假设已有独立材质。见 [references/materials.md](references/materials.md)。
- 以上要求先于图像评分。违规版本即使数值通过也不得验收。

## 所有审查画面必须是同相机对比图

- **凡提供给用户审查重建效果的视角，都必须同时展示 PLY 和 OmniGibson 的配对画面。** 适用于初版展示、进度更新、局部检查、随机 10 视角、最终报告，以及消息中的图片和图片链接；不能只给重建截图，再让用户自行寻找参考图。
- 一次审查使用同一份 `cameras.json` 驱动原始 PLY 与当前 OmniGibson 场景渲染，逐视角保持相同的相机 ID、位置、朝向、内参、分辨率、坐标系和裁剪范围。两侧都渲染完成并核对相机后再一起展示，不能用相近视角、其他位姿的旧图或 Blender 预览替代。
- 使用 `ply-scene make-review-pairs` 输出原分辨率双栏图，固定 **左 PLY、右重建**，两栏都标注 seed、视角 ID 与真实后端（OmniGibson 或 Isaac Sim）；固定近景标为 diagnostic。评分三联图可额外提供误差列，但必须保留这两栏；差分图不能单独充当审查画面。不得对任一侧单独裁剪、缩放、配准或调色。
- 单侧原图只作为底层渲染产物保存；对外审查链接指向配对图。缺少任一侧、相机不一致或渲染失败时，先补齐/修复，不发布单侧画面。配对展示不代表评分或验收通过；脚本及单视角用法见 [references/evaluation.md](references/evaluation.md)。

## 先建立可核验的参照

- 确认输入是普通 RGB 点云还是含 `f_dc_* / opacity / scale_* / rot_*` 的 3DGS PLY。3DGS 颜色、尺度和透明度不能按普通 RGB 点处理。
- 确认米制尺度、Z-up、地面高度、坐标变换和场景边界；优先使用已有相机标定和对齐网格。普通点云没有天然米制尺度，无法确认时保留尺度待定，不能凭外观猜一个值。
- 初次清点先按 [无模型三维粗分割](references/coarse_segmentation.md) 运行 `ply-scene coarse-segment-ply`，快速生成未知类别的平面/物体候选、原始点索引和粗范围；无需模型、相机或已建场景。结合参考视角确认类别、合并碎片/拆开粘连，再摆放近似资产。候选不是已确认物体，分割不应阻止先打开原型；之后沿用稳定 ID，不必每轮重跑全场分割。
- 渲染内部视角及去顶俯视图，先测量房间边界、通道和主要家具的局部 XYZ 包围盒、中心、朝向及置信度；小件与细节随阶段补测，不在打开初版前穷尽全部测量。遮挡区域与未扫描区域明确标记为未知。
- 项目内保存 `scene_manifest.json`：逐物体记录测量依据、尺寸、位置、朝向、复用或新建决策、几何来源、资产 ID、材质来源及参数调整、关节参考 ID、建模文件、未解决差异。不要把机器上的数据集、key 或输出目录写死在生成的代码中。

## 迭代决策

开始或恢复重建时读取 [四级迭代与资产决策](references/iteration_workflow.md)。按全场的 **物体存在/姿态/尺寸 → 颜色 → 形状 → SimReady** 推进；基本可用的物体先保留，保存 `current_stage`、证据、延期项和下一步。旧检查点按实际证据重新判阶段，视觉原型和阶段保留均不代表最终通过。

按当前工作读取工具说明：

- [资产索引](references/assets.md)、[关节结构](references/articulation.md)、[材质调色](references/materials.md)、[SimReady](references/simready.md)。
- [三维粗分割](references/coarse_segmentation.md)、[SAM 测量](references/segmentation.md)、[几何查询](references/object_geometry.md)、[可编辑点实例](references/point_instances.md)。
- [摆放物理](references/placement_physics.md)、[目标诊断相机](references/object_views.md)、[物体问题台账](references/object_issues.md)、[版本回归](references/version_regression.md)。

## 各阶段的随机视角比较与最终验收

执行细节、相机约定和命令见 [references/evaluation.md](references/evaluation.md)。

- 第一阶段尽早打开复用原型，继续补齐全场物体并校核姿态、尺寸；之后依次迭代颜色、形状和 SimReady 正确性。每轮保存配对图、原阈值分数和待办；早期不要求最终 RGB、分割细边界或完整物理验证通过才推进。
- **每轮必须使用新 seed，重新 roll 10 个视角，不能一直围着同一批相机修补。** 用 `ply-scene sample-views` 从有证据支持的室内可通行区域随机采样相机位置、高度、水平朝向及适度俯仰；记录 seed、地图及相机参数。地图应避开未知区域和相机高度处的障碍物，不能从重建中挑选“看起来最好”的区域。新批次要逐张审查，不能只挑熟悉方向；无效相机按参考覆盖或占用证据判定并记录原因，不按相似度挑选。
- 旧批次只作为修改前后的回归对照，桌面等固定近景只作专项诊断；二者均不能抵消每轮新增的随机 10 视角。在清单中分别记录 `fresh_random_seed`、回归批次和专项近景，持续记录各区域、方位与高度的覆盖缺口，补充有依据的专项视角。
- 目标区域看不清时，按 [目标诊断相机](references/object_views.md) 使用 `ply-scene plan-object-views` 生成近景候选，再用参考捕获核验视域与深度支持。二维通行图及部分障碍记录不能证明完整三维净空，深度支持也不确认物体身份。
- 修改前后的数值回归使用 [compare_scene_versions.py](references/version_regression.md)，核对同相机、同参考及渲染设置，绑定两版 manifest；颜色阶段可统计已确认的固定物体区域。它报告局部改善或退化，不替代原有 RGB/SAM 验收、新随机批次或人工审查，颜色统计不自动判断材质根因。
- 对同一批相机渲染原始 PLY 和当前重建。3DGS 使用 `ply-scene render-ply-views`；Blender 开发预览用 `ply-scene render-blender-views`；重建侧使用 `ply-scene render-og-views`，独立 Isaac Sim 交付使用 `ply-scene render-isaac-views`。位姿、内参、分辨率、坐标系必须相同；禁止对图像事后配准、裁剪、缩放、挑选视角或套用参考图来骗过评分。
- `ply-scene compare-views` 输出逐视角 PSNR、SSIM、LPIPS、局部块分数、差分图和总览图。默认阈值是每张 **PSNR ≥ 35 dB、SSIM ≥ 0.98、LPIPS ≤ 0.03**，还必须通过局部误差和参考覆盖率检查，详见 `acceptance.json`（用 `ply-scene resource acceptance.json` 定位）。不是 10 张的平均值通过即可。
- **每轮新增 SAM 3 双侧实例评估**：按 [references/segmentation_evaluation.md](references/segmentation_evaluation.md) 运行 `ply-scene evaluate-sam3-views compare`，以相同权重、提示词和置信度分别分割 PLY 与 OmniGibson 原图，逐类别一对一匹配，比较数量、mask IoU、边界、位置及面积；禁止从参考侧复制 mask 到候选侧。
- **显式传入 `--stage` 与 `--granularity`，按清点范围逐步提高粒度。** 第一阶段先 `coarse` 发现大件，再 `fine` 补小件，必要时扩充全部可见对象；颜色阶段保留已经覆盖的类别，形状阶段增加 `all` 部件，最终第四阶段必须 `all`。脚本的历史默认映射不等同于开发优先级，不依赖默认值推迟小件清点。细粒度保留粗粒度类别，不降低阈值或分辨率。
- 对照原图核实漏检、重复分割和类别覆盖；两侧都没检测到不算满分。把 `repair_queue` 关联到具体物体后，按当前阶段重新排优先级：第一阶段先处理漏项、数量、姿态和尺寸，不逐条追平所有边界差异。修正后重渲染并复测；SAM 3 的错误先修正检测方法，不能为了迎合错误 mask 改坏场景。
- 分割默认逐实例 **IoU ≥ 0.90、边界 F1 ≥ 0.90、中心偏移 ≤ 图像对角线 1%、面积误差 ≤ 10%**，且没有未匹配实例；逐视角通过并核实当前范围后给出 `stage_segmentation_pass`，只有阶段 4 + `all` 且全物体覆盖核对通过才有最终 `segmentation_pass`。配置见 `segmentation_acceptance.json`（用 `ply-scene resource segmentation_acceptance.json` 定位）；分割通过仍不能替代 RGB、原生材质、导航或关节检查。粗粒度通过不能冒充最终通过，不同范围的均分不能直接当作改善；未达标继续修补。
- 逐图检查缺项与重要几何错误，并在当前迭代重点内使用差分图定位问题。颜色、形状、材质与物理差异按四级优先级排队，不能因为它们造成最低 RGB 分数就打断物体、姿态与尺寸迭代。对未扫描部分的假设须明确。
- 修正后可重测原批次以定位改善，同时必须采样新的 10 视角检查其他区域。接近达标时，冻结模型及阈值，再抽一批未参与调整的 10 视角复验；修复过的复验批次即成为开发数据，必须再抽新批次。
- 验收要求：当前批次与冻结后新批次都逐张通过 RGB 与 SAM 3 分割评估及覆盖核对；冻结时同时固定提示词、权重和阈值。Codex 逐张检查配对图，看不到明显物体、边缘或纹理差异；最终使用约定的交付运行时渲染（独立交付则为 Isaac Sim），并完成导航/交互验证。`metric_pass` 或 `segmentation_pass` 不自动证明“人眼无法分辨”。
- 未达到要求就按四级优先级持续修正，不能私自放宽阈值、忽略失败相机、换成低分辨率或把阻塞说成通过。连续修正无进展时，保留最佳版本和差异证据，重新定位原因、改变方法并继续修补；不要无变化地重复渲染，也不要仅报告无进展便结束任务。

## 交付

交付场景入口、独立资产/Blender 源文件、测量和资产/材质决策清单、逐资产 SimReady 报告与物理估计依据、关节参考与开合测试记录、每轮相机/配对审查图/评分，以及可复现命令。存在外部资产缺口时附采购清单和用户填写的映射。审查入口和报告中的每个场景视角均链接到 PLY / 重建对比图。先检查重建方式与来源，记录 `reconstruction_method_pass` 及依据；图像评分脚本不能代替此检查。只有满足重建方式要求并完成上述验证才能标记达标；清楚区分工具已验证、场景已能运行、视觉已通过、交互已通过。
