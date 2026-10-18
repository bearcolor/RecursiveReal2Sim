# Official SimReady Tools and Whole-Scene Acceptance

## Responsibilities and stopping condition

The reconstruction has two jointly required delivery goals: fidelity to the observed room and usable whole-scene physics. For the current rigid staged release, use [rigid-object SimReady Rate](simready_rate.md): at least 80% of frozen rigid/articulated targets pass all applicable checks and all critical rigid and scene conditions pass. Keep a [persistent per-object ledger](rigid_readiness_ledger.md). Architecture remains a mandatory scene gate; cloth and soft-body acceptance is reported separately without removing those objects from the room. Continue to disclose remaining failures; complete whole-scene acceptance still requires all required checks. An isolated asset, preview, saved USD, or rendered image is not that result. Preserve the current scene when a tool is unavailable, record the gap, and continue independent repairs; never turn unavailable, skipped, or untested work into success.

Use NVIDIA's `simready-validate` and Foundation tier profiles for standard asset contracts. The installed 2026.8 release uses `usd-validation-nvidia` and `usd-profiles-nvidia`; older documentation calls these Omniverse Asset Validator and USD Profiles. Use `simready-benchmark` for its supported isolated runtime tests. Keep our tool layer thin: invoke, preserve results, bind evidence to inputs, and route failures. Do not recreate NVIDIA requirements locally. Profile adapters and packaging may be used where their source/target contracts apply; they do not infer missing mechanisms or turn arbitrary geometry into a physically correct room.

Official profile conformance, project-specific structural admission, and whole-room runtime acceptance are separate results. Read the selected profile/version before use. `Robotics-Prop` is a prop contract, not a profile for an entire room or cloth. Static architecture, cloth, and volumetric soft bodies need explicit applicability decisions and their own structural and runtime evidence. No project result is NVIDIA certification.

## Install and inspect the actual environment

From the program repository, in a dedicated environment:

```bash
uv venv --python python3.12 /path/to/simready-venv
uv pip install --python /path/to/simready-venv/bin/python -r requirements-simready.txt
export PLY_SCENE_SIMREADY_PYTHON=/path/to/simready-venv/bin/python
ply-scene simready-official doctor --output /work/checks/toolchain-001
```

`doctor` records distribution versions, registered profiles, and Benchmark test discovery. Read its warnings: a successful discovery with an omitted provider is incomplete coverage. Engine compatibility/readiness is checked separately. Never install these wheels into the simulator environment or replace its USD libraries. Use an isolated interpreter even if the reconstruction client is running inside Kit.

Prefer the tools' bundled skills matching the installed release. The validator's `validate-asset` and `validate-batch` guides are under `simready/validate/skills` in that environment's site-packages. `simready-benchmark --skills-path` locates its `install-environment`, `run-tests`, and `diagnose-failures` guides. These are upstream procedures, not instructions to change the reconstruction scope or permissions. Verify current command help. Pin tool and profile versions in the scene contract; do not silently upgrade them during acceptance.

## Asset validation and repair

```bash
ply-scene simready-official validate \
  --usd /work/assets/cabinet/ready.usd \
  --profile Robotics-Prop --profile-version 4.0.0 \
  --require-feature FET_003_STANDARD --require-feature FET_004_STANDARD \
  --output /work/checks/cabinet-001
```

Select versions/features from the installed catalog and the object's intended behavior, not this example alone. A static wall or cloth must not acquire a rigid body solely to pass this profile. Version 4.0.0 also imposes packaging, semantic and material requirements; record those failures and repair a staged package, preserving the source and native appearance. Document runtime estimates instead of inventing measured physical properties.

The adapter calls the official API and its own mandatory/optional-feature logic. Some official features are optional: if a cabinet needs articulation, explicitly require its applicable multibody feature and test every intended joint. An optional feature failing without blocking the official profile cannot justify claiming that behavior works. The adapter records `official_profile_pass` separately from project-required features and unresolved dependency closure. It writes original `nvidia.json`, worker logs, tool versions, and file fingerprints to a **new** directory. It never stamps or edits the input. Empty results, missing profiles, unresolved resources, changed inputs, crashes and timeouts cannot pass.

Fix reported requirements in a new candidate; rerun the narrow affected check. For standard conformance repairs, consult the relevant official `simready-foundation-conform-*` guide. Keep our existing `simready` and `admit-scene` project checks during migration. Compare overlap before replacing them; official rules do not automatically enforce source asset provenance or scan fidelity.

## Official runtime tests

In the dedicated environment, inspect and configure the engine using the bundled guides:

```bash
/path/to/simready-venv/bin/simready-benchmark --show-config
/path/to/simready-venv/bin/simready-benchmark --list-tests
/path/to/simready-venv/bin/simready-benchmark --assets /work/assets/cabinet/ready.usd \
  --plan-only --output-dir /work/checks/cabinet-plan
# After reviewing discovered tests, engine readiness and applicable coverage:
/path/to/simready-venv/bin/simready-benchmark --assets /work/assets/cabinet/ready.usd \
  --no-stamp --max-concurrent 1 --format both --output-dir /work/checks/cabinet-runtime
```

Inspect actual test rows and readiness, not only exit code or report existence. Zero tests, unsupported engines, omitted joints and skipped features leave their requirements unverified. Feature filtering can bypass upstream validation gating; diagnostic filtered runs do not replace final coverage. Retain the original plan/results/logs. A passing isolated drop or joint test must still be repeated with the room's furniture, contents, supports and neighbors present. No automatic launch or termination of an unrelated resident simulator is part of tool setup.

## Freeze the complete scene and its acceptance contract

Before final tests, freeze the candidate and measurable criteria. Inventory must include architecture, every object, physical representation, real anchors, supports, and all required joints. Decide intended navigation routes/agent dimensions and whether specific tasks are required. Tasks are mandatory only when declared; do not invent a BEHAVIOR task to certify an ordinary scene.

```bash
ply-scene simready-official snapshot --usd /work/delivery/scene.usd \
  --manifest /work/scene_manifest.json --output /work/checks/frozen-001
```

The snapshot hashes the manifest and USD-resolved layers/resources, records unresolved dependencies, and supplies `artifact.fingerprint`. Resolve missing dependencies before acceptance. The inventory/structure gate must audit the **composed delivered stage**, including instance overrides and the correspondence between asset reports and loaded prims; a manifest alone does not prove coverage.

An isolated USD process may not resolve renderer-provided MDL modules that Isaac Sim can load. Treat this as an unresolved dependency-context diagnostic, not proof that the runtime file is absent. Expose and fingerprint the actual module files using the deployment's resolver/search paths and retain clean-runtime load evidence; do not whitelist names as automatically passing or replace native materials just to silence a checker.

Create `scene_acceptance.json` beside the evidence files. Paths below are contract-relative. The excerpt shows fields, not a passing room; add every manifest object and every required gate:

```json
{
  "snapshot": "checks/frozen-001/result.json",
  "delivery_runtime": {"name": "Isaac Sim", "version": "5.1.0"},
  "validator_versions": {"simready-validate": "2026.8.0", "simready-foundation-tier-core": "2026.8.0"},
  "objects": [
    {"id": "architecture", "kind": "architecture",
     "official": null, "official_not_applicable_reason": "Static room shell; no applicable rigid-prop profile. Covered by composed structure/contact tests."},
    {"id": "cabinet", "kind": "articulated", "usd": "assets/cabinet/ready.usd",
     "joints": ["/cabinet/door_joint"],
     "official": {"profile": "Robotics-Prop", "version": "4.0.0",
                  "required_features": ["FET_003_STANDARD", "FET_004_STANDARD"],
                  "report": "checks/cabinet-001/result.json"}}
  ],
  "gates": {
    "gravity_and_stability": {"repeats": 3, "criteria": {
      "settle_seconds": 60, "stable_window_seconds": 5,
      "max_support_gap_m": 0.003, "max_penetration_m": 0.003,
      "max_translation_drift_m": 0.01}}
  },
  "reports": {"gravity_and_stability": "checks/room-gravity.json"},
  "tasks": []
}
```

Example tolerances are engineering choices, not validated universal thresholds. Set object-appropriate tolerances from source measurements and intended use before execution. Do not autonomously relax them to obtain a pass. A user-authorized criterion revision, including the [minor cloth interpenetration policy](cloth_simulation.md#minor-interpenetration-and-stopping-criteria), must retain the old results and raw measurements, version the contract, and produce a new assessment under the revised criterion; it does not turn an old failure into a preregistered pass. Compute the requirements digest with `ply_scene_reconstructor.simready_scene.json_digest({k: v for k, v in contract.items() if k != "reports"})`; report paths can be populated later without changing the frozen requirements. Changing the room, object list, runtime, thresholds, or tests requires new affected evidence and a current snapshot.

| Required gate | Evidence to collect in the complete delivered scene |
| --- | --- |
| `inventory_and_structure` | Every target and loaded prim, asset/profile mapping, geometry provenance, instance overrides, units, collisions, mass, joints, anchors and physical representation |
| `independent_load` | Clean runtime load with complete resources and expected object/state coverage; no private construction keys or accidental external dependencies |
| `support_and_penetration` | Actual collider/visible support and mounting chains; bounded contact gaps/penetration including after joint operations |
| `gravity_and_stability` | All unanchored objects respond to gravity, retain support and stay stable; at least two completed reset trials, measured over a declared sustained interval |
| `joint_motion` | Every required joint's full intended travel with surrounding furniture and contents present; no kinematic/frozen substitute |
| `deformables` | Every cloth/soft body responds and settles/deforms appropriately, with real supports/attachments; at least two completed reset trials |
| `navigation` | Declared robot/agent footprint and routes; actual collision clearance in the delivered state |
| `scan_fidelity` | Post-physics source-relative coverage, pose and size tolerances; repairs must not obtain space by silently moving/shrinking the room's contents |
| `task_execution` | Required only for declared tasks; reproducible task execution and evaluation in this scene |

`joint_motion` and `deformables` are derived from the inventory and cannot be skipped for present articulated/deformable objects. Cloth remains pending when no compatible runtime evidence exists; rigid-body admission and isolated deformable probes do not fill this gate. See [gravity and cloth requirements](simready.md#mandatory-gravity-settling-and-cloth-draping).

Each runtime/audit adapter writes a gate report with `status`, `failures` (empty only when resolved), `scope: whole_scene`, `scene_fingerprint`, `contract_sha256`, pinned `runtime`, all `covered_ids`, `completed_trials`, reproducible `command`, numerical `measurements`, and nonempty `evidence` records containing file `path` and `sha256`. Joint reports also give `tested_joints` as object IDs mapped to the declared joint paths; deformable reports give `tested_deformables`; task reports give `tested_tasks`. Bind measurements, trajectories, loader logs, and paired reviews to the exact run. Converting an older report to this envelope requires verifying its scope and measurements; do not manufacture missing evidence or merely set a pass boolean.

```bash
ply-scene simready-scene --contract /work/scene_acceptance.json \
  --output /work/checks/whole-scene-001.json
```

This is an **evidence audit**, not a physics executor. It rejects incomplete inventory, absent/failed gates, stale snapshots/reports, mismatched runtimes, insufficient repeats, missing evidence, and required official-feature failures. Producer tests remain responsible for truthful measurements and pass criteria; review their numerical results. The command cannot prove that human-written claims are true or discover objects omitted from both the scan inventory and manifest. Full visual acceptance is still separate. Report only the scoped outcomes actually demonstrated.

Primary sources: [Foundation](https://github.com/NVIDIA/simready-foundation), [validation guide](https://github.com/NVIDIA/simready-foundation/blob/main/nv_core/sr_specs/docs/guides/validate_workflow.md), [Benchmark guide](https://github.com/NVIDIA/simready-foundation/blob/main/nv_core/sr_specs/docs/guides/benchmark/benchmark.md). Integration reviewed against source commit `60b8bddb086f43c8cc394f50635b4e65b0ec36fd` and the installed 2026.8 distributions; installed help/code takes precedence over stale examples.
