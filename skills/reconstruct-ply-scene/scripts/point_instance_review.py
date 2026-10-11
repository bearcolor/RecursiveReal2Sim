"""Compatibility entry point; implementation lives in the installed ply-scene-reconstructor package."""

from importlib import import_module
import sys

module = import_module("ply_scene_reconstructor.point_instance_review")

sys.modules[__name__] = module
