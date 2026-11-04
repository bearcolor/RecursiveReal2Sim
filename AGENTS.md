# Coding style

This is a research toolkit of scripts, not a service framework.

- Keep one implementation per tool in `src/ply_scene_reconstructor/`. Expose it through `ply-scene`; do not add compatibility wrappers.
- Prefer direct functions and explicit arguments over layers, registries, or configurable abstractions.
- Fail fast. Let exceptions propagate; do not add catch-and-log blocks, speculative fallbacks, or automatic retries.
- Catch only an expected exception with a concrete recovery action. Use `finally` when simulator or file resources need cleanup.
- Keep checks that define the tool's result: camera alignment, physics state, input formats, and asset provenance. Never turn an error into a passing report.
- Keep scene assets, logs, generated reports, and experiment-specific scripts outside this repository.
- Keep documentation beside the relevant workflow. Do not duplicate the same instructions in multiple files.
- Favor readable lines up to roughly 140 characters and minimal boilerplate.
- Do not add or run tests unless explicitly requested. For an ordinary edit, review the diff and report that it was not executed.
