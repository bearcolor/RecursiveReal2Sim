# Native cloth and cushion conversion

The `deformable-asset` command separates physical adaptation from appearance editing. BEHAVIOR category names do not change the default rigid representation. The skill routes thin textile surfaces to particle cloth and closed cushions to a volumetric soft body; the program prepares, authors, and tests the selected mesh.

Read the [workflow and commands](../skills/reconstruct-ply-scene/references/deformable_assets.md) before conversion. Preparation uses a CPU environment with `.[deformable]`; build and validation use Isaac Sim 5.1 Python with this package on `PYTHONPATH`. The adapter currently uses upstream-deprecated PhysX 107.3 helpers.

## What is reusable

- The selected native geometry, material resources, source identity, and documented geometry adaptation.
- A portable USD package with explicit metric scale and estimated physics parameters.
- A versioned validator that measures live solver state and visible geometry, keeps trajectories and frames, and binds results to package and runtime hashes.

A different scale, mesh, physical parameter set, or runtime needs a new validation. Inserting a passing asset into a new room still requires actual support, neighbor, manipulation, reset, and delivery checks. Stage-wide readback settings must be validated with the rest of the scene. No isolated report grants whole-scene admission.

## Validation scope

Development uses native `bath_towel/thmepr` and `pillow/gqsmrz`. The towel retains an explicitly selected connected native facing surface and material; the cushion retains its native closed render mesh with a tetrahedral simulation embedding. The test fixtures are diagnostic supports, not reconstructed objects or permitted substitutes for library furniture.

The towel falls over a support. The cushion settles before receiving a 1 kg load, which must remain upright and supported by the visible cushion. Tests distinguish a rigid fall from deformation and a solver update from visible-mesh motion. The target receives no pose, velocity, or particle writes during a trial. Contact checks sample vertices; they do not establish continuous collision safety.

These are selected development examples, not a benchmark of all BEHAVIOR textiles or calibrated material properties. Whole-scene SimReady, cloth manipulation, native OmniGibson task states, multi-panel garments, and attached upholstery remain outside the demonstrated scope. Native assets and dataset keys are not distributed in this repository.

## Recorded development examples

Two completed fresh-process loads per asset, with two trials each, pass the scoped probes at 120 Hz. The towel runs for 60 seconds per trial; the cushion runs for 20 seconds. Across the four completed trials per asset, the maximum final-window sample motion is 4.37 mm for the towel and 0 mm for the sleeping cushion; sampled support penetration is zero. The cushion's rigid-aligned load response is 2.38–2.40 mm, with a final volume ratio of 0.989. Motion is sampled every 0.1 seconds in the final five seconds, not continuously.

Earlier preparation and worker-shutdown failures are retained in the [measurement archive](https://github.com/xuao575/ply-scene-reconstructor-latex/blob/codex/deformable-assets/sources/deformable-assets-20261014.json); they are not counted as completed trials. The released CLI isolates the runtime and exits after stopping physics and flushing evidence to avoid an upstream Kit teardown crash. This does not establish safe in-process embedding. The CPU regression suite passes 187 tests, including 11 geometry/probe invariants for this module.
