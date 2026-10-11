# 同相机比较场景版本

`ply-scene compare-scene-versions` 在 CPU 上读取共同的参考 RGB / alpha、修改前后的重建 RGB 和两个 manifest，比较固定相机下的逐视角及已确认物体区域。使用现有 NumPy、SciPy、Pillow、scikit-image，不启动模拟器、SAM 或 LPIPS，也不修改场景。

它回答“这次修改在这些固定画面里改善或退化了什么”。这份回归报告不能替代每轮新随机 10 视角、SAM 双侧评估、coverage、人工审查或物理验收；始终输出 `fresh_random_acceptance:false`、`overall_acceptance:"not_evaluated"`。

## 输入与最小查询

所有路径相对查询 JSON 所在目录解析，也可使用绝对路径。沿用现有渲染目录：每侧有原始分辨率的 `<view_id>.png`、`cameras.json` 和 `render_info.json`；共同参考还有 `<view_id>.alpha.npy`。RGB 必须为 RGB PNG；alpha 为 `[0,1]` 覆盖率，非有限值及低于阈值的像素排除。图像宽高至少 7 像素。

三个目录的 `cameras.json` 必须与查询指定文件逐字节一致，包括视角 ID、位姿、内参、分辨率及 seed。不能用不同 seed 的均分作版本比较，也不允许缩放、裁剪、配准或事后调色。回归视角数量不限制为 10，可以复用上一批或固定诊断近景。

下面是现有 OG 渲染格式的最小可运行 schema；替换路径与版本标签，并根据实际证据填写设置说明。两个 manifest 必须有 `objects` 列表，也支持 `visual_prototypes`；不要求重新执行物理 admission。

```json
{
  "schema_version": 1,
  "cameras": "shared/cameras.json",
  "reference": "shared/reference",
  "before": {"version_id": "v1", "renders": "v1/omnigibson", "manifest": "v1/scene_manifest.json"},
  "after": {"version_id": "v2", "renders": "v2/omnigibson", "manifest": "v2/scene_manifest.json"},
  "unverified_settings": {
    "lighting": "两次捕获使用相同灯光配置；render_info 未记录实际灯光，仅由本项目捕获记录确认。",
    "exposure": "两次捕获使用相同固定曝光；render_info 未记录实际曝光。",
    "render_settings": "两次捕获使用相同渲染器配置；render_info 未完整记录实际设置。"
  }
}
```

```bash
python -m ply_scene_reconstructor compare-scene-versions \
  --query /work/review/version_query.json \
  --output /work/review/version_report.json
```

输出父目录须存在，报告文件必须不存在。成功退出只表示生成了比较证据，改善或退化都正常退出；相机、分辨率、后端、设置不一致及必要断言缺失直接失败，不写报告。

## 实际记录与断言的区别

前后 `render_info.backend` 必须一致。工具比较两侧记录的 `warmup_render_frames`、`physics_stepped_during_capture`、`actual_render_settings`、`actual_lighting`、`actual_exposure` 及其他 `actual_*` 设置。记录在两侧都有时必须一致；只有一侧记录或值不同直接失败。设置相同仅表示记录一致，不能独立验证运行时没有发生未记录变化。

缺失、`null`、空字符串、空对象或含这些未知值的设置要求 `unverified_settings` 提供非空说明：`actual_render_settings` 对应 `render_settings`，`actual_lighting` 对应 `lighting`，`actual_exposure` 对应 `exposure`；其余设置使用原字段名。报告将其标为 `caller_asserted_not_verified`，不把断言升级成实际测量。

存在 `actual_intrinsics` 时，两侧都必须在现有 renderer 容差内符合指定相机。存在 `actual_views` 时，两侧的视角集合、位置及单位四元数朝向必须符合指定相机。缺失这些实际记录时，也分别要求 `unverified_settings.actual_intrinsics` 或 `unverified_settings.actual_views` 明确断言；独立 Isaac 的旧渲染通常没有 `actual_views`。仅单侧记录时拒绝比较。

若 `render_info.manifest_sha256` 存在，必须与对应 manifest 文件 SHA-256 一致；否则在 `before` / `after` 中分别加入 `manifest_binding_assertion`，说明捕获与版本的关联依据。两侧 `version_id` 必须不同；标签由调用者提供，工具另外保存实际记录的 worker `session_id` / `revision`。manifest 哈希不覆盖其引用的外部资产，不能证明资产文件从未被原地修改。

## 固定物体区域与可选颜色

可在最小查询中加入以下字段。`regions` 每项使用唯一 `id`，指定 `view_id`、两版 manifest 都存在的 `object_id`、`identity_confirmed:true`，以及恰好一个 `mask` 或 `roi_xyxy`。身份和区域需先由调用者核实，工具不做 SAM 推理或自动关联。

```json
{
  "rgb_encoding": "srgb",
  "parameters": {"alpha_min": 0.95, "mask_erode_px": 2},
  "regions": [
    {"id": "cabinet_color", "view_id": "view_000", "object_id": "cabinet_1", "identity_confirmed": true,
     "mask": "confirmed_masks/cabinet_1.png", "color": true},
    {"id": "table_area", "view_id": "view_001", "object_id": "table_1", "identity_confirmed": true,
     "roi_xyxy": [100, 120, 320, 260]}
  ]
}
```

这段是对完整查询的补充，不能单独运行。ROI 使用原图整数像素 `[x0,y0,x1,y1]`，右下界不包含。mask 是原分辨率二值 NPY 或灰度 PNG，只接受 `0/1/255`。同一个固定区域用于参考、before 和 after，不能各自选择有利像素。

区域默认腐蚀 2 次（四邻域，每次一个像素），再排除参考 alpha < 0.95 或非有限的像素。两个参数可覆盖，未知参数拒绝。报告记录原选中数量、腐蚀后数量、alpha 排除数量和最终支持数量；无支持直接失败。小区域仍保留数值及像素计数，不冒称充分代表整个物体。

`color:true` 要求 mask 与显式 `rgb_encoding:"srgb"`。工具先按标准 sRGB 传递函数解码，再用 D65 白点转换到 CIELAB；报告各侧平均 Lab、对参考的有符号／绝对明度差、有符号色度差、平均／中位 ΔE76，以及前后平均 ΔE76 变化。sRGB 是调用者对捕获颜色编码的断言，不是工具检验出的事实。

颜色统计仅描述这些固定可见像素的渲染外观。灯光、曝光、纹理、反射、姿态、遮挡和几何都可能改变结果，不能反推出基色、材质参数或问题根因，也不能据此烘焙扫描贴图。

## 结果解释与溯源

`views` 和 `regions` 分别保存 `before`、`after` 的 MAE、MSE、PSNR、SSIM，以及 `delta_after_minus_before`。RGB 数值归一化到 `[0,1]`；MAE / MSE 越低越好，PSNR / SSIM 越高越好。`mae_direction`、`mse_direction` 只是各自误差的 `improved` / `degraded` / `unchanged`，不同指标可能方向不一致，不自动综合成质量结论。

全部指标使用参考 alpha 筛选的固定支持。SSIM 用全图生成 7×7 窗口 map，但只统计窗口完全落在支持区域内的中心像素，另存 `ssim_pixel_count`。没有完整窗口时 SSIM 为 `null`；MSE 为零时 PSNR 为 `null` 且 `psnr_infinite:true`，涉及无穷值的 PSNR 差值也为 `null`。

报告保存查询配置、工具、共同相机、三个目录的相机／render_info、两个 manifest、所有使用的参考 RGB / alpha、候选 RGB 和物体 mask 的路径及 SHA-256；区域 ROI、实际参数、worker 版本和不可核验设置断言直接写入报告。`manifest_changes` 仅比较 manifest 中的物体条目增删及改变，不解析外部资源依赖。

逐视角与固定区域的进退证据应与同相机配对审查一起使用。此工具不生成审查图片；需要展示画面时，继续按 [评估流程](evaluation.md) 用 `ply-scene make-review-pairs` 生成 PLY / 重建配对图。
