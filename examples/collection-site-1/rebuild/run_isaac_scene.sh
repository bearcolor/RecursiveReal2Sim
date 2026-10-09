#!/usr/bin/env bash
# Load an exported package without mounting the BEHAVIOR dataset or key.
set -euo pipefail
repo_root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
scene_dir=$(realpath "$1")
cameras=$(realpath "$2")
output=$(realpath -m "$3")
mkdir -p "$(dirname "$output")"
cache_dir=${ISAAC_CACHE_DIR:-"$HOME/.cache/ply-scene-reconstructor/isaac"}
exec docker run --rm --gpus all --ipc host --memory 20g --memory-swap 22g \
    -e OMNI_KIT_ACCEPT_EULA=YES -e PYTHONUNBUFFERED=1 -e OMP_NUM_THREADS=4 -e MKL_NUM_THREADS=4 \
    -e NVIDIA_DRIVER_CAPABILITIES=all \
    -v "$scene_dir:/scene:ro" -v "$cameras:/cameras.json:ro" \
    -v "$repo_root/skills/reconstruct-ply-scene/scripts:/tools:ro" \
    -v "$(dirname "$output"):/renders" -v "$cache_dir:/root/.cache" \
    --entrypoint /isaac-sim/python.sh "${ISAAC_DOCKER_IMAGE:-b1k-evaluator:isaac51-og393}" \
    /tools/render_isaac_views.py --scene-dir /scene --cameras /cameras.json --output "/renders/$(basename "$output")"
