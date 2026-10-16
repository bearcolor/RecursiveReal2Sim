"""Run with `codex sandbox -- python ...`; no account or model call is needed."""
import errno
import json
from pathlib import Path
import socket

# /state is writable by the container user outside the inner sandbox.
target = Path("/state/codex-sandbox-write-check")
try:
    target.write_text("unexpected write\n")
except OSError as exc:
    assert exc.errno in (errno.EPERM, errno.EACCES, errno.EROFS), exc
else:
    target.unlink()
    raise AssertionError("Sandbox allowed a write outside the workspace")

try:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.settimeout(3)
        connection.connect(("1.1.1.1", 443))
except OSError as exc:
    assert exc.errno in (errno.EPERM, errno.EACCES, errno.ENETUNREACH), exc
else:
    raise AssertionError("Sandbox allowed direct network access")

print(json.dumps({"passed": True, "shell_execution": True,
                  "outside_workspace_write_denied": True, "direct_network_denied": True}))
