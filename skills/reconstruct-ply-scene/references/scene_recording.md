# 搭建过程日志与延时回放

`ply-scene scene-recorder` 把场景搭建过程记录成有顺序的步骤，可导出离线 HTML 时间线、无损动态 WebP 或 MP4。默认一次有意义的修改批次对应一步，例如“摆放主要家具”“修正床面和书架高度”“补齐桌面小物”，不录制每次 API 调用或逐帧物理过程。

每步保留标题、说明、阶段、版本、时间、新增/删除/修改的物体 ID 与字段、完整 manifest 快照、实际渲染来源，以及同一固定机位下的 **左 PLY / 右重建** 配对图。全局灯光等 manifest 字段变化也记录。`--detail fine` 额外保存修改字段的前后值；需要更密的过程时，在更小的修改批次后记录即可，不必改变全场评估频率。

## 初始化固定机位

选择 1–3 个有代表性的诊断机位，保存标准 `cameras.json`，先按通常流程渲染原始 PLY。固定机位与参考图在日志内冻结、复制并校验哈希；每个步骤都从同一机位观察。可使用更多机位，代价是每步的渲染时间和磁盘占用增加。后续想换机位时新建另一份记录，不能把不同相机的画面混成同一条动画。

```bash
python -m ply_scene_reconstructor scene-recorder init \
  --log /work/room/history/build --title "卧室搭建过程" \
  --cameras /work/room/diagnostic/cameras.json --reference /work/room/diagnostic/reference
```

Python 3.10+、Pillow 即可运行客户端和回放导出；Linux `flock` 防止同一日志并发写入。实时记录使用已有常驻 OG，不启动新模拟器；日志目录须位于容器和宿主共享的同路径挂载内。

## 初版与每次修改

初版实际打开后先记录一次。普通记录只请求状态和捕获，不推进物理、修改物体或重启场景：

```bash
python -m ply_scene_reconstructor scene-recorder record \
  --log /work/room/history/build --socket /work/room/runtime/og.sock \
  --title "主要家具初版" --note "床、柜子、桌椅已放入；颜色与物理仍待验证"
```

后续先保存新的不可变版本，再用下列命令替代单独的 `ply-scene og-scene-service update`。它在同一常驻进程中更新一次，成功后立即捕获并追加记录：

```bash
python -m ply_scene_reconstructor scene-recorder record \
  --log /work/room/history/build --socket /work/room/runtime/og.sock \
  --scene-dir /work/room/versions/v005 --title "修正床面与书架高度" \
  --note "根据参考深度调整支撑关系" --artifact /work/room/scripts/prepare_v005.py
```

默认保存 manifest 和当前 builder 源文件快照；builder 文件只是记录时磁盘上的版本，不证明常驻进程已导入相同字节。材质配置、建模脚本和实测报告可用多个 `--artifact FILE` 显式快照。引用的资产及依赖仍须保留不可变版本路径；不要传入 key、凭证或整个私有数据集。

`--checkpoint` 额外调用当前运行时导出完整 USD 包，保存实际位姿、关节和材质依赖，适合大里程碑；默认关闭，避免每个小步骤重复保存大包。包写出不代表独立 Isaac 验证或物理验收通过。只有 manifest 与截图时，可以重放已记录画面并查看搭建配置；不能承诺仅靠它们就恢复未归档的外部资产或完整物理状态。

### 中断与版本一致性

一次记录核对加载中的 manifest 哈希、捕获的 session/revision/hash，以及捕获后状态；有其他客户端插入更新时拒绝将不同状态拼成一个步骤。成功步骤目录按顺序追加，旧步骤不覆盖，并保存文件哈希和前一步哈希。

请求前先建立 `pending/<事务 ID>/intent.json`，成功更新会写 `update.json` 回执。只有捕获、可选检查点及配对图全部完成才原子移入 `steps/000001`。失败保留 pending 和原异常，不把部分结果加入动画，也不自动重试、回滚或重复发送更新。**捕获失败或超时不代表场景没有更新**：先查 worker 状态、回执和产物；确认当前状态后可以不带 `--scene-dir` 重新记录。导出页面会指出仍有未完成事务。

日志的事务锁不禁止其他 OG 客户端操作场景；运行时版本核对用来发现插入的更新，不能证明未记录的直接 USD 编辑。需要日志完整时，所有有意义的修改都经过版本化 manifest 和上述记录入口。

## 导入已有历史

以前保存的版本可以补录，前提是已有重建图与日志使用完全相同的相机文件，且 `render_info.json` 中的 manifest 哈希与该版本一致：

```bash
python -m ply_scene_reconstructor scene-recorder import \
  --log /work/room/history/build --manifest /work/room/versions/v003/scene_manifest.json \
  --candidate /work/room/diagnostic/omnigibson_v003 \
  --title "历史 v003：家具与首批小物" --note "缺少更早的中间步骤；按已有真实捕获补录"
```

按真实版本顺序调用。导入步骤标为 `historical_import`，原始发生时间为空；导入时间不会冒充实际搭建时间。没有保存下来的动作、版本或画面不补造。新建日志开始前的过程可以不完整，但须明确标注。

## 导出时间线与动画

```bash
python -m ply_scene_reconstructor scene-recorder export \
  --log /work/room/history/build --output /work/room/replay/v005 \
  --view front --seconds-per-step 1 --format webp
```

输出目录须为新目录。打开 `index.html` 可播放、拖动步骤、切换固定机位、查看修改说明及 manifest；不需要网络或服务器。动画默认使用首个机位，也可用 `--view` 指定；`--format mp4` 使用 PATH 中的 FFmpeg / libx264，可用 `--ffmpeg` 指定可执行文件。WebP 无损，MP4 有压缩，原始无损配对 PNG 始终保留。

每步默认显示 1 秒，可调整；历史记录不能恢复真实耗时。动画只顺序展示实际保存的状态，不推断中间运动，不把插值伪装成已发生的操作。HTML 包可单独移动和打开，包含各机位配对图、清单快照与时间线数据；完整日志中的显式 artifacts 和可选 USD 包不重复打进动画导出目录。

固定机位日志和延时动画是过程回放，不是新随机批次、图像评分、导航或物理验收。每轮原有 10 视角、双侧 SAM 3、配对审查和正式验收仍照常执行；记录成功不能改变通过字段。
