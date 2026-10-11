"""Compatibility entry point; implementation lives in the installed ply-scene-reconstructor package."""

from importlib import import_module
import sys

module = import_module("ply_scene_reconstructor.export_isaac_scene")

sys.modules[__name__] = module
