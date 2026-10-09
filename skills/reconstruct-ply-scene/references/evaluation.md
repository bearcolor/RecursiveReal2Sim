# 随机视角与严格比较

## 先检查重建方式

检查场景、生成脚本与逐物体清单：几何须为 OmniGibson 资产或独立建模，材质优先复用最相似的原生材质，物理结构按 OmniGibson 要求实现。初版允许记录清楚的近似资产或基础几何占位；最终验收须解决所有占位差异。扫描网格、PLY/3DGS 及参考渲染仅用于参照，不能出现在候选场景中充当背景或物体，也不能将其颜色烘焙成贴图、顶点色或发光表面。原生材质自带的贴图允许保留。

在场景验收记录中保存 `reconstruction_method_pass` 和来源检查依据。发现上述替代方式时设为 `false`，保留失败证据并改为逐物体重建。`compare_views.py` 只检查图像与相机，不能判断建模方式是否合规；其 `metric_pass` 或退出码 0 不能覆盖此项失败。

## 阶段检查与修补循环

按 [SKILL.md](../SKILL.md) 的复用初版、对照决策、小件、持续修补四阶段推进：

- 阶段 1 先建立基本硬装修并放入已有大件模型，实际打开 OmniGibson，检查相机查看/移动、物理稳定、主要碰撞及通道，保存启动命令和同相机 PLY / OmniGibson 对比图。`prototype_opened: true` 只表示已实际加载并查看，附运行检查结果；不能据此宣称视觉、机器人导航或全部交互已通过。保存 USD 或仅有 Blender 预览不满足“初版已打开”。
- 阶段 2 才用初版的随机 10 视角配对图和逐物体差异决定是否重新建模。记录保留、调整、换资产或 Blender 重建的依据及优先级，执行一组改动后重新打开和比较。不能因严格检索 `no_match` 或图像低分直接批量定制建模。
- 阶段 3 补小件也先复用、后对照，每轮保存完整图像和原阈值分数。占位差异与尚未补齐的对象列入待修清单；全图低分不妨碍当前阶段的运行与布局检查通过后继续迭代。

初版检查与最终验收分开记录，不能为阶段通过裁剪图像、忽略缺项或降低验收阈值。所有临时占位须在最终验收前替换，或通过严格尺寸、外观和交互检查后明确转为正式复用。

阶段 4 对整场景执行“10 视角比较 → 定位到构件/物体/材质/灯光 → 修补 → 同批复测 → 新批检查”的循环。每轮记录改动对象、差异原因、前后证据及下一步。评分失败或改善缓慢时继续修补，必要时返回前序阶段；生成报告、保存检查点或完成一轮不是任务终点。修补过的验收批次转为开发批次，冻结后另抽全新 10 视角，直到满足完整验收条件。

## 相机与空间合同

`sample_views.py` 读取事先测量的 free-space PNG：纯白像素代表已知可用相机位置，黑色为障碍/未知区域。图像第 0 行对应最大 Y；`--origin X_MIN Y_MIN` 是图像左下角在世界中的坐标，`--resolution` 单位米/像素。地图不仅应考虑地面占用，还应避开所选相机高度范围内的柜体、悬挂物和未扫描空间。

脚本在 clearance 内缩后的可用像素上随机选择位置、yaw、pitch 和高度。它不执行三维碰撞检查；生成后须在参考几何和重建中确认相机没有穿墙/置于物体内部。无效批次记录原因后整批重采样，不从评分差的相机中择优删除。需要覆盖独立房间或关键物体时可额外增加专项批次，不能用它们替代随机批次。

```bash
uv run "$SKILL_DIR/scripts/sample_views.py" \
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

## 三个渲染后端

原始 3DGS 参考：在已经支持当前 GPU 的 torch/gsplat 环境中执行，不为运行这个脚本重装用户的 CUDA 栈。

```bash
python "$SKILL_DIR/scripts/render_ply_views.py" \
  --ply /data/scene.ply --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/reference
```

支持原始 3DGS 的 DC/高阶 SH、log-scale、logit-opacity 和 wxyz 旋转。普通 RGB PLY 不满足此接口，会明确失败；普通点云需要建立固定的 surfel/mesh 参考渲染后端并提供相同输出合同。稀疏扫描不足以证明未观测区域的照片级一致，不得用大片空白通过验收。

Blender 建模预览（保留 `.blend` 的光照/色彩设置）：

```bash
blender --background /work/scene.blend --python "$SKILL_DIR/scripts/render_blender_views.py" -- \
  --cameras /work/evaluation/batch_6101/cameras.json --output /work/evaluation/batch_6101/blender
```

供用户审查的场景使用 OmniGibson 或约定的独立 Isaac Sim 运行时渲染，标签写实际后端；Blender 仅用于内部建模调试。独立导出和验证见 [isaac_runtime.md](isaac_runtime.md)。在当前项目可工作的 OmniGibson 环境/容器内执行：

```bash
OMNIGIBSON_HEADLESS=1 python "$SKILL_DIR/scripts/render_og_views.py" \
  --scene-builder /work/build_scene.py --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/omnigibson
```

`build_scene.py` 提供 `build_scene()`，负责导入/配置对象、设置状态和物理稳定，返回 `og.Environment`；禁止在模块顶层启动无限 UI 循环。捕获器只渲染，不在相机间推进物理，以免比较不同物体状态。它会核对模拟器实际内参。曝光、背景、白平衡、色彩空间和光照应在场景/渲染器中校准并记录；不要在比较时自动修改图像。

所有渲染输出为原分辨率 RGB PNG（`view_000.png` 等）。参考额外提供 `view_000.alpha.npy`，表示观测覆盖率，而非为低分区域制作的忽略 mask。3DGS 工具还保存 expected camera-Z 深度，可用于定位几何误差，不能直接当作 Euclidean range。

## 对外审查只提供配对图

初版、局部检查、进度消息和最终报告中的每个场景视角都遵守相同流程：用共享相机清单分别渲染 PLY 与当前 OmniGibson 场景，两侧完成后一起生成审查图。不要求两个后端在同一时刻占用 GPU，但必须使用同一组相机与本轮记录的输入；不能把“看起来角度差不多”的图片拼在一起。

```bash
uv run "$SKILL_DIR/scripts/make_review_pairs.py" \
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
uv run "$SKILL_DIR/scripts/compare_views.py" \
  --cameras /work/evaluation/batch_6101/cameras.json \
  --reference /work/evaluation/batch_6101/reference --candidate /work/evaluation/batch_6101/omnigibson \
  --output /work/evaluation/batch_6101/comparison --device cpu
```

已有匹配依赖时直接 `python`；LPIPS 首次使用可能下载官方 torchvision AlexNet 权重。没有权重/依赖时让错误显式出现，不能替换成未训练网络或跳过 LPIPS。

默认 [acceptance.json](acceptance.json) 是此 skill 的严格工程验收配置，**不是“人眼无法分辨”的公认定理**：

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
