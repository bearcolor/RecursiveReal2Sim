"""Read native collision pieces with solver poses, without OmniGibson or setters."""
import itertools
import numpy as np


class NativeSupportSnapshot:
    def __init__(self, stage, tensor, body_paths, objects):
        from pxr import Usd, UsdGeom, UsdPhysics, UsdUtils, PhysicsSchemaTools
        from omni.physx import get_physx_cooking_interface
        from omni.physx.bindings._physx import PhysxCollisionRepresentationResult
        self.stage = stage
        self.objects = list(objects)
        roots = [o["path"] for o in objects]
        # Some legacy package manifests omit architecture from the asset list.
        # Preserve that geometry as explicit support objects rather than dropping it.
        for prim in stage.Traverse():
            if not prim.HasAPI(UsdPhysics.CollisionAPI):
                continue
            path = str(prim.GetPath())
            if any(path == r or path.startswith(r + "/") for r in roots):
                continue
            self.objects.append({"name": "unlisted:" + path, "path": path})
            roots.append(path)
        self.paths = body_paths
        self.pieces, self.issues, self.bodies = [], [], []
        self.cache = UsdGeom.XformCache()
        self.authored = {p: np.asarray(self.cache.GetLocalToWorldTransform(stage.GetPrimAtPath(p)))
                         for p in body_paths}
        stage_id = UsdUtils.StageCache.Get().GetId(stage).ToLongInt()
        for entry in self.objects:
            oid, root_path = entry["name"], entry["path"]
            root = stage.GetPrimAtPath(root_path)
            if not root:
                self.issues.append({"object": oid, "reason": "missing_root"})
                continue
            for prim in Usd.PrimRange(root):
                path = str(prim.GetPath())
                if prim.HasAPI(UsdPhysics.RigidBodyAPI):
                    rb = UsdPhysics.RigidBodyAPI(prim)
                    self.bodies.append({"path": path, "object": oid,
                        "enabled": rb.GetRigidBodyEnabledAttr().Get() is not False,
                        "kinematic": rb.GetKinematicEnabledAttr().Get() is True,
                        "disable_gravity": prim.GetAttribute("physxRigidBody:disableGravity").Get() is True})
                if not prim.HasAPI(UsdPhysics.CollisionAPI):
                    continue
                if UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get() is False:
                    continue
                # Longest matching body wins regardless of native view ordering.
                candidates = [p for p in body_paths if path == p or path.startswith(p + "/")]
                active_parent = max(candidates, key=len) if candidates else None
                matrix = np.asarray(self.cache.GetLocalToWorldTransform(prim))
                local, mode = [], prim.GetTypeName()
                if prim.IsA(UsdGeom.Cube):
                    size = float(UsdGeom.Cube(prim).GetSizeAttr().Get())
                    local = [np.asarray(list(itertools.product([-.5, .5], repeat=3))) * size]
                elif prim.IsA(UsdGeom.Mesh):
                    mode = UsdPhysics.MeshCollisionAPI(prim).GetApproximationAttr().Get()
                    if mode in ("convexHull", "convexDecomposition"):
                        def cooked(result, hulls):
                            if result != PhysxCollisionRepresentationResult.RESULT_VALID:
                                raise RuntimeError(("Native cooking failed", path, result))
                            local.extend(np.asarray([[v.x, v.y, v.z] for v in hull.vertices])
                                         for hull in hulls)
                        get_physx_cooking_interface().request_convex_collision_representation(
                            stage_id=stage_id, collision_prim_id=PhysicsSchemaTools.sdfPathToInt(path),
                            run_asynchronously=False, on_result=cooked)
                    elif mode == "boundingCube":
                        points = np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get())
                        local = [np.asarray(list(itertools.product(*zip(points.min(0), points.max(0)))))]
                if not local:
                    self.issues.append({"object": oid, "collider": path,
                                        "reason": "unsupported_collision_representation",
                                        "representation": mode})
                for i, points in enumerate(local):
                    self.pieces.append({"object": oid, "id": f"{path}#{i}",
                        "representation": mode, "link": active_parent or root_path,
                        "body": active_parent, "matrix": matrix, "points": points})
        # This PhysX GPU API supports rigid body filters, not arbitrary static
        # collider paths. Net forces include static contacts; name static supports
        # separately using actual cooked geometry, never a zeroed filter column.
        # Rigid pose views also include bodies whose package never enabled
        # contact reporting. These are not valid filter patterns in PhysX.
        # Keep their geometry and mark the missing evidence explicitly.
        sensors = []
        for path in body_paths:
            if "PhysxContactReportAPI" in stage.GetPrimAtPath(path).GetAppliedSchemas():
                sensors.append(path)
            else:
                self.issues.append({"body": path, "reason": "native_contact_reporting_not_enabled"})
        self.contacts = None
        if sensors:
            self.contacts = tensor.create_rigid_contact_view(
                sensors, [sensors for _ in sensors], max_contact_data_count=32768)
            if set(self.contacts.sensor_paths) != set(sensors):
                raise RuntimeError("Contact sensor coverage differs from requested reporting bodies")

    def contact_forces(self, dt):
        if self.contacts is None:
            return np.empty((0, 0, 3)), np.empty((0, 3))
        return (self.contacts.get_contact_force_matrix(dt).detach().cpu().numpy().copy(),
                self.contacts.get_net_contact_forces(dt).detach().cpu().numpy().copy())

    def capture(self, poses, source):
        from pxr import Gf
        live = {}
        for p, pose in zip(self.paths, poses):
            authored = Gf.Matrix4d(self.authored[p].tolist())
            residual = authored * authored.RemoveScaleShear().GetInverse()
            rotation = Gf.Matrix4d().SetRotate(Gf.Quatd(float(pose[6]), Gf.Vec3d(*map(float, pose[3:6]))))
            rotation.SetTranslateOnly(Gf.Vec3d(*map(float, pose[:3])))
            live[p] = np.asarray(residual * rotation)
        objects = {o["name"]: {"id": o["name"], "prim_path": o["path"], "pieces": []}
                   for o in self.objects}
        for part in self.pieces:
            matrix = part["matrix"]
            if part["body"]:
                matrix = matrix @ np.linalg.inv(self.authored[part["body"]]) @ live[part["body"]]
            points = (np.c_[part["points"], np.ones(len(part["points"]))] @ matrix)[:, :3]
            objects[part["object"]]["pieces"].append({
                "id": part["id"], "link": part["link"], "representation": part["representation"],
                "vertices_world_m": points.tolist()})
        return {"schema_version": 1, "units": "meters", "up_axis": "Z",
                "source": source, "objects": list(objects.values()), "coverage_issues": self.issues,
                "bodies": self.bodies,
                "contact_sensor_paths": list(self.contacts.sensor_paths) if self.contacts else [],
                "contact_filter_paths": self.contacts.filter_paths if self.contacts else [],
                "force_scope": "Only bodies with native contact reporting enabled. Pairwise forces among these bodies; net forces include static contacts. Missing reporting bodies are coverage issues, never zero-force passes. Static support identity requires cooked and visible geometry checks."}

    def close(self):
        self.contacts = None
