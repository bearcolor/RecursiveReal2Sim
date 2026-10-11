"""Run explicitly with Isaac Sim's Python and OmniGibson installed; no licensed object assets or rendering needed."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"))
import omnigibson as og
from omnigibson.macros import gm
from check_scene_placement import write_check
from settle_scene import settle

gm.ENABLE_OBJECT_STATES = False
gm.ENABLE_TRANSITION_RULES = False
gm.ENABLE_FLATCACHE = True
output = Path(sys.argv[1])
output.mkdir(parents=True, exist_ok=False)
env = og.Environment(configs={"scene": {"type": "Scene", "use_floor_plane": False, "use_skybox": False}, "objects": [
    {"type": "PrimitiveObject", "name": "table", "primitive_type": "Cube", "size": 1., "scale": [2, 2, .2],
     "position": [0, 0, .5], "fixed_base": True, "abilities": {}, "include_default_states": False},
    {"type": "PrimitiveObject", "name": "prop", "primitive_type": "Cube", "size": .1,
     "position": [0, 0, .72], "mass": .1, "abilities": {}, "include_default_states": False},
    {"type": "PrimitiveObject", "name": "ring", "primitive_type": "Torus", "size": 1.,
     "position": [4, 0, 1], "fixed_base": True, "abilities": {}, "include_default_states": False},
    {"type": "PrimitiveObject", "name": "inside_ring", "primitive_type": "Cube", "size": .05,
     "position": [4, 0, 1], "fixed_base": True, "abilities": {}, "include_default_states": False}]})
prop = env.scene.object_registry("name", "prop")
import torch
from pxr import UsdPhysics
og.sim.stop()
with og.sim.editing_usd():
    for name, approximation in [("prop", "convexHull"), ("ring", "convexDecomposition")]:
        for link in env.scene.object_registry("name", name).links.values():
            for mesh in link.collision_meshes.values():
                UsdPhysics.MeshCollisionAPI(mesh.prim).GetApproximationAttr().Set(approximation)
og.sim.play()
og.sim.step_physics()
prop.set_position_orientation(position=torch.tensor([0., 0., .72]))
prop.set_linear_velocity(torch.zeros(3))
source = {"fixture": "table_and_dynamic_box", "simready_status": "diagnostic_fixture_not_admitted"}
initial = write_check(env, output / "clear", {}, source)
assert initial["collision_proxy_check_pass"], initial
geometry = json.loads((output / "clear/collision_snapshot.json").read_text())
assert len(next(obj for obj in geometry["objects"] if obj["id"] == "ring")["pieces"]) > 1
query = {"schema_version": 1, "objects": [{"id": "prop", "support_id": "table", "max_drop_m": .15,
                                          "max_horizontal_m": .03, "max_rotation_deg": 10}]}
result = settle(env, query, output / "settle", source)
assert result["settling_pass"], result
assert abs(prop.get_position_orientation()[0][2].item() - .72) < 1e-5
assert float(prop.get_linear_velocity().norm()) < 1e-5
assert .64 < result["after"]["prop"]["position"][2] < .66, result["after"]
prop.set_position_orientation(position=torch.tensor([0., 0., .60]))
hit = write_check(env, output / "penetrating", {}, source)
assert not hit["collision_proxy_check_pass"] and abs(hit["pairs"][0]["max_piece_penetration_m"] - .05) < .003, hit
blocked = settle(env, query, output / "blocked", source)
assert not blocked["settling_pass"] and not blocked["physics_stepped"], blocked
query["objects"][0]["id"], query["objects"][0]["support_id"] = "table", "prop"
try:
    settle(env, query, output / "fixed_rejected", source)
except ValueError as error:
    assert "unanchored" in str(error), error
else:
    raise AssertionError("Fixed-base object was accepted for settling")
query["objects"][0]["id"], query["objects"][0]["support_id"] = "prop", "table"
prop.set_position_orientation(position=torch.tensor([1.5, 0., .72]))
missed = settle(env, query, output / "missed_support", source)
assert not missed["settling_pass"] and not missed["objects"]["prop"]["expected_support_contact"]
assert abs(prop.get_position_orientation()[0][0].item() - 1.5) < 1e-5
(output / "success.json").write_text(json.dumps({"cooked_collision": True, "gravity_settling": True,
    "scene_restored": True, "initial_penetration_rejected": True, "fixed_object_rejected": True,
    "convex_decomposition_cavity_preserved": True, "missed_support_rejected": True}, indent=2))
og.shutdown()
