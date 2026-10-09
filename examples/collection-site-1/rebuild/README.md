# 采集场复用初版

这是当前逐物体重建的原型脚本：独立建筑几何、OmniGibson 原生材质和已有家具资产。PLY 只用于测量和配对参考，没有导入扫描背景或烘焙扫描贴图。尺寸、种子区域和家具布局针对 CollectionSite_1，不能直接用于其他场景。

| 脚本 | 用途 |
|---|---|
| `measure_architecture.py` | 从 PLY 的指定区域拟合建筑边界、地面和天花板，估计灯具位置 |
| `model_architecture.py` | 在 Blender 中建立独立建筑构件，输出 `.blend` 和几何 JSON |
| `author_scene.py` | 引用原生材质，建立建筑 USD、碰撞及初始清单 |
| `prepare_prototype.py` | 加入 62 个原生家具占位，加上玻璃门共 63 个资产 |
| `build_scene.py` | 在 OmniGibson 加载原型，检查地面接触，可选力矩开门测试 |
| `run_scene.sh` | 使用本地 OmniGibson 容器打开场景或生成配对所需的候选渲染 |
| `preview_assets.py` | 按需解码候选并准备 Blender 用的原生漫反射材质预览 |

生成顺序是测量 → Blender 建筑几何 → 原生材质绑定 → 家具占位 → 实际打开 → 同相机配对审查。Python 命令的输入见各脚本 `--help`；Blender 使用 `blender --background --python model_architecture.py -- --measurements ... --output ...`。本地使用 Blender 5.2.1、Isaac Sim 5.1 / OmniGibson 3.9.3；建筑脚本使用 Blender 5.2 返回顶点索引的三角化接口。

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

```bash
export DATASET_ROOT=/path/to/datasets
# 桌面查看还需有效的 DISPLAY 和 XAUTHORITY。
bash examples/collection-site-1/rebuild/run_scene.sh outputs/collection-site-1/rebuild/prototype_v1
# 无界面渲染使用现有参考批次的同一份 cameras.json。
bash examples/collection-site-1/rebuild/run_scene.sh outputs/collection-site-1/rebuild/prototype_v1 \
  outputs/collection-site-1/batch_6101/cameras.json outputs/collection-site-1/rebuild/prototype_v1/new_batch
```

候选渲染完成后，使用 skill 的 `make_review_pairs.py` 和 `compare_views.py` 与同批 PLY 参考图一起审查。所有场景审查都提供左 PLY / 右 OmniGibson 的同相机配对图；单侧底层渲染和测量图不能替代配对审查。SAM 3 的独立实测记录见 [sam3_trial.json](../sam3_trial.json)。

本地原型已打开并完成 10 视角渲染，地面接触检查通过；视觉、完整导航和交互均未验收。家具仍为近似占位，部分布局穿透、缺失小件及材质差异待修补。玻璃门先前的力矩测试失败；`COLLECTION_SITE_TEST_JOINTS=1` 可显式重测，失败会抛出错误。默认不执行这项测试不代表关节通过。提交脚本仅保存可继续迭代的检查点。
