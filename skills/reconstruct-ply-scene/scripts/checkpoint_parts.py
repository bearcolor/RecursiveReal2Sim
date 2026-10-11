"""Compatibility entry point; implementation lives in the installed ply-scene-reconstructor package."""

from importlib import import_module
import sys

module = import_module("ply_scene_reconstructor.checkpoint_parts")

if __name__ == "__main__":
    raise SystemExit(module.main())

sys.modules[__name__] = module
