# Simple Cloth Simulation and Practical Acceptance

Read this when configuring or reviewing clothes, towels, blankets, curtains, or other deforming textiles. This is the project's practical engineering criterion, not an NVIDIA certification or a claim that BEHAVIOR defaults have been validated. It supplements [gravity and cloth acceptance](simready.md#mandatory-gravity-settling-and-cloth-draping).

## Current textile scope

Focus reconstruction effort on rigid objects. For the current phase:

- **Include bedding and curtains.** Simulate sheets and blankets as cloth, pillows and mattresses as volumetric soft bodies where appropriate, and curtains as cloth with their actual rail/rod attachments. Preserve and reuse working implementations rather than restarting them. Inclusion or an existing implementation does not establish acceptance; retain pending settling, interaction, reset, or delivery checks.
- **Defer other hanging or draped textiles.** Skip hook-supported towels/clothes, clothes hanging on doors, and garments draped over chair backs or other furniture. Do not start asset modeling, attachment fitting, or cloth tuning for these objects. Keep the rigid hook, door, chair, or other support as part of the normal reconstruction. The curtain exception is intentional; it does not reopen arbitrary hanging garments.
- **Record the scope decision by object ID.** Retain the source observation, support, and reason in the inventory and deferred-issue log. These are intentionally omitted objects, not unknown objects, completed reconstructions, or physics passes. Do not substitute rigid cloth, frozen drapes, or simple geometry. Only an explicit scope change reopens their reconstruction; an unmatched SAM instance alone does not.
- **Apply the change through normal versioning.** For an existing scene, preserve historical versions, assets, and evidence. At its next authorized reconstruction iteration, omit the deferred textile from the new active composition and remove only its obsolete physics bindings/constraints, preserving the supporting rigid object and its mechanisms. Update inventory, acceptance contract, recording, and affected validation evidence. Do not merely hide its render mesh while leaving an invisible collider or active cloth solver behind.
- **Report omissions honestly.** Retain original PLY references, raw RGB/SAM scores, and unmatched detections. Annotate the known scope deferrals separately and keep them out of the active repair queue. Do not edit images, thresholds, counts, or pass flags to conceal them. Report physics acceptance for the declared delivered inventory separately from full-reference visual coverage; a scoped reconstruction cannot claim every scanned object was rebuilt. All objects actually present still require their applicable physics checks.

These are temporary project priorities, not a claim that bedding or curtains are universally easy, or that hanging-cloth simulation is unsupported. Historical garment experiments below remain evidence, not instructions to resume deferred work.

## Prefer a simple implementation

- Keep a compatible, working simulator and use its existing cloth/deformable APIs. Record the runtime version and distinguish backend API availability from successful BEHAVIOR asset loading. A loader failure before simulation provides no evidence about native cloth jitter. Do not change simulator versions merely to chase residual micro-motion.
- Preserve the visible asset and record its origin: native BEHAVIOR model ID, edited native asset, or evidence-supported custom geometry. A custom simulation mesh does not make a garment a BEHAVIOR native asset; using PhysX APIs does not make its parameters native defaults. Follow the existing [asset rules](assets.md#object-identity-and-modeling-boundaries).
- When a detailed or solidified render mesh is unsuitable for simulation, prepare a simpler triangulated surface and bind the render vertices to it. For a mesh with verified paired inner/outer layers representing thickness, a single midsurface can avoid simulating both render layers. Preserve real seams, openings, folds, and distinct garment panels; do not merge unrelated opposing surfaces. Use existing mesh scripts or Blender only as needed.
- A barycentric binding with local offsets can preserve render detail and thickness. Verify the rest shape and the deformed visible surface, then connect the binding to live rendering and preserve it through export/reload. Computing a final skinned mesh offline alone does not complete this integration.
- Use physical scale, mass distributed over surface area, gravity, real support colliders, and suitable self-collision. Inspect particle spacing, cloth thickness, and both particle-particle and particle-support offsets; their meanings differ. Keep supporting furniture dynamic unless it has a genuine anchor. Add pins only at actual attachments; never freeze cloth or reset particle poses/velocities to disguise instability.
- Begin with one cloth object and its actual supports to diagnose geometry and contacts. Then verify the implementation in the complete scene. Increase mesh resolution, solver iterations, or damping only to address an observed defect. Once the applicable criteria below are met, stop parameter sweeps and proceed with integration.

## Practical acceptance

For ordinary room reconstruction, accept small, bounded residual motion, transient particle-speed peaks, and minor localized cloth interpenetration when all applicable conditions hold:

- **Appearance:** the cloth deforms and drapes naturally, with no distracting persistent vibration at the intended viewing distance and playback rate. Review a short rendered sequence; a still image cannot establish absence of jitter.
- **Placement and contact:** it retains the intended support and acceptable shape, without continuing to creep, float, or fall through supports. Small, localized overlap between cloth layers or at a cloth/support contact may remain when it does not materially spoil the drape or impair the intended interaction. Check the visible surface as well as the simulation proxy; a nonzero signed distance alone is not an automatic cloth failure.
- **Interaction:** required manipulation or a controlled perturbation produces a plausible response, without explosive motion, sustained growth of oscillation, or abnormal displacement/ejection of neighboring objects. Cloth manipulation or force-sensitive tasks may need stricter task-specific criteria.
- **Reset and delivery:** repeated resets produce acceptable behavior; identical particle trajectories are not required. The complete scene and standalone package must retain cloth physics, live visual deformation, and required interactions after reload.

Record particle displacement statistics over a sustained interval, drift, speeds, contact error, and affected-neighbor motion. Treat a maximum speed peak as a diagnostic to inspect its location, persistence, displacement, and contact effects, not as a universal veto. Do not equate displacement between 0.1-second samples with the full vibration amplitude: finer sampling or rendered playback is needed when intervening motion matters. Read live solver/tensor states; stale authored USD points cannot prove settling.

### Minor interpenetration and stopping criteria

Zero penetration is not required for included room textiles, including bedding and curtains. Review the depth, affected area, location, persistence, object scale, and visible effect together. Inspect ordinary room views plus a local diagnostic; do not hide a defect by choosing a distant camera. Record approximate depth/extent, relevant views, and the reason for accepting the residual. A single maximum depth or percentage is a diagnostic, not a universal pass/fail rule.

Continue repairing broad or visually disruptive intersections, cloth passing through a support, loss of support, progressive sinking, solver instability, or interference with required motion/manipulation. Do not freeze cloth, disable collision, alter reference imagery, or omit required interactions to conceal these problems. Once the practical criteria are met, stop parameter sweeps aimed only at removing slight overlap and proceed to remaining integration, reset, and delivery checks.

Use a declared duration, sample interval, and tolerances appropriate to object scale and intended use. The scene-0000 diagnostic below used two 60-second trials, a final 5-second measurement window, 0.1-second sampling, displacement limits of 2 mm at the 95th percentile and 5 mm maximum, and a 3 mm contact tolerance. These are a documented example, not mandatory values for every textile. Its earlier 0.05 m/s maximum-speed cutoff was a project heuristic and is no longer an automatic failure criterion for room cloth.

When a user accepts a revised criterion, record that decision separately and retain the original measurements and historical test outcomes. Do not rewrite an old failed gate as a preregistered pass. Apply a user-authorized criterion change through a new documented assessment, retaining measured residuals and the previous outcome. Separate acceptance of residual motion or minor interpenetration from unperformed rendering, interaction, or delivery checks. This cloth-specific criterion does not relax RGB/SAM gates, rigid-body checks, or asset provenance requirements.

## Observed scene-0000 example

The October 14, 2026 isolated diagnostic used a self-authored v018 garment and an adapted BEHAVIOR `lxmgbs` chair in Isaac Sim 5.1. It retained 15,714 render vertices and prepared an offline visual binding while reducing the earlier 31,219-vertex simulation mesh to a 3,969-vertex midsurface. Gravity was 9.81 m/s², the time step was 1/120 s, and the garment had no pins, pose locks, or runtime particle position/velocity setters. Material parameters were estimates, not measured fabric properties or BEHAVIOR defaults.

| Measurement | Trial 1 | Trial 2 |
| --- | ---: | ---: |
| Maximum displacement between 0.1 s samples, at 55–60 s | 2.990 mm | 2.399 mm |
| Maximum sampled live particle speed, at 55–60 s | 0.118 m/s | 0.186 m/s |
| Maximum sampled visual penetration at the final state | 0.980 mm | 0.846 mm |

Both trials met the declared sampled-displacement and final contact checks but exceeded the former speed cutoff. Longer settling did not eliminate the peaks. The user accepted this level of residual motion and the practical criterion above; further tuning solely to eliminate peaks is unnecessary. Final-state penetration checks do not prove collision safety throughout the trajectory. This experiment did not validate BEHAVIOR native cloth defaults, live visual binding, complete-scene interactions, or export/reload. Keep those scopes explicit rather than claiming whole-scene SimReady.

Locate the evidence in the scene workspace under `physics/serial_simready_audit_20261013/simple_cloth_v042_50_combined_review.json`, with its runtime and geometry reports. Keep scene data, experiment scripts, and detailed parameter histories in that workspace, not in the distributed skill.
