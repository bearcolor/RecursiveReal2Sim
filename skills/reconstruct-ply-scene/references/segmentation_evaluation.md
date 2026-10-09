# SAM 3 双侧实例分割评估

每轮同时使用实例分割评估、原有 RGB 指标和配对审查。SAM 3 提供可量化的物体级差异：先查漏项、数量和位姿，再查轮廓、可见面积与遮挡。mask 相同仍可能存在材质、颜色、灯光和关节差异，不能取代原有验收。

## 准备类别覆盖

先根据 PLY 各视角和物体清单整理完整的英文提示词，阶段 2 覆盖建筑和大件，阶段 3 加入小件，最终覆盖所有可见对象。默认 [evaluation_prompts.json](evaluation_prompts.json) 提供 77 类物体/部件起点，**不是自动发现所有物体的保证**。未识别对象、远处小物和未知类别保持待处理；不得只挑识别容易的类别来提高分数。

用 `--stage 1|2|3|4` 选择阶段，粒度默认随阶段变化；也可用 `--granularity coarse|fine|all` 显式覆盖。评估器不传阶段时默认阶段 4 / `all`。

| 阶段 | 默认粒度 | 默认提示覆盖 |
|---|---|---|
| 1、2：初版与大件修正 | `coarse` | 22 类：建筑、床、柜子、桌椅、大型电器等整体 |
| 3：补小件 | `fine` | 累积 49 类：保留大件，加入枕头、被子、衣物、书、杯瓶、台面设备等 |
| 4：精细修补与验收 | `all` | 累积 77 类：再加入衣架、线缆、插座、开关、小工具、把手、柜门、抽屉、床架等部件，并按清点继续扩充 |

粒度改变评估对象和部件层级，不降低置信度、IoU 或其他验收门槛，也不降低图像分辨率。细粒度保留粗粒度全部类别，避免补细节时遗漏整体。`all` 指运行提示目录中的全部条目，不能据此声称涵盖现实中的一切物体；最终仍须核对场景清单、补充未知类别和未分割区域。远处小物若无法看清，增加两侧同步渲染的局部近景批次；不能仅放大、裁剪某一侧来评分，也不能取代随机 10 视角。

自定义条目可带 `min_granularity`，例如 `"tiny_handle": {"text": "drawer handle", "min_granularity": "all", "instance_kind": "part"}`；未指定时属于 `coarse`，兼容已有提示文件。每次输出记录阶段、实际粒度、选中和排除的类别，纳入评估哈希。升级粒度时建立新基线；不同类别范围的平均分不能直接比较为“改善”。

沿用 `{"bed": {"text": "bed"}}` 的提示格式；类别 ID 使用字母、数字、下划线。两侧必须使用同一份提示文件、checkpoint、置信度门槛和 SAM 3 配置，并各自从原始 RGB 推理；不能把 PLY 的框、mask 或提示位置复制到重建图上。文字同义词、整体和部件可能重叠，例如床与枕头，故类别计数不能相加当成场景物体总数。依据清点结果明确实例粒度，检查上下铺重复分割等问题。

提示词也要对应所选层级：单独的 `shelf` 容易分割每块层板，因此粗粒度的 `shelf` 类默认使用 `freestanding shelving unit` 表示完整柜架，`all` 中仍由 `shelf_board` 评估层板。对照配对标注图确认实际 mask 的层级；修正歧义提示词后，两侧重跑并建立新基线，不能把粒度变化造成的计数或分数变化记成模型改善。

## 运行

使用 [segmentation.md](segmentation.md) 的独立 SAM 3 环境和本地权重，原始 PLY 与 OmniGibson 输入遵守同相机、同分辨率合同。默认要求恰好 10 个不同视角；原始参考还需 alpha 覆盖率文件。

```bash
.venv-sam3/bin/python skills/reconstruct-ply-scene/scripts/evaluate_sam3_views.py compare \
  --checkpoint models/sam3/sam3.pt \
  --cameras outputs/round_01/cameras.json \
  --reference outputs/round_01/reference \
  --candidate outputs/round_01/omnigibson \
  --stage 2 --granularity coarse \
  --prompts skills/reconstruct-ply-scene/references/evaluation_prompts.json \
  --output outputs/round_01/sam3_evaluation
```

输出目录须是新目录。工具加载一次本地 SAM 3，每幅图单独编码，每类提示独立推理，记录原图、相机、权重、提示、配置和实际 mask 的哈希。不存在自动套用上一版本图像或分割结果的路径。硬件或推理错误直接失败，不跳过相机。

## 匹配与默认门槛

在同视角、同类别内按 mask IoU 做 Hungarian 一对一匹配。先最大化 IoU ≥ 0.05 的匹配数量，再最大化其 IoU 总和；0.05 只是保留严重错位的诊断匹配，不是验收线。没匹配上的参考实例和候选实例分别列出，不强行一对多或跨类匹配。

默认配置见 [segmentation_acceptance.json](segmentation_acceptance.json)，以下是新增的工程门槛，并非对 SAM 3 精度的保证：

| 检查范围 | 通过条件 |
|---|---|
| 每个匹配实例 | mask IoU ≥ 0.90 |
| 每个匹配实例 | 边界 F1 ≥ 0.90，边界允许 2 像素距离 |
| 每个匹配实例 | mask 质心偏移 / 原图对角线 ≤ 0.01 |
| 每个匹配实例 | 可见面积相对误差 ≤ 0.10，以 PLY mask 面积为分母 |
| 每个观察到的类别 | 实例一一对应，没有未匹配的参考或候选实例 |
| 每个视角 | 参考 alpha ≥ 0.95 的像素占比 ≥ 0.95，存在参考检测，所有观察到的类别通过 |
| 整批 | 10 个视角逐一通过，并核实完整类别覆盖和两侧分割正确性 |

同时记录 Dice、匹配实例比例与 `penalized_iou = 匹配 IoU 总和 / max(两侧实例数)`。这使漏项和多余实例降低得分；汇总按类别平均，不能让大面积地板掩盖小物缺失。均值只用于排序，不能抵消某个实例或视角失败。两侧都未检出的类别记为 `not_observed`，分数为 `null`，不计作 1；一侧有检测另一侧没有则失败。两侧全部没有检测的视角不能通过。

## 产物与覆盖核对

- `report.json`：逐视角、逐类别的实例对应、指标、检查项、未匹配列表及按优先级排列的 `repair_queue`。`reference_index` / `candidate_index` 对应同一类别中的实例记录，不能当作跨视角全局 ID。
- `masks/reference/`、`masks/candidate/`：各自推理的二值 mask，仅作为诊断证据，不用于场景几何或贴图。
- `review/`：未经标注、像素不变的同相机配对图。
- `annotated_review/`：两侧分别叠加分割的配对图；`category_review/`：逐类配对图，适合密集物体审查。匹配对象两侧共用 `类别/M编号` 和颜色；未匹配参考为红色，候选为紫色。
- `coverage_audit.template.json`：待核对的覆盖记录，默认全部未确认，实例数为 `null`，不会自动把检测数量认定为真实数量。

`mask_metric_pass` 仅表示被检测到的实例通过数值检查；`stage_segmentation_pass` 还要求当前粒度的覆盖核对通过。只有阶段 4 + `all`，并确认所有可见对象覆盖时，才能有最终的 `segmentation_pass`。阶段 4 显式改用 `coarse` / `fine` 可用于诊断，但即使当前范围满分也不能成为最终通过。Codex 对照原始与标注配对图完成核对，不需要让用户逐项批准：

1. 每个视角核实当前粒度的全部对象已被提示覆盖，设置 `in_scope_objects_covered`；最终 `all` 还须确认所有可见物体和需还原部件，设置 `all_visible_objects_covered`。有遗漏就先扩充提示词或补充能看清的专项视角，保持未完成。
2. 检查两侧 false positive、漏检、重复/合并分割和物体部件粒度，确认正确后设置 `both_sides_masks_reviewed`，未解决问题放入 `unresolved`。
3. `reference_instances` 填写每类人工核实的可见实例数，包括确认为零的类别。缺值或与检测数不符时不通过；禁止照抄自动计数来掩盖漏检。
4. 保留本次 `evaluation_sha256`，用完成的核对文件生成新的报告：

```bash
.venv-sam3/bin/python skills/reconstruct-ply-scene/scripts/evaluate_sam3_views.py audit \
  --report outputs/round_01/sam3_evaluation/report.json \
  --audit outputs/round_01/sam3_evaluation/coverage_audit.reviewed.json \
  --output outputs/round_01/sam3_evaluation/reviewed_report.json
```

该步骤不重跑模型、不覆盖旧报告；不允许核对记录消除数值失败。改过画面、mask、粒度、类别、阈值或模型的旧核对记录不能用于新报告。`compare` 完成后尚未核对，故退出码为 1；`audit` 在 `stage_segmentation_pass` 时返回 0，否则返回 1。退出码 0 可能只表示粗粒度阶段通过，最终须读取 `segmentation_pass`，不能只看退出码。通过 `report.json` 与 traceback 区分未达标和执行错误，不吞掉异常。

## 修补循环

读取 `repair_queue`，先核对分割是否可信，再把差异关联到 `scene_manifest.json` 的具体对象：未匹配可能来自缺失/多余物体、严重错位或检测错误；面积和中心偏差优先检查位姿、尺度和遮挡；边界与 IoU 偏差再检查模型轮廓。mask 差异无法单独判断谁遮挡了谁，必要时查看其他视角与深度证据。

确认是重建差异后，调整位姿、换更合适的原生资产、补缺项，只有对照证明需要时才逐物体建模。保存修改、对象 ID、对应视角及前后指标，重新渲染同批相机的当前重建并运行双侧评估。发现检测器错误时修正提示/实例定义并重新建立整批基线；不能通过降低门槛、删除难例或移动物体来迎合错误 mask。

未通过就继续定位和修补，不能以“平均分较好”、只有分割通过或工具已生成报告作为场景完成。最终须同时满足覆盖核对、逐实例分割门槛、原有 RGB 指标、人工配对审查和导航/关节验证。冻结场景、提示词、权重和阈值后，再用全新随机 10 视角重复两类评分与覆盖核对；任何新的修补都使该批次成为开发数据，需要另取新批次复验。检测器仍无法可靠覆盖的物体明确保留为未完成证据，不虚报全场达标。
