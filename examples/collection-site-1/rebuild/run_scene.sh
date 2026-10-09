#!/usr/bin/env bash
# Usage: DATASET_ROOT=... run_scene.sh MODEL_DIR [CAMERAS_JSON OUTPUT_DIR]
set -euo pipefail

repo_root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
model_dir=$(realpath "$1")
dataset_root=$(realpath "${DATASET_ROOT:?Set DATASET_ROOT to the directory containing behavior-1k-assets and omnigibson.key}")
cache_dir=${ISAAC_CACHE_DIR:-"$HOME/.cache/ply-scene-reconstructor/isaac"}
mkdir -p "$cache_dir"
model_relative=$(realpath --relative-to="$repo_root" "$model_dir")
image=${OG_DOCKER_IMAGE:-b1k-evaluator:isaac51-og393}
display_args=()
if [[ $# == 1 ]]; then
    headless=0
    display_args=(-e "DISPLAY=${DISPLAY:?Desktop DISPLAY is required for interactive viewing}"
                  -e XAUTHORITY=/tmp/scene.Xauthority -v /tmp/.X11-unix:/tmp/.X11-unix:ro
                  -v "${XAUTHORITY:?Set XAUTHORITY to your desktop authorization file}:/tmp/scene.Xauthority:ro")
    entry=(/work/examples/collection-site-1/rebuild/build_scene.py)
elif [[ $# == 3 ]]; then
    headless=1
    cameras_relative=$(realpath --relative-to="$repo_root" "$2")
    output_relative=$(realpath -m --relative-to="$repo_root" "$3")
    entry=(/work/skills/reconstruct-ply-scene/scripts/render_og_views.py
           --scene-builder /work/examples/collection-site-1/rebuild/build_scene.py
           --cameras "/work/$cameras_relative" --output "/work/$output_relative")
else
    echo 'Usage: run_scene.sh MODEL_DIR [CAMERAS_JSON OUTPUT_DIR]' >&2
    exit 2
fi

exec docker run --rm --gpus all --ipc host --memory 20g --memory-swap 22g \
    -e TORCHDYNAMO_DISABLE=1 -e OMP_NUM_THREADS=4 -e MKL_NUM_THREADS=4 -e OMNI_KIT_ACCEPT_EULA=YES \
    -e "OMNIGIBSON_HEADLESS=$headless" -e OMNIGIBSON_DATA_PATH=/data -e NVIDIA_DRIVER_CAPABILITIES=all \
    -e PYTHONUNBUFFERED=1 -e "COLLECTION_SITE_REBUILD_DIR=/work/$model_relative" \
    -e "COLLECTION_SITE_TEST_JOINTS=${COLLECTION_SITE_TEST_JOINTS:-0}" \
    -v "$dataset_root:/data:ro" -v "$dataset_root:$dataset_root:ro" -v "$repo_root:/work" \
    -v "$cache_dir:/root/.cache" "${display_args[@]}" \
    --entrypoint /isaac-sim/python.sh "$image" "${entry[@]}"
