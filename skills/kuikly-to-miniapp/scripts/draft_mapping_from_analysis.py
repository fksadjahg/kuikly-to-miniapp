#!/usr/bin/env python3
"""Draft mapping inventory from refined/source analysis + optional reuse search hints.

Optimization #2: one-shot mapping draft from source-analysis, with contract-scan
suggestions for reuse candidates under the miniapp tree.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set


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

LEVEL_HINTS = {
    "param": "direct",
    "lifecycle": "direct",
    "state": "direct",
    "request": "project-adapter",
    "list": "composed",
    "route": "project-adapter",
    "event": "direct",
    "visual": "direct",
    "capability": "project-adapter",
    "cleanup": "direct",
    "effect": "direct",
    "handle": "direct",
    "computed": "direct",
    "asset": "direct",
    "copy": "direct",
    "method": "direct",
}

SEARCH_ROOTS = (
    "src/components",
    "src/package-list",
    "src/package-goods",
    "src/package-order",
    "src/package-user",
    "src/utils",
    "src/api",
    "src/store",
    "src/common",
)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value or "unknown"))
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "unknown"


def semantic_name(value: str) -> str:
    value = re.sub(r"\(.*$", "", str(value or "unknown"))
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", value)
    return tokens[-1] if tokens else value


def feature_id(category: str, name: str) -> str:
    return f"{slug(category)}.{slug(semantic_name(name))}"


def item_name(item: Any) -> str:
    if isinstance(item, str):
        return item
    for key in ("id", "name", "source", "source_call", "component", "reference", "feature_id"):
        if isinstance(item, dict) and item.get(key):
            return str(item[key])
    return "unknown"


def discover_features(analysis: dict, tiers: Set[str]) -> List[dict]:
    delivery = analysis.get("delivery") or {}
    features = delivery.get("features")
    if isinstance(features, list) and features:
        return [item for item in features if item.get("delivery_tier", "required") in tiers]

    out = {}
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
            if isinstance(raw, dict):
                tier = raw.get("delivery_tier") or tier
                evidence = raw.get("evidence") or raw.get("source_evidence") or []
            else:
                evidence = []
            if tier not in tiers:
                continue
            out[identifier] = {
                "source_id": identifier,
                "category": category,
                "name": name,
                "delivery_tier": tier,
                "evidence": evidence if isinstance(evidence, list) else [evidence],
            }
    return sorted(out.values(), key=lambda item: item["source_id"])


def default_level(category: str, tier: str) -> str:
    if tier == "noise":
        return "unsupported"
    # 草稿只表达候选，不把未经目标契约核验的能力预判为 direct/reuse。
    return "pending-classification"


def default_decision(category: str, name: str, level: str, tier: str) -> str:
    if tier == "noise":
        return "noise / framework symbol; accepted-difference unless business-critical"
    if level == "project-adapter":
        return f"pending: locate miniapp adapter/API for {name}"
    if level == "composed":
        return f"pending: compose existing miniapp pieces for {name}"
    return f"pending semantic and target-contract review for {category}.{semantic_name(name)}"


def search_tokens(name: str) -> List[str]:
    raw = semantic_name(name)
    tokens = set()
    tokens.add(raw)
    tokens.add(slug(raw))
    # CamelCase splits
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", raw)
    for part in parts:
        if len(part) >= 3:
            tokens.add(part)
            tokens.add(part.lower())
    # drop ultra-generic
    generic = {"view", "text", "list", "page", "data", "item", "get", "set", "load"}
    return sorted(token for token in tokens if token and token.lower() not in generic)


def build_reuse_corpus(miniapp_root: Path) -> List[dict]:
    """Read the target source corpus once for all mapping features.

    The previous implementation recursively walked and read the entire miniapp
    once per source_id, making planning O(features × project files) in disk I/O.
    """
    if not miniapp_root.exists():
        return []
    roots = [miniapp_root / rel for rel in SEARCH_ROOTS if (miniapp_root / rel).exists()]
    if not roots:
        roots = [miniapp_root / "src"] if (miniapp_root / "src").exists() else [miniapp_root]
    corpus = []
    seen = set()
    extensions = {".js", ".jsx", ".ts", ".tsx", ".scss", ".json"}
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in extensions:
                continue
            if "node_modules" in path.parts or "dist" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            # lightweight contract hints
            contract_hints = []
            for hint_name, hint_re in (
                ("export default", r"export\s+default"),
                ("named export", r"export\s+(function|const|class|async)"),
                ("props", r"props\.|this\.props"),
                ("observer", r"\bobserver\b"),
                ("navigate", r"navigateTo|redirectTo|reLaunch|navigateBack"),
                ("request", r"request\(|api\.|Api\."),
            ):
                if re.search(hint_re, text):
                    contract_hints.append(hint_name)
            corpus.append({
                "path": str(path.relative_to(miniapp_root)),
                "text": text,
                "contract_scan": contract_hints,
            })
    return corpus


def scan_reuse_candidates(
    miniapp_root: Path,
    tokens: List[str],
    limit: int = 8,
    corpus: Optional[List[dict]] = None,
) -> List[dict]:
    if not miniapp_root.exists() or not tokens:
        return []
    patterns = [re.compile(re.escape(token), re.I) for token in tokens[:6]]
    hits = []
    rows = corpus if corpus is not None else build_reuse_corpus(miniapp_root)
    for row in rows:
        text = row["text"]
        matched = [token for token, pattern in zip(tokens[:6], patterns) if pattern.search(text)]
        if not matched:
            continue
        hits.append({
            "path": row["path"],
            "matched_tokens": matched,
            "contract_scan": row["contract_scan"],
            "review": "open file and verify props/side-effects before marking reuse",
        })
        if len(hits) >= limit:
            return hits
    return hits


def build_entry(
    feature: dict,
    miniapp_root: Optional[Path],
    with_search: bool,
    boundary_owner_index: Optional[dict] = None,
    reuse_corpus: Optional[List[dict]] = None,
) -> dict:
    category = feature.get("category") or "unknown"
    name = feature.get("name") or feature.get("source_id")
    tier = feature.get("delivery_tier") or "required"
    level = default_level(category, tier)
    tokens = search_tokens(str(name))
    reuse = []
    hinted_level = LEVEL_HINTS.get(category, "manual")
    if with_search and miniapp_root and tier != "noise":
        # Prefer reuse scan for request/route/capability/list/method names that look reusable.
        if category in {"request", "route", "capability", "list", "method", "event", "state"} or len(tokens) >= 2:
            reuse = scan_reuse_candidates(miniapp_root, tokens, corpus=reuse_corpus)

    status = "accepted-difference" if tier == "noise" else "pending"
    target = None
    if tier == "noise":
        target = "n/a-framework-noise"
    # 字符串命中只能产生候选，不能在未打开实现和调用方前预判 reuse。
    suggested_level = level
    owner = str(feature.get("owner") or "")
    if not owner:
        evidence_rows = feature.get("evidence") or []
        if evidence_rows and isinstance(evidence_rows[0], dict):
            evidence_path = evidence_rows[0].get("path")
            if evidence_path:
                owner = Path(str(evidence_path)).stem
    if not owner:
        parts = str(feature.get("source_id") or "").split(".")
        owner = parts[1] if len(parts) > 2 else ""
    boundary_id = (boundary_owner_index or {}).get(slug(owner))

    return {
        "source_id": feature["source_id"],
        "source": name,
        "category": category,
        "delivery_tier": tier,
        "mapping_level": suggested_level,
        "target": target,
        "decision": default_decision(category, str(name), suggested_level, tier),
        "status": status,
        "verification": [],
        "source_evidence": feature.get("evidence") or [],
        "target_evidence": [],
        "target_contract": "unresolved" if tier != "noise" else "n/a",
        "covered_by_boundary": boundary_id,
        "planning_scope": "boundary-internal" if boundary_id else "page-direct",
        "source_owner": owner,
        "execution_links": [],
        "differences": [] if tier != "noise" else ["framework/noise; not required for delivery"],
        "reuse_search": {
            "tokens": tokens,
            "candidates": reuse,
            "suggested_level": "candidate-review-required" if reuse else hinted_level,
        },
    }


def main():
    parser = argparse.ArgumentParser(
        description="Draft mapping inventory from source-analysis (prefer refined)."
    )
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--miniapp-root", help="Scan for reuse candidates / contract hints")
    parser.add_argument("--output", help="Default: mapping-inventory.draft.json beside analysis")
    parser.add_argument(
        "--tiers",
        default="required,supporting",
        help="Comma list: required,supporting,noise (default required,supporting)",
    )
    parser.add_argument(
        "--no-reuse-search",
        action="store_true",
        help="Skip filesystem reuse candidate scan",
    )
    parser.add_argument(
        "--merge-existing",
        help="Optional existing mapping JSON to preserve filled decisions/targets",
    )
    parser.add_argument(
        "--component-inventory",
        help="Optional component-inventory.json; marks internal capabilities as inherited by preserve boundary contracts",
    )
    args = parser.parse_args()

    analysis_path = Path(args.source_analysis).expanduser().resolve()
    analysis = read_json(analysis_path)
    tiers = {item.strip() for item in args.tiers.split(",") if item.strip()}
    features = discover_features(analysis, tiers)
    miniapp_root = Path(args.miniapp_root).expanduser().resolve() if args.miniapp_root else None
    identity = analysis.get("identity") or {}
    entry_owner = str(identity.get("class") or identity.get("class_name") or "")
    boundary_owner_index = {}
    preserve_components = []
    if args.component_inventory:
        inventory = read_json(Path(args.component_inventory).expanduser().resolve())
        for component in inventory.get("components") or []:
            if component.get("boundary_policy") != "preserve":
                continue
            preserve_components.append(component)
            component_id = str(component.get("source_id") or "")
            name = str(component.get("name") or "")
            for candidate in {name, name + "View", re.sub(r"View$", "", name)}:
                if candidate:
                    boundary_owner_index[slug(candidate)] = component_id

    existing_by_id = {}
    if args.merge_existing:
        existing = read_json(Path(args.merge_existing).expanduser().resolve())
        root = existing.get("mapping_inventory", existing)

        def walk(value):
            if isinstance(value, list):
                for item in value:
                    walk(item)
            elif isinstance(value, dict):
                if value.get("source_id"):
                    existing_by_id[value["source_id"]] = value
                else:
                    for child in value.values():
                        walk(child)

        walk(root)

    entries = []
    reuse_corpus = (
        build_reuse_corpus(miniapp_root)
        if miniapp_root and not args.no_reuse_search
        else []
    )
    for feature in features:
        entry = build_entry(
            feature,
            miniapp_root,
            with_search=not args.no_reuse_search,
            boundary_owner_index=boundary_owner_index,
            reuse_corpus=reuse_corpus,
        )
        prior = existing_by_id.get(entry["source_id"])
        if prior:
            for key in (
                "mapping_level",
                "target",
                "decision",
                "status",
                "target_evidence",
                "target_contract",
                "verification",
                "differences",
                "execution_links",
            ):
                if prior.get(key) not in (None, "", [], "unresolved", "pending"):
                    entry[key] = prior[key]
        entries.append(entry)

    # 非 UI owner（ViewModel/Model/Helper/Repository）也用可审阅 owner contract 收口，
    # 但 route/event/capability/param/lifecycle 保持页面直接责任，不能被内部合同隐藏。
    inheritable_categories = {
        "state", "method", "computed", "request", "effect", "cleanup", "handle", "list",
    }
    owner_groups = {}
    for item in entries:
        owner = str(item.get("source_owner") or "")
        if (
            item.get("planning_scope") == "page-direct"
            and item.get("category") in inheritable_categories
            and owner
            and owner != entry_owner
        ):
            owner_groups.setdefault(owner, []).append(item)
    for owner, group in owner_groups.items():
        if len(group) < 6:
            continue
        boundary_id = f"owner-boundary.{slug(owner)}"
        for item in group:
            item["covered_by_boundary"] = boundary_id
            item["planning_scope"] = "owner-internal"
        entries.append({
            "source_id": boundary_id,
            "source": owner,
            "category": "owner-boundary",
            "delivery_tier": "required",
            "mapping_level": "pending-classification",
            "target": None,
            "decision": "pending: map owner as page Store/module/adapter contract",
            "status": "pending",
            "verification": [],
            "source_evidence": [
                evidence
                for item in group[:3]
                for evidence in (item.get("source_evidence") or [])[:1]
            ],
            "target_evidence": [],
            "target_contract": {
                "planned_target": "unresolved",
                "public_api": "unresolved",
                "state": "unresolved",
                "requests": "unresolved",
                "effects": "unresolved",
                "consumers": "unresolved",
                "error_settle": "unresolved",
                "covered_source_ids": [item["source_id"] for item in group],
            },
            "execution_links": [],
            "differences": [],
            "planning_scope": "owner-boundary",
            "reuse_search": {
                "tokens": search_tokens(owner),
                "candidates": [],
                "suggested_level": "new-store|new-module|reuse|project-adapter",
            },
        })

    # 没有独立 ComposeView 边界的视觉区域仍按 owner 收口成 visual contract。
    # 每条视觉/资产/文案 source ID 保留，Gate C 的逐节点矩阵不受影响。
    visual_groups = {}
    for item in entries:
        owner = str(item.get("source_owner") or "")
        if (
            item.get("planning_scope") == "page-direct"
            and item.get("category") in {"visual", "asset", "copy"}
            and owner
        ):
            visual_groups.setdefault(owner, []).append(item)
    for owner, group in visual_groups.items():
        if len(group) < 6:
            continue
        boundary_id = f"visual-boundary.{slug(owner)}"
        for item in group:
            item["covered_by_boundary"] = boundary_id
            item["planning_scope"] = "visual-internal"
        entries.append({
            "source_id": boundary_id,
            "source": owner,
            "category": "visual-boundary",
            "delivery_tier": "required",
            "mapping_level": "pending-classification",
            "target": None,
            "decision": "pending: review source UI region against one target JSX/SCSS section",
            "status": "pending",
            "verification": [],
            "source_evidence": [
                evidence
                for item in group[:3]
                for evidence in (item.get("source_evidence") or [])[:1]
            ],
            "target_evidence": [],
            "target_contract": {
                "planned_target": "unresolved",
                "nodes": "unresolved",
                "constraints": "unresolved",
                "assets": "unresolved",
                "copy_branches": "unresolved",
                "conditions": "unresolved",
                "covered_source_ids": [item["source_id"] for item in group],
            },
            "execution_links": [],
            "differences": [],
            "planning_scope": "visual-boundary",
            "reuse_search": {
                "tokens": search_tokens(owner),
                "candidates": [],
                "suggested_level": "composed|new-component|reuse|project-adapter",
            },
        })

    existing_ids = {item["source_id"] for item in entries}
    for component in preserve_components:
        component_id = str(component.get("source_id") or "")
        if not component_id or component_id in existing_ids:
            continue
        component_props = sorted({
            str(item.get("name"))
            for item in (component.get("attrs") or [])
            if isinstance(item, dict) and item.get("name")
        })
        component_events = sorted({
            str(item.get("name"))
            for item in (component.get("events") or [])
            if isinstance(item, dict) and item.get("name")
        })
        component_children = list(component.get("children") or [])
        entries.append({
            "source_id": component_id,
            "source": component.get("name") or component_id,
            "category": "component",
            "delivery_tier": "required",
            "mapping_level": "pending-classification",
            "target": None,
            "decision": "pending: review preserve component boundary as one maintainable target contract",
            "status": "pending",
            "verification": [],
            "source_evidence": component.get("source_evidence") or [],
            "target_evidence": [],
            "target_contract": {
                "planned_target": "unresolved",
                "props": component_props,
                "events": component_events,
                "state_owner": f"{component.get('name') or component_id} component-local unless parent Attr proves ownership",
                "lifecycle": "preserve source ComposeView lifecycle; none observed at call site",
                "visual_scope": "preserve complete component subtree and source attrs",
                "interaction_scope": component_events,
                "child_components": component_children,
                "covered_source_ids": [component_id, *component_children],
                "source_contract_status": "source-derived",
            },
            "execution_links": [],
            "differences": [],
            "planning_scope": "preserve-boundary",
            "reuse_search": {
                "tokens": search_tokens(str(component.get("name") or "")),
                "candidates": [],
                "suggested_level": "reuse-component|new-component|platform-adapter",
            },
        })
        existing_ids.add(component_id)

    by_source_id = {item["source_id"]: item for item in entries}
    for item in entries:
        boundary_id = item.get("covered_by_boundary")
        boundary = by_source_id.get(boundary_id)
        contract = (boundary or {}).get("target_contract")
        if boundary_id and isinstance(contract, dict):
            covered_ids = contract.setdefault("covered_source_ids", [])
            if item["source_id"] not in covered_ids:
                covered_ids.append(item["source_id"])

    by_category: Dict[str, List[dict]] = {}
    for entry in entries:
        by_category.setdefault(entry["category"], []).append(entry)

    planning_units = {
        "page_direct": [
            item["source_id"] for item in entries if item.get("planning_scope") == "page-direct"
        ],
        "component_boundaries": [
            item["source_id"] for item in entries if item.get("planning_scope") == "preserve-boundary"
        ],
        "owner_boundaries": [
            item["source_id"] for item in entries if item.get("planning_scope") == "owner-boundary"
        ],
        "visual_boundaries": [
            item["source_id"] for item in entries if item.get("planning_scope") == "visual-boundary"
        ],
        "inherited_evidence": [
            item["source_id"]
            for item in entries
            if item.get("planning_scope") in {
                "boundary-internal", "owner-internal", "visual-internal",
            }
        ],
        "review_order": [
            "resolve Gate A blockers",
            "review page_direct route/event/capability/lifecycle contracts",
            "review component_boundaries UI contracts",
            "review visual_boundaries node/style/asset/copy contracts",
            "review owner_boundaries state/request contracts",
            "validate inherited source-id coverage",
        ],
    }

    document = {
        "schema_version": "1.0-draft",
        "status": "draft-from-analysis",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_analysis": str(analysis_path),
        "tiers": sorted(tiers),
        "mapping_inventory": entries,
        "categories": by_category,
        "planning_units": planning_units,
        "completion_gate": {
            "all_required_source_ids_present": True,
            "all_targets_verified": False,
            "reuse_contracts_reviewed": False,
            "ready_for_generation": False,
        },
        "counts": {
            "entries": len(entries),
            "with_reuse_candidates": sum(
                1 for item in entries if (item.get("reuse_search") or {}).get("candidates")
            ),
            "page_direct_units": len(planning_units["page_direct"]),
            "component_boundary_units": len(planning_units["component_boundaries"]),
            "owner_boundary_units": len(planning_units["owner_boundaries"]),
            "visual_boundary_units": len(planning_units["visual_boundaries"]),
            "inherited_source_ids": len(planning_units["inherited_evidence"]),
        },
    }

    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else analysis_path.with_name("mapping-inventory.draft.json")
    )
    write_json(output, document)
    print(
        json.dumps(
            {
                "output": str(output),
                "entries": len(entries),
                "tiers": sorted(tiers),
                "with_reuse_candidates": document["counts"]["with_reuse_candidates"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
