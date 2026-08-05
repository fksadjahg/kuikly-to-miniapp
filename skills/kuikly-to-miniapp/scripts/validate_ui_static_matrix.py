#!/usr/bin/env python3
"""Draft/preserve the exhaustive source UI matrix used by Gate C."""

import argparse
import json
from pathlib import Path


OK = {"implemented", "verified", "equivalent", "accepted-difference", "done", "complete"}


def entries(document):
    root = document.get("mapping_inventory", document)
    if isinstance(root, list):
        return root
    result = []
    if isinstance(root, dict):
        for value in root.values():
            if isinstance(value, list):
                result.extend(value)
    return result


def flatten_nodes(view_tree):
    result = []

    def visit(node):
        if not isinstance(node, dict):
            return
        result.append(node)
        for child in node.get("children") or []:
            visit(child)

    for root in (view_tree or {}).get("roots") or []:
        visit(root)
    return result


def structured_evidence(item):
    for evidence in (item or {}).get("target_evidence") or []:
        if isinstance(evidence, dict) and evidence.get("target_file"):
            return evidence
    return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    analysis = json.loads(Path(args.source_analysis).read_text(encoding="utf-8"))
    mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    by_id = {str(item.get("source_id")): item for item in entries(mapping)}
    output = Path(args.output).resolve()
    existing = {}
    if output.is_file():
        old = json.loads(output.read_text(encoding="utf-8"))
        existing = {
            str(row.get("source_id")): row
            for row in old.get("rows") or []
            if isinstance(row, dict)
        }

    rows = []
    gaps = []
    for node in flatten_nodes(analysis.get("view_tree")):
        # Structural analyzer nodes use source_id; semantic-only trees may use id.
        identifier = str(node.get("id"))
        preserved = existing.get(identifier, {})
        row = {
            "source_id": identifier,
            "kind": "node",
            "source_component": node.get("component"),
            "source_parent": node.get("parent"),
            "source_location": node.get("source_location"),
            "source_conditions": node.get("conditions") or [],
            "source_content": node.get("content_inputs") or [],
            "source_attrs": node.get("attr_inputs") or [],
            "target_file": preserved.get("target_file", ""),
            "target_locator": preserved.get("target_locator", ""),
            "conditions": preserved.get("conditions", []),
            "content": preserved.get("content", []),
            "attrs": preserved.get("attrs", []),
        }
        complete = bool(row["target_file"] and row["target_locator"])
        complete = complete and len(row["conditions"]) >= len(row["source_conditions"])
        complete = complete and len(row["content"]) >= len(row["source_content"])
        complete = complete and len(row["attrs"]) >= len(row["source_attrs"])
        row["planned_complete"] = complete
        if not complete:
            gaps.append(identifier)
        rows.append(row)

    for constraint in analysis.get("visual_constraints") or []:
        identifier = str(constraint.get("source_id") or constraint.get("id"))
        item = by_id.get(identifier)
        preserved = existing.get(identifier, {})
        evidence = structured_evidence(item)
        row = {
            "source_id": identifier,
            "kind": "visual",
            "ui_node": constraint.get("ui_node"),
            "constraint": constraint.get("constraint"),
            "source_expression": constraint.get("expression"),
            "source_evidence": constraint.get("evidence") or [],
            "target_file": preserved.get(
                "target_file", evidence.get("target_file", "")
            ),
            "target_locator": preserved.get(
                "target_locator", evidence.get("target_locator", "")
            ),
            "target_property": preserved.get(
                "target_property", evidence.get("target_property", "")
            ),
            "target_value": preserved.get(
                "target_value", evidence.get("target_value", "")
            ),
            "conversion": preserved.get(
                "conversion", evidence.get("conversion", "identity")
            ),
            "rationale": preserved.get(
                "rationale", evidence.get("rationale", "")
            ),
            "mapping_status": (item or {}).get("status", "missing"),
        }
        compose_presence = constraint.get("constraint") == "compose-view-presence"
        complete = bool(row["target_file"] and row["target_locator"])
        if not compose_presence:
            complete = complete and bool(row["target_property"] and row["target_value"])
        if row["conversion"] in {"dynamic", "platform", "accepted-difference"}:
            complete = complete and bool(row["rationale"])
        row["planned_complete"] = complete
        if not complete or not item or item.get("status") not in OK:
            gaps.append(identifier)
        rows.append(row)

    summary = {
        "ui_nodes": len(flatten_nodes(analysis.get("view_tree"))),
        "visual_constraints": len(analysis.get("visual_constraints") or []),
        "rows": len(rows),
        "planned_complete": len(rows) - len(gaps),
    }
    result = {
        "schema_version": "2.0-source-target-pixel-contract",
        "summary": summary,
        "rows": rows,
        "gaps": gaps,
        "passed": bool(rows) and not gaps,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), **summary}, ensure_ascii=False))
    if args.strict and not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
