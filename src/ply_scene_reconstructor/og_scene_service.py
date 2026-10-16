"""Keep OmniGibson and its scene resident; process local requests serially on the simulator's main thread."""

import argparse
import json
import os
from pathlib import Path
import runpy
import socket
import sys
import time
import uuid


def request(socket_path, payload, timeout=600):
    """No implicit startup, retries or replay: a timeout leaves the request's outcome unknown."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(socket_path))
        client.sendall(json.dumps(payload).encode() + b"\n")
        with client.makefile("rb") as stream:
            response = stream.readline()
        if not response:
            raise RuntimeError("Resident worker disconnected before acknowledging the request; inspect its log before retrying")
        return json.loads(response)


def serve_requests(socket_path, handle, ready, owner_uid=None):
    """A failed command terminates the worker, so a partially edited scene cannot produce subsequent captures."""
    socket_path = Path(socket_path)
    ready_path = socket_path.with_suffix(".ready.json")
    if socket_path.exists() or ready_path.exists():
        raise FileExistsError(f"Worker endpoint already exists: {socket_path}; check its process before removing stale files")
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(socket_path))
        os.chmod(socket_path, 0o600)
        if owner_uid is not None:
            os.chown(socket_path, owner_uid, -1)
        server.listen()
        ready_path.write_text(json.dumps(ready, indent=2) + "\n")
        print(json.dumps({"ready": True, **ready}), flush=True)
        try:
            while True:
                connection, _ = server.accept()
                with connection, connection.makefile("rb") as stream:
                    payload = json.loads(stream.readline())
                    response = handle(payload)
                    try:
                        connection.sendall(json.dumps(response).encode() + b"\n")
                    except (BrokenPipeError, ConnectionResetError):
                        # The command succeeded; a cancelled client must not discard the resident scene or replay the edit.
                        print(json.dumps({"command_completed": payload["command"], "reply_delivered": False,
                                          "reason": "client_disconnected"}), flush=True)
                if payload["command"] == "shutdown":
                    break
        finally:
            socket_path.unlink()
            ready_path.unlink()


class SceneWorker:
    def __init__(self, builder_path, scene_dir):
        started = time.monotonic()
        self.builder_path = Path(builder_path).resolve()
        sys.path.insert(0, str(self.builder_path.parent))
        self.builder = runpy.run_path(str(self.builder_path))
        self.env = self.builder["build_scene"](Path(scene_dir).resolve())
        self.session_id = uuid.uuid4().hex
        self.revision = 0
        self.started = started
        self.load_seconds = time.monotonic() - started
        self.render_requests = 0

    def status(self):
        return {"session_id": self.session_id, "pid": os.getpid(), "revision": self.revision,
                "scene_builder": str(self.builder_path), "initial_load_seconds": self.load_seconds,
                "uptime_seconds": time.monotonic() - self.started, "render_requests": self.render_requests,
                "scene_objects": len(self.env.scene.objects), **self.builder["describe_scene"](self.env)}

    def handle(self, payload):
        command = payload["command"]
        if command in {"status", "shutdown"}:
            return self.status()
        if command == "render":
            from .render_og_views import render_views
            result = render_views(self.env, payload["cameras"], payload["output"], payload.get("warmup", 32), self.status())
            self.render_requests += 1
            return result
        if command == "update":
            started = time.monotonic()
            report = self.builder["update_scene"](self.env, Path(payload["scene_dir"]).resolve())
            self.revision += 1
            return {**self.status(), "update_seconds": time.monotonic() - started, "changes": report}
        if command == "check_placement":
            from .check_scene_placement import write_check
            return write_check(self.env, payload["output"], payload["settings"], self.status())
        if command == "settle_preview":
            from .settle_scene import settle
            return settle(self.env, payload["query"], payload["output"], self.status())
        if command == "export":
            from .export_isaac_scene import export_scene
            import omnigibson as og
            og.sim.update_handles()
            output = Path(payload["output"])
            report = export_scene(self.env, output)
            (output / "resident_source.json").write_text(json.dumps(self.status(), indent=2) + "\n")
            (output / "delivery_status.json").write_text(json.dumps({**self.status(), "acceptance_pass": False,
                                                                    "full_scene_physics_pass": False}, indent=2) + "\n")
            return {**self.status(), "output": str(output), "exported_objects": len(report["objects"])}
        raise ValueError(f"Unknown worker command: {command}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["serve", "status", "update", "export", "shutdown"])
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--scene-builder", type=Path)
    parser.add_argument("--scene-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--owner-uid", type=int, help="Container launchers may assign the socket to the host user's UID")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    if args.command == "serve":
        if args.scene_builder is None or args.scene_dir is None:
            parser.error("serve requires --scene-builder and --scene-dir")
        # Reject duplicate endpoints before initializing the expensive simulator.
        if args.socket.exists() or args.socket.with_suffix(".ready.json").exists():
            raise FileExistsError(args.socket)
        worker = SceneWorker(args.scene_builder, args.scene_dir)
        serve_requests(args.socket, worker.handle, worker.status(), args.owner_uid)
        import omnigibson as og
        og.shutdown()
        return
    if args.command == "update" and args.scene_dir is None:
        parser.error("update requires --scene-dir")
    if args.command == "export" and args.output is None:
        parser.error("export requires --output")
    payload = {"command": args.command}
    for name in ("scene_dir", "output"):
        if getattr(args, name) is not None:
            payload[name] = str(getattr(args, name).resolve())
    print(json.dumps(request(args.socket, payload, args.timeout), indent=2))


if __name__ == "__main__":
    main()
