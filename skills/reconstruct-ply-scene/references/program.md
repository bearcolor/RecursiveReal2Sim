# 程序入口与运行环境

`ply-scene-reconstructor` 是独立 Python 包；skill 提供流程和质量约束。程序不读取 skill，不依赖 Codex，场景数据仍在项目工作区。CLI 和 Python API 共用 `src/ply_scene_reconstructor/` 中的实现。

## 安装与选择解释器

在程序仓库根目录，将程序装入实际要用的 Python 环境：

```bash
uv pip install --python /path/to/python --no-deps -e .
/path/to/python -m ply_scene_reconstructor --help
/path/to/python -m ply_scene_reconstructor scene-recorder --help
```

`--no-deps` 适用于已配置好依赖的环境。新建 CPU 环境可用 `uv pip install --python /path/to/python -e '.[geometry,recording,usd]'`。RGB 评估另外需要 `evaluation` extra；SAM 3 使用独立环境与仓库中的 `requirements-sam3.txt`。基础包仅依赖标准库，CLI 按需加载选中的模块，因此查询资产索引或发送运行时请求不要求安装 torch、USD 或模拟器。

`ply-scene COMMAND` 与 `python -m ply_scene_reconstructor COMMAND` 等价。多环境工作时显式选择 Python，避免 PATH 选中错误环境。不要将 OG、Isaac Sim、Blender、SAM 3 的依赖合并进一个环境；尤其不向模拟器环境安装 PyPI 的 `usd-core` 或另一套 torch。只有对应工具需要的依赖缺失时才安装它们。

默认配置和 HTML 模板随程序安装，不在 skill 中另存一份：

```bash
python -m ply_scene_reconstructor resource acceptance.json
python -m ply_scene_reconstructor resource evaluation_prompts.json
```

修改项目阈值或提示词时先复制到项目工作区并显式传入参数，保留原有验收合同；不要直接改安装目录中的共享配置。

## 模拟器与 Blender

在各运行时自己的 Python 中安装基础包（`--no-deps`），或者将仓库只读挂载，并设置 `PYTHONPATH=/mounted/reconstructor/src`。源代码挂载也能直接使用 `python -m ply_scene_reconstructor ...`，无需安装依赖或生成新的代码副本。容器须能读取完整 `src` 目录，单独挂载 skill 已不能提供程序实现。

Blender 使用包中的专用转发入口，它从自身路径导入程序；查询路径的 Python 与 Blender 必须能看到同一份安装或源码。其他 Blender 脚本要通过 `PYTHONPATH` 导入程序时，还需加 `--python-use-system-env`，因为 Blender 默认忽略该环境变量：

```bash
export PYTHONPATH=/path/to/ply-scene-reconstructor/src
blender --background --python-exit-code 1 /work/scene.blend \
  --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- \
  render-blender-views --cameras /work/cameras.json --output /work/preview
```

Python 调用使用包名，例如：

```python
from ply_scene_reconstructor.og_scene_service import request
from ply_scene_reconstructor.og_scene_manifest import read_manifest, apply_update
from ply_scene_reconstructor.scene_recorder import record_live
```

具体参数仍以工具 `--help` 和对应参考文档为准。运行时的 socket 协议、场景 builder 接口、manifest 和过程日志格式保持兼容。录制器仍是按步骤调用的客户端；不需要额外常驻进程。

## 已有项目迁移

旧 `scripts/<tool>.py` 路径暂时保留薄转发入口；基础包必须已安装在执行它的解释器中，或通过 `PYTHONPATH` 可导入。旧项目将 scripts 加入 `sys.path` 后的模块导入也转到同一包。新增脚本直接导入 `ply_scene_reconstructor`，不要复制这些兼容入口或修改其中逻辑。

旧脚本的 PEP 723 自动依赖安装方式不再使用：先安装包和该命令需要的依赖，再调用 CLI。仅复制 skill 不会安装程序。开发机可将已检查差异的 skill 目录链接到仓库的 `skills/reconstruct-ply-scene`，代码通过 editable 安装共享同一来源；保留被替换目录作为迁移备份。

已有常驻 worker 不会因文件迁移自动升级。需要加载新程序时先保存状态，再在合适时机明确重启一次；不要重启正在执行任务的进程，也不要热替换其已导入模块。
