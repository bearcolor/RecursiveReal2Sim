# 按 OmniGibson 结构设计可交互物体

适用于复用资产的交互检查，以及资产缺失时在 Blender 自建柜子、抽屉、洗衣机门等。以本机 OmniGibson 加载器和相似资产为可执行参照；不同版本的 API 可能变化。

执行时机遵守四级优先级：先物体存在/姿态/尺寸，再颜色、形状，最后 SimReady 正确性。早期保留已有原生关节并记录交互缺口，不为调关节摩擦、驱动力或完整开合测试拖延物体放入。形状阶段拆分部件时查阅真实关节参照、保留内腔与枢轴布局；第四阶段集中补齐物理参数并执行下述动态验证。静态预览中的开门姿态不算交互实现。

## 先看参照，再设计

1. 按类别、部件数、开合方式筛选设计参照。尺寸不符的资产可以作为参照，但不因此成为可复用替代品。柜门优先参考柜门铰链，抽屉优先参考抽屉滑轨。
2. 用 `ply-scene decode-asset` 查看原模型和 `.inspection.json`，或对已有 USD 运行：

   ```bash
   python -m ply_scene_reconstructor inspect-articulation \
     --usd /work/reference/cabinet.usda --output /work/reference/cabinet_joints.json
   ```

3. 记录参考 category/model 和具体 joint 路径，读取：
   - `PhysicsRevoluteJoint` / `PhysicsPrismaticJoint`、body0/body1 及父子 link。
   - `physics:axis`、`localPos0/1`、`localRot0/1`、上下限、drive、阻尼、摩擦和关节碰撞设置（有 authored 属性时）。
   - 两侧 link 的变换和实际几何；轴是 **关节局部坐标系**的轴，不能只看 `axis=Z` 就判定它在世界中竖直。
   - USD 转动限位采用度，移动限位采用 stage 长度单位；OmniGibson 控制接口通常使用弧度/米。检查转换链，避免混用。

检查报告把 USD 中无界的 `inf` / `-inf` 等数值记录为字符串，避免输出不符合标准 JSON 的 `Infinity`。

## Blender 与 USD / URDF

- 物体拆成 base、各门、各抽屉等刚性 link；把手并入相应移动 link 或固定连接，不能留在柜体上。
- 闭合姿态、枢轴和部件局部原点明确。铰链放在门边，抽屉轴沿滑轨。根据新物体真实尺寸重新计算两侧局部 joint frames，不能照搬参照资产的位置数值。
- 旋转/平移限位应保证可达、无穿透，并符合实际开合。用正向和反向小位移验证轴符号。箱体壁厚、门缝和把手留出合理空间。
- 复用资产保留原视觉网格与材质；自建物体使用独立几何及最相似的 OmniGibson 原生材质，按原生材质需要建立 UV，禁止烘焙扫描贴图。材质选择见 [assets.md](assets.md)。为各 link 单独生成碰撞几何、质量与惯量。容器和柜体必须保留内部空腔，避免整体凸包封死入口或把抽屉焊到柜身。
- 使用当前 OmniGibson 的 URDF 转换流程或显式 USD Physics articulation。Blender 层级、普通 USD 导出、动画关键帧都不能自动代替运行时关节。检查 rigid body、碰撞、articulation root、固定基座与质量属性。
- 要支持 `Open`、`Inside`、开关等状态时，对照原资产的能力、类别和 metadata links，以及相应状态类要求。能转动不等于已兼容全部 BEHAVIOR 谓词。
- 导入前检查运行环境加载器接受的扩展名。OmniGibson 3.9.3 `add_asset_to_stage` 接受 `.usd` / `.usda`，不接受 `.usdc`；二进制 USD 可以使用 `.usd` 后缀。不能仅凭 usd-core 能打开文件就认定模拟器能导入。
- 普通 `USDObject` / 家具的关节在 OmniGibson 中通常是被动关节；即使 USD 含 DriveAPI，`joint.set_pos(..., drive=True)` 也可能因 `is_driven=False` 被拒绝。测试被动门可用有界力矩 `set_effort` 加物理推进，或真实机器人接触；不要修改内部标志来伪装成可控机器人，也不要改成瞬移来绕过动态验证。

## 动态验证

在 OmniGibson 中加载后，对每个可动关节记录闭合、中间、接近上限、返回闭合的状态和图像，并实际推进物理。验证：

- 关节驱动/施力能够移动，坐标变化与门或抽屉实际运动一致，固定柜体没有漂移或爆炸。
- 门与把手一起移动；各 link 不产生不应有的穿透；限位和碰撞阻挡有效。只调用 teleport 设置关节位置不能证明动态交互可用。
- 打开后内部空间可接近，碰撞体没有堵住放置/抓取路径；关闭后稳定。
- 如声明支持 OmniGibson `Open` / `Inside` 等状态，实际查询并验证相应状态；不支持的能力明确保留为未完成。

最终图片比较前将交互物体恢复到 PLY 采集时的姿态。图像指标和交互检查分别报告，两者不能互相替代。

参考官方实现：[DatasetObject](https://github.com/StanfordVL/BEHAVIOR-1K/blob/main/OmniGibson/omnigibson/objects/dataset_object.py)、[资产转换工具](https://github.com/StanfordVL/BEHAVIOR-1K/blob/main/OmniGibson/omnigibson/utils/asset_conversion_utils.py)、[物体状态](https://behavior.stanford.edu/omnigibson/object_states.html)。
