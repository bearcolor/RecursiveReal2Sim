# Object Issue Ledger

`ply-scene track-object-issues` uses the Python standard library on CPU to read existing two-sided SAM evaluations, the current manifest, verified identity mappings, and the preceding ledger. It groups diagnostics by stable `scene_object_id` and retains stage-level `keep/defer` decisions. It starts no inference or simulator and neither adds nor removes scene objects.

## Minimal run

Given `outputs/round_01/scene_manifest.json` and `outputs/round_01/sam3_evaluation/report.json`, save this as `outputs/round_01/object_issues.query.json`:

```json
{
  "schema_version": 1,
  "round_id": "round_01",
  "manifest": "scene_manifest.json",
  "evaluations": ["sam3_evaluation/report.json"]
}
```

Run from the repository root:

```bash
python3 -m ply_scene_reconstructor track-object-issues \
  --query outputs/round_01/object_issues.query.json \
  --output outputs/round_01/object_issues.json
```

Input paths resolve relative to the query directory or may be absolute. The output parent must exist and the output file must not; errors surface directly without overwriting old ledgers. The minimal query has no verified identities, so `repair_queue` differences enter `unresolved` instead of automatically merging by category.

## Confirm identity and retain it across rounds

After reviewing original and annotated pairs, add `mappings` to the query. Each reference must include the current report's `evaluation_sha256`, `view_id`, `category`, `side`, and local `index`. `side` is `reference` or `candidate`. The hash and indices below illustrate the format; replace them with verified current-report values:

```json
{
  "evaluation_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "view_id": "front_000",
  "category": "cabinet",
  "side": "reference",
  "index": 0,
  "scene_object_id": "cabinet_1",
  "confirmed": true,
  "review_note": "Verified paired images and confirmed cabinet_1 in the inventory"
}
```

Only `confirmed: true` mappings participate in grouping, and their IDs must already exist in the current manifest or previous ledger. Unconfirmed mappings remain candidates. Explicit mappings may associate multiple views or prompt categories with one object; category alone does not establish identity. If a mismatch's two sides are confirmed as different objects, keep the diagnostic in `unresolved` instead of forcing a merge. Missing masks may reflect occlusion, wrong categories, misalignment, or detection failure; they do not automatically prove missing scene objects.

Subsequent queries use a new `round_id`, point `previous` to the prior ledger, and may include multiple current reports in `evaluations`. Load only one version per `evaluation_sha256`; prefer an available reviewed report. Local indices belong only to that hash-bound view/category batch; do not apply old mappings to new indices. To resolve an earlier unknown identity, reload its original report with matching mappings.

`object_reviews` records verified stage-level retention decisions, for example:

```json
{
  "scene_object_id": "cabinet_1",
  "confirmed": true,
  "stage": 1,
  "retention": "keep",
  "review_note": "Presence, pose, and dimensions are adequate; retain this object and continue with color review",
  "evidence_files": ["sam3_evaluation/review/front_000_pair.png"]
}
```

`stage` is 1–4 and `retention` is `keep` or `defer`, with a required note and saved review evidence. Stage opinions are independent of SAM failures and do not establish final acceptance. Carry previous opinions forward when no new review is provided, retaining `stage_reviews`. If an old ID is temporarily absent from the manifest, set `manifest_present: false` without deleting its record or closing issues.

## Issue states and explicit resolution

`issues` uses stable keys `scene_object_id:kind`, where `kind` is `unmatched_reference`, `unmatched_candidate`, or `instance_mismatch`. Multi-view evidence for the same object and diagnostic kind merges into one issue while preserving hashes, views, categories, indices, and failed checks.

| State | Basis |
| --- | --- |
| `new` | First identity-confirmed diagnostic for this stable object. |
| `continuing` | Previously unresolved; remains open even when unseen, unmapped, or undetected this round. |
| `resolved` | Explicit review of confirmed identity and a passing matched instance in a new evaluation. |
| `reappeared` | New failure evidence after explicit resolution; replaying old evidence does not trigger this state. |

To close an issue, query `resolutions` must specify `issue_id`, `confirmed: true`, `masks_reviewed: true`, `review_note`, and nonempty `observations`. Each observation uses the five-field reference above and a current confirmed mapping to the same object. Its matched instance must have `passed: true` and cannot come from an old evaluation that recorded this issue's failure. Closure is rejected while a current confirmed failure of the same kind remains. A passing score, absent category, or shorter `repair_queue` does not automatically resolve an issue. Unknown-identity `unresolved` records also persist across rounds.

Optional `geometry_reports` points to [object geometry query](object_geometry.md) outputs. The ledger records group candidate-box comparisons and runtime AABB neighbors as `geometry_candidates` with `association: "candidate_only"`. Nearest distance, category, or containment never confirms identity or resolves issues. Temporary IDs from [one-sided SAM geometry association](segmentation.md) likewise cannot replace stable scene IDs.

## Outputs and limitations

Output contains `schema_version`, `round_id`, `objects`, `issues`, `unresolved`, `geometry_candidates`, and `provenance`. Object records retain retention opinions and current manifest presence. Issues retain full `evidence`, `history`, first/last observed rounds, and `observed_this_round`. `provenance` records paths and SHA-256 hashes for the query, script, manifest, previous ledger, SAM reports, and geometry reports; stage-review evidence has separate hashes.

Inputs must be complete JSON reports from the [two-sided SAM evaluator](segmentation_evaluation.md); one-sided `objects.json` is not two-sided failure evidence. Mappings and manual reviews are explicit caller assertions. File hashes establish provenance, not correctness of judgment. Resolving one SAM diagnostic does not establish color, material, joint, scene-coverage, or SimReady success. Continue the original fresh random 10-view batches, RGB/segmentation scoring, and paired review.

Minimal CLI smoke test:

```bash
python3 -m unittest discover -s tests -p 'test_object_issues_smoke.py' -v
```
