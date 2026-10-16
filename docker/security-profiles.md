# Nested Codex sandbox support

These profiles derive from [moby/profiles](https://github.com/moby/profiles/tree/4b8214fc4971e06172938a1f1554ccff6647ee80)
commit `4b8214fc4971e06172938a1f1554ccff6647ee80` (Apache-2.0). The upstream license is in `licenses/moby-LICENSE`.

The seccomp profile keeps Moby's default rules and permits `clone`, `clone3`,
`unshare`, `setns`, `mount`, `umount2`, and `pivot_root` for rootless bubblewrap.
The AppArmor profile keeps Moby's file, proc, sysfs, network, signal and ptrace
restrictions, while allowing mounts, root pivots and user namespaces. No SYS_ADMIN capability,
privileged mode, host filesystem, or Docker socket is granted. The inner Codex
sandbox remains enabled; no approval-bypass or full-access flag is added.

On AppArmor-enabled hosts an administrator must load this named profile once:

```bash
sudo apparmor_parser -r codex.apparmor
```

It affects only containers explicitly using `apparmor=ply-scene-codex`. Other
Docker profiles are unchanged. To remove it after stopping these containers:

```bash
sudo apparmor_parser -R codex.apparmor
```

Use `./ply-container agent` to launch Codex with these profiles. On a host without
AppArmor only the seccomp profile is applied. User namespaces must be permitted
by the host kernel. `./ply-container tools codex login --device-auth` needs no
sandbox profile because login does not execute agent shell commands.
