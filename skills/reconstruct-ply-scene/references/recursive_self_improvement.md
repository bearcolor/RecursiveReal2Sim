# Recursive self-improvement before reconstruction retries

RSI-Renovator improves both a room and the process used to reconstruct it. The [fixed review module](rsi_review.md) evaluates whether this second loop is needed every N rounds (default 10) and on immediate tool requests or difficulties. Read this protocol when review selects a capability improvement, before retrying the affected step.

## Scope and formal model

Let `x_t` be the scene and its evidence, and `C_k = (G_k, T_k, P_k)` the current reconstruction capability: skill/guide `G`, executable tools `T`, and execution/recovery procedures `P`. The language-model weights can remain fixed. Ordinary reconstruction updates the scene using `C_k`. The review chooses continue, reuse, improve, or external blockage. When it selects improvement for a difficulty `d`, invoke:

```text
d = observe_difficulty(x_t, C_k)
C_candidate = revise(C_k, evidence(d))
C_next = C_candidate if validate(C_candidate, d, regressions, E) == pass
         else C_k
x_next = reconstruct(x_t, C_next)       # only after resolving the affected step
```

`E` is the unchanged evaluation contract: inventory/scope, required behavior, source-relative tolerances, camera/metric settings, and test semantics. Validation must establish the declared improvement on the triggering case without violating affected regression requirements. Faster execution counts only if correctness is retained and the timing includes improvement overhead. A documentation change needs an exercised decision or recovery procedure, not just a syntax check. State the scope of any pass; one case does not establish generality.

The retained `C_next` becomes the capability used to diagnose and implement later improvements. This inheritance is what makes the loop recursive. Editing a scene, generating a disposable script, or merely obtaining write permission does not by itself establish RSI. The review scheduler and evidence audit are implemented in `rsi_review.py`; the agent performs diagnosis, repository changes, and validation. No autonomous optimizer or model-training service is implied.

Anthropic's [When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement) discusses AI contributing to AI development and distinguishes engineering execution from research judgment. We apply that motivation to a bounded reconstruction system: agents revise their working instructions and tools, while task objectives and evaluation remain externally specified. This operational use of RSI does not claim autonomous development of successor foundation models.

## Trigger and priority

- Request immediate review for any difficulty: ambiguous geometry, unreliable segmentation, asset-search mismatch, missing analysis capability, runtime errors, repeated manual steps, ineffective retries, or regressions in dependent objects.
- First inspect previous episodes and the applicable guide. Apply a verified existing remedy if its assumptions still hold, and record its reuse. Do not rewrite an adequate rule just to create a diff.
- Review may leave ordinary scene-specific work unchanged. A repeated or reproducible difficulty requires a persistent reusable remedy before another reconstruction retry. A scene-specific parameter correction alone is insufficient when the cause is a flawed measurement, missing check, or deficient tool. Add the smallest useful rule, diagnostic, tool correction, or recovery procedure.
- Changes remain within the user's task and existing authorization. RSI cannot relax user requirements, the model preflight, native-asset/modeling boundaries, or acceptance checks. Repository publishing, unrelated system changes, or new external services do not become authorized merely because a script could use them.

## Required execution cycle

1. **Preserve and characterize.** Save the scene milestone, failing command/input, tool and runtime versions, observations, and expected behavior. Reproduce deterministically where possible; otherwise retain seeds, repeated observations, and uncertainty. Never label an intermittent or untested symptom reproducible. Classify the cause as a decision rule, missing tool, implementation defect, execution procedure, observation limit, or external dependency.
2. **Define the improvement.** Record one testable hypothesis and the smallest correction. Freeze the reproduction case, success criterion, and relevant regression controls before editing. Consult the current skill and tool implementation. If existing evidence already validates the remedy under matching conditions, link it rather than rerunning costly unchanged tests.
3. **Revise the capability.** Correct the responsible instructions or tools, including when the missing analysis requires a new script. General implementations belong in `src/ply_scene_reconstructor/`, with an existing API/CLI entry point when appropriate and focused tests for changed behavior. Document invocation, inputs/units/frames, dependencies, limitations, and when to use it in the relevant reference. Put scene-specific inputs, prototypes, outputs, and episode records in the scene workspace. Promote only the reusable part; never embed local asset paths or secrets in the shared skill.
4. **Validate before adoption.** Exercise the original case with the parent and candidate under matched conditions, using preserved parent evidence when valid. Run controls covering changed behavior and dependent objects. A repeatable failure should fail before the correction and pass afterward; an efficiency claim needs measured cost at equal correctness. For decision rules, replay the decision with retained evidence and check the chosen action and its consequences. A tool's successful exit alone is insufficient. Keep final acceptance independent of the candidate change. A genuine evaluator bug requires separate documented correction and rerunning both versions under the same corrected evaluator, not counting the evaluator change as reconstruction improvement.
5. **Retain or reject.** Adopt only a validated candidate, with its diff, parent/candidate fingerprints, applicability, evidence, and rollback point. Revert a failing candidate without discarding its diagnostic record. For a nonreproducible symptom, retain an explicitly provisional diagnostic improvement only after its own checks pass; do not claim that the symptom is fixed. Every retained general tool must have a discoverable skill/reference entry so later work can actually reuse it.
6. **Resume and observe reuse.** Resume the affected reconstruction step with the adopted capability, check the repaired scene and dependent relationships, and record the episode in the construction step. Subsequent agents/resumptions read the current skill and episode status. If the difficulty recurs, reopen the episode and revise its diagnosis; do not repeat the same workaround indefinitely.

If the cause is an unavailable GPU, missing asset access, absent evidence, or another external dependency, record `blocked_external`, the attempted recovery, and the condition needed to resume. Add or refine reusable detection/recovery guidance where evidence warrants it; never invent a tool or weaken a check to manufacture progress. Continue unaffected tasks. Failed or inconclusive candidates keep the affected step unresolved. Each further attempt needs new evidence or a different testable hypothesis, preventing an endless self-editing loop.

## Persistent episode record

Maintain `rsi/episodes.jsonl` and supporting evidence in the shared review workspace (the recording log directory when using the recorder). Link each episode to its module `review_id`; `rsi/reviews.json` records scheduling and decisions. Append status events rather than erasing unsuccessful attempts. Each event identifies:

| Field | Required content |
| --- | --- |
| `episode_id`, `review_id`, `parent_episode_id`, `status` | Stable identity, earlier improvement if any, and actual state |
| `scene_milestone`, `trigger`, `recurrence` | Affected scene/object/step and links to prior occurrences |
| `reproduction`, `hypothesis` | Inputs/commands/seeds, observed versus expected behavior, proposed cause |
| `parent_capability`, `candidate_capability` | Git revisions plus hashes/diff for uncommitted skill/tool changes |
| `evaluation_contract`, `regression_controls` | Frozen criteria, evaluator version, test inputs, affected dependencies |
| `validation`, `cost`, `evidence` | Actual outcomes, limitations, tool/model/runtime effort, evidence paths |
| `retained_paths`, `resume_action`, `reuse_evidence` | Discoverable remedy, next action, and later observed use |

Use states `observed`, `characterized`, `candidate`, `validated`, `adopted`, `resumed`, `rejected`, and `blocked_external`. Fields unavailable at an early state remain explicitly pending. A candidate is not adopted until validation passes; `resumed` does not imply full-room acceptance. This is an agent-maintained record format, not a new CLI subcommand.

## Examples of the required response

- **Repeated size errors from mixed Gaussian depth:** preserve the failing views, diagnose surface mixing, add a depth-validity or multi-view consistency check to the measurement tool and guide, verify the failing case plus a known-good object, then remeasure and place the affected asset. Do not keep manually shrinking assets to fit the erroneous estimate.
- **A known camera-frame mistake:** verify that the recorded remedy applies, reuse the transform check, and link the passing evidence. Another duplicate paragraph in the skill adds no capability.
- **Unavailable GPU or asset permission:** validate the preflight/recovery diagnostic that can be tested locally, retain the unresolved dependency, and continue CPU inspection if useful. No scene or simulation pass may be inferred from that diagnostic improvement.
