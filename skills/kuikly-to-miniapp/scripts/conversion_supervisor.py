#!/usr/bin/env python3
"""Supervise task planning, diagnosis, deterministic repair, and pipeline resume.

The supervisor never invents business code. It runs registered argv-only fixers for
known diagnostics and emits a precise Codex repair task for unknown problems.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from ui_outline import build_draft as build_ui_outline_draft
from ui_outline import outline_required


SCRIPT_DIR = Path(__file__).resolve().parent
PARALLEL_TASKS = (
    ("target-reuse", "只读核验目标页面、组件、Store、API、路由候选及副作用"),
    ("mapping", "按 source_id 补全映射决策、目标合同和阻塞项"),
    ("interactions", "补全 required 交互的触发、守卫、动作、分支、可见结果和收口"),
    ("ui-components", "核对 UI 树、视觉约束、资产、文案分支和组件边界"),
)

COMPONENT_FAST_PATH_EFFECT_CATEGORIES = {
    "request", "route", "capability", "effect", "cleanup",
}
COMPONENT_FAST_PATH_MAX_FEATURE_FILES = 6
COMPONENT_FAST_PATH_MAX_PUBLIC_CONTRACTS = 32
COMPONENT_FAST_PATH_MAX_INTERACTION_FAMILIES = 6
COMPONENT_FAST_PATH_MAX_ENTRY_UI_NODES = 80
COMPONENT_FAST_PATH_MAX_PRESERVE_DEPENDENCIES = 6
MAX_PARALLEL_SHARED_INPUT_BYTES = 64 * 1024
MAX_STAGE_RESUME_BYTES = 16 * 1024


def load_json(path: Path, default=None):
    if not path.is_file():
        return {} if default is None else default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_stage_resume(
    work_dir: Path,
    status: str | None = None,
    current_stage: str | None = None,
    next_action=None,
) -> Path:
    """Persist a compact, context-compaction-safe continuation capsule."""
    pipeline = load_json(work_dir / "pipeline-state.json", {})
    supervisor = load_json(work_dir / "supervisor-state.json", {})
    manifest = load_json(work_dir / "source-slices" / "manifest.json", {})
    unresolved = load_json(work_dir / "unresolved-decisions.json", {})
    plan = load_json(work_dir / "conversion-plan.json", {})
    source_analysis_path = work_dir / "source-analysis.refined.json"
    if not source_analysis_path.is_file():
        source_analysis_path = work_dir / "source-analysis.json"
    queue = as_list(plan.get("implementation_queue"))
    packet_index = [
        {
            "packet_id": item.get("packet_id"),
            "capability": item.get("capability"),
            "bytes": item.get("bytes"),
            "path": item.get("path"),
        }
        for item in as_list(manifest.get("packets"))
    ]
    capsule = {
        "schema_version": 1,
        "policy": (
            "resume from this capsule; read only the current capability packet/source IDs; "
            "never reload full source-context, analysis, mapping, or conversation history"
        ),
        "status": status or pipeline.get("status") or supervisor.get("status") or "prepared",
        "current_stage": current_stage or pipeline.get("resume_from"),
        "next_action": next_action if next_action is not None else supervisor.get("next_action"),
        "canonical_artifacts": {
            "collector": str(work_dir / "analysis.json"),
            "source_analysis": str(source_analysis_path),
            "capability_manifest": str(work_dir / "source-slices" / "manifest.json"),
            "context_budget": str(work_dir / "context-budget.json"),
            "read_ledger": str(work_dir / "source-read-ledger.json"),
            "unresolved_decisions": str(work_dir / "unresolved-decisions.json"),
            "conversion_plan": str(work_dir / "conversion-plan.json"),
        },
        "capability_packets": packet_index,
        "unresolved_source_ids": [
            item.get("source_id") or item.get("id")
            for item in as_list(unresolved.get("items") or unresolved.get("decisions"))
            if isinstance(item, dict)
        ],
        "implementation_source_ids": [
            item.get("source_id") or item.get("id")
            for item in queue
            if isinstance(item, dict)
        ],
    }
    path = work_dir / "stage-resume.json"
    save_json(path, capsule)
    # Keep the complete canonical indexes elsewhere and deterministically shrink
    # only this restart capsule.
    while path.stat().st_size > MAX_STAGE_RESUME_BYTES:
        packets = capsule.get("capability_packets") or []
        unresolved_ids = capsule.get("unresolved_source_ids") or []
        implementation_ids = capsule.get("implementation_source_ids") or []
        if packets:
            capsule["capability_packet_count"] = len(packet_index)
            capsule["capability_packets"] = packets[:-1]
        elif implementation_ids:
            capsule["implementation_source_id_count"] = len(
                capsule.get("implementation_source_ids") or []
            )
            capsule["implementation_source_ids"] = implementation_ids[:-1]
        elif unresolved_ids:
            capsule["unresolved_source_id_count"] = len(
                capsule.get("unresolved_source_ids") or []
            )
            capsule["unresolved_source_ids"] = unresolved_ids[:-1]
        else:
            capsule["next_action"] = {
                "kind": "query-supervisor-state-on-demand",
                "path": str(work_dir / "supervisor-state.json"),
            }
            save_json(path, capsule)
            break
        save_json(path, capsule)
    if path.stat().st_size > MAX_STAGE_RESUME_BYTES:
        raise SystemExit("stage-resume.json exceeds 16 KiB after deterministic compaction")
    return path


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def source_features(analysis: dict) -> list[dict]:
    delivery = analysis.get("delivery") or {}
    features = as_list(delivery.get("features"))
    if features:
        return [item for item in features if isinstance(item, dict)]
    result = []
    for key, values in analysis.items():
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, dict) and item.get("source_id"):
                result.append(item)
    return result


def source_kind(analysis: dict, collector: dict) -> str:
    return str(
        (analysis.get("identity") or {}).get("kind")
        or collector.get("source_kind")
        or ""
    )


def feature_evidence_paths(feature: dict) -> set[str]:
    paths = set()
    for item in as_list(feature.get("evidence") or feature.get("source_evidence")):
        if isinstance(item, dict) and item.get("path"):
            paths.add(str(Path(str(item["path"])).resolve()))
    return paths


def interaction_family_count(analysis: dict, tiers: list[dict]) -> int:
    """Count one gesture family per UI source node instead of every touch phase."""
    event_nodes = {
        str(item.get("id") or item.get("source_id")): str(item.get("source_node") or "")
        for item in as_list(analysis.get("events"))
        if isinstance(item, dict)
    }
    families = set()
    for item in tiers:
        category = str(item.get("category") or item.get("kind") or "")
        if category not in {"event", "route", "interaction", "request"}:
            continue
        source_id = str(item.get("source_id") or "")
        node = event_nodes.get(source_id)
        families.add((category, node or source_id))
    return len(families)


def component_fast_path_profile(
    analysis: dict,
    collector: dict,
    inventory: dict,
    tiers: list[dict],
    interaction_families: int,
) -> dict:
    """Classify presentation-only ComposeViews without weakening Gate A/B/C.

    Raw source IDs are intentionally not used as the size signal: methods may be
    represented in both `actions` and `public_methods`, touch phases form one
    interaction family, and visual attributes already belong to the UI tree.
    """
    identity = analysis.get("identity") or {}
    entry_value = str(identity.get("source_path") or "")
    entry_path = str(Path(entry_value).resolve()) if entry_value else ""
    coverage = collector.get("coverage") or {}
    feature_files = int(coverage.get("feature_file_count") or 0)
    if not feature_files:
        feature_files = len({
            str(item.get("path"))
            for item in as_list(collector.get("entry_reachable_source_files"))
            if isinstance(item, dict)
            and item.get("path")
            and item.get("external_depth") in {0, "0", None}
            and item.get("category") != "call-site"
        })

    entry_features = [
        item for item in tiers
        if not entry_path or entry_path in feature_evidence_paths(item)
    ]
    public_contracts = sum(
        str(item.get("category") or item.get("kind") or "")
        in {"param", "state", "event", "handle", "computed"}
        for item in entry_features
    )
    external_effects = sorted({
        str(item.get("source_id") or "")
        for item in entry_features
        if str(item.get("category") or item.get("kind") or "")
        in COMPONENT_FAST_PATH_EFFECT_CATEGORIES
    })
    direct_effect_collections = {
        name: len(as_list(analysis.get(name)))
        for name in (
            "requests", "routes", "modules", "platform_capabilities",
            "storage", "storage_and_cache", "bus_events", "effects",
        )
        if as_list(analysis.get(name))
    }
    profile_evidence = (collector.get("page_profile") or {}).get("evidence") or {}
    if profile_evidence.get("network_calls"):
        direct_effect_collections["collector.network_calls"] = 1
    if as_list(profile_evidence.get("navigation_calls")):
        direct_effect_collections["collector.navigation_calls"] = len(
            as_list(profile_evidence.get("navigation_calls"))
        )
    entry_components = []
    for item in as_list(inventory.get("components")):
        call_path = str((item.get("call_site") or {}).get("path") or "")
        if not entry_path or (call_path and str(Path(call_path).resolve()) == entry_path):
            entry_components.append(item)
    preserve_dependencies = {
        str(item.get("name") or item.get("source_id") or "")
        for item in entry_components
        if item.get("boundary_policy") == "preserve"
    }
    refined_coverage = analysis.get("source_coverage") or {}
    blockers = (
        as_list(collector.get("collection_blockers"))
        + as_list(coverage.get("collection_blockers"))
        + as_list(refined_coverage.get("collection_blockers"))
        + as_list(refined_coverage.get("unresolved_project_symbols"))
        + as_list(refined_coverage.get("ambiguous_project_symbols"))
        + as_list(refined_coverage.get("unexpanded_dependencies"))
        + as_list(refined_coverage.get("unresolved_assets"))
        + as_list(analysis.get("analysis_blockers"))
        + as_list(inventory.get("blockers"))
    )
    eligible = all((
        source_kind(analysis, collector) == "component",
        coverage.get("truncated") is not True,
        refined_coverage.get("truncated") is not True,
        refined_coverage.get("complete_enough_to_claim_full_context") is not False,
        not blockers,
        not external_effects,
        not direct_effect_collections,
        feature_files <= COMPONENT_FAST_PATH_MAX_FEATURE_FILES,
        public_contracts <= COMPONENT_FAST_PATH_MAX_PUBLIC_CONTRACTS,
        interaction_families <= COMPONENT_FAST_PATH_MAX_INTERACTION_FAMILIES,
        len(entry_components) <= COMPONENT_FAST_PATH_MAX_ENTRY_UI_NODES,
        len(preserve_dependencies) <= COMPONENT_FAST_PATH_MAX_PRESERVE_DEPENDENCIES,
    ))
    return {
        "eligible": eligible,
        "policy": "single-presentation-component-v1",
        "feature_files": feature_files,
        "public_contracts": public_contracts,
        "interaction_families": interaction_families,
        "entry_ui_nodes": len(entry_components),
        "preserve_dependencies": len(preserve_dependencies),
        "external_effects": external_effects,
        "direct_effect_collections": direct_effect_collections,
        "blockers": [str(item) for item in blockers],
        "limits": {
            "feature_files": COMPONENT_FAST_PATH_MAX_FEATURE_FILES,
            "public_contracts": COMPONENT_FAST_PATH_MAX_PUBLIC_CONTRACTS,
            "interaction_families": COMPONENT_FAST_PATH_MAX_INTERACTION_FAMILIES,
            "entry_ui_nodes": COMPONENT_FAST_PATH_MAX_ENTRY_UI_NODES,
            "preserve_dependencies": COMPONENT_FAST_PATH_MAX_PRESERVE_DEPENDENCIES,
        },
    }


def build_planning_brief(
    work_dir: Path,
    analysis: dict,
    collector: dict,
    inventory: dict,
    tiers: list[dict],
) -> Path:
    """Write an agent-sized index; canonical JSON stays available for on-demand lookup."""
    brief_path = work_dir / "planning-brief.json"
    probe = load_json(work_dir / "conversion-probe.json", {})
    preserve = [
        {
            "source_id": item.get("source_id"),
            "name": item.get("name"),
            "owner": item.get("owner"),
            "call_site": item.get("call_site"),
        }
        for item in as_list(inventory.get("components"))
        if item.get("boundary_policy") == "preserve"
    ]
    feature_index = [
        {
            "source_id": item.get("source_id"),
            "category": item.get("category") or item.get("kind"),
            "delivery_tier": item.get("delivery_tier") or item.get("tier"),
            "evidence_paths": sorted(feature_evidence_paths(item)),
        }
        for item in tiers
    ]
    feature_index_path = work_dir / "planning-feature-index.json"
    save_json(feature_index_path, {
        "schema_version": 1,
        "policy": "canonical planning index; query by source_id/category, do not inject whole file",
        "features": feature_index,
    })
    brief = {
        "schema_version": 1,
        "policy": "compact-agent-index; query canonical artifacts only for assigned source_ids",
        "identity": analysis.get("identity") or {},
        "source_kind": source_kind(analysis, collector),
        "adaptive_probe": {
            "capabilities": probe.get("capabilities") or [],
            "risk": probe.get("risk") or {},
            "required_expansions": probe.get("required_expansions") or [],
        },
        "coverage_summary": {
            key: (collector.get("coverage") or {}).get(key)
            for key in (
                "feature_file_count", "external_dependency_file_count",
                "selected_call_site_count", "truncated",
            )
        },
        "features": feature_index,
        "preserve_boundaries": preserve,
        "canonical_artifacts": {
            "feature_index": str(feature_index_path),
            "source_analysis": str(work_dir / "source-analysis.refined.json"),
            "component_inventory": str(work_dir / "component-inventory.json"),
            "interaction_draft": str(work_dir / "interaction-contracts.draft.json"),
            "mapping_draft": str(work_dir / "mapping-inventory.draft.json"),
        },
    }
    save_json(brief_path, brief)
    if brief_path.stat().st_size > MAX_PARALLEL_SHARED_INPUT_BYTES:
        counts = {}
        for item in feature_index:
            category = str(item.get("category") or "unknown")
            counts[category] = counts.get(category, 0) + 1
        brief["feature_counts"] = counts
        brief["feature_count"] = len(feature_index)
        brief["features"] = feature_index[:120]
        brief["omitted_feature_count"] = max(0, len(feature_index) - 120)
        brief["preserve_boundary_count"] = len(preserve)
        brief["preserve_boundaries"] = preserve[:50]
        brief["omitted_preserve_boundary_count"] = max(0, len(preserve) - 50)
        brief["policy"] = (
            "compact-agent-index; sampled source_ids only; query planning-feature-index.json "
            "by assigned category/source_id without loading the whole file"
        )
        save_json(brief_path, brief)
    # A fixed sample count is not a byte guarantee: long source IDs, evidence
    # paths, or component call-site locators can still push a legitimate large
    # page above the 64 KiB worker-input contract. Keep the complete canonical
    # indexes and shrink only this sampled brief until the serialized artifact
    # fits. This preserves deterministic ordering and never drops source facts.
    while brief_path.stat().st_size > MAX_PARALLEL_SHARED_INPUT_BYTES:
        features = brief.get("features") or []
        boundaries = brief.get("preserve_boundaries") or []
        if not features and not boundaries:
            break
        if len(features) >= len(boundaries) and features:
            brief["features"] = features[:-1]
        elif boundaries:
            brief["preserve_boundaries"] = boundaries[:-1]
        brief["omitted_feature_count"] = max(
            0, len(feature_index) - len(brief.get("features") or [])
        )
        brief["omitted_preserve_boundary_count"] = max(
            0, len(preserve) - len(brief.get("preserve_boundaries") or [])
        )
        save_json(brief_path, brief)
    if brief_path.stat().st_size > MAX_PARALLEL_SHARED_INPUT_BYTES:
        raise SystemExit("planning brief still exceeds 64 KiB after deterministic compaction")
    return brief_path


def build_task_graph(work_dir: Path, target: Path | None) -> dict:
    previous_graph = load_json(work_dir / "task-graph.json", {})
    previous_tasks = {
        item.get("id"): item
        for item in as_list(previous_graph.get("tasks"))
        if isinstance(item, dict) and item.get("id")
    }
    analysis = load_json(
        work_dir / "source-analysis.refined.json",
        load_json(work_dir / "source-analysis.json", {}),
    )
    collector = load_json(work_dir / "analysis.json", {})
    probe = load_json(work_dir / "conversion-probe.json", {})
    probe_capabilities = set(as_list(probe.get("capabilities")))
    probe_risk = probe.get("risk") or {}
    static_demo = (collector.get("page_profile") or {}).get("fast_path") is True
    inventory = load_json(work_dir / "component-inventory.json", {})
    features = source_features(analysis)
    tiers = [
        item for item in features
        if str(item.get("delivery_tier") or item.get("tier") or "required")
        in {"required", "supporting"}
    ]
    source_files = set()
    coverage = collector.get("coverage") or {}
    source_items = (
        as_list(collector.get("entry_reachable_source_files"))
        or as_list(collector.get("source_files"))
        or as_list(collector.get("collected_files"))
    )
    for value in source_items:
        if isinstance(value, str):
            source_files.add(value)
        elif isinstance(value, dict) and value.get("path"):
            source_files.add(str(value["path"]))
    interactions = [
        item for item in tiers
        if str(item.get("category") or item.get("kind") or "")
        in {"event", "route", "interaction", "request", "lifecycle"}
    ]
    interaction_families = interaction_family_count(analysis, tiers)
    components = as_list(inventory.get("components"))
    visual = [
        item for item in tiers
        if str(item.get("category") or item.get("kind") or "")
        in {"ui", "visual", "layout", "style", "asset", "copy", "component"}
    ]
    raw_score = (
        len(tiers)
        + len(source_files) * 2
        + len(interactions) * 3
        + len(components) * 2
        + len(visual)
    )
    component_fast_path = component_fast_path_profile(
        analysis, collector, inventory, tiers, interaction_families
    )
    component_decision_score = (
        component_fast_path["feature_files"]
        + math.ceil(component_fast_path["public_contracts"] / 8)
        + component_fast_path["interaction_families"]
        + component_fast_path["preserve_dependencies"]
        + 10 * (
            len(component_fast_path["external_effects"])
            + len(component_fast_path["direct_effect_collections"])
        )
    )
    decision_groups = set()
    if probe_capabilities & {"request", "route", "storage", "module_bridge", "event_bus"}:
        decision_groups.add("effects")
    if probe_capabilities & {"events", "route", "request", "lifecycle", "ref_controller", "timer_async"}:
        decision_groups.add("interactions")
    if probe_capabilities & {"list", "assets"} or visual or components:
        decision_groups.add("ui")
    if probe_capabilities & {"platform", "module_bridge"}:
        decision_groups.add("platform")
    if "dynamic_dispatch" in probe_capabilities:
        decision_groups.add("ambiguity")
    if int((probe_risk.get("vector") or {}).get("dependency") or 0) >= 2:
        decision_groups.add("dependency")
    adaptive_score = (
        int(probe_risk.get("total") or 0)
        + len(decision_groups) * 3
        + min(len(source_files), 8)
    )
    if probe:
        score = (
            max(component_decision_score, adaptive_score)
            if source_kind(analysis, collector) == "component"
            else adaptive_score
        )
        planning_basis = "risk-adaptive-v1"
    else:
        score = component_decision_score if source_kind(analysis, collector) == "component" else raw_score
        planning_basis = "legacy-evidence-fallback"
    if static_demo:
        complexity, workers = "L1-static-demo", 1
    elif component_fast_path["eligible"]:
        complexity, workers = "L1-component-fast-path", 1
    elif score >= 80:
        complexity, workers = "L4", 4
    elif score >= 35:
        complexity, workers = "L3", 4
    elif score >= 15:
        complexity, workers = "L2", 2
    else:
        complexity, workers = "L1", 1
    should_split = (
        complexity not in {"L1", "L1-static-demo", "L1-component-fast-path"}
        and not component_fast_path["eligible"]
        and (
        len(tiers) >= 12
        or len(source_files) >= 8
        or len(interactions) >= 2
        or len(components) + len(visual) >= 2
        )
    )
    lightweight_ui_required = (
        outline_required(inventory, source_kind=source_kind(analysis, collector))
        and not static_demo
        and not component_fast_path["eligible"]
    )
    selected = []
    if should_split:
        if not probe:
            selected = list(PARALLEL_TASKS[:workers])
            if lightweight_ui_required and not any(
                task_id == "ui-components" for task_id, _ in selected
            ):
                selected[-1] = next(
                    item for item in PARALLEL_TASKS if item[0] == "ui-components"
                )
        else:
            wanted = {"mapping"}
            if "effects" in decision_groups or "dependency" in decision_groups:
                wanted.add("target-reuse")
            if "interactions" in decision_groups or interactions:
                wanted.add("interactions")
            if lightweight_ui_required or "ui" in decision_groups:
                wanted.add("ui-components")
            selected = [item for item in PARALLEL_TASKS if item[0] in wanted][:workers]
            if lightweight_ui_required and selected and not any(
                task_id == "ui-components" for task_id, _ in selected
            ):
                selected[-1] = next(
                    item for item in PARALLEL_TASKS if item[0] == "ui-components"
                )
            if len(selected) < 2:
                should_split = False
                selected = []
    ui_outline_draft = work_dir / "ui-outline.draft.json"
    if lightweight_ui_required and not ui_outline_draft.exists():
        save_json(ui_outline_draft, build_ui_outline_draft(analysis, inventory))
    planning_brief = build_planning_brief(
        work_dir, analysis, collector, inventory, tiers
    )
    tasks = []
    for task_id, description in selected:
        output_dir = work_dir / "parallel" / task_id
        previous = previous_tasks.get(task_id) or {}
        output_file = output_dir / (
            "ui-outline.json" if task_id == "ui-components" else "result.json"
        )
        prompt = (
            f"执行 Kuikly 转小程序规划子任务 {task_id}：{description}。"
            f"只读共享产物，输出写入 {output_dir}；逐项给出 source_id、源码/目标证据、"
            "阻塞项和建议，不修改目标业务代码或共享 JSON，不宣布门禁通过。"
            f"先读紧凑索引 {planning_brief}；仅按分配的 source_id 定点查询 canonical JSON，"
            "禁止整文件加载 source-analysis.refined.json。"
        )
        if task_id == "ui-components":
            prompt += (
                f"以 {ui_outline_draft} 为草稿，只整理一级可见区域的顺序、显示条件、"
                "行列/列表/Swiper/弹层布局摘要、主要数据源、资产、文案和目标组件策略；"
                f"合并重复广告位或技术 wrapper 时写 disposition，完成后把 reviewed 产物写到 {output_file}。"
            )
        inputs = [str(planning_brief)]
        optional_input = None
        if task_id == "target-reuse":
            optional_input = work_dir / "target-decisions.draft.json"
        elif task_id == "interactions":
            optional_input = work_dir / "interaction-contracts.draft.json"
        if task_id == "ui-components":
            optional_input = ui_outline_draft
        if optional_input and optional_input.is_file():
            declared_bytes = sum(Path(item).stat().st_size for item in inputs)
            if declared_bytes + optional_input.stat().st_size <= MAX_PARALLEL_SHARED_INPUT_BYTES:
                inputs.append(str(optional_input))
            else:
                prompt += (
                    f"候选产物 {optional_input} 超过共享输入预算，不得整文件注入；"
                    "只按当前能力类别/source_id 定点查询。"
                )
        input_bytes = sum(
            Path(item).stat().st_size
            for item in inputs
            if Path(item).is_file()
        )
        if input_bytes > MAX_PARALLEL_SHARED_INPUT_BYTES:
            raise SystemExit(
                f"task {task_id} inputs exceed 64 KiB; create a narrower source_id slice"
            )
        tasks.append({
            "id": task_id,
            "status": previous.get("status", "pending"),
            "mode": "agent-readonly",
            "context_policy": "fork_turns=none; compact brief first; canonical lookup by source_id only",
            "watchdog": {
                "checkpoint_seconds": 30,
                "first_material_result_seconds": 90,
                "on_first_timeout": "interrupt and reissue implementation-only/source_id-scoped task",
                "on_second_timeout": "primary agent takes over; do not spawn replacement planners",
            },
            "description": description,
            "inputs": inputs,
            "input_bytes": input_bytes,
            "output_dir": str(output_dir),
            "output_file": str(output_file),
            "forbidden_writes": [
                str(work_dir / "mapping-inventory.resolved.json"),
                str(work_dir / "interaction-contracts.resolved.json"),
                str(target) if target else "<target>",
            ],
            "prompt": prompt,
            **({"result": previous["result"]} if previous.get("result") else {}),
        })
    graph = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "complexity": complexity,
        "score": score,
        "should_split": should_split,
        "recommended_workers": len(selected) if should_split else 1,
        "metrics": {
            "planning_basis": planning_basis,
            "probe_risk": probe_risk,
            "probe_capabilities": sorted(probe_capabilities),
            "decision_groups": sorted(decision_groups),
            "required_supporting": len(tiers),
            "raw_atom_score": raw_score,
            "decision_score": score,
            "source_files": len(source_files),
            "interactions": len(interactions),
            "interaction_families": interaction_families,
            "components": len(components),
            "visual_items": len(visual),
            "static_demo_fast_path": static_demo,
            "component_fast_path": component_fast_path,
            "planning_brief_bytes": planning_brief.stat().st_size,
            "parallel_shared_input_limit_bytes": MAX_PARALLEL_SHARED_INPUT_BYTES,
        },
        "lightweight_ui": {
            "required": lightweight_ui_required,
            "draft": str(ui_outline_draft) if lightweight_ui_required else None,
            "merged": str(work_dir / "ui-outline.json"),
            "policy": "primary-regions-only",
        },
        "serial_barriers": ["gate-a", "merge-plan", "gate-b", "implementation", "build", "gate-c"],
        "tasks": tasks,
    }
    if previous_graph:
        previous_semantic = dict(previous_graph)
        current_semantic = dict(graph)
        previous_semantic.pop("generated_at", None)
        current_semantic.pop("generated_at", None)
        if previous_semantic == current_semantic and previous_graph.get("generated_at"):
            graph["generated_at"] = previous_graph["generated_at"]
    save_json(work_dir / "task-graph.json", graph)
    write_stage_resume(work_dir, status="planning", current_stage="gate-ab")
    return graph


def failure_text(stage: dict) -> str:
    return "\n".join(
        str(stage.get(key) or "") for key in ("diagnostic_signature", "stdout", "stderr", "message")
    )


def issue_signature(stage_id: str, text: str) -> str:
    normalized = re.sub(r":\d+:\d+", ":LINE:COLUMN", text)
    normalized = re.sub(r"\b[0-9a-f]{8,64}\b", "<HASH>", normalized, flags=re.I)
    return hashlib.sha256(f"{stage_id}\n{normalized}".encode()).hexdigest()


def classify_issue(stage_id: str, stage: dict, config: dict) -> dict:
    text = failure_text(stage)
    rules = as_list((config.get("supervisor") or {}).get("diagnostics"))
    matched = None
    for rule in rules:
        patterns = as_list(rule.get("match"))
        if patterns and any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            matched = rule
            break
    default_owner = {
        "prepare": "source-collection",
        "gate-ab": "analysis-or-plan",
        "implementation": "implementation",
        "pre-delivery": "target-source",
        "build": "build",
        "runtime": "runtime",
        "gate-c": "parity-evidence",
        "finalize": "report",
    }.get(stage_id, stage_id)
    issue = {
        "signature": issue_signature(stage_id, text),
        "stage": stage_id,
        "status": "repairable" if matched and matched.get("fixer") else "codex-repair-required",
        "code": (matched or {}).get("code") or stage.get("diagnostic_signature") or "UNCLASSIFIED_FAILURE",
        "owner": (matched or {}).get("owner") or default_owner,
        "summary": (matched or {}).get("summary") or f"{stage_id} 阶段失败，需要检查日志和产物",
        "stdout_excerpt": str(stage.get("stdout") or "")[-2000:],
        "stderr_excerpt": str(stage.get("stderr") or "")[-2000:],
        "resume_from": (matched or {}).get("resume_from") or stage_id,
        "fixer": (matched or {}).get("fixer"),
    }
    return issue


def run_command(command: list[str], cwd: Path) -> dict:
    if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
        raise SystemExit("supervisor fixer must be a non-empty argv array")
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    return {
        "command": command,
        "exit_code": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def supervise(config_path: Path, max_cycles: int) -> int:
    config = load_json(config_path)
    work_dir = Path(config.get("work_dir") or config_path.parent).resolve()
    target_value = ((config.get("target_lock") or {}).get("source_dir"))
    target = Path(target_value).resolve() if target_value else None
    state_path = work_dir / "pipeline-state.json"
    ledger_path = work_dir / "supervisor-state.json"
    ledger = load_json(ledger_path, {
        "schema_version": 1,
        "status": "running",
        "cycles": [],
        "issues": {},
    })
    pipeline_command = [
        sys.executable,
        str(SCRIPT_DIR / "run_conversion_pipeline.py"),
        "--config",
        str(config_path),
        "--state",
        str(state_path),
    ]
    for cycle in range(1, max_cycles + 1):
        result = subprocess.run(
            pipeline_command,
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        state = load_json(state_path, {})
        if (work_dir / "source-analysis.json").exists():
            build_task_graph(work_dir, target)
        cycle_record = {
            "cycle": cycle,
            "pipeline_exit_code": result.returncode,
            "pipeline_status": state.get("status"),
            "resume_from": state.get("resume_from"),
        }
        ledger["cycles"].append(cycle_record)
        write_stage_resume(
            work_dir,
            status=str(state.get("status") or "running"),
            current_stage=state.get("resume_from"),
        )
        if result.returncode == 0 and state.get("status") == "complete":
            ledger["status"] = "complete"
            ledger["next_action"] = None
            save_json(ledger_path, ledger)
            write_stage_resume(work_dir, status="complete", current_stage="finalize", next_action=None)
            print(json.dumps({"status": "complete", "state": str(ledger_path)}, ensure_ascii=False))
            return 0
        stage_id = state.get("resume_from")
        stage = (state.get("stages") or {}).get(stage_id or "", {})
        if state.get("status") == "waiting-codex" and stage_id == "gate-ab":
            graph = load_json(work_dir / "task-graph.json", {})
            pending = [
                item for item in as_list(graph.get("tasks"))
                if item.get("status") != "merged"
            ]
            ledger["status"] = "waiting-task-merge"
            ledger["next_action"] = {
                "kind": "execute-task-graph",
                "task_graph": str(work_dir / "task-graph.json"),
                "tasks": pending,
                "instruction": (
                    "并行执行可用的只读规划任务；校验证据并合并共享事实源后，"
                    "把对应 task.status 更新为 merged，再使用同一 config 继续监督。"
                ),
            }
            save_json(ledger_path, ledger)
            write_stage_resume(
                work_dir,
                status=ledger["status"],
                current_stage="gate-ab",
                next_action=ledger["next_action"],
            )
            print(json.dumps({
                "status": ledger["status"],
                "pending_tasks": [item.get("id") for item in pending],
                "state": str(ledger_path),
            }, ensure_ascii=False))
            return 2
        issue = classify_issue(stage_id or "unknown", stage, config)
        previous = (ledger.get("issues") or {}).get(issue["signature"], {})
        issue["attempts"] = int(previous.get("attempts", 0)) + 1
        ledger.setdefault("issues", {})[issue["signature"]] = issue
        cycle_record["issue"] = issue["signature"]
        if issue.get("fixer") and issue["attempts"] <= 3:
            repair = run_command(issue["fixer"], work_dir)
            cycle_record["repair"] = repair
            if repair["exit_code"] == 0:
                ledger["status"] = "repairing"
                save_json(ledger_path, ledger)
                continue
            issue["status"] = "fixer-failed"
        ledger["status"] = issue["status"]
        ledger["next_action"] = {
            "kind": "codex-repair",
            "issue": issue,
            "instruction": (
                "读取失败阶段 stdout/stderr、相关源码与验证产物，修复根因；"
                "修复后重新运行 conversion_supervisor.py supervise 使用同一 config。"
            ),
            "resume_command": [
                sys.executable,
                str(Path(__file__).resolve()),
                "supervise",
                "--config",
                str(config_path),
            ],
        }
        save_json(ledger_path, ledger)
        write_stage_resume(
            work_dir,
            status=ledger["status"],
            current_stage=stage_id,
            next_action=ledger["next_action"],
        )
        print(json.dumps({
            "status": ledger["status"],
            "issue": issue,
            "state": str(ledger_path),
        }, ensure_ascii=False))
        return 2
    ledger["status"] = "max-cycles-reached"
    ledger["next_action"] = {"kind": "inspect-supervisor-ledger", "path": str(ledger_path)}
    save_json(ledger_path, ledger)
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="build deterministic task graph from analysis artifacts")
    plan.add_argument("--work-dir", required=True)
    plan.add_argument("--target")
    run = sub.add_parser("supervise", help="run, diagnose, repair known issues, and resume")
    run.add_argument("--config", required=True)
    run.add_argument("--max-cycles", type=int, default=6)
    args = parser.parse_args()
    if args.command == "plan":
        graph = build_task_graph(
            Path(args.work_dir).resolve(),
            Path(args.target).resolve() if args.target else None,
        )
        print(json.dumps({
            "task_graph": str(Path(args.work_dir).resolve() / "task-graph.json"),
            "complexity": graph.get("complexity"),
            "score": graph.get("score"),
            "should_split": graph.get("should_split"),
            "recommended_workers": graph.get("recommended_workers"),
            "tasks": [item.get("id") for item in graph.get("tasks") or []],
            "planning_basis": (graph.get("metrics") or {}).get("planning_basis"),
        }, ensure_ascii=False))
        return
    if args.max_cycles < 1:
        raise SystemExit("--max-cycles must be >= 1")
    raise SystemExit(supervise(Path(args.config).resolve(), args.max_cycles))


if __name__ == "__main__":
    main()
