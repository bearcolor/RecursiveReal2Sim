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

## 2026-10-16 input bundle

The bundle adds seven supplied reusable modules and `19F_gaussian.ply` to the
existing environment. All 973 payload files were compared byte-for-byte with
their supplied sources using SHA256. Each of the seven primary USD files opened
inside an isolated tools container; dependency discovery found no unresolved
references. All six URDF files resolved their mesh references from the bundled
directory. Asset USD hashes also matched the supplied `SIMREADY_REPORT.json`.
The PLY was memory-mapped successfully: all 8,685,511 vertices and their 14 float
properties were finite. Historical benchmark scratch stages under `reports/`
contain original host paths and are preserved as records, not counted as portable
entry points. The primary assets have no such unresolved dependencies.

This update checks input integrity and portability. The supplied asset physics
reports are retained unchanged; their physical experiments were not repeated by
the packaging task. The new office reference has not been reconstructed here.

## 2026-10-17 Vast SSH compatibility

The 2026.10.16 tools image reproduced the reported exit code 2 when `/bin/sh`
appended to `~/.bashrc` before the entrypoint ran: `/state/home` did not exist.
The separate `2026.10.17-vast` tools tag prepares an existing root home and the
tool/skill environment at build time, and permits the platform's root SSH setup.
It preserves the original input-bundle layers and does not replace the generic
non-root image or `latest`.

`python3 docker/vast_smoke.py IMAGE` checks a derived-image build that writes
`~/.bashrc` without invoking our entrypoint, and a real local SSH session with
throwaway authentication keys. Both passed. The SSH session located Codex and
`ply-scene`, reported their versions, and resolved both bundled input paths.
The image contains no pre-generated SSH host keys. No paid Vast instance, new
registry pull verification, or simulator/scene physics test was performed.

### Follow-up: missing SSH server host keys

The user's deployed Vast instance subsequently reported
`sshd: no hostkeys available -- exiting` and
`connect_to localhost port 22: failed`, despite a Running container state.
The previous smoke test explicitly ran `ssh-keygen -A` before starting SSH;
Vast's launcher did not, so that test did not validate the actual startup path.

`2026.10.17-vast2` adds a package-diverted sshd wrapper that generates only missing
host keys at runtime under a lock, then executes the original OpenSSH daemon.
No key material is baked into the public image. The updated regression starts
sshd directly without entrypoint initialization or test-side host-key generation.
Local SSH login, preserved host identity after container restart, and distinct
host identities in separate containers all passed. The first build-time home
directory regression also passed. Cloud repair of the existing instance still
requires a separate action; publication does not update a running container.
