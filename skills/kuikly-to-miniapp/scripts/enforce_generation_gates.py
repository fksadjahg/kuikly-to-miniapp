#!/usr/bin/env python3
"""Hard gates that block Kuikly → Taro code generation on dirty source/mapping.

Three competitive advantages vs free-form LLM conversion:
1. Collection/analysis unclean → refuse business generation
2. Mapping missing required source_id → refuse business generation
3. Always leave a machine-checkable gate report for the session

Stages:
  collect   coverage from analysis.json / source-analysis coverage
  analyze   source-analysis completeness and dispositioned unresolved
  map       every required (or selected tier) source_id has a mapping entry
  generate  collect + analyze + map (default for business migration)
  scaffold  soft-check only; allows explicit scaffold-only generation

Delivery-tier policy (see references/kuikly/source-analysis-rules.md, Delivery Tiers):
  refined analysis classifies scope but never relaxes incomplete source coverage
  complete conversion checks required + supporting tiers; noise is disposition-only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Set

from interaction_contracts import required_source_ids, validate_contract
from ui_outline import outline_required, validate_outline

SOURCE_COLLECTIONS = {
    "params": "param",
    "state": "state",
    "observables": "state",
    "computed": "computed",
    "handles": "handle",
    "lifecycle": "lifecycle",
    "public_methods": "method",
    "methods": "method",
    "actions": "method",
    "requests": "request",
    "effects": "effect",
    "events": "event",
    "platform_capabilities": "capability",
    "modules": "capability",
    "assets": "asset",
    "asset_inventory": "asset",
    "copy_matrix": "copy",
    "cleanup": "cleanup",
    "routes": "route",
    "lists": "list",
    "visual_constraints": "visual",
}

IMPLEMENTEDISH = {
    "done",
    "implemented",
    "verified",
    "build-verified",
    "runtime-verified",
    "accepted-difference",
    "pending",  # mapped but not yet coded is OK for generation start
}
DELIVERY_POLICY_VERSION = "2.0-complete-coverage"
BOUNDARY_CONTRACT_FIELDS = {
    "planned_target",
    "props",
    "events",
    "state_owner",
    "lifecycle",
    "visual_scope",
    "interaction_scope",
    "child_components",
}
OWNER_CONTRACT_FIELDS = {
    "planned_target",
    "public_api",
    "state",
    "requests",
    "effects",
    "consumers",
    "error_settle",
}
VISUAL_CONTRACT_FIELDS = {
    "planned_target",
    "nodes",
    "constraints",
    "assets",
    "copy_branches",
    "conditions",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value: str) -> str:
    value = str(value or "unknown")
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return value or "unknown"


def semantic_name(value: str) -> str:
    value = str(value or "unknown")
    value = re.sub(r"\(.*$", "", value)
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", value)
    return tokens[-1] if tokens else value


def feature_id(category: str, name: str) -> str:
    return f"{slug(category)}.{slug(semantic_name(name))}"


def item_name(item) -> str:
    if isinstance(item, str):
        return item
    for key in ("id", "name", "source", "source_call", "component", "reference", "feature_id"):
        if isinstance(item, dict) and item.get(key):
            return str(item[key])
    return "unknown"


def is_dispositioned_unresolved(item) -> bool:
    if not isinstance(item, dict):
        return False
    status = str(item.get("status") or item.get("resolution_status") or "").lower()
    mapping_level = str(item.get("mapping_level") or "").lower()
    disposition = item.get("disposition") or item.get("manual_decision") or item.get("decision")
    accepted = item.get("accepted_by") or item.get("accepted_reason")
    if status in {
        "manual",
        "manual-decision",
        "degraded",
        "unsupported",
        "accepted-difference",
        "documented-difference",
    }:
        return True
    if mapping_level in {"manual", "degraded", "unsupported"}:
        return True
    return bool(disposition or accepted)


def iter_mapping_entries(value):
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and (
                item.get("source_id") or item.get("source") or item.get("category")
            ):
                yield item
            else:
                yield from iter_mapping_entries(item)
    elif isinstance(value, dict):
        if value.get("source_id") or value.get("source") or (
            value.get("category") and value.get("target") is not None
        ):
            yield value
        else:
            for child in value.values():
                yield from iter_mapping_entries(child)


def delivery_summary(analysis: dict) -> dict:
    delivery = analysis.get("delivery") or {}
    summary = delivery.get("summary") or {}
    return summary if isinstance(summary, dict) else {}


def discover_source_ids(analysis: dict, tiers: Optional[Set[str]] = None) -> list:
    tiers = tiers or {"required", "supporting", "noise"}
    delivery = analysis.get("delivery") or {}
    features = delivery.get("features")
    if isinstance(features, list) and features:
        out = []
        for item in features:
            tier = item.get("delivery_tier") or "required"
            if tier not in tiers:
                continue
            out.append(
                {
                    "source_id": item.get("source_id")
                    or feature_id(item.get("category", "unknown"), item.get("name", "unknown")),
                    "category": item.get("category") or "unknown",
                    "name": item.get("name") or item.get("source_id"),
                    "delivery_tier": tier,
                }
            )
        return sorted(out, key=lambda item: item["source_id"])

    discovered = {}
    for collection, category in SOURCE_COLLECTIONS.items():
        values = analysis.get(collection, [])
        if isinstance(values, dict):
            values = list(values.values())
        for raw in values or []:
            name = item_name(raw)
            identifier = None
            if isinstance(raw, dict):
                identifier = raw.get("id") if category == "visual" else raw.get("feature_id")
                identifier = identifier or raw.get("id")
            identifier = identifier or feature_id(category, name)
            tier = "required"
            if isinstance(raw, dict) and raw.get("delivery_tier"):
                tier = raw["delivery_tier"]
            elif "delivery" not in analysis:
                # Unrefined analysis: treat all as required (legacy Gate B).
                tier = "required"
            if tier not in tiers:
                continue
            discovered[identifier] = {
                "source_id": identifier,
                "category": category,
                "name": name,
                "delivery_tier": tier,
            }
    return sorted(discovered.values(), key=lambda item: item["source_id"])


def coverage_blockers(
    analysis: dict,
    collector_analysis: Optional[dict] = None,
    allow_truncated_when_delivery_ready: bool = False,
) -> list:
    failures = []
    coverage = (
        analysis.get("source_coverage")
        or analysis.get("coverage")
        or (collector_analysis or {}).get("coverage")
        or {}
    )
    summary = delivery_summary(analysis)
    delivery_ready = bool(summary.get("delivery_ready") or analysis.get("delivery_status") == "ready")

    if not isinstance(coverage, dict) or not coverage:
        failures.append("source coverage is missing")
        return failures

    truncated = coverage.get("truncated")
    if truncated is not False:
        if allow_truncated_when_delivery_ready and delivery_ready and truncated is True:
            pass  # refined large-page path
        else:
            failures.append("source coverage must explicitly declare truncated=false")
            if truncated is True:
                failures.append("source coverage is truncated")
    for key in ("unexpanded_dependencies", "ambiguous_project_symbols", "unresolved_assets"):
        value = coverage.get(key)
        if value:
            if allow_truncated_when_delivery_ready and delivery_ready and key in {
                "unexpanded_dependencies",
                "ambiguous_project_symbols",
            }:
                # Large-page refined path: keep as soft warning; agent must still classify.
                failures.append(
                    f"coverage.{key} is not empty ({len(value) if hasattr(value, '__len__') else 1}); "
                    "refine/disposition before claiming full context"
                )
            else:
                failures.append(
                    f"coverage.{key} is not empty ({len(value) if hasattr(value, '__len__') else 1})"
                )
    if coverage.get("call_site_review_status") == "required-missing":
        failures.append("component call-site review is required but missing")
    if coverage.get("contract_boundary_review_status") == "required-missing":
        failures.append("component contract boundary review is required but missing")
    for blocker in coverage.get("collection_blockers") or []:
        kind = blocker.get("kind") if isinstance(blocker, dict) else str(blocker)
        failures.append(f"coverage.collection_blockers contains {kind}")
    unresolved_symbols = coverage.get("unresolved_project_symbols") or []
    if unresolved_symbols and coverage.get("complete_enough_to_claim_full_context") is not True:
        if not (allow_truncated_when_delivery_ready and delivery_ready):
            failures.append(
                f"coverage.unresolved_project_symbols still present ({len(unresolved_symbols)}); "
                "resolve or classify before claiming full context"
            )

    collection_model = str(
        (collector_analysis or {}).get("collection_model")
        or coverage.get("collection_model")
        or ""
    )
    capability_context = coverage.get("capability_context") or {}
    if collection_model.startswith("2.") or capability_context:
        closure = coverage.get("dependency_closure") or {}
        if closure.get("status") != "closed" or closure.get("fixed_point_reached") is not True:
            failures.append(
                "coverage.dependency_closure must reach a closed fixed point before planning"
            )
        if int(closure.get("unresolved_business_edge_count") or 0) != 0:
            failures.append(
                "coverage.dependency_closure still has unresolved business edges"
            )
        if capability_context.get("status") != "ready":
            failures.append(
                "coverage.capability_context must be ready; build bounded capability packets"
            )
        if capability_context.get("blockers"):
            failures.append(
                f"coverage.capability_context has {len(capability_context.get('blockers') or [])} blocker(s)"
            )
        if int(capability_context.get("candidate_only_materialized_count") or 0) != 0:
            failures.append(
                "candidate-only raw source was materialized into Agent capability context"
            )
        peak_bytes = int(capability_context.get("peak_packet_bytes") or 0)
        max_bytes = int(capability_context.get("max_packet_bytes") or 0)
        if not max_bytes or peak_bytes > max_bytes:
            failures.append(
                f"capability packet budget exceeded ({peak_bytes}/{max_bytes or 'missing'} bytes)"
            )
    return failures


def analyze_blockers(
    analysis: dict,
    allow_refined_delivery: bool = False,
) -> list:
    failures = []
    analysis_status = str(analysis.get("analysis_status") or "").lower()
    summary = delivery_summary(analysis)
    delivery_ready = bool(summary.get("delivery_ready") or analysis.get("delivery_status") == "ready")

    if analysis_status != "complete":
        if allow_refined_delivery and delivery_ready:
            pass
        else:
            failures.append(
                f"source analysis status is {analysis_status or 'missing'}, expected complete"
            )

    blockers = analysis.get("analysis_blockers") or analysis.get("collection_blockers") or []
    if isinstance(blockers, dict):
        blocker_count = len(blockers)
    elif isinstance(blockers, list):
        blocker_count = len(blockers)
    else:
        blocker_count = 1 if blockers else 0
    if blocker_count:
        failures.append(f"source analysis has {blocker_count} analysis blocker(s)")

    unresolved = analysis.get("unresolved") or analysis.get("unresolved_items") or []
    if isinstance(unresolved, dict):
        unresolved_values = list(unresolved.values())
    elif isinstance(unresolved, list):
        unresolved_values = unresolved
    elif unresolved:
        unresolved_values = [unresolved]
    else:
        unresolved_values = []

    blocking_unresolved = []
    for item in unresolved_values:
        if is_dispositioned_unresolved(item):
            continue
        # With refined tiers, only required unresolved blocks Gate A.
        if allow_refined_delivery and isinstance(item, dict):
            tier = item.get("delivery_tier") or "supporting"
            if tier != "required":
                continue
        blocking_unresolved.append(item)
    if blocking_unresolved:
        failures.append(
            f"source analysis has {len(blocking_unresolved)} unresolved item(s) without "
            "manual/degraded/unsupported/accepted-difference disposition"
        )

    source_objects = 0
    for collection in SOURCE_COLLECTIONS:
        value = analysis.get(collection, [])
        if isinstance(value, dict):
            source_objects += len(value)
        elif isinstance(value, list):
            source_objects += len(value)
        elif value:
            source_objects += 1
    if source_objects == 0:
        failures.append("source analysis has no source capability objects")

    if allow_refined_delivery and delivery_ready:
        required_count = (summary.get("feature_counts") or {}).get("required")
        if required_count is not None and required_count <= 0:
            failures.append("refined delivery_ready but required feature set is empty")

    failures.extend(ui_tree_blockers(analysis))
    return failures


def ui_tree_blockers(analysis: dict) -> list:
    """Gate A visual hierarchy: flat candidate-tree must not reach codegen.

    Historical failure: brace-naive UI extractors flattened ComposeView trees into
    sibling roots with empty children, starving visual_* source_ids and shipping
    empty-shell pages while Gate A still passed on symbol coverage alone.
    """
    failures = []
    structural = analysis.get("structural_ast") or {}
    structural_blockers = structural.get("analysis_blockers") or []
    structural_coverage = structural.get("coverage") or {}
    if structural_blockers:
        failures.append(
            f"structural AST has {len(structural_blockers)} unresolved blocker(s)"
        )
    if structural and structural_coverage.get("ui_tree_node_coverage") != 100.0:
        failures.append(
            "structural AST ui_tree_node_coverage must be 100% before planning"
        )
    identity = analysis.get("identity") or {}
    kind = str(
        analysis.get("source_kind")
        or analysis.get("kind")
        or identity.get("kind")
        or ""
    ).lower()
    # Pages always need a nested tree. Components with any UI roots do too.
    view_tree = analysis.get("view_tree")
    if not isinstance(view_tree, dict):
        if kind in {"page", "component", ""}:
            failures.append("view_tree missing or not an object")
        return failures

    status = str(view_tree.get("status") or "")
    nested = int(view_tree.get("nested_child_count") or 0)
    roots = view_tree.get("roots") or []
    visual = analysis.get("visual_constraints")
    if not isinstance(visual, list):
        visual = []

    needs_ui = kind in {"page", "component"} or bool(roots)
    if not needs_ui:
        return failures

    if status and status != "complete-tree":
        failures.append(
            f"view_tree.status={status} (expected complete-tree); "
            "UI nesting was not extracted — fix analyzer before business codegen"
        )
    elif not status and roots and nested <= 0:
        failures.append(
            "view_tree has roots but nested_child_count=0 (flat candidate-tree); "
            "cannot map visual hierarchy"
        )
    if roots and nested <= 0:
        failures.append(
            "view_tree.nested_child_count must be > 0 for pages/components with UI roots"
        )
    if kind == "page" and not visual:
        failures.append(
            "visual_constraints is empty on a page analysis; ComposeView/style "
            "constraints must become required visual source_ids before mapping"
        )
    elif kind == "component" and roots and not visual:
        failures.append(
            "visual_constraints is empty on a component with UI roots"
        )

    # 视觉约束数量正常并不证明资源和文案分支已被盘点。历史上分析器能产出
    # 数百条宽高/颜色约束，却完全漏掉 Image/Icon 与 Text 分支，Gate A 仍会放行。
    nodes = []
    stack = list(roots)
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        nodes.append(node)
        stack.extend(node.get("children") or [])
    image_kinds = {"image", "wgimage", "icon", "pag", "apng", "video"}
    has_asset_nodes = any(
        str(node.get("component") or node.get("name") or "").lower() in image_kinds
        for node in nodes
    )
    has_text_nodes = any(
        str(node.get("component") or node.get("name") or "").lower() in {"text", "richtext", "link"}
        or bool(node.get("content_inputs"))
        for node in nodes
    )
    asset_inventory = analysis.get("asset_inventory")
    copy_matrix = analysis.get("copy_matrix")
    if has_asset_nodes and not asset_inventory:
        failures.append(
            "asset_inventory is empty although reachable Image/Icon/PAG/media nodes exist"
        )
    for item in asset_inventory or []:
        if not isinstance(item, dict):
            continue
        source_id = item.get("source_id") or "asset.unknown"
        kind = item.get("asset_kind")
        status = item.get("status")
        if status == "source-review-required":
            failures.append(f"{source_id} has an unresolved visible asset source")
        if kind in {"page_assets", "common_assets"} and not item.get("local_path"):
            failures.append(
                f"{source_id} is {kind} but has no uniquely resolved local_path"
            )
        resolved_ref = str(item.get("resolved_source_ref") or item.get("source_ref") or "")
        if kind == "other" and re.fullmatch(
            r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Z0-9_]*", resolved_ref
        ):
            failures.append(
                f"{source_id} is still a static symbol classified as asset_kind=other"
            )
    if has_text_nodes and not copy_matrix:
        failures.append(
            "copy_matrix is empty although reachable Text/RichText/Link content exists"
        )
    return failures


def mapping_blockers(
    analysis: dict,
    mapping_document: dict,
    tiers: Set[str],
    require_implementation_evidence: bool = False,
) -> list:
    failures = []
    root = mapping_document.get("mapping_inventory", mapping_document)
    entries = list(iter_mapping_entries(root))
    real_entries = []
    for item in entries:
        if not item.get("source_id") and item.get("target") is None and not item.get("decision"):
            continue
        real_entries.append(item)

    if not real_entries:
        failures.append(
            "mapping_inventory has no real semantic entries "
            "(scaffold empty category buckets do not count)"
        )
        return failures

    by_id = {}
    duplicates = []
    for item in real_entries:
        source = item.get("source") or item.get("source_id") or "unknown"
        source_id = item.get("source_id") or feature_id(item.get("category", "unknown"), source)
        if source_id in by_id:
            duplicates.append(source_id)
        by_id[source_id] = item
    if duplicates:
        failures.append(
            "mapping_inventory has duplicate source_id(s): "
            + ", ".join(sorted(set(duplicates))[:20])
        )

    discovered = discover_source_ids(analysis, tiers=tiers)
    if not discovered:
        failures.append(
            "no discoverable source_ids for selected tiers; "
            "run refine_source_analysis.py or widen --tiers"
        )
        return failures

    missing = [item["source_id"] for item in discovered if item["source_id"] not in by_id]
    if missing:
        preview = ", ".join(missing[:20])
        extra = "" if len(missing) <= 20 else f" ... and {len(missing) - 20} more"
        failures.append(
            f"mapping_inventory missing {len(missing)}/{len(discovered)} "
            f"source_id(s) in tiers={sorted(tiers)}: {preview}{extra}"
        )

    incomplete = []
    selected_ids = {item["source_id"] for item in discovered}
    boundary_entries = {
        source_id: item
        for source_id, item in by_id.items()
        if (
            item.get("category") == "component"
            and item.get("mapping_level") in {
                "reuse-component", "new-component", "platform-adapter", "reuse", "project-adapter",
            }
        ) or (
            item.get("category") == "owner-boundary"
            and item.get("mapping_level") in {
                "new-store", "new-module", "reuse", "project-adapter",
            }
        ) or (
            item.get("category") == "visual-boundary"
            and item.get("mapping_level") in {
                "composed", "new-component", "reuse", "project-adapter",
            }
        )
    }
    for source_id in sorted(selected_ids & set(by_id)):
        item = by_id[source_id]
        needed = []
        covered_by = item.get("covered_by_boundary")
        if covered_by:
            boundary = boundary_entries.get(str(covered_by))
            contract = (boundary or {}).get("target_contract")
            if not boundary:
                incomplete.append(
                    f"{source_id} covered_by_boundary={covered_by} has no component mapping"
                )
                continue
            if not isinstance(contract, dict):
                incomplete.append(
                    f"{source_id} covered_by_boundary={covered_by} has no boundary target_contract"
                )
                continue
            required_fields = (
                OWNER_CONTRACT_FIELDS
                if boundary.get("category") == "owner-boundary"
                else (
                    VISUAL_CONTRACT_FIELDS
                    if boundary.get("category") == "visual-boundary"
                    else BOUNDARY_CONTRACT_FIELDS
                )
            )
            missing_contract = sorted(
                key for key in required_fields
                if key not in contract or contract.get(key) in (None, "", "unresolved")
            )
            covered_ids = set(str(value) for value in contract.get("covered_source_ids") or [])
            if source_id not in covered_ids:
                missing_contract.append("covered_source_ids")
            if missing_contract:
                incomplete.append(
                    f"{source_id} boundary contract {covered_by} missing "
                    + ",".join(missing_contract)
                )
            if item.get("category") == "asset":
                atomic = item.get("target_contract")
                atomic_missing = [
                    key for key in ("source_ref", "asset_kind", "mapping_strategy")
                    if not isinstance(atomic, dict)
                    or atomic.get(key) in (None, "", "unresolved")
                ]
                if isinstance(atomic, dict) and atomic.get("mapping_strategy") == "copy-local":
                    for key in ("local_path", "target_asset"):
                        if atomic.get(key) in (None, "", "unresolved"):
                            atomic_missing.append(key)
                if atomic_missing:
                    incomplete.append(
                        f"{source_id} inherited asset obligation missing "
                        + ",".join(sorted(set(atomic_missing)))
                    )
            # 内部能力仍逐 source_id 保留，但目标合同由已审阅的组件边界合同继承，
            # 避免对 createAttr/helper/视觉原子项重复填写同一目标文件。
            continue
        if not item.get("source_id"):
            needed.append("source_id")
        if not item.get("category"):
            needed.append("category")
        if not item.get("mapping_level"):
            needed.append("mapping_level")
        if item.get("target") in (None, "", "unknown") and item.get("mapping_level") not in {
            "unsupported",
            "manual",
            "degraded",
        }:
            needed.append("target")
        if not item.get("decision"):
            needed.append("decision")
        if not item.get("source_evidence"):
            needed.append("source_evidence")
        target_contract = item.get("target_contract")
        if item.get("mapping_level") not in {"unsupported", "manual", "degraded"}:
            if not isinstance(target_contract, dict) or not target_contract:
                needed.append("target_contract")
            elif require_implementation_evidence and not target_contract.get("target_evidence"):
                needed.append("target_contract.target_evidence")
        allowed_statuses = {"planned"} if not require_implementation_evidence else set()
        if item.get("status") not in IMPLEMENTEDISH | allowed_statuses and item.get("status") not in {
            "blocked",
            "accepted-difference",
        }:
            if not item.get("status"):
                needed.append("status")
        if needed:
            incomplete.append(f"{source_id} missing {','.join(needed)}")
    if incomplete:
        preview = "; ".join(incomplete[:15])
        extra = "" if len(incomplete) <= 15 else f"; ... and {len(incomplete) - 15} more"
        failures.append(f"mapping entries incomplete: {preview}{extra}")
    return failures


def component_boundary_blockers(component_inventory: Optional[dict], mapping_document: dict) -> list:
    if not component_inventory:
        return ["component-inventory.json is required for plan/generate"]
    entries = list(iter_mapping_entries(mapping_document.get("mapping_inventory", mapping_document)))
    by_id = {str(item.get("source_id")): item for item in entries if item.get("source_id")}
    failures = []
    preserve_levels = {
        "reuse-component", "new-component", "platform-adapter", "reuse", "project-adapter",
    }
    for component in component_inventory.get("components") or []:
        if component.get("boundary_policy") != "preserve":
            continue
        source_id = str(component.get("source_id"))
        mapping = by_id.get(source_id)
        if not mapping:
            failures.append(f"{source_id}: preserve component has no mapping")
            continue
        if mapping.get("mapping_level") not in preserve_levels:
            failures.append(
                f"{source_id}: preserve component cannot map as "
                f"{mapping.get('mapping_level') or 'empty'}"
            )
            continue
        contract = mapping.get("target_contract")
        if not isinstance(contract, dict):
            failures.append(f"{source_id}: preserve component target_contract must be an object")
            continue
        missing = sorted(
            key for key in BOUNDARY_CONTRACT_FIELDS
            if key not in contract or contract.get(key) in (None, "", "unresolved")
        )
        if missing:
            failures.append(
                f"{source_id}: preserve component boundary contract missing {','.join(missing)}"
            )
    return failures


def evaluate(
    stage: str,
    analysis: Optional[dict],
    mapping: Optional[dict],
    collector: Optional[dict],
    interaction_contracts: Optional[dict] = None,
    component_inventory: Optional[dict] = None,
    ui_outline: Optional[dict] = None,
    use_refined: bool = False,
    tiers: Optional[Set[str]] = None,
):
    tiers = tiers or {"required"}
    result = {
        "stage": stage,
        "passed": True,
        "hard_failures": [],
        "soft_warnings": [],
        "counts": {},
        "policy": {
            "use_refined": use_refined,
            "mapping_tiers": sorted(tiers),
        },
    }
    if analysis is None and stage in {"collect", "analyze", "map", "plan", "generate", "scaffold"}:
        result["hard_failures"].append("source-analysis.json is required")
        result["passed"] = False
        return result

    if use_refined and analysis.get("delivery"):
        policy_version = (analysis.get("delivery") or {}).get("policy_version")
        if policy_version != DELIVERY_POLICY_VERSION:
            result["hard_failures"].append(
                "refined source analysis uses stale or missing delivery policy "
                f"({policy_version or 'missing'}); rerun refine_source_analysis.py"
            )

    # Refined tiers are classification metadata, never permission to waive source debt.
    allow_refined = False

    if stage == "scaffold":
        warnings = coverage_blockers(analysis, collector, allow_truncated_when_delivery_ready=False)
        if analysis and str(analysis.get("analysis_status") or "").lower() != "complete":
            warnings.append(
                f"analysis_status={analysis.get('analysis_status')}; scaffold allowed only with --scaffold-only"
            )
        result["soft_warnings"] = warnings
        result["passed"] = True
        return result

    if stage in {"collect", "analyze", "plan", "generate"}:
        failures = coverage_blockers(
            analysis,
            collector,
            allow_truncated_when_delivery_ready=allow_refined,
        )
        result["hard_failures"].extend(failures)

    if stage in {"analyze", "plan", "generate"}:
        failures = analyze_blockers(analysis, allow_refined_delivery=allow_refined)
        for item in failures:
            if item not in result["hard_failures"]:
                result["hard_failures"].append(item)

    if stage in {"map", "plan", "generate"}:
        if mapping is None:
            result["hard_failures"].append("mapping inventory JSON is required")
        else:
            # Gate B is a planning gate: new targets do not have code-line or
            # compiled evidence yet. Gate C (`enforce_delivery_gates.py`) owns
            # implementation/runtime evidence.
            result["hard_failures"].extend(
                mapping_blockers(
                    analysis,
                    mapping,
                    tiers,
                    require_implementation_evidence=False,
                )
            )
            if stage in {"plan", "generate"}:
                result["hard_failures"].extend(
                    component_boundary_blockers(component_inventory, mapping)
                )
                analysis_kind = str((analysis.get("identity") or {}).get("kind") or "")
                if component_inventory and outline_required(
                    component_inventory, source_kind=analysis_kind
                ):
                    if ui_outline is None:
                        result["hard_failures"].append(
                            "reviewed ui-outline.json is required for pages with multiple primary regions"
                        )
                    else:
                        ui_result = validate_outline(
                            ui_outline, component_inventory, source_kind=analysis_kind
                        )
                        result["hard_failures"].extend(
                            f"ui-outline: {item}" for item in ui_result["failures"]
                        )
                        result["counts"]["ui_outline"] = ui_result["counts"]
            discovered = discover_source_ids(analysis, tiers=tiers)
            mapped = list(iter_mapping_entries(mapping.get("mapping_inventory", mapping)))
            result["counts"].update({
                "discovered_source_ids": len(discovered),
                "mapping_entries": len(mapped),
                "mapping_tiers": sorted(tiers),
            })
        required_interactions = required_source_ids(analysis)
        if required_interactions:
            if interaction_contracts is None:
                result["hard_failures"].append(
                    "interaction-contracts.json is required because required user events/routes exist"
                )
            else:
                contracts = interaction_contracts.get("interactions") or []
                covered = set()
                for contract in contracts:
                    if contract.get("delivery_tier", "required") != "required":
                        continue
                    covered.update(str(item) for item in contract.get("source_ids") or [])
                    result["hard_failures"].extend(validate_contract(contract, "map"))
                missing_interactions = sorted(required_interactions - covered)
                if missing_interactions:
                    result["hard_failures"].append(
                        "required event/route source_ids without complete interaction contract: "
                        + ", ".join(missing_interactions)
                    )
                result["counts"]["required_interaction_source_ids"] = len(required_interactions)
                result["counts"]["interaction_contracts"] = len(contracts)

    result["passed"] = not result["hard_failures"]
    return result


def parse_tiers(raw: str, include_supporting: bool) -> Set[str]:
    tiers = {
        item.strip()
        for item in (raw or "required,supporting").split(",")
        if item.strip()
    }
    if include_supporting:
        tiers.add("supporting")
    return tiers


def main():
    parser = argparse.ArgumentParser(
        description="Enforce collection/analysis/mapping hard gates before Kuikly→Taro generation."
    )
    parser.add_argument(
        "--stage",
        choices=["collect", "analyze", "map", "plan", "generate", "scaffold"],
        default="plan",
        help="plan/generate=Gate B planning hard gate; Gate C uses enforce_delivery_gates.py",
    )
    parser.add_argument("--source-analysis", required=True, help="Final or refined source-analysis.json")
    parser.add_argument(
        "--collector-analysis",
        help="Optional collector analysis.json for coverage fallback",
    )
    parser.add_argument(
        "--mapping",
        help="Work-directory mapping inventory; required for map/generate",
    )
    parser.add_argument(
        "--interaction-contracts",
        help="Reviewed interaction-contracts.json; required when required events/routes exist",
    )
    parser.add_argument(
        "--component-inventory",
        help="AST-derived component-inventory.json; required for plan/generate",
    )
    parser.add_argument(
        "--ui-outline",
        help="Reviewed lightweight primary-region ui-outline.json; required for multi-region pages",
    )
    parser.add_argument(
        "--report-out",
        help="Write gate result JSON (default: beside source-analysis as generation-gates.json)",
    )
    parser.add_argument(
        "--allow-scaffold-only",
        action="store_true",
        help="Force stage=scaffold semantics even if --stage generate was passed",
    )
    parser.add_argument(
        "--use-refined",
        action="store_true",
        help="Use refined tier annotations; source coverage must still be complete",
    )
    parser.add_argument(
        "--tiers",
        default="required,supporting",
        help="Comma list of delivery tiers for Gate B (default: required,supporting)",
    )
    parser.add_argument(
        "--include-supporting",
        action="store_true",
        help="Also require supporting-tier source_ids in Gate B",
    )
    args = parser.parse_args()

    stage = "scaffold" if args.allow_scaffold_only else args.stage
    analysis_path = Path(args.source_analysis).expanduser().resolve()
    analysis = read_json(analysis_path)

    # Auto-prefer sibling refined file when --use-refined and path is the draft.
    if args.use_refined and analysis_path.name == "source-analysis.json":
        refined = analysis_path.with_name("source-analysis.refined.json")
        if refined.exists() and "delivery" not in analysis:
            analysis = read_json(refined)
            analysis_path = refined

    collector = (
        read_json(Path(args.collector_analysis).expanduser().resolve())
        if args.collector_analysis
        else None
    )
    mapping = None
    if args.mapping:
        mapping = read_json(Path(args.mapping).expanduser().resolve())
    elif stage in {"map", "plan", "generate"}:
        print("error: --mapping is required for map/plan/generate stages", file=sys.stderr)
        raise SystemExit(2)
    interaction_contracts = (
        read_json(Path(args.interaction_contracts).expanduser().resolve())
        if args.interaction_contracts
        else None
    )
    component_inventory = (
        read_json(Path(args.component_inventory).expanduser().resolve())
        if args.component_inventory
        else None
    )
    ui_outline = (
        read_json(Path(args.ui_outline).expanduser().resolve())
        if args.ui_outline
        else None
    )

    tiers = parse_tiers(args.tiers, args.include_supporting)
    # If analysis has no delivery block and user did not ask for refined, keep legacy all-ids Gate B.
    use_refined = args.use_refined or bool(analysis.get("delivery"))
    if not use_refined and "delivery" not in analysis:
        tiers = {"required", "supporting", "noise"}

    result = evaluate(
        stage,
        analysis,
        mapping,
        collector,
        interaction_contracts,
        component_inventory,
        ui_outline,
        use_refined=use_refined,
        tiers=tiers,
    )
    result["generated_at"] = datetime.now(timezone.utc).isoformat()
    result["source_analysis"] = str(analysis_path)
    if args.mapping:
        result["mapping"] = str(Path(args.mapping).expanduser().resolve())
    if args.interaction_contracts:
        result["interaction_contracts"] = str(
            Path(args.interaction_contracts).expanduser().resolve()
        )
    if args.ui_outline:
        result["ui_outline"] = str(Path(args.ui_outline).expanduser().resolve())

    report_out = (
        Path(args.report_out).expanduser().resolve()
        if args.report_out
        else analysis_path.with_name("generation-gates.json")
    )
    write_json(report_out, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
