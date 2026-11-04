"""Unified entry point; load only the selected tool and its runtime dependencies."""

import argparse
from importlib import import_module
from pathlib import Path
import sys

from . import __version__

COMMANDS = {
    "admit-scene": ("simready.admission", "Verify SimReady reports before loading assets"),
    "align-ply-scene": ("align_ply_scene", "Align reference floor, room axes, Gaussians and cameras before reconstruction"),
    "asset-index": ("asset_index", "Index and search local asset metadata"),
    "check-scene-placement": ("simready.placement", "Check inter-object collision geometry"),
    "check-scene-support": ("simready.support", "Audit object support, wall mounting, and anchored support chains"),
    "checkpoint-parts": ("checkpoint_parts", "Split and restore model checkpoint files"),
    "coarse-segment-ply": ("coarse_segment_ply", "Find rough object regions without a model"),
    "compare-scene-versions": ("compare_scene_versions", "Compare saved versions with shared cameras"),
    "compare-views": ("compare_views", "Score paired reference and reconstruction images"),
    "decode-asset": ("decode_asset", "Decode a selected local USD asset"),
    "evaluate-sam3-views": ("evaluate_sam3_views", "Evaluate independent SAM 3 segmentations"),
    "import-obj-blender": ("import_obj_blender", "Import editable geometry inside Blender"),
    "inspect-articulation": ("inspect_articulation", "Inspect USD joint structure"),
    "inspect-object-geometry": ("inspect_object_geometry", "Measure saved depth and masks"),
    "live-physics-scene": ("live_physics_scene", "Open or capture standalone scenes with real physics and verified live display"),
    "make-review-pairs": ("make_review_pairs", "Build lossless same-camera review images"),
    "og-scene-service": ("og_scene_service", "Serve or request the resident OmniGibson runtime"),
    "plan-object-views": ("plan_object_views", "Plan and validate diagnostic cameras"),
    "procurement": ("procurement", "Prepare and bind missing-asset requests"),
    "render-blender-views": ("render_blender_views", "Render development previews inside Blender"),
    "render-isaac-views": ("render_isaac_views", "Validate and render a standalone Isaac Sim scene"),
    "render-og-views": ("render_og_views", "Capture the reconstruction from shared cameras"),
    "render-ply-views": ("render_ply_views", "Render the original Gaussian reference"),
    "resource": (None, "Print a bundled profile or template path"),
    "rsi-review": ("rsi_review", "Schedule periodic or tool-requested skill reviews and record validated decisions"),
    "sample-views": ("sample_views", "Sample reproducible random camera batches"),
    "scene-recorder": ("scene_recorder", "Record build steps and export a timelapse"),
    "segment-ply-views": ("segment_ply_views", "Measure reference views with SAM 3"),
    "segment-point-instances": ("segment_point_instances", "Maintain editable source-point assignments"),
    "settle-scene": ("simready.settle", "Preview bounded gravity settling"),
    "simready": ("simready.asset", "Check and convert individual physics assets"),
    "simready-official": ("simready.official", "Run NVIDIA profile validation in an isolated environment"),
    "simready-rate": ("simready.rate", "Audit object readiness, coverage and the staged release policy (JSON only)"),
    "simready-scene": ("simready.scene", "Audit frozen whole-scene SimReady evidence and coverage"),
    "track-object-issues": ("track_object_issues", "Track confirmed object discrepancies"),
    "tune-materials": ("tune_materials", "Inspect and tune native material parameters"),
}
DATA = Path(__file__).with_name("data")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", choices=COMMANDS, help="Tool to run; use COMMAND --help for its options")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    parser.epilog = "Commands:\n" + "\n".join(f"  {name:26} {description}" for name, (_, description) in COMMANDS.items())
    args = parser.parse_args(argv)
    if args.command == "resource":
        resource = argparse.ArgumentParser(prog="ply-scene resource", description="Print the installed resource's absolute path")
        resource.add_argument("name", choices=sorted(path.name for path in DATA.iterdir() if path.is_file()))
        print((DATA / resource.parse_args(args.args).name).resolve())
        return 0
    module = import_module(f".{COMMANDS[args.command][0]}", package="ply_scene_reconstructor")
    # Existing tool parsers and embedded runtimes consume sys.argv; never leak the dispatch command into them.
    previous = sys.argv
    sys.argv = [f"ply-scene {args.command}", *args.args]
    try:
        return module.main()
    finally:
        sys.argv = previous
