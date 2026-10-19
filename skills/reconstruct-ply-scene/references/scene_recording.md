# Construction Logs and Time-Lapse Replay

Each committed live step also updates the [fixed RSI review module](rsi_review.md), with a default interval of 10 rounds. Inspect the returned `rsi_review` field and complete pending periodic reviews before the next round. Use this same log directory with `ply-scene rsi-review --workspace LOG`; historical imports do not add rounds, and status/resume reconcile committed steps idempotently. Tool-requested reviews can be submitted at any time. Review failures never replay an already committed scene mutation.


`ply-scene scene-recorder` records scene construction as ordered steps and exports an offline HTML timeline, lossless animated WebP, or MP4. By default, one meaningful edit batch is one step, such as placing major furniture, correcting bed and bookshelf heights, or adding desktop objects. It does not record every API call or physics frame.

Each step retains a title, note, stage, version, time, added/removed/modified object IDs and fields, a complete manifest snapshot, actual rendering provenance, and **PLY-left / reconstruction-right** pairs from fixed cameras. Global manifest changes such as lighting are also recorded. `--detail fine` adds before/after field values. For finer history, record smaller edit batches without changing whole-scene evaluation frequency.

## Initialize fixed cameras

Choose 1–3 representative diagnostic viewpoints, save a standard `cameras.json`, and render the original PLY through the usual workflow. Cameras and references are frozen, copied, and hash-verified in the log so every step uses the same views. More cameras increase per-step rendering time and disk usage. Create another log if viewpoints change; do not mix different cameras into one animation.

```bash
python -m ply_scene_reconstructor scene-recorder init \
  --log /work/room/history/build --title "Bedroom construction" \
  --cameras /work/room/diagnostic/cameras.json --reference /work/room/diagnostic/reference
```

Python 3.10+ and Pillow suffice for the client and replay export. Linux `flock` prevents concurrent writes to one log. Live recording uses the existing resident OG without starting a new simulator. Mount the log directory at the same shared path in the container and host.

## Initial version and subsequent edits

Record once after actually opening the initial version. Ordinary recording requests status and capture only; it does not advance physics, change objects, or restart the scene:

```bash
python -m ply_scene_reconstructor scene-recorder record \
  --log /work/room/history/build --socket /work/room/runtime/og.sock \
  --title "Initial furniture layout" --note "Bed, cabinet, desk, and chair placed; color and physics await validation"
```

For later edits, save a new immutable version and use this command instead of a separate `ply-scene og-scene-service update`. It updates once in the same resident process, then immediately captures and appends the record after success:

```bash
python -m ply_scene_reconstructor scene-recorder record \
  --log /work/room/history/build --socket /work/room/runtime/og.sock \
  --scene-dir /work/room/versions/v005 --title "Correct bed and bookshelf heights" \
  --note "Adjust support relations using reference depth" --artifact /work/room/scripts/prepare_v005.py
```

By default, the manifest and current builder source are snapshotted before any scene update. The builder snapshot reflects the file on disk at recording time, not proof that the worker imported identical bytes. Use repeated `--artifact FILE` options for material configurations, modeling scripts, and measured reports. Keep referenced assets and dependencies at immutable version paths. Do not pass keys, credentials, or entire private datasets.

`--checkpoint` additionally exports a complete USD package from the current runtime, preserving actual poses, joints, and material dependencies for major milestones. It is off by default to avoid duplicating large packages for small steps. Writing the package does not establish standalone Isaac validation or physics acceptance. Manifest-and-image logs replay recorded views and expose construction configuration; they cannot guarantee restoration of unarchived external assets or complete physical state.

### Interruptions and version consistency

A recording checks the loaded manifest hash, capture session/revision/hash, and post-capture state. It rejects mixed states if another client inserts an update. Successful step directories append sequentially without overwriting old steps, retaining file hashes and the preceding step's hash.

Before any update, the recorder persists the title, note, detail level, checkpoint choice, immutable manifest/artifact snapshots, and prior history position in `pending/<transaction ID>/`. Each render/export attempt gets its own output directory. Metadata uses atomic writes and filesystem syncs; a complete step is atomically moved into `steps/000001` after its images, optional checkpoint, and pairs are verified. Exceptions remain visible and all partial attempts are retained. A failed capture or timeout does not mean the scene was not updated.

After a task, client, or simulator interruption, keep the **same log and fixed cameras**. Inspect it and finish the pending step before making the next scene edit; do not initialize another log simply because a conversation or process restarted:

```bash
python -m ply_scene_reconstructor scene-recorder status --log /work/room/history/build
python -m ply_scene_reconstructor scene-recorder resume --log /work/room/history/build
```

Complete saved captures and checkpoints can finish offline, including when the worker finished but its reply was lost. `resume` rebuilds partial review pairs and finishes an interrupted final rename. It retains the original step options and snapshots even if their source files have changed or disappeared. Repeating `resume --transaction ID` after completion returns `already_completed`; it never appends the same transaction twice. A bare `resume` with no unfinished transaction returns `no_pending`.

If a capture or requested checkpoint is incomplete, the command reports that a live worker is required. Keep or restore the saved version in OG, then run:

```bash
python -m ply_scene_reconstructor scene-recorder resume \
  --log /work/room/history/build --socket /work/room/runtime/og.sock
```

Recovery checks the worker session, revision, and loaded manifest hash before proceeding. It does not blindly replay an update or rewind a newer scene. An update that was never applied can proceed only when the original worker is still at its exact pre-update state and the source manifest still matches the frozen snapshot. `resume` does not start or restore a simulator itself; follow [resident runtime](resident_runtime.md) if the worker has exited. `status` provides the snapshot path and requested scene directory for restoration. Preserve versioned assets and use milestone checkpoints when actual runtime state matters.

If new images are needed, they are labeled `recovered_capture` with the actual new capture time. They do not establish the exact physical state at the interruption. A checkpoint must match its capture's worker session and revision; restoring a different worker requires a new matching capture and checkpoint. Existing completed images retain their original capture time. The timeline distinguishes reused captures from new recovery captures.

New recording/import commands refuse to append while a transaction is unfinished. Select one with `--transaction ID` if multiple transactions exist. `status` also lists `.preparing-*` directories left by interruptions while freezing inputs: no scene update was submitted by those preparations, so the original recording command can be retried. They are retained for inspection and excluded from replay.

If the required version cannot be restored, preserve the transaction as an explicit gap before continuing:

```bash
python -m ply_scene_reconstructor scene-recorder mark-gap \
  --log /work/room/history/build --transaction TRANSACTION_ID \
  --reason "The runtime was lost before capture and its versioned assets are unavailable"
```

This archives all available evidence under `gaps/`; it does not delete or fabricate the missing step. HTML lists each gap and reason, and exported animations flag the incomplete history. Use it only for genuinely unrecoverable history. Existing completed logs remain readable. Old unfinished transactions without the new recovery metadata require explicit gap archival and, where possible, import of verified saved captures; missing options and timestamps are not inferred.

Recovery preserves saved step history, not unsaved changes or every physics frame. Keep the log on persistent storage: deleting it or losing the disk is outside interruption recovery. Original attempts and adopted captures/checkpoints are both retained, so allow additional disk space, especially for full USD checkpoints.

The log's transaction lock does not prevent other OG clients from operating on the scene. Runtime version checks detect intervening updates but cannot establish the absence of unrecorded direct USD edits. For complete history, route every meaningful change through versioned manifests and this recording entry point.

## Import existing history

Previously saved versions can be imported if their reconstruction captures use exactly the log's camera file and the manifest hash in `render_info.json` matches that version:

```bash
python -m ply_scene_reconstructor scene-recorder import \
  --log /work/room/history/build --manifest /work/room/versions/v003/scene_manifest.json \
  --candidate /work/room/diagnostic/omnigibson_v003 \
  --title "Historical v003: furniture and initial small objects" --note "Earlier intermediate steps were not saved; imported from actual captures"
```

Import in actual version order. Imported steps are marked `historical_import` with a null original event time; import time is not presented as construction time. Do not fabricate unsaved actions, versions, or images. History preceding log initialization may be incomplete, but must be labeled accordingly.

## Export a timeline and animation

```bash
python -m ply_scene_reconstructor scene-recorder export \
  --log /work/room/history/build --output /work/room/replay/v005 \
  --view front --seconds-per-step 1 --format webp
```

The output directory must be new. Open `index.html` to play, seek steps, switch fixed cameras, and inspect notes and manifests without a network or server. Animation defaults to the first camera; use `--view` to choose another. `--format mp4` uses FFmpeg/libx264 from PATH, or the executable supplied with `--ffmpeg`. WebP is lossless and MP4 is compressed; original lossless paired PNGs are always retained.

Each step displays for 1 second by default, which is configurable; historical records cannot recover actual durations. Animation shows saved states in order without inferring intermediate motion or presenting interpolation as recorded actions. The portable HTML package includes paired images for every camera, manifest snapshots, and timeline data. Explicit artifacts and optional USD packages in the full log are not duplicated into animation exports.

Fixed-camera logs and time-lapse animations replay the process; they are not fresh random batches, image scores, navigation tests, or physics acceptance. The existing 10-view, two-sided SAM 3, paired-review, and formal acceptance requirements still apply each round. Successful recording must not change pass fields.
