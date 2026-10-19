# Fixed RSI review module

Use `ply-scene rsi-review` or `ply_scene_reconstructor.rsi_review.submit_event(workspace, event)` to schedule and record review. This CPU-only module uses the standard library; it does not start a model, simulator, or another agent. The current agent performs a distinct review pass using the saved evidence and the checklist below.

## When review runs

- **Periodic:** every N completed construction rounds, **N=10 by default**. One committed live `scene-recorder` step is one round. The recorder queues a review automatically and returns it in `rsi_review`. Review the latest interval before the next round, including successes, failures, retries, and effort.
- **Immediate:** at any difficulty, or whenever a tool requests inspection. Submit a `request` event without waiting for the interval. Use a stable `failure_key` across occurrences of the same problem and mark `reproducible` only with supporting evidence. Immediate requests do not reset the periodic cadence.
- **Resume:** inspect pending reviews and unresolved improvement decisions before resuming affected work. Status/resume reconcile committed recorder steps, including a crash after scene commit but before review scheduling. Duplicate step/request IDs do not count twice. Historical imports do not count as new work.

Use the **recording log directory** as `--workspace` throughout a recorded reconstruction; state lives in `LOG/rsi/reviews.json`. If working without the recorder, select one scene workspace and submit one `round` event per completed edit-and-check batch. Do not count both a manual round and its recorder step. Existing live recording history is reconciled when first encountered; resulting reviews are created now, not fabricated historical decisions.

```bash
ply-scene rsi-review --workspace /path/to/recording configure --interval 10
ply-scene rsi-review --workspace /path/to/recording status
ply-scene rsi-review --workspace /path/to/recording submit --event /path/to/request.json
```

Changing N schedules the next periodic review N new rounds from the change, preserving pending reviews. Reapplying the same N leaves the schedule intact. Return code 0 means the request was recorded, not that a review passed; inspect `attention_required` and each review's `status`.

## Required review and decision

The review must address all four fields with evidence, even for a no-change decision:

| Check | Review question |
| --- | --- |
| `recurrence` | Is this difficulty repeated, reproducible, or a return of a supposedly fixed issue? |
| `capability` | Is a skill rule, analysis tool, implementation, or recovery procedure missing or unreliable? |
| `regressions` | Did recent actions cause dependent failures, repeated work, or avoidable cost? |
| `transfer` | Is there a small reusable remedy, and what controls test its applicability beyond this case? |

Record one decision:

| Decision | Consequence |
| --- | --- |
| `continue` | No capability change is justified; explain why the issue is ordinary scene work or why the process is adequate. Closes this review only. |
| `reuse` | Apply an existing remedy and validate its applicability before retrying. No duplicate patch is needed. |
| `improve` | Specify a change and success criterion; enter the [RSI improvement cycle](recursive_self_improvement.md#required-execution-cycle). |
| `blocked_external` | Record the unavailable dependency and concrete resume condition; continue independent tasks. |

The module rejects `continue` for requests marked reproducible or sharing a recurring failure key. The reviewer must also detect recurrence in periodic evidence and submit an immediate request for a discovered difficulty. A request can target one step; an unresolved external dependency does not forbid unrelated work. A pending periodic review must be decided before the next round. Pending validation still prevents retrying its affected step even after review itself is complete.

## Tool request and manual round

Paths below are examples of actual saved files the caller must supply. Relative evidence/capability paths resolve against `--workspace`, not the event file. Records retain absolute paths and SHA-256 fingerprints; do not overwrite evidence after submission.

```json
{
  "action": "request",
  "request_id": "depth-check-004",
  "source": "inspect-object-geometry",
  "reason": "Multiple views produce incompatible cabinet widths",
  "failure_key": "cabinet-depth-surface-mixing",
  "reproducible": true,
  "evidence": ["diagnostics/depth-check-004.json"]
}
```

Any tool can submit the same object directly:

```python
from ply_scene_reconstructor.rsi_review import submit_event
result = submit_event(recording_log, request_event)
```

Outside the recorder, a round event is `{"action":"round","round_id":"v012","evidence":["checks/v012.json"]}`. IDs are stable across retries. A reused ID with different content is rejected. Review identifiers, such as `review_000001`, are returned by the module.

## Decision and validation records

A decision event records the reviewer's judgments and snapshots the capability files before any improvement:

```json
{
  "action": "decide",
  "review_id": "review_000001",
  "decision": {
    "decision": "improve",
    "reviewer": "current reconstruction agent",
    "rationale": "The saved reproducer isolates mixed surfaces in the depth query",
    "checks": {
      "recurrence": "Two attempts reproduce the same width error",
      "capability": "The depth query needs a surface-consistency check",
      "regressions": "Recheck the known-good object and dependent asset search",
      "transfer": "Check a second multi-view object before generalizing the rule"
    },
    "plan": "Add the consistency diagnostic and document how to use it",
    "success_criterion": "Reject mixed surfaces while retaining the known-good bounds",
    "capability_files": ["/absolute/path/to/tool.py", "/absolute/path/to/guide.md"],
    "evidence": ["diagnostics/depth-check-004.json"]
  }
}
```

`reuse` also requires `plan`, `success_criterion`, and `capability_files`. `blocked_external` instead requires `resume_condition`. `continue` requires the reviewer, rationale, four checks, and evidence, but no patch plan.

After actually running the reproducer and regression checks, submit:

```json
{
  "action": "resolve",
  "review_id": "review_000001",
  "resolution": {
    "outcome": "adopted",
    "rationale": "Original failure and affected controls passed under unchanged criteria",
    "evaluation_unchanged": true,
    "trigger_check_passed": true,
    "regression_checks_passed": true,
    "capability_files": ["/absolute/path/to/tool.py", "/absolute/path/to/guide.md"],
    "evidence": ["rsi/validation/depth-fix.json"]
  }
}
```

The allowed successful outcomes are `adopted` for improvement, `reused` for reuse, and `dependency_restored` for external recovery. Adoption requires changed capability fingerprints; reuse requires unchanged ones. Each successful outcome requires the three explicit validation confirmations and supporting files. The module verifies record structure and fingerprints, not the physical truth of submitted results. The agent must inspect those results and preserve the independent scene evaluator.

`rejected` and `unresolved` outcomes append their evidence while leaving the remedy open. They require a rationale and evidence, not invented passing flags. To revise a diagnosis after new evidence, submit `{"action":"reconsider","review_id":"review_000001","rationale":"new diagnosis","evidence":["diagnostics/new.json"]}`; the earlier decision and unsuccessful resolutions remain in history, and the review becomes pending again.

## Persistence and boundaries

The state is locked across concurrent tool calls and written atomically. The recorder commits scene history first; a review write failure is surfaced with `attention_required` and never rolls back or repeats that scene mutation. Repair the review-state error and run `scene-recorder status` to reconcile. Do not delete the review state to clear pending work.

Review state stores scheduling, judgments, and adoption evidence. Detailed RSI episodes and validation files remain alongside it in `LOG/rsi/`; link them to the construction record and the reusable code/skill revision. Closing a review is not scene acceptance, and the scheduler does not itself enforce a process-wide simulator lock. The skill requires the agent to honor its decisions before continuing affected reconstruction.
