# 采集场复用初版

这是当前逐物体重建的原型脚本：独立建筑几何、OmniGibson 原生材质和已有家具资产。PLY 只用于测量和配对参考，没有导入扫描背景或烘焙扫描贴图。尺寸、种子区域和家具布局针对 CollectionSite_1，不能直接用于其他场景。

| 脚本 | 用途 |
|---|---|
| `measure_architecture.py` | 从 PLY 的指定区域拟合建筑边界、地面和天花板，估计灯具位置 |
| `model_architecture.py` | 在 Blender 中建立独立建筑构件，输出 `.blend` 和几何 JSON |
| `author_scene.py` | 引用原生材质，建立建筑 USD、碰撞及初始清单 |
| `prepare_prototype.py` | 加入 62 个原生家具占位，加上玻璃门共 63 个资产 |
| `prepare_simready.py` | 按逐对象物理合同转换所选资产，生成入场报告和新检查点 |
| `model_furniture.py` / `author_furniture.py` | Blender 独立家具几何、原生材质及真实门/抽屉关节 |
| `prepare_revision_four.py` | 根据操作侧证据修正两组台面柜、两张误识别的办公桌，补五个衣架并重新入场检查 |
| `build_scene.py` | 在 OmniGibson 加载原型，检查地面接触，可选力矩开门测试 |
| `run_scene.sh` | 使用本地 OmniGibson 容器打开场景或生成配对所需的候选渲染 |
| `preview_assets.py` | 按需解码候选并准备 Blender 用的原生漫反射材质预览 |

生成顺序是测量 → Blender 建筑几何 → 原生材质绑定 → 家具候选 → SimReady 转换/检查 → 实际打开 → 同相机配对审查。Python 命令的输入见各脚本 `--help`；Blender 使用 `blender --background --python model_architecture.py -- --measurements ... --output ...`。本地使用 Blender 5.2.1、Isaac Sim 5.1 / OmniGibson 3.9.3；建筑脚本使用 Blender 5.2 返回顶点索引的三角化接口。

测量和 USD 处理环境需要 NumPy、SciPy、Pillow、matplotlib、plyfile、usd-core；解码需要 cryptography。先用 skill 的 `asset_index.py build --dataset "$DATASET_ROOT/behavior-1k-assets"` 建立默认索引。`author_scene.py --donors` 要求该目录包含以下解码后的材质来源：

| 本地文件 | 原生资产 |
|---|---|
| `floor.usd` | `floors/rfqizg` |
| `wall.usd` | `walls/xnwlii` |
| `ceiling.usd` | `ceilings/flxdap` |
| `metal.usd` | `commercial_kitchen_shelf/dvnwfa` |
| `window.usd` | `fixed_window/bvqijp` |

使用 skill 的 `decode_asset.py` 按本地授权解码，保留原生纹理依赖。建筑目录、原型目录须为同级目录，以保留复制 USD 后的相对材质引用；donors 目录也必须保留。数据集、密钥、解码文件和生成资产不入库。

从仓库根目录运行，模型、相机和输出路径须在仓库内；输出渲染目录必须是新目录。`DATASET_ROOT` 指向同时包含 `behavior-1k-assets` 和 `omnigibson.key` 的目录；需要已有兼容的本地容器镜像，可用 `OG_DOCKER_IMAGE` 指定。

新增入场门槛后，历史 `prototype_v1` 等清单不会自动视为合格。先准备 `contracts.json`，以 `defaults` 保存摩擦、恢复系数、碰撞策略、MDL 搜索目录等共同配置，以 `objects` 按所有 ID（包括 `architecture`）填写质量、用途和所需关节数。字段见 [SimReady 协议](../../../skills/reconstruct-ply-scene/references/simready.md)。只需 Isaac 物理交互时，可显式去掉 OG 状态标记 link。然后运行：

```bash
python examples/collection-site-1/rebuild/prepare_simready.py \
  --manifest outputs/collection-site-1/rebuild/prototype_v1/scene_manifest.json \
  --contracts /path/to/contracts.json --key "$DATASET_ROOT/omnigibson.key" \
  --output outputs/collection-site-1/rebuild/prototype_simready
```

失败报告保存在新目录，原件不变；任何对象失败都不能加载这份清单。补参数不能补出缺失的柜门关节，需修复对应模型后重新转换。下面的 `prototype_simready` 指所有资产检查均通过的版本。加载器只加载检查过的 USD，并复核报告；材质 MDL 目录按合同只读挂载。资产修改后旧报告失效。

```bash
export DATASET_ROOT=/path/to/datasets
# 桌面查看还需有效的 DISPLAY 和 XAUTHORITY。
bash examples/collection-site-1/rebuild/run_scene.sh outputs/collection-site-1/rebuild/prototype_simready
# 无界面渲染使用现有参考批次的同一份 cameras.json。
bash examples/collection-site-1/rebuild/run_scene.sh outputs/collection-site-1/rebuild/prototype_simready \
  outputs/collection-site-1/batch_6101/cameras.json outputs/collection-site-1/rebuild/prototype_v1/new_batch
```

候选渲染完成后，使用 skill 的 `make_review_pairs.py` 和 `compare_views.py` 与同批 PLY 参考图一起审查。所有场景审查都提供左 PLY / 右 OmniGibson 的同相机配对图；单侧底层渲染和测量图不能替代配对审查。SAM 3 的独立实测记录见 [sam3_trial.json](../sam3_trial.json)。

每轮重新随机 10 视角；已有 `batch_6101` 只能用于回归检查。独立 Isaac Sim 导出/验证方法见 [运行时交付](../../../skills/reconstruct-ply-scene/references/isaac_runtime.md)。新增的 `model_furniture.py` 和 `author_furniture.py` 提供独立上下铺/衣架建模示例，输出仍须经过同一入场门槛。

本地历史原型已打开并完成 10 视角渲染，地面接触检查通过；视觉、完整导航和交互均未验收。家具仍为近似占位，部分布局穿透、缺失小件及材质差异待修补。玻璃门先前的力矩测试失败。当前 `COLLECTION_SITE_TEST_JOINTS=1` 会逐个测试已加载物体的全部可动关节，以限幅力矩/力驱动到行程的 25%、70%、5% 并返回初始位置，保存 `joint_physics_check.json`；检查位置误差和基座漂移，失败会抛出错误。默认不执行不代表通过，诊断控制器无法驱动时需排查质量、阻尼、碰撞及机构。提交脚本仅保存可继续迭代的检查点。

也可传入逗号分隔的物体 ID，只验证本轮改动，如 `COLLECTION_SITE_TEST_JOINTS=cabinet_southeast_1,cabinet_southeast_2`。这不代表其他物体关节通过；未知 ID 会报错。

加载器在环境初始化前就提供目标位姿；声明 `joint_positions` 时同时清零初始关节速度，避免默认朝向初始化产生的碰撞速度污染最终布局。开合诊断按 PhysX 的关节有效惯量设置阻尼，并补偿重力/科氏力；输出实际控制参数，施力仍限幅至 5 N 或 N·m。它通过推进物理施力验证，不通过逐帧设角度绕过接触和限位。控制器失败与模型碰撞失败需分别定位。

## 第四版柜体和桌子修正

操作侧 PLY 近景确认：靠床侧的横缝是固定背板，柜门在另一侧；原先标为 `cabinet_kitchen_1/2` 的区域实际为办公桌，`sink_kitchen` 是误放的占位。新的台面柜按四扇门建模，使用 `metal_bottom_cabinet/bbjuqu` 的竖直铰链结构为参照，重新计算局部枢轴和限位；嵌入式水槽保留真实开口和碰撞内腔。几何 JSON 的顶点使用资产坐标，每个部件记录 `link` 和 `link_origin`，USD 作者脚本把顶点变为 link 局部坐标，同时写入真实刚体及关节。

用 `model_furniture.py --kind metal_counter|sink_counter|reception_desk|return_desk` 分别生成 `custom_assets/metal_counter_v4`、`sink_counter_v4`、`reception_desk_v4`、`return_desk_v4`。将 [revision_four_materials.json](revision_four_materials.json) 复制到每个目录的 `materials.json` 后运行 `author_furniture.py --model ... --materials .../materials.json`。模板相对路径对应本地 `rebuild` 目录，要求已解码 `metal_candidates_v4/metal_bottom_cabinet_bbjuqu.usd`、`bed_candidates_v2/bed_jpuihb.usd` 及已有建筑材质；全部来自原生资产，无扫描贴图。

再运行 `prepare_revision_four.py --previous .../reconstruction_v3_simready --assets .../custom_assets --output .../reconstruction_v4`。脚本保留旧版，记录被撤销的错误占位，逐一转换新资产并检查全场入场报告。五个衣架复用前一轮独立建模的 `clothes_rail_v1`。该脚本包含采集场的实测布局，不能泛用于其他场景；执行成功只代表结构检查通过，后续仍须进行关节物理测试、新随机视角配对渲染和 RGB/SAM 3 评分。

第四版 seed 6103 已完成 10 张配对审查，RGB 和阶段 2 SAM 3 均为 0/10；八个柜门力矩测试通过，但一个门的初始状态半开，桌子还错误采样了木材图集的空白部分。第五版使用 [revision_five_materials.json](revision_five_materials.json) 中有效的原生木材区域，并用清单的 `joint_positions` 显式指定初始角度/位移；加载器推进物理后检查这些状态，异常时拒绝继续渲染。材质模板已同步修正，不应重用早期失效的 UV 配置。

第五版将同样的四份家具几何写到 `custom_assets/*_v5`，增加 `model_furniture.py --kind shower_cabin` 生成的 `shower_cabin_v5`。候选核查排除了库中十个矩形淋浴房；圆弧玻璃门以绕轨道圆心的旋转表示曲线滑动，内外轨道留有间隙，玻璃碰撞按弧段拆分，基座没有整体凸包封闭内部。此等效机构仍须验证，不能凭结构检查宣称现实机械细节全部一致。运行 `prepare_revision_five.py --previous .../reconstruction_v4 --rebuild .../rebuild --output .../reconstruction_v5`，还会复用 `washer_candidates_v5` 中重新筛选的白色前开门洗衣机 `ynwamu` 和顶开门洗衣机 `zgzvcv`，并修正摆放。所有新资产重新入场检查；随机批次使用新 seed 6104。

后续浴室局部测量还确认了原生水槽柜过宽、偏北而侵入淋浴门运动范围。`floating_vanity` 配方提供双门悬空浴室柜；宽度、深度和柜底高度来自同相机参考深度，门沿用经过检查的柜门关节结构。运行时失败的旧检查点保留，不能通过禁用碰撞解决。

第五版再次量取东侧底盘边界后，把圆弧淋浴房从 `[7.63, 4.99]` 调整为 `[7.48, 5.40]`；两扇门重新通过物理测试，19 项声明的初始关节状态全部通过。新 seed 6104 的 RGB / SAM 3 仍均为 0/10，十张配对图逐张检查后发现北侧淋浴房实际是方形，不能复用东侧的圆弧配方。独立 Isaac Sim 已在不挂载数据集/key、不导入 OmniGibson 的容器中完成三张同机位浴室诊断渲染和落地检查；完整导航、全场交互仍未通过。实测记录见 [reconstruction_trial.json](reconstruction_trial.json)。

## 待对照的床与地面标线

`model_furniture.py --kind upholstered_bed` 为北侧蓝色床独立建立软包轮廓及几何褶皱；使用 [blue_bed_v6_materials.json](blue_bed_v6_materials.json) 中的原生床面料。被褥目前为阶段 2 刚体近似，未实现布料抓取或软体物理，不能标记该交互已完成。

`measure_floor_tape.py --ply ... --output ...` 只从地面黄色证据点拟合直线段；`model_floor_tape.py --measurements ... --output ...` 在 Blender 中建立独立长方形胶带和斜条纹几何，再使用 [floor_tape_v6_materials.json](floor_tape_v6_materials.json) 中的原生黄色/黑色材质参数。没有把扫描点或颜色转成可见网格/贴图。断点、遮挡端点和条纹相位仍需配对核实。两种资产各自经 `simready.py` 转换后，`prepare_revision_six.py --previous ... --assets .../custom_assets --output ...` 才能插入新检查点；新批次为 seed 6105，结构检查不代表视觉通过。

第六版准备脚本要求 `blue_bed_v6`、`floor_tape_v6_corrected` 的 `ready.usd` / `spec.json` / `report.json`，以及 `shower_cabin_v6`、`rectangular_shower_v6`、`wire_shelf_v7` 的 `asset.usd`。后面三项由准备脚本按场景 ID 重新转换。胶带两种走向都使用朝上的顶面法线；圆弧玻璃原先反向的体积面已修正，并将后背板改为观察到的浅色不透明板。使用 [bath_revision_six_materials.json](bath_revision_six_materials.json) 绑定原生玻璃、涂装和金属；磨砂只调整本机 `OmniGlass.mdl` 已核对的 `frosting_roughness` 参数。

`rectangular_shower` 参考已解码检查的 `sliding_door/tprpvb:j_movingpart` 线性关节，重设轴和 0.43 m 行程。滑动机制由重叠玻璃推断，仍需核实真实五金，不能宣称已精确恢复。`wire_shelf` 建立五层开放黑色钢丝架，各根杆有独立碰撞；尺寸来自 seed 6103 view_005 的可见杆件深度。两项都保留待对照项；第五版数值不能作为第六版成绩。

第六版已完成 seed 6105 的十张逐图审查，RGB / SAM 3 均为 0/10。18 项初始关节状态、三个本轮淋浴门关节通过；独立 Isaac Sim 也完成旧 seed 6104 的十视角回归渲染和落地检查。回归不抵消新随机批次，床宽、书柜、浴室镜子和邻室结构仍有明显错误。

## 第七版洗衣区

`model_furniture.py --kind mini_washer|top_washer|laundry_sink` 分别生成 `custom_assets/mini_washer_v7`、`top_washer_v7`、`laundry_sink_v7`。将 [laundry_revision_seven_materials.json](laundry_revision_seven_materials.json) 复制到各目录后执行作者脚本。小滚筒机参考已检查的 `washer/ynwamu:j_door`，顶开门参考 `washer/zgzvcv:j_link_0`；局部朝向、枢轴及行程按新尺寸设置。柜体沿用 `bbjuqu` 门铰链参照，保留水槽内腔及洗衣机空位。质量分别估计为 18、35、28 kg；门、顶盖与柜门均有独立刚体和碰撞。

建筑配方增加玻璃隔断上方的不透明填充，避免原型留下的天空缝隙；从原测量重新生成 `architecture_v7`。运行 `prepare_revision_seven.py --previous .../reconstruction_v6 --rebuild .../rebuild --output .../reconstruction_v7`，重新转换建筑和三个洗衣区物体，并检查全部 69 项资产。玻璃颜色仅设置已核查的原生 `OmniGlass` 参数，没有采样参考画面生成材质。

第七版实测：20 项声明初始状态、四个新关节的物理开合全部通过；seed 6106 的十张同相机配对图已逐张审查，RGB / 阶段 2 粗粒度 SAM 3 仍为 0/10。另在无数据集/key、无 OmniGibson 导入的独立 Isaac Sim 中完成三张浴室诊断配对和落地检查。新洗衣柜和小机器的占位、轮廓更接近，但金属响应、台面圆角、控件和周围小件仍不符；整场景未验收。

## 第八版床与东北浴室柜

`model_furniture.py --kind ornate_bed|wide_blue_bed|drawer_vanity` 生成 `custom_assets/cream_bed_v8`、`blue_bed_v8`、`drawer_vanity_v8`。奶油色床采用 [bed_revision_eight_materials.json](bed_revision_eight_materials.json)，蓝床沿用第六版面料，浴室柜沿用第六版浴室材质；按前述步骤复制材质配置并执行 `author_furniture.py`。奶油色床建立独立软包凹陷、扣点和弧形边框，被褥仍是刚体近似；北侧蓝床按跨视角深度加宽至 1.24 m 并修正位置。历史 ID `bed_south_pink` 实际对应奶油色床，清单保留 ID 并更正标签。

浴室柜根据 seed 6106 view_008 的台面深度重新定位，并参考已检查的 `furniture_sink/xiybkb:j_drawer0,j_drawer1` 建立两层可滑动抽屉。镜内深度落在反射场景中，不能当成镜面位置；镜面范围使用分割边界与已拟合墙面相交测量。先复用原生 `mirror/qqniad` 并旋转成横向，不缩放；其高度约短 7 cm，仍需对照修正。先解码到 `mirror_qqniad_v8/mirror_qqniad.usd`，再执行 `prepare_revision_eight.py --previous .../reconstruction_v7 --rebuild .../rebuild --output .../reconstruction_v8`。

第八版 70 项资产入场检查、22 项声明初始关节状态和两个新增抽屉物理开合通过。seed 6107 已完成十张逐图审查，RGB / 阶段 2 粗粒度 SAM 3 仍为 0/10。奶油色床主要轮廓更接近，但床头背面出现不应有的凹凸，面料、枕头和图案仍不符；其余床、柜、桌、小件及西侧房间仍待修复。

独立 Isaac Sim 已完成 seed 6106 的十视角回归和落地检查。对照 view_003 / view_008 后发现原镜子的根节点旋转在 `USDObject` 设置位姿时被覆盖，运行时仍是竖向。准备脚本现改为在物理 link 下分别旋转原生视觉与碰撞组；USD 包围盒在重置根位姿后保持约 `0.011 × 0.998 × 0.511 m`，修正后的运行时画面仍需下一检查点验证。旧版不能据资产静态检查宣称镜子已正确放置。

## 第九版西侧房间与玻璃门

早期建筑测量裁掉了西侧远处点云，房间深度只能粗估。`measure_west_rooms.py --ply ... --base .../stage1_v4/architecture.json --output .../west_measurements_v9/architecture.json` 从完整 PLY 的明确种子区域拟合后墙、侧墙和隔墙；低透明度观测保留过滤依据，后墙残差约 9–12 cm。房间深度修正为约 8.2–8.7 m，并用局部洞口替代错误的整面后墙玻璃。内侧门窗分格、灯光、设备及部分洞口类型仍待核实，不能将拟合平面视为整间房已完成。

使用新的测量文件重新运行 `model_architecture.py`，再运行 `author_scene.py --model .../architecture_v9_doorfix --donors .../donors`。`prepare_revision_nine.py --previous .../reconstruction_v8 --architecture .../architecture_v9_doorfix --mirror-donor .../mirror_qqniad_v8/mirror_qqniad.usd --seed 6108 --output .../reconstruction_v9_doorfix` 重新转换建筑和横向镜子，并复查全部 70 项资产。镜子的旋转位于视觉及碰撞子组，避免被物体根位姿覆盖。

玻璃门先前被横跨门洞的隔断底轨挡住；当前几何在实测门洞两侧截断底轨，保留其余碰撞。失败的 `reconstruction_v9_mirrorfix` 检查点未继续渲染。修正后 23 项初始关节状态通过，玻璃门以物理施力完成四个目标位置，包括返回 0.55 rad 初始开角，未禁用接触或放宽容差。

seed 6108 的新随机十视角已逐张审查，RGB / 阶段 2 粗粒度 SAM 3 仍为 0/10。本轮 SAM 的 `shelf` 提示改为整件独立置物架，修正将层板当成整架的歧义；这是新的范围基线，不能把跨提示词得分差异称为重建改善。独立 Isaac Sim 完成旧 seed 6106 的十视角回归和落地检查，针对五张西侧/浴室配对图的检查确认镜子仍为横向；房间设备、门框、家具和小件等仍明显不符。

## 原生材质调色试验

`build_scene.py` 加载后会保存 `material_catalog.json`，列出真实材质槽及绑定几何。若清单含 `"material_overrides": "material_overrides.json"`，会调用 skill 的 `tune_materials.py` 应用配置，并保存参数前后值与未选中物体隔离检查到 `material_changes.json`。

保留原型目录，复制 `architecture.usd` 和 `scene_manifest.json` 到同级的新试验目录，复制这里的 [material_overrides.json](material_overrides.json)，再在复制的清单中加入上述配置路径。沿用相同 `run_scene.sh` 命令和相机批次渲染，随后生成配对审查图。恢复时从未调色清单重新加载；不修改数据集文件。

该配置仅试调 `bed_southwest` 的原生 `wyxtqf` 材质（视角 009），对照 `bed_north_white` 的同模型实例（视角 004）检查隔离。床架和床品共用一个槽，因此不能分别调色。详细参数与状态效果限制见 [材质工具说明](../../../skills/reconstruct-ply-scene/references/materials.md)。该试验验证工具，不表示场景已通过颜色、几何或交互验收。

[实测记录](../material_tuning_trial.json)：已用相同 10 相机完成 VRay 调色渲染、RGB 与阶段 2 / `coarse` SAM 3 评估。其他 64 个物体的受检材质参数、全场物体位姿/包围盒/关节数量保持不变，地面接触通过。视角 009 的 PSNR 为 10.36 → 11.47，SSIM 为 0.5064 → 0.5244；床头仍偏暗，RGB 和分割均 0/10，场景未验收。OmniPBR 粗糙度另由 USD 测试和原生 API 核对覆盖。
