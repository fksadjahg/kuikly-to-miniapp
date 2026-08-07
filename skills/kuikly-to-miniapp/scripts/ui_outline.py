#!/usr/bin/env python3
"""Draft and validate a lightweight, primary-region UI outline for Gate B.

This deliberately reuses the existing AST/component inventory. It does not repeat
the full per-node visual matrix owned by Gate C.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


PLACEHOLDERS = {"", "todo", "tbd", "unknown", "source-review-required", "pending"}
DISPOSITION_STATUSES = {
    "nested",
    "technical-wrapper",
    "state-only",
    "duplicate-slot",
    "platform-not-visible",
    "merged-into-region",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value: object) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", str(value or "region"))
    return re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower() or "region"


def candidate_regions(component_inventory: dict) -> tuple[str, list[dict]]:
    """Return preserve-boundary calls owned by the dominant page-content owner."""
    components = [
        item for item in component_inventory.get("components") or []
        if isinstance(item, dict)
        and item.get("source_id")
        and item.get("owner")
        and item.get("boundary_policy") == "preserve"
    ]
    if not components:
        return "", []
    owner_counts = Counter(str(item["owner"]) for item in components)
    owner = owner_counts.most_common(1)[0][0]
    candidates = [item for item in components if str(item.get("owner")) == owner]
    candidates.sort(key=lambda item: (
        int(((item.get("source_evidence") or [{}])[0]).get("line") or 0),
        str(item.get("source_id")),
    ))
    return owner, candidates


def outline_required(component_inventory: dict, source_kind: str | None = None) -> bool:
    # The outline is a page-level primary-region planning aid. A ComposeView's
    # nested custom children are component boundaries, not independent page
    # regions; Gate C still validates every UI node and visual constraint.
    if source_kind == "component":
        return False
    _, candidates = candidate_regions(component_inventory)
    return len(candidates) >= 2


def build_draft(source_analysis: dict, component_inventory: dict) -> dict:
    owner, candidates = candidate_regions(component_inventory)
    regions = []
    for index, item in enumerate(candidates, start=1):
        evidence = item.get("source_evidence") or []
        line = int((evidence[0] if evidence else {}).get("line") or index)
        regions.append({
            "region_id": f"{slug(item.get('name'))}-{line}",
            "order": index,
            "name": item.get("name") or "Region",
            "source_ids": [str(item["source_id"])],
            "visibility_condition": "source-review-required",
            "layout_summary": "source-review-required",
            "data_sources": [],
            "data_scenarios": [],
            "assets": [],
            "visible_copy": [],
            "target_strategy": "source-review-required",
            "source_evidence": evidence,
            "review_status": "source-review-required",
        })
    return {
        "schema_version": "1.0-light",
        "status": "source-review-required",
        "policy": "primary-regions-only",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": (source_analysis.get("identity") or {}).get("source_path"),
        "primary_owner": owner,
        "candidate_source_ids": [str(item["source_id"]) for item in candidates],
        "regions": regions,
        "candidate_dispositions": [],
        "unresolved": [
            "Review, merge, or disposition every candidate primary region before Gate B."
        ] if candidates else [],
    }


def _non_placeholder(value: object) -> bool:
    return str(value or "").strip().lower() not in PLACEHOLDERS


def validate_outline(
    outline: dict,
    component_inventory: dict,
    source_kind: str | None = None,
) -> dict:
    _, candidates = candidate_regions(component_inventory)
    candidate_ids = {str(item["source_id"]) for item in candidates}
    failures: list[str] = []
    regions = outline.get("regions") or []
    dispositions = outline.get("candidate_dispositions") or []
    if outline.get("schema_version") != "1.0-light":
        failures.append("ui-outline schema_version must be 1.0-light")
    if outline.get("status") != "reviewed":
        failures.append("ui-outline status must be reviewed")
    if outline.get("unresolved"):
        failures.append("ui-outline unresolved must be empty")
    if outline_required(component_inventory, source_kind=source_kind) and len(regions) < 2:
        failures.append("ui-outline must retain at least two reviewed primary regions")

    covered: set[str] = set()
    region_ids: set[str] = set()
    orders: set[int] = set()
    for index, region in enumerate(regions):
        prefix = f"regions[{index}]"
        region_id = str(region.get("region_id") or "")
        order = region.get("order")
        if not _non_placeholder(region_id):
            failures.append(f"{prefix}.region_id is required")
        elif region_id in region_ids:
            failures.append(f"duplicate region_id: {region_id}")
        region_ids.add(region_id)
        if not isinstance(order, int) or order < 1:
            failures.append(f"{prefix}.order must be a positive integer")
        elif order in orders:
            failures.append(f"duplicate region order: {order}")
        if isinstance(order, int):
            orders.add(order)
        source_ids = region.get("source_ids") or []
        if not source_ids:
            failures.append(f"{prefix}.source_ids must not be empty")
        duplicate_assignments = sorted(set(str(item) for item in source_ids) & covered)
        if duplicate_assignments:
            failures.append(
                f"{prefix}.source_ids assigned more than once: "
                + ", ".join(duplicate_assignments)
            )
        covered.update(str(item) for item in source_ids)
        for field in ("visibility_condition", "layout_summary", "target_strategy"):
            if not _non_placeholder(region.get(field)):
                failures.append(f"{prefix}.{field} requires source-reviewed content")
        for field in (
            "data_sources", "data_scenarios", "assets", "visible_copy", "source_evidence",
        ):
            if not isinstance(region.get(field), list):
                failures.append(f"{prefix}.{field} must be an array")
        data_sources = region.get("data_sources") or []
        target_shapes: set[str] = set()
        for source_index, source in enumerate(data_sources):
            source_prefix = f"{prefix}.data_sources[{source_index}]"
            if not isinstance(source, dict):
                failures.append(
                    f"{source_prefix} must be an object with name/source_shape/"
                    "target_shapes/normalization"
                )
                continue
            for field in ("name", "source_shape", "normalization"):
                if not _non_placeholder(source.get(field)):
                    failures.append(f"{source_prefix}.{field} is required")
            shapes = source.get("target_shapes")
            if not isinstance(shapes, list) or not shapes or not all(
                _non_placeholder(item) for item in shapes
            ):
                failures.append(f"{source_prefix}.target_shapes must be a non-empty array")
            else:
                target_shapes.update(str(item) for item in shapes)
        scenarios = region.get("data_scenarios") or []
        if data_sources:
            by_name = {}
            for scenario_index, scenario in enumerate(scenarios):
                scenario_prefix = f"{prefix}.data_scenarios[{scenario_index}]"
                if not isinstance(scenario, dict):
                    failures.append(f"{scenario_prefix} must be an object")
                    continue
                name = str(scenario.get("name") or "")
                if not _non_placeholder(name):
                    failures.append(f"{scenario_prefix}.name is required")
                    continue
                if name in by_name:
                    failures.append(f"{prefix}.data_scenarios has duplicate name: {name}")
                by_name[name] = scenario
                for field in ("expected_visibility", "expected_content"):
                    if not _non_placeholder(scenario.get(field)):
                        failures.append(f"{scenario_prefix}.{field} is required")
            required_scenarios = {"empty", "populated"}
            if "observable-array-like" in target_shapes:
                required_scenarios.add("observable-array-like")
            if "serialized-json" in target_shapes:
                required_scenarios.update({"serialized-json", "malformed"})
            missing_scenarios = sorted(required_scenarios - set(by_name))
            if missing_scenarios:
                failures.append(
                    f"{prefix}.data_scenarios missing risk cases: "
                    + ", ".join(missing_scenarios)
                )
        if not region.get("source_evidence"):
            failures.append(f"{prefix}.source_evidence must not be empty")
        if region.get("review_status") != "reviewed":
            failures.append(f"{prefix}.review_status must be reviewed")

    if orders and sorted(orders) != list(range(1, len(regions) + 1)):
        failures.append("ui-outline region order must be contiguous from 1")

    disposition_ids: set[str] = set()
    for index, item in enumerate(dispositions):
        source_id = str(item.get("source_id") or "")
        if not source_id:
            failures.append(f"candidate_dispositions[{index}].source_id is required")
            continue
        if source_id in covered or source_id in disposition_ids:
            failures.append(
                f"candidate_dispositions[{index}].source_id assigned more than once: {source_id}"
            )
        disposition_ids.add(source_id)
        if item.get("status") not in DISPOSITION_STATUSES:
            failures.append(
                f"candidate_dispositions[{index}].status must be a supported disposition"
            )
        if not _non_placeholder(item.get("reason")):
            failures.append(f"candidate_dispositions[{index}].reason is required")

    missing = sorted(candidate_ids - covered - disposition_ids)
    unknown = sorted((covered | disposition_ids) - candidate_ids)
    if missing:
        failures.append("primary region candidates without review: " + ", ".join(missing))
    if unknown:
        failures.append("ui-outline references unknown primary candidates: " + ", ".join(unknown))
    return {
        "schema_version": "1.0-light-validation",
        "passed": not failures,
        "failures": failures,
        "counts": {
            "candidate_regions": len(candidate_ids),
            "reviewed_regions": len(regions),
            "dispositions": len(disposition_ids),
            "covered_candidates": len(candidate_ids - set(missing)),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    draft = subparsers.add_parser("draft")
    draft.add_argument("--source-analysis", required=True)
    draft.add_argument("--component-inventory", required=True)
    draft.add_argument("--output", required=True)
    validate = subparsers.add_parser("validate")
    validate.add_argument("--outline", required=True)
    validate.add_argument("--component-inventory", required=True)
    validate.add_argument("--source-kind", choices=("page", "component"))
    validate.add_argument("--report-out")
    args = parser.parse_args()

    inventory = read_json(Path(args.component_inventory).resolve())
    if args.command == "draft":
        analysis = read_json(Path(args.source_analysis).resolve())
        output = Path(args.output).resolve()
        write_json(output, build_draft(analysis, inventory))
        print(json.dumps({"output": str(output), "status": "source-review-required"}))
        return

    outline = read_json(Path(args.outline).resolve())
    result = validate_outline(outline, inventory, source_kind=args.source_kind)
    if args.report_out:
        write_json(Path(args.report_out).resolve(), result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["passed"] else 2)


if __name__ == "__main__":
    main()
