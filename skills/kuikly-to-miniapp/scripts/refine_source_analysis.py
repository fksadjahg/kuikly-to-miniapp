#!/usr/bin/env python3
"""Refine draft source-analysis into a delivery-ready capability set.

Optimizations covered:
1) Layered collection awareness + framework symbol auto-classification
2) Batch disposition templates for framework/noise unresolved
3) Delivery tiers: required / supporting / noise

Outputs:
- source-analysis.refined.json (default beside input)
- optional --write-back into source-analysis.json
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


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
DELIVERY_POLICY_VERSION = "2.0-complete-coverage"

REQUIRED_CATEGORIES = {
    "param",
    "lifecycle",
    "state",
    "request",
    "list",
    "route",
    "event",
    "visual",
    "capability",
    "asset",
    "copy",
}
# `method`/`action` 默认 supporting，但业务导航/用户手势入口必须上调为 required（见 classify_tier）。
SUPPORTING_CATEGORIES = {"cleanup", "effect", "handle", "computed", "method"}

# 用户可点入口 / 领域路由：漏映射会直接造成「不支持、跳错页、弹层形态错」。
USER_NAV_METHOD_RE = re.compile(
    r"(^|[._])("
    r"to[A-Z][A-Za-z0-9_]*|"
    r"open[A-Z][A-Za-z0-9_]*|"
    r"handle(Fans|Agent|Promoter|Invite|Header|Search|Sort)[A-Za-z0-9_]*|"
    r"showInvite[A-Za-z0-9_]*|"
    r"change(Sort|Search|Tag)[A-Za-z0-9_]*|"
    r"search([A-Z][A-Za-z0-9_]*)?"
    r")$"
)
ROUTER_OWNER_RE = re.compile(r"RouterUtil|RouterHelper|RouteHelper", re.I)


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


def load_allowlist(skill_root: Path) -> dict:
    path = skill_root / "references" / "kuikly" / "framework-symbol-allowlist.json"
    return read_json(path)


def match_noise_pattern(name: str, patterns: List[str]) -> bool:
    text = slug(name)
    raw = semantic_name(name)
    for pattern in patterns:
        if re.search(pattern, text, re.I) or re.search(pattern, raw, re.I):
            return True
    return False


def file_layer(path_text: str, entry_hints: List[str]) -> str:
    text = (path_text or "").replace("\\", "/").lower()
    if any(hint.lower() in text for hint in entry_hints if hint):
        return "entrypoint"
    if (
        "/kuikly_core/" in text
        or "/kuikly_foundation/" in text
        or ("/wg/" in text and "features/" not in text)
    ):
        return "framework"
    if "/features/" in text or "/business_" in text:
        return "feature"
    if "/commonmain/" in text:
        return "shared"
    return "external"


def classify_tier(
    category: str,
    name: str,
    evidence: List[Any],
    allowlist: dict,
    entry_hints: List[str],
) -> str:
    token = semantic_name(name)
    token_slug = slug(token)
    full = str(name or "")
    noise_patterns = allowlist.get("noise_name_patterns") or []
    if match_noise_pattern(token, noise_patterns) or match_noise_pattern(token_slug, noise_patterns):
        return "noise"
    if token in set(allowlist.get("kotlin_stdlib_noise") or []):
        return "noise"
    if token in set(allowlist.get("framework_components") or []):
        return "supporting"
    if token in set(allowlist.get("framework_modules") or []):
        return "supporting"

    evidence_text = " ".join(str(item) for item in evidence or [])
    layer = file_layer(evidence_text + " " + full, entry_hints)

    # 领域 *RouterUtil.to* / ContentView 邀请与 Header 手势：即使落在 actions→method，也是交付必映射。
    # 历史 bug：method 在 SUPPORTING_CATEGORIES，Gate B 默认只查 required → 导航被整批漏掉，实现阶段臆造 hash。
    if category == "method" or category == "route":
        if ROUTER_OWNER_RE.search(full) or ROUTER_OWNER_RE.search(evidence_text):
            if layer != "framework" or token.startswith("to") or token.startswith("open"):
                return "required"
        if USER_NAV_METHOD_RE.search(token) or USER_NAV_METHOD_RE.search(full):
            if layer in {"feature", "entrypoint", "shared"}:
                return "required"

    if layer == "framework":
        # 外部 Foundation/manager/child-component 的私有对象留在源码和组件边界证据中，
        # 但不应逐字段膨胀为入口组件的 required/supporting 责任。可见 UI、资产与文案
        # 仍保持 supporting，由 preserve/visual contract 覆盖并在 Gate C 逐项反查。
        return (
            "noise"
            if category in {
                "computed", "method", "state", "lifecycle", "event",
                "effect", "cleanup", "handle",
            }
            else "supporting"
        )

    if category in REQUIRED_CATEGORIES:
        # Nested foundation lifecycles/methods often look required by category but are noise.
        if category == "lifecycle" and token not in {
            "created",
            "body",
            "page_did_appear",
            "page_did_disappear",
            "page_will_destroy",
            "on_receive_pager_event",
            "view_destroyed",
            "view_did_load",
            "view_did_layout",
        } and layer != "entrypoint":
            return "supporting"
        return "required"

    if category in SUPPORTING_CATEGORIES:
        if category == "method":
            # 其它 method 保持 supporting；上面已把导航/手势入口抬成 required。
            return "supporting"
        if category == "computed" and layer == "feature":
            return "supporting"
        return "supporting"
    return "supporting"


def auto_disposition_for(name: str, allowlist: dict) -> Optional[dict]:
    token = semantic_name(name)
    auto = allowlist.get("auto_disposition") or {}
    if token in set(allowlist.get("kotlin_stdlib_noise") or []):
        return dict(auto.get("kotlin_stdlib_noise") or {})
    if token in set(allowlist.get("framework_components") or []):
        return dict(auto.get("framework_components") or {})
    if token in set(allowlist.get("framework_modules") or []):
        return dict(auto.get("framework_modules") or {})
    if match_noise_pattern(token, allowlist.get("noise_name_patterns") or []):
        return dict(auto.get("noise_name_patterns") or {})
    return None


def discover_features(analysis: dict, allowlist: dict, entry_hints: List[str]) -> List[dict]:
    features = {}
    for collection, category in SOURCE_COLLECTIONS.items():
        values = analysis.get(collection, [])
        if isinstance(values, dict):
            values = list(values.values())
        for raw in values or []:
            name = item_name(raw)
            identifier = None
            if isinstance(raw, dict):
                # 视觉事实必须保持节点/属性/位置级 ID，禁止回退到聚合 feature_id。
                identifier = raw.get("source_id") or raw.get("id")
                identifier = identifier or raw.get("feature_id")
            identifier = identifier or feature_id(category, name)
            evidence = []
            if isinstance(raw, dict):
                evidence = raw.get("evidence") or raw.get("source_evidence") or []
                if not isinstance(evidence, list):
                    evidence = [evidence]
            tier = classify_tier(category, name, evidence, allowlist, entry_hints)
            if isinstance(raw, dict) and raw.get("delivery_tier") in {"required", "supporting", "noise"}:
                tier = raw["delivery_tier"]
            features[identifier] = {
                "source_id": identifier,
                "category": category,
                "name": name,
                "delivery_tier": tier,
                "evidence": evidence,
                "collection": collection,
            }
    return sorted(features.values(), key=lambda item: item["source_id"])


SOFT_GAP_WHY = (
    "static analyzer could not prove this semantic from collected evidence",
    "cleanup pairing was not proven",
    "collector coverage is incomplete or has unresolved/ambiguous/unexpanded items",
)


def is_already_dispositioned(item: dict) -> bool:
    return bool(
        item.get("disposition")
        or item.get("manual_decision")
        or item.get("accepted_by")
        or str(item.get("status") or "").lower()
        in {"manual", "degraded", "unsupported", "accepted-difference", "documented-difference"}
    )


def allowlisted_symbol_names(allowlist: dict) -> set:
    names = set()
    for key in ("kotlin_stdlib_noise", "framework_components", "framework_modules"):
        for item in allowlist.get(key) or []:
            names.add(str(item))
    return names


def refine_coverage(coverage: Any, allowlist: dict) -> dict:
    """Drop allowlisted false-positive project symbols and recompute completeness."""
    if not isinstance(coverage, dict):
        return {}
    next_coverage = dict(coverage)
    allowlisted = allowlisted_symbol_names(allowlist)
    unresolved_symbols = list(next_coverage.get("unresolved_project_symbols") or [])
    kept = []
    removed = []
    for symbol in unresolved_symbols:
        token = semantic_name(str(symbol))
        if str(symbol) in allowlisted or token in allowlisted:
            removed.append(str(symbol))
        else:
            kept.append(symbol)
    next_coverage["unresolved_project_symbols"] = kept
    if removed:
        next_coverage["allowlist_filtered_unresolved_project_symbols"] = removed
    next_coverage["complete_enough_to_claim_full_context"] = (
        next_coverage.get("truncated") is False
        and not kept
        and not (next_coverage.get("ambiguous_project_symbols") or [])
        and not (next_coverage.get("unexpanded_dependencies") or [])
        and not (next_coverage.get("unresolved_assets") or [])
        and next_coverage.get("call_site_review_status") != "required-missing"
        and next_coverage.get("contract_boundary_review_status") != "required-missing"
        and not (next_coverage.get("collection_blockers") or [])
    )
    return next_coverage


def source_tier_for_unresolved(identifier: str, feature_tiers: Dict[str, str]) -> Optional[str]:
    matches = [
        (source_id, tier)
        for source_id, tier in feature_tiers.items()
        if identifier == source_id or identifier.startswith(source_id + ".")
    ]
    if not matches:
        return None
    return max(matches, key=lambda item: len(item[0]))[1]


def refine_unresolved(
    unresolved: Any,
    allowlist: dict,
    feature_tiers: Optional[Dict[str, str]] = None,
    coverage_complete: bool = False,
) -> List[dict]:
    if isinstance(unresolved, dict):
        values = list(unresolved.values())
    elif isinstance(unresolved, list):
        values = unresolved
    elif unresolved:
        values = [unresolved]
    else:
        values = []

    refined = []
    for item in values:
        if not isinstance(item, dict):
            refined.append(
                {
                    "id": str(item),
                    "status": "accepted-difference",
                    "mapping_level": "unsupported",
                    "disposition": "non-dict unresolved coerced to noise",
                    "delivery_tier": "noise",
                }
            )
            continue
        name = item.get("id") or item.get("name") or item.get("question") or "unknown"
        if name == "source.coverage" and coverage_complete:
            continue
        disposition = auto_disposition_for(str(name), allowlist)
        next_item = dict(item)
        source_tier = source_tier_for_unresolved(str(name), feature_tiers or {})
        if source_tier:
            next_item["delivery_tier"] = source_tier
        if disposition and not is_already_dispositioned(next_item):
            next_item.update(
                {
                    "status": disposition.get("status", "accepted-difference"),
                    "mapping_level": disposition.get("mapping_level", "unsupported"),
                    "disposition": disposition.get("disposition"),
                    "delivery_tier": disposition.get("delivery_tier", "noise"),
                    "auto_dispositioned": True,
                }
            )
        elif "delivery_tier" not in next_item:
            next_item["delivery_tier"] = "supporting"
        # Large-page soft gaps: supporting analyzer incompleteness should not block Gate A
        # once coverage debt is cleared. Keep the record with an explicit disposition.
        why = str(next_item.get("why_unresolved") or "")
        tier = next_item.get("delivery_tier") or "supporting"
        if (
            not is_already_dispositioned(next_item)
            and tier in {"supporting", "noise"}
            and why in SOFT_GAP_WHY
        ):
            next_item.update(
                {
                    "status": "accepted-difference",
                    "mapping_level": "manual",
                    "disposition": (
                        "supporting/noise semantic soft-gap after coverage cleanup; "
                        "continue via mapping inventory + interaction contracts"
                    ),
                    "auto_dispositioned": True,
                }
            )
        refined.append(next_item)
    return refined


def annotate_collections(analysis: dict, feature_tiers: Dict[str, str]) -> dict:
    result = json.loads(json.dumps(analysis))
    for collection, category in SOURCE_COLLECTIONS.items():
        values = result.get(collection)
        if values is None:
            continue
        if isinstance(values, dict):
            iterable = values.items()
            for key, raw in iterable:
                if not isinstance(raw, dict):
                    continue
                identifier = (
                    raw.get("source_id")
                    or raw.get("id")
                    or raw.get("feature_id")
                    or feature_id(category, item_name(raw))
                )
                raw["feature_id"] = identifier
                raw["delivery_tier"] = feature_tiers.get(identifier, raw.get("delivery_tier", "supporting"))
        elif isinstance(values, list):
            for raw in values:
                if not isinstance(raw, dict):
                    continue
                identifier = (
                    raw.get("source_id")
                    or raw.get("id")
                    or raw.get("feature_id")
                    or feature_id(category, item_name(raw))
                )
                raw["feature_id"] = identifier
                raw["delivery_tier"] = feature_tiers.get(identifier, raw.get("delivery_tier", "supporting"))
    return result


def build_delivery_summary(
    features: List[dict],
    unresolved: List[dict],
    coverage: dict,
    analysis_blockers: Optional[List[dict]] = None,
) -> dict:
    counts = {"required": 0, "supporting": 0, "noise": 0}
    for item in features:
        counts[item["delivery_tier"]] = counts.get(item["delivery_tier"], 0) + 1
    blocking_unresolved = [
        item
        for item in unresolved
        if item.get("delivery_tier") == "required"
        and not (
            item.get("disposition")
            or item.get("manual_decision")
            or str(item.get("status") or "").lower()
            in {"manual", "degraded", "unsupported", "accepted-difference", "documented-difference"}
        )
    ]
    truncated = (coverage or {}).get("truncated") is not False
    coverage_debt = any(
        (coverage or {}).get(key)
        for key in (
            "unexpanded_dependencies",
            "ambiguous_project_symbols",
            "unresolved_project_symbols",
            "unresolved_assets",
        )
    )
    delivery_ready = (
        counts["required"] > 0
        and not blocking_unresolved
        and not truncated
        and not coverage_debt
        and not (analysis_blockers or [])
    )
    return {
        "feature_counts": counts,
        "blocking_required_unresolved": len(blocking_unresolved),
        "analysis_blockers": len(analysis_blockers or []),
        "delivery_ready": delivery_ready,
        "policy": (
            "delivery_ready requires complete source coverage; tiering classifies scope but never "
            "waives truncated, ambiguous, unresolved, or unexpanded source debt"
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="Refine source-analysis with delivery tiers and auto dispositions.")
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--collector-analysis", help="Optional analysis.json for entry hints/coverage")
    parser.add_argument("--output", help="Default: source-analysis.refined.json beside input")
    parser.add_argument("--write-back", action="store_true", help="Also overwrite --source-analysis")
    parser.add_argument(
        "--entrypoint-hint",
        action="append",
        default=[],
        help="Path substrings treated as entrypoint/feature owners; repeatable",
    )
    args = parser.parse_args()

    skill_root = Path(__file__).resolve().parents[1]
    allowlist = load_allowlist(skill_root)
    analysis_path = Path(args.source_analysis).expanduser().resolve()
    analysis = read_json(analysis_path)
    collector = (
        read_json(Path(args.collector_analysis).expanduser().resolve())
        if args.collector_analysis
        else {}
    )

    identity = analysis.get("identity") or {}
    entry_hints = list(args.entrypoint_hint)
    for key in ("source_path", "source_class", "public_id", "class_name"):
        value = identity.get(key) or analysis.get(key)
        if value:
            entry_hints.append(str(value))
    if collector.get("source_path"):
        entry_hints.append(str(collector["source_path"]))
    if collector.get("class_name"):
        entry_hints.append(str(collector["class_name"]))

    features = discover_features(analysis, allowlist, entry_hints)
    feature_tiers = {item["source_id"]: item["delivery_tier"] for item in features}
    refined = annotate_collections(analysis, feature_tiers)
    raw_coverage = refined.get("source_coverage") or refined.get("coverage") or collector.get("coverage") or {}
    coverage = refine_coverage(raw_coverage, allowlist)
    unresolved = refine_unresolved(
        analysis.get("unresolved") or [],
        allowlist,
        feature_tiers,
        coverage_complete=coverage.get("complete_enough_to_claim_full_context") is True,
    )
    refined["unresolved"] = unresolved
    refined["source_coverage"] = coverage
    if isinstance(refined.get("coverage"), dict):
        refined["coverage"] = coverage
    analysis_blockers = refined.get("analysis_blockers") or []
    summary = build_delivery_summary(features, unresolved, coverage, analysis_blockers)
    refined["delivery"] = {
        "schema_version": "1.0",
        "policy_version": DELIVERY_POLICY_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "features": features,
        "summary": summary,
    }
    required_blocking = [
        item
        for item in unresolved
        if item.get("delivery_tier") == "required" and not is_already_dispositioned(item)
    ]
    view_tree = refined.get("view_tree") or {}
    view_ok = (
        not view_tree
        or (
            view_tree.get("status") == "complete-tree"
            and int(view_tree.get("nested_child_count") or 0) > 0
        )
    )
    if (
        coverage.get("complete_enough_to_claim_full_context")
        and not required_blocking
        and not analysis_blockers
        and view_ok
    ):
        # Gate A requires analysis_status=complete; supporting soft-gaps stay dispositioned.
        refined["analysis_status"] = "complete"
        refined["analysis_status_note"] = (
            "complete via refine: coverage debt cleared / allowlisted; "
            "supporting soft-gaps dispositioned; required unresolved empty"
        )
    if summary["delivery_ready"]:
        refined["delivery_status"] = "ready"
        if refined.get("analysis_status") != "complete":
            refined["analysis_status_note"] = (
                f"draft status remains {refined.get('analysis_status')}; "
                "delivery_ready=true via required-tier policy"
            )
    else:
        refined["delivery_status"] = "blocked"

    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else analysis_path.with_name("source-analysis.refined.json")
    )
    write_json(output, refined)
    if args.write_back:
        write_json(analysis_path, refined)

    print(
        json.dumps(
            {
                "output": str(output),
                "write_back": bool(args.write_back),
                "delivery_status": refined.get("delivery_status"),
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
