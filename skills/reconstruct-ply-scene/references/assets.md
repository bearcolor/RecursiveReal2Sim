# 本地资产索引

资产选择先解决物体存在、姿态与尺寸。已有模型的颜色不符时先保留并记录，待全场物体与布局基本正确后使用 [材质调色工具](materials.md)；颜色之后再迭代形状，重要形状问题处理后才做精确材质匹配。不要因颜色或装饰差异立即换模型、重建几何或展开材质搜索。

设 `SKILL_DIR` 为当前 skill 的目录。`ply-scene asset-index` 只依赖 Python 标准库，默认数据库位于 `~/.cache/reconstruct-ply-scene/assets.sqlite`（遵守 `XDG_CACHE_HOME`）。多个数据集可用 `--index` 分别管理，参数放在子命令之前。

```bash
python -m ply_scene_reconstructor asset-index build --dataset /data/behavior-1k-assets
python -m ply_scene_reconstructor asset-index categories --contains cabinet
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --category metal_bottom_cabinet --size 0.6 1.2 0.9
python -m ply_scene_reconstructor asset-index show --category washer --model ziomqg
```

`--size` 是目标物体自身坐标系的 XYZ 尺寸（米），不是随意视角下的世界 AABB。返回的 `yaw_offset_deg` 需与物体在场景中的 yaw 相加。默认只评估原尺寸；有明确依据时才用 `--max-scale-change 0.1` 允许 ±10% **均匀**缩放。默认 `--purpose reuse` 要求每轴误差 `abs(candidate-target)/target` 全部 ≤ `--tolerance`。

返回 `no_match` 是正常结果，不能自动调大容差。零厚度的平面资产仍被索引，但不参与三维尺寸筛选。`needs_visual_review` 要继续核对外观与交互，不能直接视作最终复用决定。

## 初版临时占位与后续建模参照

初版没有精确匹配时，先检索可放入场景的近似模型：

```bash
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --size 0.8 1.8 1.0 --purpose prototype
```

`prototype_only` 按尺寸误差排序返回候选及 `dataset_object` 加载配置，允许尺寸超差。它保留原容差、`size_compatible` 和每轴误差，默认不缩放；不会判断外观、实际通道或碰撞是否合适。结合预览挑选最相似且能放入空间的资产，不直接选排序第一项。即使尺寸通过，此模式的结果仍是初版候选，不能自动升级为最终复用。

在 `scene_manifest.json` 为临时对象记录 `decision: prototype_placeholder`、category/model、目标与实际尺寸、位姿、尺寸误差、外观/交互差异及 `next_action`。缺少近似资产时使用基础几何占位并记录几何来源；不为了填补初版缺口立即精细建模。保存可打开的初版后，按姿态/尺寸、颜色、形状、物理的优先级继续迭代，形状阶段再根据配对图决定是否重建。转为正式复用必须满足严格尺寸、外观和交互检查，不能只删除占位标记。

对应物体已放入，主要姿态与尺寸基本正确且能正常显示时，记录 `good_enough_for_stage: true` 并先处理其他缺项。保留原有占位与差异记录；不要为了换一种颜色、修饰轮廓或小幅提高图像分数，反复搜索已经基本可用的物体。该阶段标记不等于最终复用通过。

只有后续对照确认需要自建时，再检索关节和部件设计参照：

```bash
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --size 0.8 1.8 1.0 --min-links 2 --purpose design-reference
```

`design_reference_only` 中的模型可以尺寸不符，只借鉴部件和关节结构，不返回 `dataset_object` 加载配置。它与允许临时摆放的 `prototype` 用途不同；两者都不是最终验收。多 link 也可能只有固定关节，需要检查 USD 才能确认。

## 按需解码

`DatasetObject(category=..., model=...)` 适合检索候选的隔离预览。第一阶段按需解码即可用于标记清楚的视觉原型，不要求批量导出整个库；第四阶段正式物理入场前须通过 [SimReady 协议](simready.md)：

```bash
python -m ply_scene_reconstructor decode-asset \
  --category washer --model ziomqg --key /data/omnigibson.key --output /work/reference/washer.usda
```

脚本使用与 OmniGibson 相同的 Fernet 读取流程，生成 USD 和同名 `.inspection.json`，记录关节和模型尺寸。`--key` 接收文件路径，不接收 key 内容。新输出不得覆盖已有文件。模型材质仍引用本机数据集文件；这不是可移植的独立资产包。不要将这些解码文件、素材或 key 随 skill 发布。

`ply-scene decode-asset` / `ply-scene inspect-articulation` 使用程序的 `usd` extra；已有 USD 环境只安装基础包。程序不安装 OmniGibson，详见 [运行环境](program.md)。

## 选择和复用原生材质

物体几何与材质分别选取。尺寸或形状不合格的候选仍可提供相似材质，但不能因此把它当成最终合格的复用物体。第一阶段保留候选原生材质，自建占位绑定已有同类材质以正常显示；第二阶段调整颜色。下面的精确选择流程在第三阶段的重要形状问题处理后使用，不因初版已经打开就提前开展。

1. 从同类或相似表面资产中寻找候选，如柜子的木板、设备的烤漆金属、把手的金属、玻璃和塑料。比较颜色、表面纹理尺度、光泽、粗糙度、金属感与透明性，选择最接近参考的原生材质。
2. 现有 `ply-scene asset-index` 索引的是物体元数据，不是独立材质库。先检索物体，再按需解码或加载候选，检查实际材质绑定和 shader；不要宣称尺寸搜索已经完成材质匹配。
3. 复用完整的材质网络及依赖，按部件绑定到新几何；原生材质需要 UV 时为新模型建立 UV 并核对尺度。允许使用资产原有贴图，禁止用 PLY 颜色、照片或参考渲染替换、生成或烘焙贴图。
4. 在当前 OmniGibson 渲染器内比较候选，不仅看 Blender 预览；必要时从相近原生材质调整颜色、粗糙度等参数。实际灯光负责照明，不能用发光材质编码扫描时的亮暗。
5. 逐部件记录来源 category/model、具体 material prim 路径、依赖、绑定对象、参数调整及选择依据。没有合适候选时标记未解决，不能用扫描贴图补齐。材质素材同样遵守数据集权限，不随 skill 发布。

## 放置资产

优先保留原资产类别与材质，将选择记录为 category/model/scale。正式物理入口加载 `admit_scene.preflight` 返回的已检查 USD，不能检查转换副本后再用 `DatasetObject` 偷换回原件。物体原点常不在包围盒中心；使用检查报告的 `bbox_center_local` 按目标旋转计算原点偏移，或在确实支持的资产 API 中调用包围盒中心定位接口，不能把测得的包围盒中心直接传给基座位姿接口。

OmniGibson 的配置和旋转四元数通常是 xyzw，USD 的关节局部旋转通常是 wxyz。以当前安装源码为准。第一阶段加载后重新测量世界包围盒，确认目标高度、朝向与摆放；第四阶段再完整验证落地接触、碰撞和通道。视觉尺寸检索不能替代最终物理检查。

本机索引重建测试使用过 8,635 个模型；这只是被验证过的数据集快照，不把数量写入逻辑或要求未来数据集相同。
