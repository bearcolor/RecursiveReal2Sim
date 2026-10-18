# Program, runtime, skill, and scene workspaces

`ply-scene-reconstructor` has one implementation in `src/ply_scene_reconstructor`. A wheel installation works without the repository, skill, or Codex; development uses an editable installation. Modules use relative imports internally, and external projects use the full package name rather than locating code through the skill directory.

## Responsibilities and dependency direction

```text
Codex + skill --+
Terminal CLI --+--> Python program --> Inputs and outputs in the scene workspace
Project Python-+          |
                          +-- Unix socket --> Resident OmniGibson + project builder
```

- **Program**: CLI, measurement/segmentation, assets/materials, evaluation, physics checks, and recording/replay. Default thresholds, prompts, and HTML templates are installed with the package.
- **Runtime**: `og_scene_service` owns simulator state, loads the project builder, and serializes `update/render/export/check_placement/settle_preview` requests. Clients use only the standard library; GPU and physics operations stay in the simulator process.
- **Skill**: defines task priorities, evidence requirements, tool selection, and quality acceptance. Detailed procedures live in references loaded as needed; the program does not depend on the skill.
- **Scene workspace**: source-data references, measurements, versioned manifests, modeling code, assets, evaluation batches, runtime sockets, build logs, and checkpoints. Scene-specific artifacts are managed outside the repository.

The initial migration preserves existing module names and behavior without simultaneously changing scene contracts. Modules cooperate directly within one package, without a plugin framework, unified simulator abstraction, or additional background service. Existing functions form the Python API; a lightweight CLI dispatches commands and loads dependencies lazily.

## Recorder

`scene_recorder` is a regular client module that performs an update and capture through the existing runtime protocol. It records meaningful edit batches by default, with detailed value diffs and USD checkpoints available on demand. HTML and video exports depend only on saved logs and do not require a running simulator.

Before mutation, a schema-2 transaction freezes its recording options, manifest, artifacts, and previous step hash. Atomic metadata writes, filesystem syncs, separate attempt directories, and an atomic final rename keep partial work distinct from committed steps. `status` inspects history; `resume` reuses verified completed outputs or captures missing outputs against the saved scene version. Recovery is idempotent by transaction ID and never blindly resends an update. New recovery captures carry their actual new time; unrecoverable transactions remain as explicit `mark-gap` archives. Matching worker identities bind each capture/checkpoint pair. See [recovery procedures and limits](../skills/reconstruct-ply-scene/references/scene_recording.md).

Recording configuration and finalized step schemas remain at version 1 with additive fields; existing completed logs stay readable. Old incomplete intents lack enough information for automatic recovery and require explicit gap archival and verified history import. The recorder does not restart the simulator, restore external assets, or reconstruct unsaved physical motion.

There is currently no automatic watcher process. A future event subscriber can wrap the same recording API in a sidecar without moving the workflow or log format back into the skill.

## Compatibility contract

Existing CLI arguments, exit codes, Unix socket messages, builder functions, manifests, reports, and log formats are preserved. Tool-source hashes change when files or imports move. Historical files and hashes remain intact; new results record the new program provenance.

`skills/reconstruct-ply-scene/scripts/*.py` contains forwarding shims only, preserving legacy command paths and imports. They require an importable program package and no longer declare or install dependencies independently. New code uses the package API directly. The compatibility layer contains no algorithms, configuration, or templates.

Locate default JSON files with `ply-scene resource NAME`, copying them into the scene workspace for customization. Former skill-local JSON / HTML resources now belong to the package. Legacy source paths and PEP 723 launch behavior are no longer installation contracts; see [program environments](../skills/reconstruct-ply-scene/references/program.md).

The simulator, Blender, SAM, and gsplat retain their own Python / CUDA environments. For source mounts, add `src` to that process's `PYTHONPATH`; for wheel installations, install only the base package and reuse native runtime dependencies. The Python distribution contains no weights, datasets, keys, or scene-specific artifacts.

## Validation boundaries

Behavior tests cover the package and CLI directly; compatibility tests separately check that legacy entries reach the same implementation. Validate the built wheel outside the repository, confirming that base commands need no GPU dependencies and that default configuration and replay templates are included. Simulator state and physics contracts still require runtime measurements. CPU tests and successful packaging do not establish acceptance of a reconstructed scene.

## SimReady Rate

`simready_rate` audits version-bound, per-object evidence and writes JSON only. It reuses the official asset-report audit in `simready_scene`; actual simulation and geometry producers remain separate. A frozen, reference-reviewed target inventory includes absent objects and records authorized scope deferrals separately. Required checks depend on physical representation. The provisional 80% staged-release gate also requires all critical objects and scene conditions to pass. Test coverage is separate from passing-object fraction, and staged release never sets the legacy full-scene acceptance flag. Reports can be supplied incrementally after interruption; changed room inputs, criteria or evidence invalidate reuse. This evaluator does not infer omitted scan objects or automatically schedule physics runs.

The reconstruction skill now defaults to a rigid/articulated-only reporting projection and an agent-maintained [per-object ledger](../skills/reconstruct-ply-scene/references/rigid_readiness_ledger.md). The v1 evaluator's aggregate and release flag remain all-kind results; derive the separately named rigid summary from its audited object rows, preserving architecture/scene gates and deformable results. The CLI does not yet create the ledger, automatically invalidate dependencies, or support narrower cross-snapshot evidence reuse. The skill specifies how to maintain those records explicitly without misrepresenting existing tool behavior.
