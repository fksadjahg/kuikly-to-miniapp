#!/usr/bin/env python3
"""Resolve a reviewed, executable Gate B plan without inventing business semantics.

The resolver auto-approves deterministic mappings and emits precise blockers for
requests, routes, assets, copy or interactions whose source contract is incomplete.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from ui_outline import outline_required, validate_outline


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value: object) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value or "unknown"))
    return re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower() or "unknown"


def object_index(analysis: dict) -> dict:
    result = {}
    for collection in (
        "params", "state", "computed", "handles", "lifecycle", "public_methods",
        "actions", "requests", "effects", "events", "routes", "platform_capabilities",
        "cleanup", "lists", "visual_constraints", "asset_inventory", "copy_matrix",
    ):
        for item in analysis.get(collection) or []:
            if not isinstance(item, dict):
                continue
            identifier = item.get("source_id") or item.get("id") or item.get("feature_id")
            if identifier:
                result[str(identifier)] = item
    return result


def enrich_boundary_contracts(entries: list[dict], analysis: dict, inventory: dict) -> None:
    objects = object_index(analysis)
    components = {
        str(item.get("source_id")): item
        for item in inventory.get("components") or []
    }
    edges = analysis.get("execution_edges") or []
    for entry in entries:
        contract = entry.get("target_contract")
        if not isinstance(contract, dict):
            continue
        covered = contract.get("covered_source_ids") or []
        covered_objects = [objects[item] for item in covered if item in objects]
        category = entry.get("category")
        if category == "owner-boundary":
            contract.update({
                "public_api": [
                    item for item in covered_objects
                    if str(item.get("id") or item.get("feature_id") or "").startswith(
                        ("method.", "action.")
                    )
                ],
                "state": [
                    item for item in covered_objects
                    if str(item.get("id") or "").startswith(("state.", "computed."))
                ],
                "requests": [
                    item for item in covered_objects
                    if str(item.get("id") or "").startswith("request.")
                ],
                "effects": [
                    item for item in covered_objects
                    if str(item.get("id") or "").startswith(("effect.", "cleanup."))
                ],
                "consumers": [
                    item for item in edges
                    if item.get("from") in covered or item.get("to") in covered
                ],
                "error_settle": [
                    {
                        "request": item.get("id"),
                        "branches": item.get("branches"),
                        "settle": item.get("settle"),
                    }
                    for item in covered_objects
                    if str(item.get("id") or "").startswith("request.")
                ],
            })
        elif category == "visual-boundary":
            contract.update({
                "nodes": sorted({
                    str(item.get("ui_node"))
                    for item in covered_objects if item.get("ui_node")
                }),
                "constraints": [
                    item for item in covered_objects
                    if str(item.get("id") or "").startswith("visual.")
                ],
                "assets": [
                    item for item in covered_objects
                    if str(item.get("source_id") or "").startswith("asset.")
                ],
                "copy_branches": [
                    item for item in covered_objects
                    if str(item.get("source_id") or "").startswith("copy.")
                ],
                "conditions": [
                    condition
                    for item in covered_objects
                    for condition in (item.get("conditions") or [])
                ],
            })
        elif category == "component":
            component = components.get(str(entry.get("source_id"))) or {}
            owner_names = {
                str(component.get("name") or ""),
                str(component.get("name") or "") + "View",
            }
            contract.update({
                "props": component.get("attrs") or [],
                "events": component.get("events") or [],
                "refs": component.get("refs") or [],
                "state_owner": f"component:{component.get('name')}",
                "lifecycle": [
                    item for item in analysis.get("lifecycle") or []
                    if item.get("owner") in owner_names
                ],
                "visual_scope": [
                    item.get("id") for item in analysis.get("visual_constraints") or []
                    if item.get("owner") in owner_names
                ],
                "interaction_scope": [
                    item.get("id") for item in analysis.get("events") or []
                    if item.get("owner") in owner_names
                ],
                "child_components": component.get("children") or [],
            })


def resolved(value: object) -> bool:
    return value not in (None, "", "unknown", "unresolved", "source-review-required")


def is_static_value(value: object) -> bool:
    if isinstance(value, (bool, int, float)) or value is None:
        return True
    if not isinstance(value, str):
        return isinstance(value, (list, dict))
    text = value.strip()
    return bool(
        re.fullmatch(r"""(?s)(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|true|false|null|-?\d+(?:\.\d+)?|\[\]|\{\})""", text)
    )


def deterministic_contract(entry: dict, source: dict, target_dir: str) -> tuple[dict, list[str]]:
    category = entry.get("category")
    source_id = entry["source_id"]
    blockers = []
    target = f"{target_dir}/index.jsx"
    level = "direct"
    contract = {"planned_target": target, "source_id": source_id}

    if category in {"state", "computed"}:
        target = f"{target_dir}/index.jsx"
        contract.update({
            "state_owner": "Taro component state",
            "type": source.get("type"),
            "initial_value": source.get("initial_value", source.get("default")),
            "reads": source.get("read_sites") or [],
            "writes": source.get("write_sites") or [],
        })
        if category == "state" and (
            not resolved(contract["type"]) or not resolved(contract["initial_value"])
            or not is_static_value(contract["initial_value"])
        ):
            blockers.append(f"{source_id}: state type/initial_value is not generator-safe")
        if category == "computed" and not resolved(source.get("expression")):
            blockers.append(f"{source_id}: computed expression unresolved")
        if category == "computed":
            blockers.append(f"{source_id}: computed getter code is not yet synthesized")
    elif category == "param":
        contract.update({
            "reader": "this.$router.params",
            "name": source.get("name") or entry.get("source"),
            "type": source.get("type") or "String",
            "default": source.get("default") or source.get("initial_value") or "",
        })
        blockers.append(f"{source_id}: page parameter read/use code is not yet synthesized")
    elif category == "lifecycle":
        contract.update({"taro_lifecycle": entry.get("source"), "actions": source.get("actions") or []})
        blockers.append(f"{source_id}: lifecycle action code is not yet synthesized")
    elif category in {"method", "event", "effect", "cleanup", "handle"}:
        contract.update({
            "handler": slug(entry.get("source")).replace("-", "_"),
            "ordered_effects": source.get("actions") or source.get("side_effects") or [],
            "cleanup": source.get("cleanup") or [],
        })
        blockers.append(f"{source_id}: executable {category} target code is not yet synthesized")
    elif category == "request":
        level = "project-adapter"
        target = f"{target_dir}/store.js"
        required = {
            "transport": source.get("transport") or source.get("method"),
            "url": source.get("url"),
            "params": source.get("params"),
            "response_type": source.get("response_type"),
            "branches": source.get("branches"),
            "settle": source.get("settle"),
        }
        missing = [key for key, value in required.items() if not resolved(value)]
        if missing:
            blockers.append(f"{source_id}: request source contract missing {','.join(missing)}")
        contract.update(required)
        contract["api_wrapper"] = "src/service/api.js"
        blockers.append(f"{source_id}: request contract requires project API code synthesis")
    elif category == "route":
        level = "project-adapter"
        destination = source.get("destination")
        helper = source.get("helper")
        if not resolved(destination) or not resolved(helper):
            blockers.append(f"{source_id}: route destination/helper unresolved")
        contract.update({
            "destination": destination,
            "open_helper": helper,
            "params": source.get("params") or {},
            "navigation_mode": source.get("navigation_mode") or "navigateTo",
        })
        blockers.append(f"{source_id}: route contract requires verified helper code synthesis")
    elif category == "capability":
        level = "project-adapter"
        purpose = source.get("user_visible_purpose") or source.get("purpose")
        if not purpose:
            blockers.append(f"{source_id}: platform capability purpose/adapter unresolved")
        contract.update({
            "purpose": purpose,
            "adapter": source.get("target_adapter") or "unresolved",
        })
        blockers.append(f"{source_id}: platform adapter code synthesis is required")
    elif category == "asset":
        target = f"{target_dir}/index.jsx"
        source_ref = source.get("source_ref") or source.get("reference")
        resolved_ref = source.get("resolved_source_ref") or source_ref
        asset_kind = source.get("asset_kind") or "other"
        local_path = source.get("local_path")
        if not resolved(source_ref):
            blockers.append(f"{source_id}: asset source_ref unresolved")
        strategy = "runtime-field"
        target_asset = resolved_ref
        if asset_kind in {"page_assets", "common_assets"}:
            strategy = "copy-local"
            if not local_path:
                blockers.append(f"{source_id}: local asset has no uniquely resolved local_path")
                target_asset = "unresolved"
            else:
                target_asset = f"{target_dir}/assets/{Path(str(local_path)).name}"
        elif asset_kind == "cdn":
            strategy = "direct-url"
        elif asset_kind == "iconfont":
            strategy = "iconfont-map"
        elif re.fullmatch(
            r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Z0-9_]*",
            str(resolved_ref or ""),
        ):
            blockers.append(f"{source_id}: static asset symbol has no terminal resolution")
        contract.update({
            "source_ref": source_ref,
            "resolved_source_ref": resolved_ref,
            "resolution_chain": source.get("resolution_chain") or [],
            "asset_kind": asset_kind,
            "asset_name": source.get("asset_name"),
            "local_path": local_path,
            "mapping_strategy": strategy,
            "target_asset": target_asset,
            "copy_local": strategy == "copy-local",
        })
    elif category == "copy":
        branches = source.get("branches") or []
        if not branches or source.get("default_branch_present") is False:
            blockers.append(f"{source_id}: copy branches/default incomplete")
        for branch in branches:
            text = branch.get("resolved_text", branch.get("text")) if isinstance(branch, dict) else branch
            if not is_static_value(text):
                blockers.append(f"{source_id}: dynamic copy has no resolved_text")
                break
        contract.update({"branches": branches})
    elif category in {"visual", "list"}:
        level = "composed"
        contract.update({
            "ui_node": source.get("ui_node") or source.get("container"),
            "constraint": source.get("constraint"),
            "expression": source.get("expression"),
            "data_chain": source.get("data_chain") or [],
        })
        required_fields = (
            ("ui_node", "constraint")
            if source.get("constraint") == "compose-view-presence"
            else ("ui_node", "constraint", "expression")
        ) if category == "visual" else ("data_chain",)
        for field in required_fields:
            if not resolved(contract.get(field)):
                blockers.append(f"{source_id}: {category} contract missing {field}")
        if category == "list":
            blockers.append(f"{source_id}: list key/refresh/pagination code is not yet synthesized")
        elif contract.get("constraint") not in {
            "height", "width", "fontSize", "borderRadius", "padding", "margin",
            "opacity", "alignItems", "justifyContent", "color", "backgroundColor",
        }:
            blockers.append(f"{source_id}: unsupported visual constraint {contract.get('constraint')}")
    elif category == "component":
        level = "new-component"
        target = f"{target_dir}/components/{slug(entry.get('source'))}/index.jsx"
        contract = entry.get("target_contract") if isinstance(entry.get("target_contract"), dict) else {}
        contract = {**contract, "planned_target": target}
        for field in ("props", "events", "refs", "state_owner"):
            if not resolved(contract.get(field)):
                blockers.append(f"{source_id}: component target contract missing {field}")
        blockers.append(f"{source_id}: preserved component implementation synthesis is required")
    elif category == "owner-boundary":
        level = "new-store"
        target = f"{target_dir}/store.js"
        contract = entry.get("target_contract") if isinstance(entry.get("target_contract"), dict) else {}
        contract = {
            **contract,
            "planned_target": target,
            "public_api": contract.get("public_api"),
            "state": contract.get("state"),
            "requests": contract.get("requests"),
            "effects": contract.get("effects"),
            "consumers": contract.get("consumers"),
            "error_settle": contract.get("error_settle"),
        }
        for field in ("public_api", "state", "requests", "effects", "consumers", "error_settle"):
            if not resolved(contract.get(field)):
                blockers.append(f"{source_id}: owner boundary contract missing {field}")
        blockers.append(f"{source_id}: owner boundary implementation synthesis is required")
    elif category == "visual-boundary":
        level = "composed"
        contract = entry.get("target_contract") if isinstance(entry.get("target_contract"), dict) else {}
        contract = {
            **contract,
            "planned_target": target,
            "nodes": contract.get("nodes"),
            "constraints": contract.get("constraints"),
            "assets": contract.get("assets"),
            "copy_branches": contract.get("copy_branches"),
            "conditions": contract.get("conditions"),
        }
        for field in ("nodes", "constraints", "assets", "copy_branches", "conditions"):
            if not resolved(contract.get(field)):
                blockers.append(f"{source_id}: visual boundary contract missing {field}")
        blockers.append(f"{source_id}: visual boundary implementation synthesis is required")
    else:
        blockers.append(f"{source_id}: unsupported automatic planning category={category}")

    return {
        **entry,
        "mapping_level": level,
        "target": target,
        "decision": "auto-resolved from confirmed source contract",
        "status": "planned" if not blockers else "blocked",
        "target_contract": contract,
    }, blockers


def inherited_boundary_contract(entry: dict, target_dir: str) -> dict:
    """Keep every compacted child auditable without duplicating its boundary task."""
    boundary_id = str(entry.get("covered_by_boundary") or "")
    inherited_target = f"{target_dir}/index.jsx"
    return {
        **entry,
        "mapping_level": "composed",
        "target": inherited_target,
        "status": "inherited",
        "decision": "implemented by preserved boundary contract",
        "verification": ["covered-by-reviewed-boundary"],
        "target_contract": {
            "planned_target": inherited_target,
            "source_id": entry.get("source_id"),
            "covered_by_boundary": boundary_id,
        },
    }


def merge_reviewed_interaction_contracts(generated: dict, reviewed: dict) -> dict:
    """Overlay only explicit human-reviewed facts onto regenerated contracts."""
    reviewed_by_id = {
        item.get("interaction_id"): item
        for item in reviewed.get("interactions") or []
        if (item.get("source_review") or {}).get("status") == "reviewed"
    }
    review_fields = (
        "guards", "ordered_actions", "branches", "observable_results",
        "navigation", "presentation", "source_review",
    )
    for contract in generated.get("interactions") or []:
        manual = reviewed_by_id.get(contract.get("interaction_id"))
        if not manual:
            continue
        for field in review_fields:
            if field in manual:
                contract[field] = manual[field]
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--component-inventory", required=True)
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--package-root", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument(
        "--target-dir",
        help="Exact target source directory; defaults to the legacy package pages path",
    )
    parser.add_argument("--target-kind", choices=("page", "component"))
    parser.add_argument(
        "--page-path",
        help="Route path relative to the package root, including the trailing index",
    )
    parser.add_argument("--output", required=True)
    parser.add_argument("--mapping-output")
    parser.add_argument("--interactions-output")
    parser.add_argument("--ui-outline")
    args = parser.parse_args()

    script_dir = Path(__file__).resolve().parent
    analysis_path = Path(args.source_analysis).resolve()
    analysis = read_json(analysis_path)
    component_inventory = read_json(Path(args.component_inventory).resolve())
    output = Path(args.output).resolve()
    work_dir = output.parent
    mapping_path = Path(args.mapping_output).resolve() if args.mapping_output else work_dir / "mapping-inventory.resolved.json"
    interactions_path = Path(args.interactions_output).resolve() if args.interactions_output else work_dir / "interaction-contracts.resolved.json"
    draft_mapping = work_dir / "mapping-inventory.auto-draft.json"
    draft_interactions = work_dir / "interaction-contracts.auto-draft.json"
    miniapp_root = Path(args.miniapp_root).resolve()
    if args.target_dir:
        target_path = Path(args.target_dir).resolve()
        try:
            target_rel = str(target_path.relative_to(miniapp_root))
        except ValueError as error:
            raise SystemExit(f"--target-dir must be inside --miniapp-root: {target_path}") from error
    else:
        target_rel = f"src/{args.package_root}/pages/{args.slug}"
    ui_outline_path = Path(args.ui_outline).resolve() if args.ui_outline else None
    ui_outline = read_json(ui_outline_path) if ui_outline_path else None

    draft_mapping_command = [
        sys.executable, str(script_dir / "draft_mapping_from_analysis.py"),
        "--source-analysis", str(analysis_path),
        "--component-inventory", str(Path(args.component_inventory).resolve()),
        "--miniapp-root", str(Path(args.miniapp_root).resolve()),
        "--output", str(draft_mapping),
    ]
    source_kind = str((analysis.get("identity") or {}).get("kind") or "")
    target_kind = args.target_kind or (
        "component" if "/components/" in target_rel.replace("\\", "/") else "page"
    )
    subprocess.run(draft_mapping_command, check=True)
    subprocess.run([
        sys.executable, str(script_dir / "interaction_contracts.py"), "draft",
        "--source-analysis", str(analysis_path), "--output", str(draft_interactions),
    ], check=True)

    source_objects = object_index(analysis)
    draft = read_json(draft_mapping)
    enrich_boundary_contracts(draft.get("mapping_inventory") or [], analysis, component_inventory)
    blockers = [f"analysis: {item.get('id') or item}" for item in analysis.get("analysis_blockers") or []]
    resolved_entries = []
    for entry in draft.get("mapping_inventory") or []:
        if entry.get("covered_by_boundary"):
            inherited = inherited_boundary_contract(entry, target_rel)
            # Boundary compaction keeps planning fast, but a visible asset still needs a
            # per-source atomic disposition so a broad "visual boundary implemented"
            # claim cannot hide a missing or substituted file.
            if entry.get("category") == "asset":
                source = source_objects.get(entry["source_id"], {})
                atomic, entry_blockers = deterministic_contract(entry, source, target_rel)
                inherited["target_contract"] = atomic.get("target_contract") or {}
                inherited["decision"] += "; preserve atomic asset mapping obligation"
                blockers.extend(entry_blockers)
            resolved_entries.append(inherited)
            continue
        source = source_objects.get(entry["source_id"], {})
        resolved_entry, entry_blockers = deterministic_contract(entry, source, target_rel)
        resolved_entries.append(resolved_entry)
        blockers.extend(entry_blockers)
    automation_markers = (
        "not yet synthesized",
        "code synthesis",
        "implementation synthesis",
        "implementation synthesis is required",
        "preserved component implementation",
        "platform adapter code synthesis",
        "list key/refresh/pagination code",
        "not generator-safe",
        "unsupported visual constraint",
    )
    automation_blockers = [
        item for item in blockers if any(marker in item for marker in automation_markers)
    ]
    planning_blockers = [item for item in blockers if item not in automation_blockers]
    if outline_required(component_inventory, source_kind=source_kind):
        if ui_outline is None:
            planning_blockers.append(
                "ui-outline: reviewed ui-outline.json is required for this multi-region page"
            )
        else:
            ui_validation = validate_outline(
                ui_outline, component_inventory, source_kind=source_kind
            )
            planning_blockers.extend(
                f"ui-outline: {item}" for item in ui_validation["failures"]
            )
    for entry in resolved_entries:
        source_id = str(entry.get("source_id") or "")
        own_blockers = [item for item in blockers if item.startswith(source_id + ":")]
        if own_blockers and all(item in automation_blockers for item in own_blockers):
            entry["status"] = "planned"
            entry["implementation_mode"] = "codex-migration"
        elif not own_blockers and entry.get("status") in {"planned", "inherited"}:
            entry["implementation_mode"] = "deterministic-generator"
    resolved_by_id = {item.get("source_id"): item for item in resolved_entries}
    for entry in resolved_entries:
        boundary_id = entry.get("covered_by_boundary")
        if not boundary_id:
            continue
        boundary = resolved_by_id.get(boundary_id)
        if not boundary or boundary.get("status") != "planned":
            entry["status"] = "blocked"
            message = (
                f"{entry.get('source_id')}: inherited boundary {boundary_id} is absent or blocked"
            )
            blockers.append(message)
            planning_blockers.append(message)

    interactions = read_json(draft_interactions)
    reviewed_interactions = work_dir / "interaction-contracts.draft.json"
    if reviewed_interactions.is_file():
        interactions = merge_reviewed_interaction_contracts(
            interactions, read_json(reviewed_interactions)
        )
    for contract in interactions.get("interactions") or []:
        actions = contract.get("ordered_actions") or []
        results = contract.get("observable_results") or []
        source_review = contract.get("source_review") or {}
        if actions and results and source_review.get("status") in {
            "reviewed", "structured-confirmed",
        }:
            contract["source_review"]["status"] = "reviewed"
            contract["source_review"]["method"] = (
                contract["source_review"].get("method")
                or "structured source contract"
            )
            contract["source_no_guards"] = not bool(contract.get("guards"))
            contract["branches_reviewed"] = True
            contract["status"] = "planned"
        else:
            contract["status"] = "blocked"
            blockers.append(
                f"{contract.get('interaction_id')}: source actions/results/branches require explicit review"
            )

    # Interaction review is a planning fact and must never be downgraded to an
    # implementation-only blocker.
    planning_blockers.extend(
        item for item in blockers
        if item not in automation_blockers and item not in planning_blockers
    )

    mapping_document = {
        **draft,
        "schema_version": "2.0-resolved",
        "status": "ready" if not planning_blockers else "blocked",
        "mapping_inventory": resolved_entries,
        "categories": {},
    }
    write_json(mapping_path, mapping_document)
    write_json(interactions_path, interactions)
    ui_region_queue = [
        {
            "work_unit_id": f"ui-region:{region.get('region_id')}",
            "category": "ui-region",
            "source_ids": region.get("source_ids") or [],
            "target": target_rel,
            "target_contract": {
                "order": region.get("order"),
                "visibility_condition": region.get("visibility_condition"),
                "layout_summary": region.get("layout_summary"),
                "data_sources": region.get("data_sources") or [],
                "assets": region.get("assets") or [],
                "visible_copy": region.get("visible_copy") or [],
                "target_strategy": region.get("target_strategy"),
            },
            "source_evidence": region.get("source_evidence") or [],
        }
        for region in sorted(
            (ui_outline or {}).get("regions") or [],
            key=lambda item: int(item.get("order") or 0),
        )
    ]
    codex_entries = [
        item for item in resolved_entries
        if item.get("implementation_mode") == "codex-migration"
    ]
    task_graph = read_json(work_dir / "task-graph.json")
    component_fast_path = bool(
        (((task_graph.get("metrics") or {}).get("component_fast_path") or {}).get("eligible"))
    )
    if component_fast_path:
        queue_groups = (
            (
                "component-contract",
                {"param", "state", "event", "handle", "computed", "lifecycle", "method"},
                "Implement the public Attr/Event/controller contract and local state semantics",
            ),
            (
                "component-render",
                {"ui", "visual", "asset", "copy", "component", "list"},
                "Implement the component render tree, styles, assets, and preserved child boundaries",
            ),
            (
                "component-adapters",
                {"request", "route", "capability", "effect", "cleanup"},
                "Implement remaining platform or behavioral adapters",
            ),
        )
        grouped_queue = []
        assigned = set()
        for work_unit_id, categories, objective in queue_groups:
            rows = [item for item in codex_entries if item.get("category") in categories]
            if not rows:
                continue
            assigned.update(str(item.get("source_id")) for item in rows)
            grouped_queue.append({
                "work_unit_id": work_unit_id,
                "category": "component-work-package",
                "objective": objective,
                "source_ids": [item.get("source_id") for item in rows],
                "target": target_rel,
                "contracts_by_source_id": {
                    str(item.get("source_id")): item.get("target_contract")
                    for item in rows
                },
                "source_evidence": [
                    evidence
                    for item in rows
                    for evidence in (item.get("source_evidence") or [])
                ],
            })
        leftovers = [
            item for item in codex_entries
            if str(item.get("source_id")) not in assigned
        ]
        if leftovers:
            grouped_queue.append({
                "work_unit_id": "component-other",
                "category": "component-work-package",
                "objective": "Implement remaining source-reviewed component contracts",
                "source_ids": [item.get("source_id") for item in leftovers],
                "target": target_rel,
                "contracts_by_source_id": {
                    str(item.get("source_id")): item.get("target_contract")
                    for item in leftovers
                },
                "source_evidence": [
                    evidence
                    for item in leftovers
                    for evidence in (item.get("source_evidence") or [])
                ],
            })
        implementation_queue = grouped_queue
    else:
        implementation_queue = ui_region_queue + [
            {
                "source_id": item.get("source_id"),
                "category": item.get("category"),
                "target": item.get("target"),
                "target_contract": item.get("target_contract"),
                "source_evidence": item.get("source_evidence") or [],
            }
            for item in codex_entries
        ]

    plan = {
        "schema_version": "1.0",
        "status": "ready" if not planning_blockers else "blocked",
        "automation_status": (
            "ready"
            if not planning_blockers and not automation_blockers
            else "needs-codex-implementation" if not planning_blockers else "blocked"
        ),
        "source_analysis": str(analysis_path),
        "mapping": str(mapping_path),
        "interactions": str(interactions_path),
        "ui_outline": str(ui_outline_path) if ui_outline_path else None,
        "target": {
            "miniapp_root": str(Path(args.miniapp_root).resolve()),
            "package_root": args.package_root,
            "slug": args.slug,
            "source_dir": str(Path(args.miniapp_root).resolve() / target_rel),
            "source_kind": source_kind or "page",
            "kind": target_kind,
            "page_path": args.page_path,
        },
        "work_units": draft.get("planning_units") or {},
        "blockers": planning_blockers,
        "automation_blockers": automation_blockers,
        "planning_mode": (
            "component-fast-path" if component_fast_path else "standard"
        ),
        "implementation_queue": implementation_queue,
    }
    write_json(output, plan)
    print(json.dumps({
        "output": str(output),
        "status": plan["status"],
        "automation_status": plan["automation_status"],
        "planning_blockers": len(planning_blockers),
        "automation_blockers": len(automation_blockers),
    }, ensure_ascii=False, indent=2))
    raise SystemExit(0 if not planning_blockers else 2)


if __name__ == "__main__":
    main()
