# 随机视角与严格比较

## 先检查重建方式

检查场景、生成脚本与逐物体清单：几何须为 OmniGibson 资产或独立建模，材质使用 OmniGibson 原生来源，最终物理结构按 OmniGibson 要求实现；精确材质匹配与完整物理检查遵守后续优先级。初版允许记录清楚的近似资产或基础几何占位；最终验收须解决所有占位差异。扫描网格、PLY/3DGS 及参考渲染仅用于参照，不能出现在候选场景中充当背景或物体，也不能将其颜色烘焙成贴图、顶点色或发光表面。原生材质自带的贴图允许保留。

在场景验收记录中保存 `reconstruction_method_pass` 和来源检查依据。发现上述替代方式时设为 `false`，保留失败证据并改为逐物体重建。`ply-scene compare-views` 只检查图像与相机，不能判断建模方式是否合规；其 `metric_pass` 或退出码 0 不能覆盖此项失败。

## 阶段检查与修补循环

按 [SKILL.md](../SKILL.md) 的四级优先级推进，不能把评分队列直接当作开发顺序：

1. **物体存在、姿态、尺寸**：先打开复用原型，按区域补齐大件及小件并校核类别、数量、位置、朝向、开合姿态、尺寸、支撑和遮挡。主要依据清点、测量和 SAM 3 数量/位置/面积差异。基本可用的物体先保留，形状和完整物理验证延期。
2. **颜色**：全场物体与姿态、尺寸基本正确后，保持几何与灯光/曝光稳定，集中调整主要颜色。纹理与光泽差异先记录。
3. **形状**：主要颜色基本对齐后，再按证据换模型、编辑或独立建模。先重要整体形状，再按质量目标处理必要装饰和材质细节；保留前两阶段已校核结果。
4. **SimReady 正确性**：集中修复和检查碰撞、质量/惯量、关节、接触与稳定性，完成正式资产入场、运行导航/交互验证，再做完整视觉验收和冻结后复验。

`prototype_opened: true` 只表示实际加载与查看。早期视觉原型可有明确标记的静态近似和 `simready_status: pending`，不能宣称物理已通过。最终正式物理入口必须执行 [SimReady 协议](simready.md)，所有占位须替换或验证为正式资产。

**早期评分用于发现重要物体差异，不是逐像素精修任务单。** 基本可用的对象记录 `good_enough_for_stage: true` 和证据，先保留并转向其他缺项；RGB、细边界及物理待办仍如实保留。这个阶段标记不是评估脚本的通过字段，不允许把 `metric_pass`、`stage_segmentation_pass`、`segmentation_pass` 或 `simready_pass` 改写成通过。

每轮执行“新随机 10 视角比较 → 按当前优先级定位问题 → 修改 → 同批复测”，保存 `iteration_focus`、对象 ID、选择理由、前后证据和 `deferred_issues`。重要漏项或姿态、尺寸错误始终优先；不能因为其他项造成较低图像分数就反复微调已经基本可用的物体。阶段推进不要求最终数值通过，也不放宽最终门槛。冻结后另抽全新 10 视角复验，修补过的验收批次转为开发数据。

用 [物体问题台账](object_issues.md) 将已确认的 SAM 差异归到稳定物体 ID，保留跨轮证据和未解决项；分割记录数不是物体数。用 [版本回归](version_regression.md) 比较相同相机下修改前后的逐视角或固定物体区域误差，不能用不同 seed 的均分直接判断版本进退。

## 相机与空间合同

`ply-scene sample-views` 读取事先测量的 free-space PNG：纯白像素代表已知可用相机位置，黑色为障碍/未知区域。图像第 0 行对应最大 Y；`--origin X_MIN Y_MIN` 是图像左下角在世界中的坐标，`--resolution` 单位米/像素。地图不仅应考虑地面占用，还应避开所选相机高度范围内的柜体、悬挂物和未扫描空间。

脚本在 clearance 内缩后的可用像素上随机选择位置、yaw、pitch 和高度。它不执行三维碰撞检查；生成后须在参考几何和重建中确认相机没有穿墙/置于物体内部。无效批次记录原因后整批重采样，不从评分差的相机中择优删除。需要覆盖独立房间或关键物体时可额外增加专项批次，不能用它们替代随机批次。

```bash
python -m ply_scene_reconstructor sample-views \
  --free-space /work/free_space.png --origin -8 -5 --resolution 0.05 \
  --floor-z -0.19 --height 1.2 1.6 --clearance 0.35 --count 10 --seed 6101 \
  --output /work/evaluation/batch_6101/cameras.json
```

输出保存 Z-up/米制约定、原始内参 K、OpenCV camera-to-world 矩阵（右/下/前）和相应 OpenGL 相机旋转 xyzw（右/上/后）。Blender 和 USD 相机使用后者。所有渲染后端都读取同一文件，并原样复制到输出目录的 `cameras.json`；比较器会核对文件一致性。

## 密集小物区域的观察位

还原桌面、台面、梳妆台或置物架等小物密集区域时，先建立能看清物体的专项观察位，再清点、建模和比较：

- 优先从桌子正面朝向桌面中心，调整相机距离与高度，使目标桌面完整入镜、占据足够画幅，并能辨认各物体的轮廓和样式。正面观察可以略带俯角，以看清桌面上的前后排布、间距、朝向与支撑关系；不要仅凭远景或沿桌沿掠看的视角推断小件。
- 前排物体遮住后排时，补充左右斜视或较高的俯视角，联合确认数量、形状、颜色和摆放。不要移动或隐藏场景物体来消除遮挡；调整观察位后仍无扫描证据的部分记录为未知。
- 将选定观察位保存为独立的 `cameras.json`，由 PLY 和当前 OmniGibson 场景共用，重新渲染两侧，始终提供左 PLY / 右 OmniGibson 的原分辨率配对图。细节不足时继续调整真实相机位置或两侧一致的成像参数，不能用单侧截图裁剪、放大或不同位姿的图片代替。
- 看清参考后再逐物体恢复，并在这些固定观察位比较数量、相对位置、遮挡及外观；SAM 3 使用当前阶段的细粒度提示辅助分割，同时核对原图中的小件漏检。修改后重测相同观察位，保留完整目标区域，不只展示已经修好的局部。

这些近景是补充诊断视角，不能替代每轮随机 10 视角和冻结后的全新 10 视角，也不能据此降低既有评分门槛。

需要重复安排目标近景时，使用 [plan_object_views.py](object_views.md) 生成并核验候选。生成阶段只检查已提供的空间证据，参考深度验证只报告视域与可见表面支持；仍需核实完整三维净空和物体身份。

## 三个渲染后端

原始 3DGS 参考：在已经支持当前 GPU 的 torch/gsplat 环境中执行，不为运行这个脚本重装用户的 CUDA 栈。

```bash
python -m ply_scene_reconstructor render-ply-views \
  --ply /data/scene.ply --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/reference
```

支持原始 3DGS 的 DC/高阶 SH、log-scale、logit-opacity 和 wxyz 旋转。普通 RGB PLY 不满足此接口，会明确失败；普通点云需要建立固定的 surfel/mesh 参考渲染后端并提供相同输出合同。稀疏扫描不足以证明未观测区域的照片级一致，不得用大片空白通过验收。

Blender 建模预览（保留 `.blend` 的光照/色彩设置）：

```bash
blender --background --python-exit-code 1 /work/scene.blend --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- render-blender-views \
  --cameras /work/evaluation/batch_6101/cameras.json --output /work/evaluation/batch_6101/blender
```

供用户审查的场景使用 OmniGibson 或约定的独立 Isaac Sim 运行时渲染，标签写实际后端；Blender 仅用于内部建模调试。独立导出和验证见 [isaac_runtime.md](isaac_runtime.md)。在当前项目可工作的 OmniGibson 环境/容器内执行：

```bash
python -m ply_scene_reconstructor render-og-views \
  --socket /work/runtime/og.sock --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/omnigibson
```

先按 [常驻运行时](resident_runtime.md) 启动服务，修改 manifest 后请求增量 `update`，成功后再捕获。`build_scene.py` 的启动/描述/增量接口保留同一 Environment；不要每次渲染重建场景。明确的一次性兼容入口仍可用 `--scene-builder /work/build_scene.py`（调用无参数 `build_scene()`）。捕获器只渲染，不在相机间推进物理，以免比较不同物体状态，并核对实际位姿与内参。曝光、背景、白平衡、色彩空间和光照应在场景/渲染器中校准并记录；不要在比较时自动修改图像。

所有渲染输出为原分辨率 RGB PNG（`view_000.png` 等）。参考额外提供 `view_000.alpha.npy`，表示观测覆盖率，而非为低分区域制作的忽略 mask。3DGS 工具还保存 expected camera-Z 深度，可用于定位几何误差，不能直接当作 Euclidean range。

## 对外审查只提供配对图

初版、局部检查、进度消息和最终报告中的每个场景视角都遵守相同流程：用共享相机清单分别渲染 PLY 与当前 OmniGibson 场景，两侧完成后一起生成审查图。不要求两个后端在同一时刻占用 GPU，但必须使用同一组相机与本轮记录的输入；不能把“看起来角度差不多”的图片拼在一起。

```bash
python -m ply_scene_reconstructor make-review-pairs \
  --cameras /work/evaluation/batch_6101/cameras.json \
  --reference /work/evaluation/batch_6101/reference --candidate /work/evaluation/batch_6101/omnigibson \
  --output /work/evaluation/batch_6101/review
```

脚本仅依赖 Pillow，核对两侧 `cameras.json` 与输入逐字节一致、RGB 分辨率一致，并要求候选 `render_info.json` 的 `backend` 为 `OmniGibson` 或 `Isaac Sim`、参考记录的 `source` 为原始 `.ply`。原始 3DGS 后端已提供这些文件；自建普通 PLY 参考渲染器也须写入同样的来源记录。来源记录用于追溯，不能代替实际渲染及相机校准。

输出 `view_000_pair.png` 等无损双栏图：左 PLY、右 OmniGibson，标题注明同一视角 ID，不改变两侧像素。`review_manifest.json` 保存两侧来源、渲染记录、相机 hash 与完整配对列表，输出目录同时保留原始 `cameras.json`。脚本不评分；生成对比图不表示验收通过。

支持任意正数个视角，单视角初版或专项诊断无需等待 LPIPS 评分即可展示，但不能替代随机 10 视角及最终验收批次。单视角也必须先在同一份单视角清单下渲染两侧。缺图、缺来源或相机不一致会报错，补齐前不向用户提供单侧图片。

消息、报告、图片链接和总览中的审查入口统一指向配对图；不链接原始单侧截图让用户自行比较。评分工具的三联图可作为补充，固定顺序为 PLY、OmniGibson、误差；保留完整两侧，不能只展示误差热图。缩略总览仅用于索引，细节审查须提供原分辨率配对图。

## 比较与验收

每轮同时运行下述 RGB 比较器和 [SAM 3 双侧实例分割评估器](segmentation_evaluation.md)。后者分别分割同相机的两侧原图，输出逐物体指标和修补清单；通过要求包括完整类别覆盖核对。两个评估器都逐视角通过后，才进入冻结后的全新 10 视角复验；分割通过不能代替材质、颜色或交互检查。

```bash
python -m ply_scene_reconstructor compare-views \
  --cameras /work/evaluation/batch_6101/cameras.json \
  --reference /work/evaluation/batch_6101/reference --candidate /work/evaluation/batch_6101/omnigibson \
  --output /work/evaluation/batch_6101/comparison --device cpu
```

已有匹配依赖时直接 `python`；LPIPS 首次使用可能下载官方 torchvision AlexNet 权重。没有权重/依赖时让错误显式出现，不能替换成未训练网络或跳过 LPIPS。

默认 `acceptance.json`（用 `ply-scene resource acceptance.json` 定位） 是此 skill 的严格工程验收配置，**不是“人眼无法分辨”的公认定理**：

| 条件（每张图） | 默认阈值 |
|---|---|
| 原参考 alpha ≥ 0.95 的像素比例 | ≥ 95% |
| PSNR | ≥ 35 dB |
| SSIM | ≥ 0.98 |
| LPIPS / AlexNet | ≤ 0.03 |
| RGB 绝对误差第 95 百分位（0–1） | ≤ 0.05 |
| 4×4 局部块的最低 PSNR / SSIM | ≥ 28 dB / ≥ 0.93 |

10 张图的每一项都通过才给出 `metric_pass: true`。数值相同图像的 PSNR 记录为 100 dB，避免 JSON 的 Infinity。脚本不缩放、重排、配准或裁剪；PNG 模式/尺寸、相机或数量不一致会直接报错。

产物：`report.json`、每张三联图（参考/重建/放大 5 倍的误差）和 `contact_sheet.jpg`。退出码 0 表示该批次数字指标通过，1 表示未达标；异常也是非零退出并带 traceback。自动流程应读取 report 判断指标未通过与执行错误，不能把非零退出吞掉。

记录每轮具体改动、最差视角、几何/材质原因和分数变化。通过后冻结模型，以新 seed 采样另一组 10 视角，同样渲染并比较。最终逐张查看两批对照图，并完成导航和关节动态验证；报告明确引用两份评分、视觉检查与交互测试。`--profile` 仅用于用户明确修改验收标准的情况，输出记录 profile 内容与 hash，不能悄悄降低门槛。
