"""Compatibility entry point; implementation lives in the installed ply-scene-reconstructor package."""

from importlib import import_module
import sys

module = import_module("ply_scene_reconstructor.render_blender_views")

if __name__ == "__main__":
    raise SystemExit(module.main())

sys.modules[__name__] = module
