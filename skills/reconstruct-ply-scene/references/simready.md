# SimReady 正式入场与缺失资产

## 第四优先级：区分视觉原型与正式物理场景

按 [SKILL.md](../SKILL.md)，先迭代物体存在、姿态和尺寸，再颜色、形状，最后集中核验 SimReady 正确性。本页的完整入场要求用于第四阶段和最终物理交付，不阻止尚未验证物理的对应物体先进入早期视觉原型。

- 视觉原型入口只检查能否加载、正常显示、单位/姿态/尺寸是否正确，保留已有原生物理结构；不为改善外观而拆毁已正常工作的关节。物理问题阻碍观察时可使用明确标记的静态预览副本，保留原件、真实问题和待办，不宣称其可交互或可导航。
- 对未完成物理验证的对象记录 `simready_status: pending`，保留所需关节与物理要求，不能把 `required_movable_joints` 改为 0、伪造报告或把失败设为通过来放行。静态开合姿态只用于显示，不算关节验证。
- 项目入口显式区分视觉原型和正式物理加载路径。原型路径不借用 `admit_scene.preflight` 的通过声明；正式路径仍严格调用现有检查器。工具没有新增“跳过失败并通过”的选项。已经完成的结构或运行检查保留真实状态，不必因开发顺序变化重做。
- 第四阶段补齐每个实际对象的物理结构，所有资产通过下述门槛后才能进入正式物理场景；再实测动态行为和导航。最终不能交付未验证的视觉替身。

## 入场含义

本工具的 `reconstruction-rigid-v1` 是本项目的刚体/关节资产入场要求，依据 [NVIDIA SimReady 物理建议](https://docs.omniverse.nvidia.com/simready/latest/simready-asset-creation/physics-best-practices.html) 和 USDPhysics 实现；不是 NVIDIA 认证器，也不覆盖布料、流体或传感器仿真。软物可以按本次重建所需的刚体近似建模并明确记录，不能声称实现了形变。

`simready_pass` 只表示当前 USD 通过结构检查，可以进入场景做运行验证。之后仍须检查落地/接触、碰撞空间与可通行性、穿透、稳定性及所有需要开合的关节。固定柜体必须锚定基座，不能把门/抽屉设为运动学刚体来冒充可动机构；加载器负责固定基座，独立 Isaac Sim 导出必须保留该固定关节。运行证据与图像验收另存，不能从结构检查推断通过。

场景摆放使用 [穿透检查与重力落稳工具](placement_physics.md)：逐碰撞部件检查重叠；小件可在有界动态预览中落到指定支撑面，再保存并核对候选位姿。检测碰撞代理与落稳通过都不替代本页逐资产入场、真实关节及导航验证。

检查内容：默认根、Z-up 米制和显式千克单位；有限几何及网格拓扑；可见表面材质与 USD 外部文件依赖；碰撞、动态网格碰撞近似；逐 link 质量、质心、惯量与主轴；物理材质的摩擦与恢复系数；关节目标、有限行程和局部坐标系；关节根及刚体层级。检查器无法证明碰撞代理贴合每个细节，也不能证明原生材质来源或可见对象无遗漏，这些必须通过来源记录、碰撞查看和运行测试核对。

## 检查 → 转换 → 复查

每个对象保存物理合同 `spec.json`，数值是本对象的估计而非通用默认：

```json
{
  "id": "bed_north_bunk",
  "category": "bunk_bed",
  "role": "fixed",
  "required_movable_joints": 0,
  "mass_kg": 65,
  "static_friction": 0.6,
  "dynamic_friction": 0.5,
  "restitution": 0.05,
  "collision_strategy": "existing",
  "preserve_cavities": true,
  "estimates": {
    "mass": "木质上下铺与两张床垫合计约 65 kg",
    "inertia": "缺失时按各 link 包围盒估计",
    "friction": "室内干燥家具接触面的近似"
  }
}
```

`role`：`static` 是无刚体的固定建筑碰撞；`fixed` 是固定家具基座（关节部件仍可动）；`dynamic` 是能被物理推动的物体。OG 加载器会建立刚体的建筑可使用 `fixed`，并填写合理的质量估计。

`required_movable_joints` 根据目标物体应有的交互填写，不能为了放行无关节的候选而改成 0。`expected_size_xyz_m` 可指定物体局部 XYZ 尺寸，默认相对容差 0.15；不自动缩放几何。单位和朝向不符要真实变换几何，不能只改 metadata。

```bash
python -m ply_scene_reconstructor simready check --usd source.usd --spec spec.json --report before.json
python -m ply_scene_reconstructor simready convert --usd source.usd --spec spec.json --output ready.usd --report report.json
```

失败返回非零，报告列出原因。转换输出必须是新路径，保留原件。转换器补千克单位、物理材质、缺失质量/质心/惯量及所选碰撞近似；已有有效质量和惯量默认保留，确需重估可显式设 `reestimate_mass: true`。`link_mass_kg` 可按 link 的完整 prim 路径指定质量。所有估计写入报告。

有内腔的柜子、架子、桌子使用逐部件碰撞代理或经检查的凸分解，不能用一个整物体凸包封住内腔。默认 `collision_strategy: existing`，已有碰撞保留。无碰撞的简单实心物体才显式选 `convexHull`；复杂形状可选 `convexDecomposition`，必须在 Isaac Sim 检查烘焙结果。转换器不会自动分拆 OBJ 的门、设计铰链、修复错误关节轴或补建缺失内腔；失败后回 Blender 编辑并重新转换。

无需 BEHAVIOR 状态的独立 Isaac 场景可显式使用 `strip_og_metadata: true`，去掉 `meta__` 状态标记 link 及关联固定关节；其余可见几何和真实关节保留。需要 OG 状态机的任务不能使用此选项。原生材质 MDL 的宿主搜索目录可记录在 `mdl_search_paths`，或通过 `MDL_USER_PATH` 配置；纹理和自定义 MDL 文件必须存在。

Blender 导入导出可能丢失原生 MDL 与关节。必须用源 USD/原生关节参考重新绑定和检查。整体只需一种材质的简单模型，可在 spec 里指定 `native_material: {"usd": "/path/to/donor.usd", "prim": "/model/Looks/Material"}`，转换时绑定该原生材质；多材质/局部 UV 对象先按部件在 USD 中绑定，不能用这个整体选项覆盖掉细分材质。

## 正式物理入口必须执行检查

`scene_manifest.json` 添加逐资产映射，包括建筑和所有占位对象。路径相对于清单：

```json
"simready": {
  "architecture": {"usd": "assets/architecture/ready.usd", "spec": "assets/architecture/spec.json", "report": "assets/architecture/report.json"},
  "bed_north_bunk": {"usd": "assets/bed_north_bunk/ready.usd", "spec": "assets/bed_north_bunk/spec.json", "report": "assets/bed_north_bunk/report.json"}
}
```

运行 `python -m ply_scene_reconstructor admit-scene --manifest scene_manifest.json`，或正式物理加载器在创建物体前调用 `preflight(manifest_path)`，**只加载返回的已检查 USD**，不能检查转换副本却再加载原始 `DatasetObject`。它复查 USD 与合同、核对报告指纹及完整对象覆盖；编辑几何、关节、外部纹理或合同后旧报告失效。正式入口必须接入此门槛；旧视觉原型没有报告时必须先完成转换和检查，不能直接把原型标签改成物理就绪。

预飞检查不包括运行时创建的不可见诊断球/相机，它们不是待重建物体。材质调色与场景摆放在已检查资产实例上进行；改变几何、碰撞、质量或关节须重新检查，场景实例的运行物理仍需测试。指纹使用原始 USD 层及实际资产依赖的内容，避免不同 USD 版本重新序列化造成误报；内置 OmniGlass/OmniPBR 等模块由渲染器安装提供，版本兼容性通过真实运行验证。

## 采购清单与用户映射

简单几何先 Blender 独立建模；不适合从零建模时编辑最相似原生模型。只有仍无法解决的对象才标记 `sourcing_status: needs_user_asset`。记录以下字段：

- `id`、`category`、`measured_target_xyz_m`、`required_movable_joints`。
- `sourcing_description`、`sourcing_reason`、`paired_references`（同相机 PLY/重建对比图路径）。
- `sourcing_attempts`：逐项 `{method, result, reason}`。method 包含 `native_search`、`blender_scratch`、`edit_native`、`simready_conversion`；result 为 `failed`、`no_match`、`impractical` 或有具体原因的 `not_applicable`。不能假造已尝试记录；无资产可转换时明确写“不适用：尚无几何”。

```bash
python -m ply_scene_reconstructor procurement build --manifest scene_manifest.json --output sourcing_round_1
python -m ply_scene_reconstructor procurement bind --mapping sourcing_round_1/procurement.json \
  --id lamp_desk_north --source /path/to/lamp.obj --units-m 0.01 --up-axis Z
```

产出给用户阅读的 `procurement.md` 和可填写的 `procurement.json`。`source_uri` 可填写本地资产或 Sketchfab/下载链接；链接只记录映射，尚不代表已取得文件或加载完成。新轮清单使用新目录，保留用户已有映射；重新提供来源会将状态重置为待导入检查，不沿用旧通过标记。不能仅因原生模型不匹配就提前索要 OBJ。

接收 OBJ 后，以明确的源单位和朝向导入：

```bash
blender --background --python-exit-code 1 --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- import-obj-blender \
  --obj /path/to/lamp.obj --units-m 0.01 --up-axis Z --output imported_lamp
```

保存可编辑 `.blend` 与米制/Z-up 几何 USD，移除第三方表面材质，先绑定已有原生材质。可按上述规则进入标记清楚的视觉原型并校核姿态、尺寸；按后续优先级调色、修形，并最终拆 link/建关节、配置物理合同、运行转换与复查。OBJ 不携带可靠物理关节信息；几块柜子网格不代表关节已实现。检查通过才更新正式入场映射。仍失败就保留待办，不能把视觉原型或整个场景标为物理达标。
