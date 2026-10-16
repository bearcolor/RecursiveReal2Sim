"""Check resident transport and delta decisions without launching Isaac Sim."""

from copy import deepcopy
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest

from ply_scene_reconstructor.og_scene_manifest import plan_update
from ply_scene_reconstructor.og_scene_service import request, serve_requests


def scene():
    return {"entries": {name: {"config": {"name": name, "usd_path": "/assets/" + name + ".usd", "scale": 1},
                              "usd_sha256": "original", "position": [0, 0, 0], "orientation": [0, 0, 0, 1],
                              "joint_positions": None, "joint_position_rad": None, "preserve_admitted_center_of_mass": []}
                        for name in ("shelf", "cabinet", "stool")}, "materials": {"schema_version": 1, "overrides": []}}


class DeltaTests(unittest.TestCase):
    def test_pose_only_reuses_all_assets_and_metadata_does_not_reload(self):
        before = scene()
        after = deepcopy(before)
        after["entries"]["cabinet"]["position"] = [0, 2, 0]
        after["manifest_sha256"] = "changed evidence"
        plan = plan_update(before, after)
        self.assertEqual(plan["reposed"], ["cabinet"])
        self.assertEqual(plan["retained"], ["shelf", "stool"])
        self.assertEqual(plan["replaced"], [])

    def test_model_and_scale_replace_only_affected_objects(self):
        before = scene()
        after = deepcopy(before)
        after["entries"]["stool"]["config"]["usd_path"] = "/assets/round_stool_v2.usd"
        after["entries"]["shelf"]["config"]["scale"] = .95
        del after["entries"]["cabinet"]
        plan = plan_update(before, after)
        self.assertEqual(plan["replaced"], ["shelf", "stool"])
        self.assertEqual(plan["removed"], ["cabinet"])

    def test_shared_layer_cannot_be_changed_in_place(self):
        before = scene()
        after = deepcopy(before)
        after["entries"]["cabinet"]["usd_sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "versioned asset"):
            plan_update(before, after)

    def test_removed_material_parameter_restores_only_that_object(self):
        before = scene()
        before["materials"]["overrides"] = [{"object": "stool", "material": "Looks/cloth", "parameters": {
            "diffuse_tint": [1, .5, .5], "albedo_add": .1}}]
        after = deepcopy(before)
        del after["materials"]["overrides"][0]["parameters"]["albedo_add"]
        self.assertEqual(plan_update(before, after)["replaced"], ["stool"])
        after = deepcopy(before)
        after["materials"]["overrides"][0]["parameters"]["albedo_add"] = .2
        self.assertEqual(plan_update(before, after)["replaced"], [])


class TransportTests(unittest.TestCase):
    def test_disconnected_client_retains_completed_edit_without_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            endpoint = Path(directory) / "og.sock"
            entered, release = threading.Event(), threading.Event()
            calls = []

            def handle(payload):
                calls.append(payload["command"])
                if payload["command"] == "update":
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("Test did not release completed update")
                return {"calls": calls}

            server = threading.Thread(target=serve_requests, args=(endpoint, handle, {"test": True}), daemon=True)
            server.start()
            deadline = time.monotonic() + 5
            while not endpoint.with_suffix(".ready.json").exists():
                if time.monotonic() > deadline:
                    self.fail("Worker did not publish readiness")
                time.sleep(.01)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(str(endpoint))
                client.sendall(json.dumps({"command": "update"}).encode() + b"\n")
                self.assertTrue(entered.wait(5))
            release.set()
            self.assertEqual(request(endpoint, {"command": "status"})["calls"], ["update", "status"])
            request(endpoint, {"command": "shutdown"})
            server.join(timeout=5)
            self.assertFalse(server.is_alive())
            self.assertFalse(endpoint.exists())

    def test_multiple_requests_share_worker_state_and_shutdown_cleans_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            endpoint = Path(directory) / "og.sock"
            calls = []

            def handle(payload):
                calls.append(payload)
                return {"completed": len(calls), "state": [p["command"] for p in calls]}

            server = threading.Thread(target=serve_requests, args=(endpoint, handle, {"test": True}), daemon=True)
            server.start()
            deadline = time.monotonic() + 5
            while not endpoint.with_suffix(".ready.json").exists():
                if time.monotonic() > deadline:
                    self.fail("Worker did not publish readiness")
                time.sleep(.01)
            self.assertEqual(endpoint.stat().st_mode & 0o777, 0o600)
            for command in ("status", "update", "render", "render"):
                result = request(endpoint, {"command": command})
            self.assertEqual(result["state"], ["status", "update", "render", "render"])
            request(endpoint, {"command": "shutdown"})
            server.join(timeout=5)
            self.assertFalse(server.is_alive())
            self.assertFalse(endpoint.exists())
            self.assertFalse(endpoint.with_suffix(".ready.json").exists())

    def test_missing_worker_never_implicitly_launches_one(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                request(Path(directory) / "absent.sock", {"command": "status"})


if __name__ == "__main__":
    unittest.main()
