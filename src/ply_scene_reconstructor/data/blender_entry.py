"""Run a ply-scene command inside Blender: --python this_file -- COMMAND OPTIONS."""

import sys
from pathlib import Path

# Blender ignores PYTHONPATH by default; this entry lives inside the package it must load.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ply_scene_reconstructor.cli import main

raise SystemExit(main(sys.argv[sys.argv.index("--") + 1:]))
