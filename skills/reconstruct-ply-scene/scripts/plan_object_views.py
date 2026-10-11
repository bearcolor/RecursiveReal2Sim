"""Compatibility entry point; implementation lives in the installed ply-scene-reconstructor package."""

from importlib import import_module
import sys

module = import_module("ply_scene_reconstructor.plan_object_views")

if __name__ == "__main__":
    raise SystemExit(module.main())

sys.modules[__name__] = module
