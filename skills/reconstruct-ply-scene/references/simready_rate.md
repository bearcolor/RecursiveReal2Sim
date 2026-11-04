# Rigid-object SimReady Rate and staged release

Use this project metric to track rigid objects, identify specific repairs, and decide when a rigid reconstruction stage can stop. NVIDIA supplies applicable asset contracts and runtime tests; **the rigid-object SimReady Rate and provisional 80% release threshold are project-defined**, not NVIDIA certification or a claim of scientific priority. Maintain the [persistent readiness ledger](rigid_readiness_ledger.md) throughout reconstruction.

## Definition and release policy

For a frozen, reference-reviewed target inventory, let `R` contain targets whose intended kind is `rigid` or `articulated`:

`Rigid SimReady Rate = count(rigid/articulated targets passing every applicable check) / count(R)`.

Use the rigid rate by default when the user asks for a scene's SimReady percentage. The provisional rigid staged-release threshold is `0.8` (inclusive), together with **all critical rigid and scene conditions**: inventory/structure audit, clean independent loading, declared navigation routes, every architectural target, and declared essential interactions/tasks. Mark critical rigid objects before testing. A high rate cannot compensate for a broken floor, blocked entrance, or failing task-essential mechanism. Full whole-scene acceptance, visual acceptance, and deformable acceptance remain separate.

This changes the reporting scope, not the reconstructed scene: preserve bedding, curtains, and appropriate soft-body simulation. Exclude `cloth`, `soft_body`, and `architecture` from both rigid numerator and denominator; keep their records and tests. Architecture remains a mandatory scene gate. Classify objects by their intended physical representation, so a rigid textile placeholder cannot earn rigid readiness credit. Deformables remain present during rigid tests, and their effects on rigid support, collision, or required interactions still matter. A missing deformable-only check does not itself lower the rigid percentage.

- Count physical objects consistently: one articulated cabinet is one target, not one target per hinge, collider, mesh or screw. Declare architecture as consistent logical assemblies, outside the rigid denominator. Publish rigid and articulated counts plus the combined, count-weighted rigid rate; report other physical kinds separately.
- Missing and untested objects remain in the denominator and do not pass. A failed check is not partial object credit. Stale, skipped, crashed or incomplete evidence is unverified. `test_coverage` is the fraction with complete valid results for every applicable object check, including failures; it is not SimReady Rate.
- Record authorized scope deferrals separately with reasons and authorization provenance. Freeze/hash this list and the target inventory. Removing a difficult target requires a new declared scope, not a hidden score improvement. Rates under different inventories, runtimes or criteria are not directly comparable.
- A target passes only its applicable checks; a rigid bottle does not need joint or cloth tests. Every object requires physical structure, support/penetration and source-relative pose/size/coverage checks. Non-architecture objects additionally require gravity/stability; articulated objects require all declared joint motions; cloth and soft bodies require deformation/settling. Genuine mounted objects may remain anchored, with mounting verified in the producer's criteria.
- Rigid/articulated objects also need the existing official asset-profile receipt, including required optional features. Architecture/deformables require explicit profile applicability explanations and their own runtime tests. The structure producer must verify that validated asset geometry/physics corresponds to the actually composed scene instance, including overrides; naming a source asset is not proof.

The threshold is a provisional engineering choice, not an empirically optimal quality level. Keep previous criteria and results when revising it. Retain scan-fidelity checks so shrinking/moving furniture out of tolerance cannot earn physical readiness credit. Do not substitute RGB or detector scores for physics, or import old test-coverage percentages as rates.

## Existing JSON-only evaluator and rigid projection

The existing CLI policy remains `scene-simready-rate-v1`. It audits all declared inventory kinds; this skill change does not add a CLI scope flag, automatic ledger maintenance, or dependency-aware cross-version reuse. Keep full-scene contracts and original outputs intact. Do not remove cloth, architecture, or loaded IDs from a contract merely to change the percentage.

```bash
ply-scene simready-rate --contract /work/scene/rate_contract.json \
  --output /work/scene/checks/rate-001.json
```

The base-Python command audits evidence; it **does not execute physics**, discover scan omissions, or prove that supplied measurements are truthful. Use existing NVIDIA/project producers to run actual tests in the complete room. No HTML is generated. Exit codes apply to the existing all-kind policy: `0` its staged-release policy met; `1` valid assessment below policy or with blockers; `2` invalid input contract. Use a new output filename on each run. An invalid contract produces a null rate, not a misleading zero or pass.

The JSON contains scene/version and dependency fingerprint, contract hash, runtime/tool versions, per-object/check status and measurements, evidence paths/hashes, overall and per-kind rates, complete-test coverage, critical blockers and `staged_release_pass`. `all_targets_ready_under_rate_contract` describes only this rate contract; use `simready-scene` separately for the stronger full-room acceptance claim. The evaluator never sets `full_scene_simready_pass`.

For a valid current assessment, select its `objects` rows with `kind` in `{"rigid", "articulated"}`. Count `status == "passed"` over every selected target, including missing or untested targets. Record this separately as `rigid_simready_rate_percent = 100 * passed / target_count`, with numerator, denominator, status counts, and source report hash in the ledger. Sum counts rather than averaging the two kind percentages. An empty rigid inventory or invalid input yields `null` with a reason. Do not use `fully_tested_count` as the numerator, or convert an absent assessment into an all-zero rate report.

Record `rigid_staged_release_pass` separately: the rigid rate reaches 80%, all critical rigid rows and architectural rows pass, and every declared scene gate passes. Preserve the CLI's original `summary.simready_rate` and `release.staged_release_pass` under their original all-kind scope. A valid rigid object rate can be reported while scene gates are pending; those gates block release, not all object credits. Do not declare a complete scene or a task requiring unfinished deformables ready from this projection.

## Frozen inputs

1. Keep the target inventory separate from the scene's loaded-object manifest. The inventory records what should exist; the manifest records what is present. Both use stable IDs. Audit the scan inventory manually or through reviewed reference evidence before freezing it.
2. Use `simready-official snapshot` to bind the delivered USD, complete dependency closure and manifest. Set the manifest's `scene_id`/`version` to the frozen identity. Both `objects` and the legacy `visual_prototypes` list are supported; explicitly include architecture IDs.
3. Hash the target-inventory file. Pin runtime, official validator versions, criteria and required trial counts. Gravity/stability and deformables need at least two completed reset trials. Other checks require at least one.

Target inventory shape (schematic; replace paths and examples with audited inputs):

```json
{
  "scene_id": "scene_0008",
  "objects": [
    {
      "id": "room_shell", "kind": "architecture", "present": true, "critical": true,
      "official_not_applicable_reason": "Static shell; audited in the complete room"
    },
    {
      "id": "cabinet", "kind": "articulated", "present": true, "critical": true,
      "joints": ["/World/cabinet/door_joint"], "usd": "assets/cabinet.usd",
      "official": {
        "profile": "Robotics-Prop", "version": "4.0.0",
        "required_features": ["FET_003_STANDARD", "FET_004_STANDARD"],
        "report": "checks/cabinet-official/result.json"
      }
    }
  ],
  "scope_deferrals": [
    {"id": "hook_garment", "reason": "Hanging textiles deferred", "authorization": "Recorded user scope decision"}
  ]
}
```

Objects not reconstructed use `present: false` and remain targets. Predeclare official receipt paths before freezing so the files can arrive later without changing the inventory hash; missing files remain unverified. An omitted official receipt also leaves the object untested, but adding its specification later changes the frozen inventory and requires rebinding the evaluation. Target `extra_checks` can add object-specific required behavior. A declared extra check cannot be silently omitted from evaluation. Deferred IDs must not remain loaded as simulated stand-ins.

Contract fields:

| Field | Meaning |
| --- | --- |
| `schema_version`, `policy` | `1`, `scene-simready-rate-v1` |
| `scene_id`, `scene_version` | Must match the snapshot-bound manifest |
| `snapshot` | JSON produced by `simready-official snapshot` |
| `target_inventory` | `{ "path": "targets.json", "sha256": "actual file SHA-256" }` |
| `delivery_runtime` | Exact `{ "name": "Isaac Sim", "version": "5.1.0" }`, or chosen runtime |
| `validator_versions` | Pinned `simready-validate`, `simready-foundation-tier-core`, plus any other audited tool versions |
| `release_threshold` | Optional fraction in `(0,1]`; default `0.8` |
| `checks` | Check name to `{ "criteria": { ...measurable limits... }, "repeats": 2 }` |
| `reports` | Check name to JSON producer report; missing reports remain untested |
| `extra_scene_checks` | Optional list of additional mandatory scene checks, e.g. task execution |

Always declare `inventory_and_structure`, `independent_load`, `navigation`, `physical_structure`, `support_and_penetration`, `scan_fidelity`. Add `gravity_and_stability` for non-architecture, `joint_motion` for articulated, and `deformables` for cloth/soft bodies, plus declared extra checks. Do not put `official_assets` in this map; those receipts come from each target's `official` field and use the existing NVIDIA adapter format. Paths in contracts, inventory entries, reports and evidence are relative to the contract directory unless absolute.

Compute the frozen digest with `ply_scene_reconstructor.simready.rate.requirements_digest(contract)` after setting all requirements. Only `reports` locations are excluded so completed reports can be attached incrementally. Missing tools/tests stay pending; do not fabricate producer rows to finish a contract.

## Producer report interface

Every check report must contain:

- `check`, `scope: "whole_scene"`, the snapshot `scene_fingerprint`, `contract_sha256`, and exact `runtime`.
- `present_ids` covering the entire present room, including objects that are not the current test target. This is runtime inventory evidence, not merely a copied manifest list.
- The reproducible `command` argument list and nonempty `evidence` entries `{path, sha256}` referencing actual logs/measurements/trajectories.
- For object checks, `objects` mapping each tested target ID to its result. Other targets can be omitted and remain untested. A report may legitimately contain both passing and failing objects.
- For scene checks, a single `result`. The inventory/structure result must also include `target_ids` covering the entire target inventory, including absent targets. Missing noncritical targets can be acknowledged accurately without failing the inventory accounting audit; they still fail object readiness.

Each completed result has `status: "passed" | "failed"`, nonempty `measurements`, `completed_trials`, and a `failures` list (empty exactly when passed). Other statuses (`not_tested`, `skipped`, `blocked`, `error`, `incomplete`) provide no readiness or complete-test coverage credit. Joint rows list the exact `tested_joints`; deformable rows identify `representation: "cloth" | "soft_body"`. A short diagnostic cannot stand in for a longer declared test. Producers must evaluate the frozen criteria and map original results faithfully; the auditor verifies metadata, coverage, trial counts, file hashes and consistency, not raw physical truth.

## Resume and agent feedback

Keep completed producer reports after interruption. Re-run the lightweight evaluator when more reports arrive; it reuses valid evidence without starting simulators. Changed assets/dependencies, inventory, criteria or runtime invalidate incompatible reports. Version 1 conservatively binds in-scene results to the whole snapshot; it does not automatically carry unaffected objects across edits. Explicit equivalence/dependency analysis is required before a future narrower reuse policy.

Read and update the same [rigid readiness ledger](rigid_readiness_ledger.md) after each edit batch, test, interruption, or rollback. Repair critical blockers first, then use per-object failure reasons and support/neighbor dependencies to choose useful edits. Recheck consequences in context. Crossing 80% of rigid targets is a rigid-stage stopping condition only when its critical conditions pass; publish the residual failure list, separate deformable status, and unsupported interactions. Do not claim this feedback already improves agent efficiency without a controlled experiment.
