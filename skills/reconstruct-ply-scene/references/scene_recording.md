# Construction Logs and Time-Lapse Replay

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

By default, the manifest and current builder source are snapshotted. The builder snapshot reflects the file on disk at recording time, not proof that the worker imported identical bytes. Use repeated `--artifact FILE` options for material configurations, modeling scripts, and measured reports. Keep referenced assets and dependencies at immutable version paths. Do not pass keys, credentials, or entire private datasets.

`--checkpoint` additionally exports a complete USD package from the current runtime, preserving actual poses, joints, and material dependencies for major milestones. It is off by default to avoid duplicating large packages for small steps. Writing the package does not establish standalone Isaac validation or physics acceptance. Manifest-and-image logs replay recorded views and expose construction configuration; they cannot guarantee restoration of unarchived external assets or complete physical state.

### Interruptions and version consistency

A recording checks the loaded manifest hash, capture session/revision/hash, and post-capture state. It rejects mixed states if another client inserts an update. Successful step directories append sequentially without overwriting old steps, retaining file hashes and the preceding step's hash.

Create `pending/<transaction ID>/intent.json` before requests; a successful update writes an `update.json` receipt. Atomically move the transaction into `steps/000001` only after capture, optional checkpoint, and pairing complete. On failure, retain pending files and the original exception; do not include partial results in animation or automatically retry, roll back, or resend updates. **Capture failure or timeout does not mean the scene was not updated**: inspect worker state, receipts, and outputs first. Once current state is confirmed, record again without `--scene-dir`. The exported page flags unfinished transactions.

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
