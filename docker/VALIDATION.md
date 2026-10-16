# Container validation — 2026-10-15

Test host: Linux x86_64, NVIDIA RTX 5090 Laptop GPU (24 GB), driver
580.178.04. Containers run as host UID/GID 1000 with normal Docker GPU access,
without privileged mode or a Docker socket. The simulator runtime is assembled
from the pinned official Isaac Sim 5.1.0 image using `runtime.Dockerfile`.

| Check | Result |
| --- | --- |
| Launcher and fresh-report handling | 10 unit tests passed |
| Existing CLI compatibility | 6 tests passed inside the public tools image |
| CPU dependency imports | NumPy, SciPy, USD and plyfile passed |
| Public source export and independent rebuild | Passed without access to the private development repository |
| Codex 0.163.0 inner sandbox | Command execution passed; writes outside the workspace and direct network access were denied |
| Isaac Sim physics and rendering | Three resets passed; a 0.2 m cube settled at z = 0.0999997 m each time; nonblank 640 × 480 frame |
| OmniGibson 3.9.3 / BDDL 3.7.0 | Native encrypted `bowl/kthvrl` loaded from a read-only authorized asset mount, fell from z = 0.98365 m to 0.03118 m, and rendered at 640 × 480 |

Machine-readable results are in `validation/`. Render filenames in those reports
refer to local test outputs; asset imagery and datasets are not distributed here.
The tests require a fresh positive report as well as a successful process exit:
Isaac's shutdown path can otherwise hide Python failures behind exit status zero.

The recipe fixes the tested PyArrow/NumPy compatibility, Isaac packaging-helper
replacement, and OmniGibson app-file permissions for host-mapped users. Codex's
supplied AppArmor and seccomp profiles allow its nested sandbox without disabling
the inner filesystem/network restrictions.

These are runtime smoke tests, not room SimReady acceptance, BDDL task completion,
or robot-control evaluation. Model API calls, interactive device login, a remote
WebRTC client and execution on a second physical server were not tested. SAM 3,
gsplat, Blender, validator environments, assets and account credentials remain
separate dependencies. Passing here does not establish compatibility with every
GPU, driver, kernel or future transitive dependency release.
