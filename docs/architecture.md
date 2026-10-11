# 程序、运行时、skill 与场景工作区

`ply-scene-reconstructor` 的唯一实现位于 `src/ply_scene_reconstructor`。安装 wheel 可在没有仓库、skill 或 Codex 的环境使用；开发时采用 editable 安装。包内使用相对导入，外部项目使用完整包名，不通过 skill 目录寻找实现。

## 职责与依赖方向

```text
Codex + skill ─┐
终端 CLI ─────┼──> Python 程序 ──> 场景工作区中的输入与输出
项目 Python ─┘          │
                        └── Unix socket ──> 常驻 OmniGibson + 项目 builder
```

- **程序**：CLI、测量/分割、资产/材质、评估、物理检查、录制/回放。默认阈值、提示词和 HTML 模板都随包安装。
- **运行时**：`og_scene_service` 持有模拟器状态，加载项目 builder，串行处理 `update/render/export/check_placement/settle_preview`。客户端只依赖标准库，GPU 和物理操作留在模拟器进程。
- **Skill**：决定任务顺序、证据要求、何时调用什么工具，以及质量验收。详细流程按需读取参考文档；它不是程序的依赖。
- **场景工作区**：原始数据引用、测量、版本化 manifest、建模代码、资产、评估批次、运行时 socket、过程日志和检查点。所有具体场景产物仍在仓库外管理。

第一轮迁移保留已有模块名和业务行为，避免同时改变场景合同。模块在同一个包中直接协作，不增加插件框架、统一模拟器抽象或新的后台服务。已有函数可作为 Python API，命令通过轻量 CLI 分发并延迟加载依赖。

## 录制器

`scene_recorder` 是普通客户端模块，通过已有运行时协议执行一次更新与捕获。默认记录一次有意义的修改批次，细粒度值差异和 USD 检查点按需开启。HTML 和视频导出仅依赖已保存日志，不需要运行模拟器。

它目前没有自动监听进程。未来需要持续事件订阅时，可以围绕同一录制 API 增加 sidecar，工作流与日志格式不需要因此搬回 skill。

## 兼容合同

保留已有 CLI 参数、退出状态、Unix socket 消息、builder 函数、manifest、报告及日志格式。工具来源哈希会随文件迁移和导入路径变化而改变，历史日志中的文件与哈希保持原样；新结果记录新的程序来源。

`skills/reconstruct-ply-scene/scripts/*.py` 仅保留转发实现，兼容旧命令路径和旧模块导入。它们需要可导入的程序包，不再单独声明或安装依赖；新代码直接使用包 API。兼容层不包含算法、配置或模板。

默认 JSON 通过 `ply-scene resource NAME` 定位，需要定制时复制到场景工作区。旧的 skill 内 JSON / HTML 路径已迁入包中。旧源码路径或 PEP 723 启动方式不再作为安装合同；环境迁移见 [程序运行环境](../skills/reconstruct-ply-scene/references/program.md)。

模拟器、Blender、SAM 和 gsplat 继续使用各自的 Python / CUDA 环境。源码挂载时将 `src` 加入该进程的 `PYTHONPATH`；轮包安装时只安装基础包，沿用运行时已有的原生依赖。发布包不包含权重、数据集、密钥或任何具体场景。

## 验证边界

现有行为测试直接覆盖包与 CLI；兼容测试另行检查旧入口指向同一实现。安装验证应在仓库外使用构建的 wheel，确认基础命令无需 GPU 依赖，默认配置和回放模板完整。真实模拟器的状态与物理合同仍通过相应运行时实测，CPU 测试或打包成功不代表具体场景通过重建验收。
