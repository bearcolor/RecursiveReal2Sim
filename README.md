# PLY Scene Reconstructor

用于 Codex 的 `reconstruct-ply-scene` skill：以 PLY / 3DGS 为参考，逐物体重建可交互的 OmniGibson 场景，并通过随机视角比较反复修正。

按四个阶段执行，阶段检查通过后自动推进：

1. **硬装修**：先把墙体、地面、天花板、柱梁和门窗洞口画对，核对尺寸与空间结构。
2. **大件家具**：先摆放相似的 OmniGibson 资产；没有合适资产就用 Blender 以物体为单位建模。
3. **小件**：逐区域补齐物件、细节、支撑关系和遮挡。
4. **持续比较修补**：每轮随机 10 视角，定位差异并修复，直到完整视觉、导航和交互验收通过；不以一轮测试或“大致相似”收尾。

前三阶段保存诊断分数，按当前阶段的结构与物体检查推进；尚未添加的后续物体不会被掩盖，也不要求空房间提前通过整场景图像阈值。最后一阶段完成严格验收，并用全新随机批次复验。

工具与约束：

- 索引本地 BEHAVIOR 资产，按类别、尺寸筛选；原尺寸不合适时不会强行拉伸复用。
- 找不到合适资产时，用 Blender 建模，检索相似物体作为关节设计参照。
- 材质优先复用 OmniGibson 库中最相似的原生材质，包括其自带贴图；禁止把 PLY 颜色或参考画面烘焙、投射为场景贴图，也禁止整体扫描背景替代逐物体重建。
- 按需使用本地 `omnigibson.key` 解码选中资产，检查关节类型、轴、局部坐标、限位和父子 link。
- 每轮随机 10 视角；原始 PLY 与重建共用相机，逐张比较 PSNR、SSIM、LPIPS、局部差异，输出差分图。
- 最终在 OmniGibson 重新渲染，用新随机批次复验，并检查导航和真实关节交互。

这是 Codex 驱动的测量、检索、建模和验证工作流，不是运行一次便自动把任意 PLY 转成完整交互场景的模型。尚未证明能把整个采集场重建到“人眼无法分辨”；工具通过测试与场景达到质量目标是两回事。

## 安装与使用

将 [skills/reconstruct-ply-scene](skills/reconstruct-ply-scene) 放入 `~/.codex/skills/reconstruct-ply-scene`，或设置了 `CODEX_HOME` 时放入其 `skills` 子目录。已有同名 skill 时先检查差异。

在新会话中调用：

```text
使用 $reconstruct-ply-scene，把这个 PLY 重建成 OmniGibson 场景。
先画对硬装修，再放大件家具，之后补小件，最后持续比较修补直到达标。
资产和材质优先复用 OmniGibson，找不到合适物体就用 Blender 独立建模。
每轮随机 10 个视角比较，柜门和抽屉需要真实关节；未达标继续修补。
```

入口：[SKILL.md](skills/reconstruct-ply-scene/SKILL.md)。详细用法：[资产索引](skills/reconstruct-ply-scene/references/assets.md)、[关节设计](skills/reconstruct-ply-scene/references/articulation.md)、[随机视角与评分](skills/reconstruct-ply-scene/references/evaluation.md)。

[采集场首轮失败记录](examples/collection-site-1/README.md)保留历史实验的测量、脚本和评分。该实验使用扫描背景与 PLY 颜色烘焙，**重建方式已被否决，不符合本 skill 要求**，不能沿用为新场景的重建流程；两个门的物理测试也不能使整场景合格。

## 工具与运行环境

| 工具 | 用途 | 环境 |
|---|---|---|
| `asset_index.py` | 建索引、查类别、尺寸匹配和设计参照 | Python 标准库 |
| `decode_asset.py` | 本地解码选中的 USD 和关节报告 | `uv run` / cryptography + usd-core |
| `inspect_articulation.py` | 检查已有或新建 USD 关节 | `uv run` / usd-core |
| `sample_views.py` | 按 free-space 地图随机采样相机 | `uv run` / NumPy + SciPy + Pillow |
| `render_ply_views.py` | 3DGS 配对参考图、alpha、深度 | 已配置 CUDA 的 torch + gsplat + plyfile |
| `render_blender_views.py` | Blender 建模预览 | Blender 的 Python |
| `render_og_views.py` | OmniGibson 最终配对渲染 | 当前项目 OmniGibson 环境 |
| `compare_views.py` | 逐张严格评分和对照图 | `uv run` / torch + torchvision + LPIPS + scikit-image |

渲染脚本不会替用户安装或重配 CUDA / OmniGibson。LPIPS 首次使用可能下载 torchvision 的 AlexNet 权重。没有 Blender skill 时可以直接使用本机 Blender CLI。

默认验收标准是每张 PSNR ≥ 35 dB、SSIM ≥ 0.98、LPIPS ≤ 0.03，外加局部误差和参考覆盖率门槛。它们是严格工程阈值，不是人眼不可分辨的数学保证；还需要人工逐图检查和冻结后的新视角复验。未通过不得自行降低门槛。

## 测试

在已有 NumPy、SciPy、Pillow、scikit-image、torch、torchvision、LPIPS 的环境中：

```bash
python -m unittest discover -s tests -v
```

测试使用合成夹具，检查尺寸与方向匹配、禁止强行缩放、设计参照分离、随机相机复现、相机坐标系、相同图像通过、单视角局部缺陷被拒绝，以及相机不一致被拒绝。不需要原始数据集或 key。

已在本地验证 8,635 个资产的索引、单个授权资产的解码与关节检查，以及 3DGS、Blender、OmniGibson 三个后端各 10 帧的渲染。OmniGibson 渲染验证使用简单物理场景及实际内参检查，不代表采集场已完成重建；5 项合成行为测试全部通过。

仓库只包含原创 skill、脚本和测试，不包含原始 PLY、BEHAVIOR 资产、解码文件、密钥或训练权重。使用资产时沿用相应项目的许可与既有授权。
