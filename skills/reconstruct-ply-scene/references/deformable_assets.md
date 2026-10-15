# Reusable deformable assets

Use `ply-scene deformable-asset` instead of writing a new physics conversion for each room. The program owns conversion and test code; this reference owns route selection and interpretation. Read [cloth acceptance](cloth_simulation.md) for practical residual-motion criteria.

## Select the physical representation

Inspect the selected native mesh, dimensions, topology, material binding, and intended interaction before conversion. BEHAVIOR's `DatasetObject` defaults to `PrimType.RIGID`; a pillow that falls as a rigid object has not demonstrated compression.

| Object | Route | Initial supported geometry |
| --- | --- | --- |
| Towel, thin cloth | `cloth` | One connected triangular sheet; optionally extract a facing surface from an approximately flat native solid textile |
| Filled pillow, cushion | `volume` | One connected, consistently oriented, closed surface after welding coincident seam vertices |
| Garment with multiple panels, upholstery attached to a frame | Explicit mesh preparation first | Preserve seams and real attachments; do not automatically flatten, merge panels, or soften the entire rigid assembly |

The cloth route keeps an adapted native visible surface, its UVs, and material. It uses that same mesh for simulation and rendering, avoiding an unconnected visual proxy. Facing-surface extraction is an explicit geometry edit for approximately flat textiles, not an automatic clothing converter. It restores enclosed steep-wrinkle patches using original faces; inspect boundary components, removed underside/thickness, and silhouette. The volume route retains the native render mesh and uses PhysX's tetrahedral embedding. A filled cushion must not collapse into a zero-pressure sheet.

## Prepare, build, test, then integrate

1. Decode the chosen local asset using `decode-asset`; never put the dataset key or decoded assets in Git. Select its visible mesh path explicitly. Record category/model, any geometry edits, and physical scale.
2. Run `prepare` in a CPU environment with the program's `deformable` dependencies. It creates a new package, normalizes the selected geometry, preserves the native material resources, and rejects unsupported topology. Provide the local OmniGibson material directory when its MDL modules are required.
3. Review or edit the new package's `config.json` before building (cloth spring/contact settings or cushion modulus, Poisson ratio, density through mass, and collision resolution). Run `build` with Isaac Sim 5.1's Python. This versioned backend authors cloth or FEM soft-body physics. Parameters are engineering estimates, not measured textile properties or native BEHAVIOR defaults. Inspect the saved configuration; changing scale, mass, stiffness, collision offsets, or runtime requires a new test.
4. Run `validate` in a fresh Isaac process. It loads only the package and runs repeated gravity/contact/shape-response trials with live solver measurements. The fixtures are diagnostic supports, not substitutes for scene assets. Require both a zero process exit code and passing probes; a saved report alone does not establish successful completion. Inspect the rendered sequence and reports. Run a second fresh process for reload evidence; bind results to the exact package fingerprint and protocol.
5. Insert the asset into a copy of the room. Remap its particle-system simulation owner to the room's physics scene, preserve real anchors, and keep dynamic neighbors dynamic. Test natural settling, draping/compression, required interaction, collision response, and reset with actual supports and surrounding objects. Verify export/reload and visual fidelity in the delivery runtime.

The tested standalone adapter uses GPU dynamics with explicit solver-to-USD readback. It does not use the direct-GPU tensor pipeline:
that configuration can leave the native visible mesh stale while solver particles move. Call
`deformable_runtime.configure_readback(sim)` before initializing physics in this adapter; it changes stage-wide settings, so recheck
the rest of the room. It enables position/velocity and particle readback and disables Fabric. The validator records updated solver
channels and separately checks visible motion. Do not infer deformation from an unchanged authored `points` array or a rigid fall.
When embedding into a different OmniGibson/Fabric runtime, validate its synchronization path separately instead of copying a passing report.

```bash
ply-scene deformable-asset prepare --source decoded.usda --mesh /MODEL/base_link/visuals/MESH \
  --asset-id bath_towel/MODEL --mode cloth --surface-axis z --mass 0.3 \
  --mdl-directory /path/to/omnigibson/materials --output /local/assets/towel

# For a pillow: --mode volume, omit --surface-axis, specify its estimated mass.
# Run the following with Isaac Sim 5.1 python.sh and the program on PYTHONPATH:
python -m ply_scene_reconstructor deformable-asset build --package /local/assets/towel
python -m ply_scene_reconstructor deformable-asset validate --package /local/assets/towel \
  --output /local/tests/towel-run1 --seconds 60 --repeats 2
```

`inspect --source ... --mesh ...` reports topology without changing the input. `prepare --scale X Y Z` bakes an explicit positive scale before physics generation. An existing package is never overwritten. Do not scale a cached physical asset later and keep its old acceptance result.

## Evidence and reuse boundary

Store the source fingerprint, mesh path, selected faces, transform, resource hashes, physics configuration, runtime version, and live trajectories with the conversion. The package fingerprint changes when any packaged file changes. Keep validation outputs outside the package so recording another trial does not invalidate its identity.

The current standard fixtures target roughly room-scale towels and cushions: a 0.16 x 0.8 x 0.45 m cloth support and a
1 kg, 0.3 x 0.3 x 0.04 m cushion load, released at 5 s from a 0.22 m center height. Only that load receives a controlled
release pose and a 0.01 m/s downward wake-up; the target receives no pose, velocity, or particle resets during a trial.
The load must remain centered, upright, and above the floor to count as sustained compression. Adapt the test fixture before
using it on incompatible dimensions; these fixture limits are not a general material benchmark. Contact checks use particle or
collision-mesh vertices, not exterior FEM grid nodes. They do not cover all triangles, self-intersections, or continuous trajectories.
The report also checks visible floor penetration and the gap between the load and the native cushion surface. The default duration
is 60 s; a shorter run can legitimately fail to settle. Motion percentiles aggregate vertex--sample pairs over the final five seconds;
the maximum covers every sampled pair. Speed peaks are reported without a universal veto.

Distinguish `prepared`, `physics_authored`, and isolated probe results. `full_scene_simready_pass` remains false in the asset test. Existing rigid-body admission cannot certify deformable behavior; keep scene admission pending until the scene-specific deformable evidence is reviewed. A drop proves gravity response, not grasping; a load probe proves a limited compression response, not a measured material law. Small sampled residual motion does not prove continuous collision safety or absence of visible jitter.

`build` and `validate` own a dedicated worker process. Isaac Sim 5.1 was observed crashing both during particle-cloth stage closure and during Python finalization after Kit shutdown. After stopping physics and releasing capture/tensor resources, the validator flushes all evidence and exits with the operation status; the OS reclaims remaining native/GPU resources. It deliberately skips Kit stage teardown. Failed probes and exceptions return nonzero. This is a process-isolation workaround, not a repair of the upstream shutdown defect; never call this CLI entry point inside an existing scene service.

The first backend targets Isaac Sim 5.1 / Omni Physics 107.3. Its particle-cloth and legacy FEM helpers are deprecated upstream; runtime migration needs a separate adapter and rerun of the tests. This module does not claim automatic conversion of every BEHAVIOR asset or native OmniGibson task/cloth-state compatibility.

Primary references: [OmniGibson DatasetObject](https://behavior.stanford.edu/reference/objects/dataset_object.html), [ClothPrim](https://behavior.stanford.edu/reference/prims/cloth_prim.html), and [Omni Physics 107.3 API](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/107.3/extensions/runtime/source/omni.physx/docs/api/python.html).
