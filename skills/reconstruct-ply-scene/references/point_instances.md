# 可编辑的原始 PLY 点实例

需要跨视角、跨轮保留物体身份，修正 SAM 漏检/误选，或把测量关联到重建清单时，运行 `ply-scene segment-point-instances`。它补充现有 `ply-scene segment-ply-views`，不替代 SAM 双侧评估、完整尺寸核验或场景验收。

工具在 CPU 使用 NumPy、SciPy、Pillow、plyfile；可使用已有渲染环境，或安装程序的 `geometry` extra。不启动模拟器、不重新推理 SAM、不下载模型。已有的配对图、参考深度和 alpha 即可使用；SAM 结果可选。

初次建场、尚无图像 mask 时，可以先用 [无模型三维粗分割](coarse_segmentation.md) 直接处理 PLY。获得配对捕获后，在本工具查询中加入 `"proposals": "coarse/v001/proposals.json"` 导入候选；省略 `segmentation` 即可不依赖 SAM。导入核对输入哈希、相同 `frame` 和原始点索引，类别保持未知；重复导入同一报告不重复创建。粗分割输出本身不需要配对捕获，浏览器审查仍需要两侧同相机图像。

## 建立第一版

在场景工作区保存查询 JSON，路径相对查询文件解析。PLY 顶点和相机世界坐标必须已经是同一米制 Z-up 坐标系。`world_to_scene` 是从该世界到重建场景的刚体变换，必须保持 Z-up；不靠它猜测或改变尺度。`scale_evidence` 记录已有尺度核验依据。

```json
{
  "ply": "../source/scene.ply",
  "frame": {
    "units": "meters",
    "up_axis": "Z",
    "scale_evidence": "measurements/scale_verification.json 已核验",
    "world_to_scene": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
  },
  "scene_manifest": "../versions/v001/scene_manifest.json",
  "sources": [{
    "id": "batch_101",
    "cameras": "../evaluation/batch_101/cameras.json",
    "reference": "../evaluation/batch_101/reference",
    "candidate": "../evaluation/batch_101/omnigibson",
    "segmentation": "../evaluation/batch_101/segmentation/objects.json"
  }]
}
```

```bash
python -m ply_scene_reconstructor segment-point-instances --query scene/instances.query.json --output scene/instances/v001
```

`sources` 可以包含多批视角，每个 ID 不重复；`segmentation` 可省略以便从人工选择开始。参考目录须有 `ply-scene render-ply-views` 的相机 Z 深度、alpha、来源信息及 RGB；候选须是真实 OmniGibson / Isaac Sim 渲染，并使用逐字节相同的相机文件。普通点云也可输入，但仍需要上述深度/相机契约的配对捕获，本工具不额外提供普通点云渲染器。

`scene_manifest` 可选，读取 `objects` 和 `visual_prototypes`，不会修改清单或场景。绑定后可查看对应资产条目；条目提供 `bbox_center`、局部 `size_xyz_m` 和 `yaw_deg` 或 `orientation_xyzw` 时，报告可见点落在候选包围盒外的比例、局部范围差及可见点中位数偏移。它们不等于完整尺寸误差或自动位姿修正。

跨轮可指定新的 `scene_manifest`，已有绑定按稳定清单 ID 保留。页面逐视角显示捕获时的清单哈希是否与当前关联清单一致；旧候选图不能冒充新版本画面，没有记录哈希的捕获标为版本未核验。

## 浏览器修正与应用

直接打开输出的 `review/index.html`，无需服务器或网络。页面嵌入同相机配对图和可见点归属；左 PLY、右真实重建后端，保留原始画面及 seed/diagnostic 标签。标注只覆盖左栏，可以关闭；鼠标位置会换算回原图像素，不将右图或标题当成选择区域。

- **点选已有物体**：点击已有标签，查看稳定 ID、可见范围、身份状态与清单关联。
- **点选局部点 / 框选可见点**：选择区域后加入、排除或拆成新物体；点选使用可调半径，不声称一次点击完成语义物体分割。
- **创建 / 合并 / 修正类别**：为漏检物体创建 ID，或把多视角重复实例合并到保留的 ID。合并保留旧 ID 的去向和拆分来源。
- **关联清单 / 确认身份**：指定清单内物体 ID，填写核对依据后确认身份；确认身份不确认完整尺寸或 SimReady。

页面明确显示待应用队列，支持撤销。**点选择、测量和归属图始终对应当前保存版本**，不会伪装成已应用排队操作。导出 `instance_edits.json` 后，在新查询中指定旧状态，再应用到新目录：

```json
{"previous": "v001/instances.json"}
```

```bash
python -m ply_scene_reconstructor segment-point-instances --query scene/revision.query.json \
  --edits scene/instance_edits.json --output scene/instances/v002
```

然后打开新版本的 `review/index.html` 检查效果。导出文件绑定旧状态 SHA-256；拿错版本会立即报错。不要直接修改已保存的点索引、mask、相机或渲染文件；需要新证据时另建源 ID/输出目录。修改可通过前一版状态撤回。

## 稳定 ID 与跨轮关联

新查询的 `previous` 保留原始点索引、ID、已排除的点、清单绑定和修改历史；`sources` 只列新增批次，旧来源自动继承。重复导入同一 SAM 报告不重复创建物体。同类别观测共享足够的原始顶点，且没有接近的竞争候选时，沿用已有 ID；同一报告同一视角中的两个实例不会自动合并。关联仍标为待核对，新增观测也会重新打开已确认身份的核对状态。

默认要求至少 32 个共享点，交集占较小点集至少 0.5，第一候选比第二候选至少高 0.15。遮挡造成不同视角完全没有公共点时，不猜测它们是同一物体；通过配对图确认后显式合并。同名类别不代表同一物体。原始 PLY 哈希、坐标变换和筛选参数在同一版本链内固定，换输入或阈值要建立新状态。

## 输出与可信范围

- `instances.json`：逐物体稳定 ID、数值标签、来源视角/mask/哈希、关联候选、编辑历史、清单绑定、可见几何和测量支持信息。
- `labels.npy`：长度等于原 PLY 顶点数，**索引严格对应原始 vertex 行号**。`0` 未分配、`-1` 多物体争用，正整数对应物体 `label`。不强迫所有点归类。
- `points/<id>/points.npy` 和 `excluded_points.npy`：已选原始点索引及持久排除索引；同一点可属于多个候选集，此时总标签为冲突。几何测量只用当前无争用的点。
- `review/index.html` 及各批次未标注配对图：人工修正和审查入口，不能作为评分输入。

3DGS 使用标准未压缩属性：opacity 的 sigmoid 值默认至少 0.5，最大的 Gaussian 标准差默认至多 0.1 米。将 **Gaussian 中心** 投影到原图，要求 alpha ≥ 0.95、中心相机 Z 与参考深度相差至多 0.03 米；SAM mask 默认内缩 2 像素。这是保守的近似归属，**不是从 rasterizer 提取每像素的 Gaussian 贡献权重**，仍可能误选、漏选。大 splat、混合深度、透明面和反射尤其需要人工核实。

`parameters` 可在第一版显式覆盖上述默认参数；数值和来源一同保存，不改变重建验收阈值。普通点云跳过 Gaussian 属性筛选；图像选择仍执行深度/alpha 检查。

包围盒来自选中点的 2%–98% 分位范围，OBB 限于 Z-up 平面内 PCA；180° 朝向歧义始终保留，近方形/样本少时 `yaw_stable: false`。点的可见范围不是完整物体尺寸。`measurement_support` 给出当前至少支持 3 个无争用点的独立相机数量、历史观测数、冲突点数量、身份核对状态；置信度不是校准后的概率，遮挡表面明确未知。所有扫描点只作测量依据，不能用于重建几何、贴图或背景。

## 可重放的程序化修改

可直接在查询中写 `operations`，方便 Codex 使用已有 ROI 或 mask。操作顺序执行，失败时不会输出成功版本。点/框是左侧参考原图像素，不含 28 像素标题偏移；框右下界不包含在选择内。`mask` 相对查询文件解析，`erode_px` 默认 0。

```json
{
  "previous": "v001/instances.json",
  "operations": [
    {"op":"create", "object_id":"bucket_red", "category":"bucket"},
    {"op":"add", "object_id":"bucket_red", "selection":{"source":"batch_101", "view":"view_000", "box_xyxy":[100,150,220,300]}},
    {"op":"remove", "object_id":"bucket_red", "selection":{"source":"batch_101", "view":"view_000", "point_xy":[110,160], "radius_px":6}},
    {"op":"bind", "object_id":"bucket_red", "scene_object_id":"cleaning_bucket_red"},
    {"op":"confirm", "object_id":"bucket_red", "review_note":"已核对正面及侧面配对图，桶与小车分开"}
  ]
}
```

另有 `split`（`object_id`、`new_object_id`、`selection`，可选 `category`）、`merge`（保留的 `object_id`、`sources` ID 列表）、`category`（修正 `category`）和 `bind` 的 `scene_object_id: null` 解绑。不同清单绑定的物体先显式解绑/修正再合并。选点也可提供 `{"point_indices":[12,45]}`，这是人工指定原始索引，不经过可见性过滤，不能据此声称这些点已被相机支持。
