# 原生材质调色

`ply-scene tune-materials` 列出物体的实际材质槽、绑定部件与可调参数，按物体实例保存和应用数值调整。颜色迭代先在已有原生材质上调色；需要更换材质的纹理、光泽差异留给后续材质迭代。保留原生纹理、UV、几何、碰撞和关节；这里的颜色是材质参数，不生成扫描贴图，也不修改原生纹理文件。

使用时机遵守 [SKILL.md](../SKILL.md)：第一优先级是物体存在、姿态和尺寸，第二是颜色，第三是形状，第四是 SimReady 正确性。第一阶段保留现有材质，自建占位绑定已有同类原生材质；不能因为单个物体基本可用，就在其他物体尚缺失时提前调色。材质缺失、全黑或错误透明性妨碍观察时只修复正常显示。第二阶段先在已有材质上调整主要颜色；第三阶段的重要形状差异处理后，再精确匹配材质、纹理与光泽。

## 可调范围

| 原生材质 | 参数 | 含义 |
|---|---|---|
| `OmniGibsonVRayMtl`、`OmniPBR` | `diffuse_tint: [r, g, b]` | 非负、有限的**线性 RGB 乘数**；`[1,1,1]` 不染色，可大于 1。不是屏幕 sRGB 或保证得到的最终颜色 |
| 同上 | `albedo_add` | `[-1,1]` 的漫反射亮度偏移；可适度提亮深色原生材质，不使用发光冒充颜色 |
| `OmniPBR` | `roughness` | `[0,1]`，越大越粗糙；设置原生 `reflection_roughness_constant`，并显式将其粗糙度纹理影响设为 0，文件与其他参数保留 |

当前 VRay MDL 只公开反射光泽度贴图，没有独立粗糙度数值输入；对它传 `roughness` 会报错。其他 shader 不自动转换。发光、纹理替换、透明度等不在这个工具的可写参数中。

原生 VRay 漫反射关系是 `diffuse_tint × (原生纹理颜色 + albedo_add)`。最终画面还受灯光、曝光、反射与原纹理影响，参数不是像素颜色；整体染色不能去掉花纹或修正几何。不要为消除真实阴影而大幅调色。

## 先查看真实材质槽

按已有授权解码候选后，可离线检查（已安装程序的 Python + `usd-core`）：

```bash
python -m ply_scene_reconstructor tune-materials inspect \
  --usd /local/decoded/bed_smmmaf.usd --object bed_south_pink=/smmmaf \
  --output /local/work/material_catalog.json
```

`consumers` 是该材质实际绑定的网格/面集，`material` 是相对物体根的路径。`authored_parameters` 的 `null` 表示 USD 没有写入该参数，使用 MDL 默认值，不代表有效值为零。有独立材质槽时可逐部件调色；若床架、床垫、床品共用一个槽，会一起变化。工具不按 SAM mask 自动分配面，也不凭部件名猜槽；有必要时在后续阶段换更合适资产或建立独立几何/材质绑定，再调色。

配置只包含场景物体名、相对材质路径和参数，保存在本地场景工作区，例如：

```json
{
  "schema_version": 1,
  "overrides": [
    {
      "object": "bed_south_pink",
      "material": "Looks/OmniGibsonVRayMtl",
      "parameters": {"diffuse_tint": [1.1, 0.55, 1.2], "albedo_add": 0.16},
      "reason": "对照同相机 PLY 床的颜色；共用槽也会改变床架，需复查"
    }
  ]
}
```

调节单位是**指定实例的材质槽**；模型相同的另一张床不应变化。工具要求材质与 shader 位于物体内部，并检查整个场景的绑定使用者；遇到跨物体共用同一 shader、实例代理或连线控制的颜色输入时直接报错。先为目标物体建立独立的原生材质实例再重试，不能改全局共享槽。所有请求先检查，再写入当前场景层，不保存源资产层。

## 在 OmniGibson 场景中应用

先启动 `og.Environment`，再导入工具（Isaac Sim 启动前可能没有 `pxr`）。在对象初始化之后调用，保留配置供每次重载使用：

```python
import json
import sys
from pathlib import Path
import omnigibson as og

# env 已由当前项目的场景入口创建。
sys.path.insert(0, str(Path(skill_dir) / "scripts"))
from ply_scene_reconstructor.tune_materials import apply_omnigibson, inspect_materials

objects = {obj.name: obj.prim_path for obj in env.scene.objects}
catalog = inspect_materials(og.sim.stage, objects)
config = json.loads(Path("material_overrides.json").read_text())
report = apply_omnigibson(env, config)
Path("material_changes.json").write_text(json.dumps(report, indent=2) + "\n")
```

不重建或替换 OmniGibson 的材质包装器，也不安装比原生状态更强的 session 覆盖层。染色不会改变关节、碰撞或物体状态逻辑；烧焦、浸湿等原生状态仍可随后修改 tint/albedo，回到普通状态时也可能重置颜色。当前工具**不实现状态相关的自定义基色保持**，不要在每帧强行覆盖状态效果。若任务需要这类状态，单独验证状态转换后的外观并记录差异。

原生参数来自模型本身，配置只描述本次增量。恢复时重新加载源场景并取消配置，不能用“全部设成白色”替代恢复；原生材质可能本来就有 tint。

离线 `apply` 可输出一个引用原 USD 的新场景覆盖文件，用于检查或 `USDObject` 加载；不会改写输入，也不会打包/解码依赖：

```bash
python -m ply_scene_reconstructor tune-materials apply \
  --usd /local/decoded/bed_smmmaf.usd --object bed_south_pink=/smmmaf \
  --config /local/work/material_overrides.json --output /local/work/tuned_bed.usda
```

文件引用本地资产绝对路径；跨机器使用需重新解析依赖。`DatasetObject` 仍按 category/model 加载原生模型，使用上面的运行时配置，不把覆盖文件当成可随意替换其模型路径的参数。

## 调整与评估

在 `scene_manifest.json` 记录配置路径、原生材质来源、调整理由和未解决差异。第二阶段按区域调整主要颜色；第三阶段的重要形状问题处理后，再调整表面参数和寻找更相似的材质。颜色迭代期间保持几何与实际灯光/曝光稳定，用同批 10 相机重渲染，并增加本轮新随机 10 视角，提供左 PLY / 右重建的原图配对和 RGB、SAM 3 评估。颜色改变不能冒充布局或实例分割改善。

SAM mask 可帮助选择物体、诊断可见颜色；只允许据此确定少量材质参数，不能把 mask/颜色转为投影、贴图或逐顶点颜色。分割 IoU 不衡量颜色，应结合 RGB 评分与多视角原图观察高光、阴影、花纹和共用槽的副作用。工具实测通过不表示颜色或整场景验收通过。

已确认物体或部件的固定区域可交给 [compare_scene_versions.py](version_regression.md)，统计同相机修改前后的颜色及参考色偏。工具排除无效参考覆盖并保留样本数，输出只表示渲染外观差异；材质、阴影、灯光、纹理和几何都可能影响结果，不能直接把像素颜色当作 `diffuse_tint`。
