# Persistent rigid readiness ledger

Read this before testing, resuming, or reporting readiness. Keep one agent-maintained JSON ledger at `SCENE/validation/rigid_readiness/ledger.json`; preserve immutable revisions under its `history/` directory and include the corresponding revision in every saved scene milestone. Scene-specific ledgers belong in scene workspaces, not the program repository. The existing evaluator audits evidence but does not maintain this ledger automatically.

## Inventory and records

Freeze a reference-reviewed target inventory with stable object IDs and intended kinds. Include missing rigid targets; record authorized scope deferrals separately. Group an articulated asset once, not once per link. Keep architecture, cloth, and soft-body records outside the rigid denominator without removing them from the room or abandoning their validation.

Record these fields:

| Level | Required information |
| --- | --- |
| Scene | Scene ID, active version, ledger revision/time, inventory path/hash, current scene/dependency fingerprint, runtime and validator versions, criteria hash, original assessment paths/hashes |
| Object | Stable ID, intended kind, present/missing, critical flag, source asset ID, effective geometry/physics/pose fingerprint, required checks, aggregate status and failure reasons |
| Check | Applicable criteria and trial counts, result status, measured values, evidence paths/hashes, tested version/fingerprint, completion time, invalidation reason, and any reviewed equivalence evidence |
| Dependencies | Actual supports, mounts, attachments, supported contents, contact neighbors, joint sweep neighbors, and shared assets/physics settings affecting the check |
| Separate gates | Architecture, inventory audit, independent loading, navigation, essential tasks, deformables, visual acceptance, and full whole-scene acceptance |

Rigid checks include official asset conformance, composed physical structure, support/penetration, gravity/stability, source-relative pose/size/coverage, and declared extra checks. Articulated targets also require every declared joint motion in the furnished scene. Keep check applicability explicit; a genuinely mounted object uses mounting criteria rather than an invented free-fall requirement.

## Status and percentages

Derive object status from its current applicable checks, not appearance or source-asset reputation:

- `passed`: every applicable check has complete, current passing evidence.
- `failed`: the target is missing or at least one applicable check has a current, valid failure. Preserve other unfinished checks too.
- `needs_retest`: no current failure takes precedence, but an edit invalidated previously recorded evidence.
- `unverified`: remaining cases, including never tested, incomplete, unavailable, or invalid evidence. Retain the specific reason; a crashed test is not a physical failure.

Historical failures remain in history when their evidence becomes stale. Mark affected checks `needs_retest` even when another current failure keeps the object's aggregate status `failed`.

For the frozen rigid/articulated inventory of size `N`, report `passed/N`, `failed/N`, `unverified/N`, and `needs_retest/N`, with both counts and percentages. The four counts must sum to `N`. The default headline is `rigid_simready_rate_percent = 100 * passed/N`; do not wait for every scene gate to pass before reporting it. A zero-target inventory or an unresolved inventory/evidence audit produces `null` and a concrete reason, not an invented zero. A legitimate zero from a valid audited inventory must include the failed/unverified/retest breakdown.

Keep stability-only percentages explicitly named, with their tested subset, duration, repetitions, and thresholds. They are useful diagnostic feedback, but cannot replace complete rigid readiness. Do not compare different subsets or old and new acceptance criteria as if they were the same rate.

## Resume, update, and reuse

1. On first adoption, recover existing per-object reports and measurements and map them to current IDs and inputs. Preserve their real scope; do not discard prior work, invent missing checks, or mark everything failed because a summary is absent.
2. Before another test or repair, read the ledger and the original evidence. Select missing, failed, or stale checks. Do not rerun a current completed test solely because a conversation restarted or a percentage is requested.
3. When retaining an edit batch, record its object/configuration diff and invalidate affected check records. Keep unaffected valid records and the previous ledger revision. Geometry, scale, collider, mass, friction, joint, or pose changes affect the object and its supports, supported contents, contact neighbors, and mechanism sweep. A purely visual material edit need not invalidate physics if that separation is verified, but still affects applicable appearance/fidelity checks.
4. Changes to a support, floor, wall, or mounted assembly propagate to dependent objects. Global timestep, solver, gravity, loader/reset, shared physics material, runtime, or criteria changes invalidate all checks they can affect. A cloth/soft-body edit can invalidate neighboring rigid checks even though the deformable is outside the rigid denominator. Unknown dependency scope means broader retesting, not assumed independence.
5. Reuse evidence only when its relevant inputs and requirements are unchanged and that equivalence is recorded. A higher version label alone neither invalidates physical behavior nor proves equivalence. **The current v1 evaluator binds in-scene evidence to the whole snapshot:** identical-input reports can be re-audited, but narrower cross-snapshot reuse needs a supported, auditable equivalence/rebinding procedure. Until then, retain old results as history and mark affected current check credit pending. Never rewrite old report hashes or fingerprints to force acceptance.
6. After each evaluation, merge validated per-check results and recompute status, counts, rigid percentage, and separate scene gates. A valid failed check does not erase other passing evidence. Save evidence incrementally and reconcile interrupted writes with the existing construction log.
7. Write a new ledger revision, then atomically replace the active ledger after checking its scene version and evidence consistency. Preserve the prior revision; reject conflicting concurrent updates. Save/link the revision with the scene manifest, runtime entry, and construction-log step. On rollback, select the matching ledger revision and reconcile later retained repairs before giving it current credit.

The ledger is an index of evidence, not a new physics validator. Keep original producer results and the evaluator's all-kind output unchanged; derive the rigid summary using [the documented projection](simready_rate.md#existing-json-only-evaluator-and-rigid-projection). Do not invent CLI flags or claim automatic dependency invalidation that the program does not implement. Until dedicated automation exists, maintain these JSON records explicitly as part of each reconstruction iteration.
