"""Create a stable, user-fillable asset sourcing list without admitting supplied models to the scene."""

import argparse
import json
from pathlib import Path


def build(manifest, output):
    data = json.loads(manifest.read_text())
    items = []
    for obj in data["objects"]:
        if obj.get("sourcing_status") != "needs_user_asset":
            continue
        attempts = obj["sourcing_attempts"]
        methods = {a["method"] for a in attempts if a.get("reason") and a["result"] in {"failed", "no_match", "impractical", "not_applicable"}}
        required = {"native_search", "blender_scratch", "edit_native", "simready_conversion"}
        if not required <= methods:
            raise ValueError(f"{obj['id']}: record native search, scratch modeling, native editing and conversion outcomes before procurement")
        items.append({"id": obj["id"], "category": obj["category"], "size_xyz_m": obj["measured_target_xyz_m"],
                      "description": obj["sourcing_description"], "required_movable_joints": obj["required_movable_joints"],
                      "paired_references": obj["paired_references"], "attempts": attempts,
                      "reason": obj["sourcing_reason"], "source_uri": None, "source_units_m": None,
                      "source_up_axis": None, "status": "awaiting_user_asset", "simready_pass": False})
    if output.exists():
        raise FileExistsError(f"Preserve any user-filled mappings; write a new list: {output}")
    output.mkdir(parents=True)
    result = {"schema_version": 1, "scene_manifest": str(manifest.resolve()), "items": items,
              "instructions": "Fill source_uri with a local OBJ/asset path or Sketchfab/download URL. Supply units/axis when known. A mapping is not SimReady approval."}
    (output/"procurement.json").write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n")
    lines = ["# 待补充资产清单", "", "填写同目录 procurement.json 中对应 ID 的 source_uri；可填本地 OBJ 路径或 Sketchfab / 下载链接。",
             "有单位、朝向和可动部件信息时一并填写。收到资产后仍须导入、绑定合适原生材质、转换并通过 SimReady 入场检查。", ""]
    if not items:
        lines.append("当前没有满足外部采购条件的条目；仍能自行建模或修复的对象继续处理。")
    for item in items:
        lines += [f"## {item['id']} — {item['description']}", "", f"类别：{item['category']}；目标 XYZ 尺寸（米）：{item['size_xyz_m']}。",
                  f"至少需要 {item['required_movable_joints']} 个可动关节。缺失原因：{item['reason']}。", "", "参考配对画面："]
        lines += [f"- {reference}" for reference in item["paired_references"]]
        lines += ["", "已尝试："]+[f"- {a['method']}：{a['result']}，{a['reason']}" for a in item["attempts"]]+[""]
    (output/"procurement.md").write_text("\n".join(lines)+"\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("build")
    create.add_argument("--manifest", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    bind = sub.add_parser("bind")
    bind.add_argument("--mapping", type=Path, required=True)
    bind.add_argument("--id", required=True)
    bind.add_argument("--source", required=True)
    bind.add_argument("--units-m", type=float)
    bind.add_argument("--up-axis", choices=["Y", "Z"])
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.manifest, args.output)
        print(json.dumps({"missing_assets": len(result["items"]), "mapping": str(args.output/"procurement.json")}))
    else:
        result = json.loads(args.mapping.read_text())
        matches = [item for item in result["items"] if item["id"] == args.id]
        if len(matches) != 1:
            raise ValueError(f"Expected one procurement entry for {args.id}")
        source = args.source
        if not args.source.startswith(("https://", "http://")):
            source = str(Path(args.source).expanduser().resolve(strict=True))
        matches[0].update(source_uri=source, source_units_m=args.units_m, source_up_axis=args.up_axis,
                          status="supplied_pending_import_and_check", simready_pass=False)
        args.mapping.write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n")
        print(f"Mapped {args.id}; asset remains outside the scene until admission passes")


if __name__ == "__main__":
    main()
