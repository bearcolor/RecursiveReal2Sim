# 物体问题台账

`track_object_issues.py` 在 CPU 用 Python 标准库读取已有 SAM 双侧评估、当前 manifest、已核实的身份映射和上一版台账。它按稳定 `scene_object_id` 归并诊断，保留阶段中的 `keep/defer` 意见，不启动推理或模拟器，也不增删场景物体。

## 最小运行

已有 `outputs/round_01/scene_manifest.json` 和 `outputs/round_01/sam3_evaluation/report.json` 时，将下面内容保存为 `outputs/round_01/object_issues.query.json`：

```json
{
  "schema_version": 1,
  "round_id": "round_01",
  "manifest": "scene_manifest.json",
  "evaluations": ["sam3_evaluation/report.json"]
}
```

在仓库根目录运行：

```bash
python3 skills/reconstruct-ply-scene/scripts/track_object_issues.py \
  --query outputs/round_01/object_issues.query.json \
  --output outputs/round_01/object_issues.json
```

所有输入路径相对 query 所在目录解析，也可用绝对路径。输出父目录须已存在，输出文件须不存在；错误直接报出，不覆盖旧台账。最小查询尚未核实身份，因此 `repair_queue` 中的差异进入 `unresolved`，不会自动按类别归并。

## 确认身份与跨轮保留

对照原始与标注配对图后，在 query 中增加 `mappings`。每条引用必须完整包含当前报告的 `evaluation_sha256`、`view_id`、`category`、`side` 和局部 `index`；`side` 为 `reference` 或 `candidate`。下面的哈希与索引仅示范格式，运行时替换为已核实的当前报告值：

```json
{
  "evaluation_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "view_id": "front_000",
  "category": "cabinet",
  "side": "reference",
  "index": 0,
  "scene_object_id": "cabinet_1",
  "confirmed": true,
  "review_note": "已核对配对图，确认为清单中的 cabinet_1"
}
```

`confirmed: true` 才用于归并，且 ID 必须在当前 manifest 或上一版台账中已存在；未确认映射保留为候选。多个视角、甚至不同提示类别可经明确映射关联到同一对象，类别本身不证明身份。一个 mismatch 的两侧若分别被确认成不同对象，整条诊断留在 `unresolved`，不强行合并。缺失 mask 也可能来自遮挡、错误类别、错位或检测失败，不自动认定场景缺物。

后续 query 使用新 `round_id`，增加 `previous` 指向上一版台账，`evaluations` 可含多个本轮报告。每个 `evaluation_sha256` 只加载一个版本；已有 reviewed report 时选择它。局部 index 只属于该哈希绑定的那批视角和类别；旧映射不能套到新一轮 index。要核实上一轮的未知身份，可重新加载那份原报告并提供对应映射。

`object_reviews` 记录已核实的阶段保留意见，例如：

```json
{
  "scene_object_id": "cabinet_1",
  "confirmed": true,
  "stage": 1,
  "retention": "keep",
  "review_note": "存在、姿态和尺寸基本可用，先保留并继续检查颜色",
  "evidence_files": ["sam3_evaluation/review/front_000_pair.png"]
}
```

`stage` 为 1–4，`retention` 为 `keep` 或 `defer`，必须有说明和已保存的审查证据文件。阶段意见与 SAM 失败独立，不表示最终验收；未提供新意见时沿用上一版，并保留 `stage_reviews`。当前 manifest 中暂时没有旧 ID 时只标 `manifest_present: false`，不删除其记录或关闭问题。

## 问题状态与明确解决

`issues` 以 `scene_object_id:kind` 为稳定键；`kind` 沿用 `unmatched_reference`、`unmatched_candidate`、`instance_mismatch`。同一对象和同类诊断的多视角证据归并到一个问题，保留各自哈希、视角、类别、索引和失败检查项。

| 状态 | 依据 |
| --- | --- |
| `new` | 首次收到该稳定对象的身份已确认诊断。 |
| `continuing` | 上一版尚未解决；本轮没看到、没映射或没检测到也继续。 |
| `resolved` | 显式复核新评估中的已确认身份与通过的匹配实例。 |
| `reappeared` | 曾明确解决，又收到新的评估失败证据；重放旧证据不触发。 |

关闭问题必须在 query 的 `resolutions` 中写出 `issue_id`、`confirmed: true`、`masks_reviewed: true`、`review_note` 和非空 `observations`。每个 observation 使用上面的五字段引用格式，并有本轮已确认的同对象 mapping；对应匹配实例必须 `passed: true`，且不能来自曾记录该问题失败的旧评估。当前仍存在该对象同类已确认失败时直接拒绝关闭。仅有通过分数、类别未出现或少一条 `repair_queue` 都不自动解决问题；未知身份的 `unresolved` 也跨轮保留。

可选 `geometry_reports` 指向 [物体几何查询](object_geometry.md) 输出。台账只记录 group 的候选盒比较和运行时 AABB 邻居为 `geometry_candidates`，标记 `association: "candidate_only"`；不会根据最近距离、同类或盒内容纳点确认身份或解决问题。[单侧 SAM 几何关联](segmentation.md) 的临时 object ID 同样不能代替稳定场景 ID。

## 输出与限制

输出包含 `schema_version`、`round_id`、`objects`、`issues`、`unresolved`、`geometry_candidates` 和 `provenance`。物体记录保存保留意见与当前 manifest 存在状态；问题保留完整 `evidence`、`history`、首次/最后观察轮次和 `observed_this_round`。`provenance` 保存 query、脚本、manifest、上一版台账、SAM 报告和几何报告的路径及 SHA-256，阶段审查文件另有独立哈希。

输入须是 [SAM 双侧评估器](segmentation_evaluation.md) 的完整 JSON 报告，不接收单侧 `objects.json` 作为双侧失败证据。映射和人工核对是调用者的明确断言，文件哈希证明来源而不自动证明判断正确。解决一个 SAM 诊断不证明颜色、材质、关节、全场覆盖或 SimReady 通过；原有新随机 10 视角、RGB 与分割评分及配对审查继续执行。

最小 CLI 冒烟：

```bash
python3 -m unittest discover -s tests -p 'test_object_issues_smoke.py' -v
```
