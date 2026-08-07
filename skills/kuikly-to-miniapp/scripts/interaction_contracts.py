#!/usr/bin/env python3
"""Draft and validate Kuikly interaction contracts and captured runtime evidence."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


BRANCHES = {
    "success",
    "business_error",
    "network_error",
    "timeout",
    "cancel",
    "permission_denied",
    "duplicate_trigger",
    "late_result_after_destroy",
    "finally",
}
NAVIGATION_FIELDS = {
    "destination",
    "mode",
    "open_helper",
    "params",
    "param_encoding",
    "permission_or_login",
    "stack_policy",
    "return_channel",
    "return_behavior",
    "failure_behavior",
}
WEBVIEW_FIELDS = {"destination_kind", "identity_strategy", "target_adapter"}
PRESENTATION_FIELDS = {
    "kind", "anchor", "placement", "mask", "dismissal", "target_adapter",
}
TARGET_FIELDS = {"handler", "state_owner", "effect_order", "settle_owner", "target_evidence"}
UNRESOLVED = {"", "unknown", "unresolved", "pending", "source-review-required", None}
NON_NAVIGATION_ROUTE_HELPERS = (
    "wg.log",
    "wg.setwindowtitle",
    "wg.showtoast",
    "wg.showloading",
    "wg.hideloading",
    "wg.getstorage",
    "wg.setstorage",
    "wg.removestorage",
    "wg.vibrate",
    "track",
)
PLACEHOLDER_TEXT = re.compile(
    r"^(?:todo(?::.*)?|tbd(?::.*)?|placeholder(?::.*)?|"
    r"handle event|result visible|navigation invoked|route-call|noop|"
    r"source-equivalent feedback|requires review|review source action)$",
    re.I,
)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value: object) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value or "unknown"))
    return re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower() or "unknown"


def source_id(item: object, category: str) -> str:
    if isinstance(item, dict):
        return str(item.get("source_id") or item.get("id") or item.get("feature_id") or "")
    text = re.sub(r"[^a-zA-Z0-9]+", "_", str(item)).strip("_").lower()
    return f"{category}.{text}"


def normalize_payload(value: object) -> object:
    if isinstance(value, str) and value.strip().lower() in UNRESOLVED:
        return {}
    return value if value is not None else {}


def first_resolved(*values: object, fallback: object) -> object:
    for value in values:
        if is_resolved(value):
            return value
    return fallback


def evidence(item: object) -> list:
    if not isinstance(item, dict):
        return []
    return item.get("source_evidence") or item.get("evidence") or []


def source_excerpt(item: object, radius: int = 12) -> dict:
    """Attach a bounded source window so review starts from evidence, not an empty shell."""
    rows = evidence(item)
    if not rows or not isinstance(rows[0], dict):
        return {}
    path = Path(str(rows[0].get("path") or ""))
    line = int(rows[0].get("line") or 0)
    if not path.is_file() or line <= 0:
        return {}
    source = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    start = max(1, line - radius)
    end = min(len(source), line + radius)
    text = "\n".join(f"{index}: {source[index - 1]}" for index in range(start, end + 1))
    call_candidates = []
    dsl_calls = {
            "attr", "event", "click", "longPress", "touchDown", "touchUp",
            "vif", "velse", "Text", "View", "Image",
            "invoke", "padding", "paddingLeft", "paddingRight", "paddingTop",
            "paddingBottom", "margin", "marginLeft", "marginRight", "marginTop",
            "marginBottom", "width", "height", "flex", "flexDirectionRow",
            "flexDirectionColumn", "backgroundColor", "color", "fontSize",
            "fontWeight", "borderRadius", "alignItems", "justifyContent",
            "absolutePositionAllZero", "positionAbsolute", "opacity", "src", "text",
            "ref", "animate", "translate", "scale", "shadow", "border",
        }
    for candidate in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", text):
        if candidate not in dsl_calls and candidate not in call_candidates:
            call_candidates.append(candidate)
    guards = [
        line_text.strip()
        for line_text in text.splitlines()
        if re.search(r"\b(if|when|return@|return)\b", line_text)
    ]
    return {
        "path": str(path),
        "start_line": start,
        "end_line": end,
        "text": text,
        "call_candidates": call_candidates[:20],
        "guard_candidates": guards[:10],
    }


def tier_for(identifier: str, item: object, tiers: dict) -> str:
    if isinstance(item, dict) and item.get("delivery_tier"):
        return str(item["delivery_tier"])
    return tiers.get(identifier, "required")


def unresolved_navigation(route: dict) -> dict:
    helper = str(route.get("helper") or "route-call")
    destination = route.get("destination")
    params = normalize_payload(route.get("params"))
    mode = route.get("navigation_mode")
    helper_lower = helper.lower()
    destination_text = str(destination or "")
    destination = first_resolved(destination, fallback=helper)
    if not is_resolved(mode):
        if "close" in helper_lower or "back" in helper_lower:
            mode = "navigateBack"
        elif "switchtab" in helper_lower:
            mode = "switchTab"
        elif "redirect" in helper_lower:
            mode = "redirectTo"
        elif "relaunch" in helper_lower:
            mode = "reLaunch"
        elif any(token in helper_lower for token in ("scan", "qr")):
            mode = "capability"
        elif any(token in helper_lower for token in ("h5", "webview")):
            mode = "webview"
        else:
            mode = "navigateTo"
    result = {
        "destination": destination,
        "mode": mode,
        "open_helper": helper,
        "params": params,
        "param_encoding": "json" if "jsonof" in destination_text.lower() else "query",
        "permission_or_login": "none",
        "stack_policy": "preserve",
        "return_channel": first_resolved(route.get("callback_or_close_result"), fallback="none"),
        "return_behavior": "close current page" if mode == "navigateBack" else "none",
        "failure_behavior": "not-handled-explicitly-in-source",
    }
    if str(mode).lower() == "webview":
        result.update({
            "destination_kind": "unresolved",
            "identity_strategy": "unresolved",
            "target_adapter": "unresolved",
        })
    return result


def presentation_from_excerpt(excerpt: dict):
    """Draft only when the source caller proves an overlay family."""
    text = str((excerpt or {}).get("text") or "")
    if re.search(r"\b(?:PopViewSelect|PopOver|createPopover)\b", text):
        return {
            "kind": "anchored-popover",
            "anchor": "unresolved",
            "placement": "unresolved",
            "mask": "unresolved",
            "dismissal": "unresolved",
            "target_adapter": "unresolved",
        }
    if re.search(r"\b(?:showActionSheet|ActionSheet)\b", text):
        return {
            "kind": "action-sheet",
            "anchor": "none",
            "placement": "bottom",
            "mask": "source-review-required",
            "dismissal": "source-review-required",
            "target_adapter": "unresolved",
        }
    if re.search(r"\b(?:ModalFrame|AlertDialog|showModalFrame|showDialog)\b", text):
        return {
            "kind": "modal",
            "anchor": "none",
            "placement": "center",
            "mask": "source-review-required",
            "dismissal": "source-review-required",
            "target_adapter": "unresolved",
        }
    return None


def base_contract(identifier: str, tier: str, trigger: dict, source_evidence: list) -> dict:
    return {
        "interaction_id": f"interaction.{slug(identifier)}",
        "delivery_tier": tier,
        "source_ids": [identifier],
        "source_trigger": {
            "owner": trigger.get("owner") or "unresolved",
            "node": trigger.get("node") or "unresolved",
            "event": trigger.get("event") or "unresolved",
            "payload": trigger.get("payload", "unresolved"),
            "evidence": source_evidence,
        },
        "guards": trigger.get("guards", []),
        "ordered_actions": trigger.get("ordered_actions", []),
        "branches": trigger.get("branches") or {
            "business_error": [],
            "cancel": [],
            "duplicate_trigger": [],
            "finally": [],
            "late_result_after_destroy": [],
            "network_error": [],
            "permission_denied": [],
            "success": trigger.get("ordered_actions", []),
            "timeout": [],
        },
        "observable_results": trigger.get("observable_results", []),
        "navigation": None,
        "presentation": None,
        "target_contract": {
            "handler": "unresolved",
            "state_owner": "unresolved",
            "effect_order": "unresolved",
            "settle_owner": "unresolved",
            "target_evidence": [],
        },
        "verification": {"static": "pending", "runtime": "pending", "cases": []},
        "status": "planned",
        "differences": [],
        "disposition": None,
        "source_review": {
            "status": trigger.get("source_review_status") or "required",
            "excerpt": trigger.get("source_excerpt") or {},
            "checklist": [
                "confirm trigger payload and guard",
                "confirm ordered calls/state writes/feedback/navigation",
                "review all real branches and settle behavior",
                "confirm visible result and return behavior",
            ],
        },
    }


def owner_from_identifier(identifier: str) -> str:
    parts = str(identifier).split(".")
    return parts[1] if len(parts) >= 2 else "unknown"


def route_is_navigation(route: dict) -> bool:
    helper = str(route.get("helper") or "").lower()
    destination = str(route.get("destination") or "").lower()
    trigger = str(route.get("trigger") or "").lower()
    params = route.get("params") or []
    if destination and destination not in {"unresolved", "unknown"}:
        return True
    if params:
        return True
    if any(token in helper for token in ("router", "navigate", "open", "redirect", "switchtab", "relaunch", "webview", "page")):
        return True
    if any(helper.startswith(prefix) for prefix in NON_NAVIGATION_ROUTE_HELPERS):
        return False
    return "click" in trigger or "route" in helper


def derive_action_results(actions: list, analysis: dict) -> tuple[list, list]:
    action_by_name = {}
    for item in analysis.get("actions") or []:
        if isinstance(item, dict) and item.get("name"):
            action_by_name.setdefault(str(item["name"]), []).append(item)
    route_by_trigger = {}
    for item in analysis.get("routes") or []:
        if isinstance(item, dict):
            route_by_trigger.setdefault(str(item.get("trigger") or ""), []).append(item)
    capability_by_trigger = {}
    for item in analysis.get("platform_capabilities") or []:
        if isinstance(item, dict):
            capability_by_trigger.setdefault(str(item.get("trigger") or ""), []).append(item)

    expanded = list(actions)
    results = []
    queue = []
    for action in actions:
        if str(action).startswith("call:"):
            queue.append(str(action).split(":", 1)[1].split(".")[-1])
        if str(action).startswith("write-state:"):
            results.append("state-updated:" + str(action).split(":", 1)[1])
        if str(action).startswith("emit-callback:"):
            results.append("callback-emitted:" + str(action).split(":", 1)[1])
    seen = set()
    while queue and len(seen) < 40:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        if re.search(r"(cancelDialog|hide|close)", name, re.I):
            results.append(f"overlay-or-page-closed:{name}")
        elif re.search(r"(showDialog|showToast|showLoading|showBottom|showCenter)", name):
            results.append(f"visible-feedback-shown:{name}")
        for route in route_by_trigger.get(name, []):
            results.append(
                f"opens:{route.get('destination')} via:{route.get('helper')}"
            )
        for capability in capability_by_trigger.get(name, []):
            results.append(
                f"platform-capability:{capability.get('name')} purpose:{capability.get('purpose')}"
            )
        for item in action_by_name.get(name, []):
            for state in item.get("writes_state") or []:
                results.append(f"state-updated:{state}")
            for child in item.get("calls") or []:
                marker = f"call:{child}"
                if marker not in expanded:
                    expanded.append(marker)
                if child not in seen:
                    queue.append(child)
    return list(dict.fromkeys(expanded)), list(dict.fromkeys(results))


def draft_contracts(analysis: dict, source_analysis_path: Path) -> dict:
    tier_index = {}
    for feature in (analysis.get("delivery") or {}).get("features") or []:
        identifier = feature.get("source_id")
        if identifier:
            tier_index[str(identifier)] = str(feature.get("delivery_tier") or "required")

    contracts = []
    covered_routes = set()
    routes = analysis.get("routes") or []
    route_by_trigger = {}
    for route in routes:
        if isinstance(route, dict):
            route_by_trigger.setdefault(str(route.get("trigger") or ""), []).append(route)

    # 同一 UI 节点上的 click/longPress/touchDown/touchUp 属于一个手势状态机。
    # 合并为一份合同但保留全部 source_ids，避免四份空壳合同掩盖动作顺序。
    event_groups = {}
    for event in analysis.get("events") or []:
        event_dict = event if isinstance(event, dict) else {}
        identifier = source_id(event, "event")
        group_key = str(event_dict.get("source_node") or identifier)
        event_groups.setdefault(group_key, []).append(event)

    for group in event_groups.values():
        event = group[0]
        identifier = source_id(event, "event")
        event_dict = event if isinstance(event, dict) else {}
        group_dicts = [item if isinstance(item, dict) else {} for item in group]
        actions = []
        for current in group_dicts:
            for action in current.get("actions") or current.get("side_effects") or []:
                if action not in actions:
                    actions.append(action)
        event_names = [str(item.get("event_name") or "event") for item in group_dicts]
        excerpt = source_excerpt(event)
        if not actions:
            actions = list(excerpt.get("call_candidates") or [])
        actions, derived_results = derive_action_results(actions, analysis)
        contract = base_contract(
            identifier,
            tier_for(identifier, event, tier_index),
            {
                "owner": event_dict.get("owner") or owner_from_identifier(identifier),
                "node": first_resolved(
                    event_dict.get("source_node"),
                    event_dict.get("trigger"),
                    event_dict.get("handler"),
                    fallback=identifier,
                ),
                "event": "+".join(event_names),
                "payload": normalize_payload(event_dict.get("payload_type")),
                "guards": event_dict.get("guards") or [],
                "ordered_actions": actions,
                "observable_results": (
                    event_dict.get("observable_results")
                    or event_dict.get("side_effects")
                    or derived_results
                ),
                "source_excerpt": excerpt,
                "source_review_status": (
                    (event_dict.get("source_review") or {}).get("status")
                ),
            },
            evidence(event),
        )
        contract["source_ids"] = [source_id(item, "event") for item in group]
        contract["gesture_family"] = event_names
        # 人工源码复核可以显式写入 presentation（包括 null）。这能避免事件窗口末尾
        # 紧邻的下一个 helper 名称被误判成当前点击事件的弹层形态。
        contract["presentation"] = (
            event_dict.get("presentation")
            if "presentation" in event_dict
            else presentation_from_excerpt(excerpt)
        )
        linked_routes = route_by_trigger.get(str(event_dict.get("handler") or ""), [])
        nav_routes = [route for route in linked_routes if route_is_navigation(route)]
        if len(nav_routes) == 1:
            route = nav_routes[0]
            route_identifier = source_id(route, "route")
            contract["source_ids"].append(route_identifier)
            contract["navigation"] = unresolved_navigation(route)
            covered_routes.add(route_identifier)
        contracts.append(contract)

    for route in routes:
        identifier = source_id(route, "route")
        if identifier in covered_routes:
            continue
        if not route_is_navigation(route if isinstance(route, dict) else {}):
            continue
        route_dict = route if isinstance(route, dict) else {}
        contract = base_contract(
            identifier,
            tier_for(identifier, route, tier_index),
            {
                "owner": route_dict.get("owner") or owner_from_identifier(identifier),
                "node": first_resolved(
                    route_dict.get("trigger"),
                    route_dict.get("handler"),
                    fallback=identifier,
                ),
                "event": "route-call",
                "payload": normalize_payload(route_dict.get("params")),
                "ordered_actions": [route_dict.get("helper")] if route_dict.get("helper") else [],
                "observable_results": (
                    [f"opens:{route_dict.get('destination')} via:{route_dict.get('helper')}"]
                    if route_is_navigation(route_dict) else []
                ),
                "source_review_status": (
                    "structured-confirmed"
                    if all(is_resolved(route_dict.get(field)) for field in (
                        "trigger", "helper", "destination", "navigation_mode",
                    ))
                    else "required"
                ),
            },
            evidence(route),
        )
        contract["navigation"] = unresolved_navigation(route_dict)
        contracts.append(contract)

    return {
        "schema_version": "1.0",
        "status": "draft-needs-source-review",
        "source_analysis": str(source_analysis_path),
        "interactions": contracts,
    }


def is_resolved(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in UNRESOLVED
    return value is not None


def contains_placeholder(value: object) -> bool:
    if isinstance(value, str):
        text = value.strip()
        return text.lower() in UNRESOLVED or bool(PLACEHOLDER_TEXT.fullmatch(text))
    if isinstance(value, list):
        return any(contains_placeholder(item) for item in value)
    if isinstance(value, dict):
        return any(contains_placeholder(item) for item in value.values())
    return False


def required_source_ids(analysis: dict) -> set[str]:
    required = set()
    features = (analysis.get("delivery") or {}).get("features") or []
    if features:
        concrete_events = [
            item for item in (analysis.get("events") or [])
            if isinstance(item, dict) and item.get("delivery_tier", "required") == "required"
        ]
        concrete_routes = [
            item for item in (analysis.get("routes") or [])
            if isinstance(item, dict)
            and item.get("delivery_tier", "required") == "required"
            and route_is_navigation(item)
        ]
        if concrete_events or concrete_routes:
            required.update(
                source_id(item, "event")
                for item in concrete_events
                if source_id(item, "event")
            )
            required.update(
                source_id(item, "route")
                for item in concrete_routes
                if source_id(item, "route")
            )
            return required
        for item in features:
            if item.get("delivery_tier") != "required":
                continue
            if item.get("category") == "event":
                required.add(str(item.get("source_id")))
                continue
            if item.get("category") == "route" and route_is_navigation(item):
                required.add(str(item.get("source_id")))
        return required
    for collection, category in (("events", "event"), ("routes", "route")):
        for item in analysis.get(collection) or []:
            identifier = source_id(item, category)
            if not identifier:
                continue
            if isinstance(item, dict) and item.get("delivery_tier", "required") != "required":
                continue
            if category == "route" and isinstance(item, dict) and not route_is_navigation(item):
                continue
            required.add(identifier)
    return required


def validate_contract(contract: dict, stage: str) -> list[str]:
    failures = []
    identifier = contract.get("interaction_id") or "<missing-interaction-id>"
    prefix = f"{identifier}: "
    source_review = contract.get("source_review") or {}
    if source_review.get("status") != "reviewed":
        failures.append(prefix + "source_review.status must be reviewed")
    if not is_resolved(contract.get("interaction_id")):
        failures.append(prefix + "interaction_id missing")
    if not contract.get("source_ids"):
        failures.append(prefix + "source_ids missing")
    trigger = contract.get("source_trigger")
    if not isinstance(trigger, dict):
        failures.append(prefix + "source_trigger missing")
    else:
        for key in ("owner", "node", "event", "payload", "evidence"):
            if key not in trigger or not is_resolved(trigger.get(key)):
                failures.append(prefix + f"source_trigger.{key} unresolved")
        if not trigger.get("evidence"):
            failures.append(prefix + "source_trigger.evidence empty")
    for key in ("guards", "ordered_actions", "observable_results"):
        if key not in contract or not is_resolved(contract.get(key)):
            failures.append(prefix + f"{key} unresolved")
        elif contains_placeholder(contract.get(key)):
            failures.append(prefix + f"{key} contains placeholder content")
    if not contract.get("ordered_actions"):
        failures.append(prefix + "ordered_actions empty")
    if not contract.get("observable_results"):
        failures.append(prefix + "observable_results empty")
    if not contract.get("guards") and not contract.get("source_no_guards"):
        failures.append(prefix + "guards empty without source_no_guards=true")
    branches = contract.get("branches")
    if not isinstance(branches, dict):
        failures.append(prefix + "branches missing")
    else:
        for key in sorted(BRANCHES):
            if key not in branches or not is_resolved(branches.get(key)):
                failures.append(prefix + f"branches.{key} unresolved")
            elif contains_placeholder(branches.get(key)):
                failures.append(prefix + f"branches.{key} contains placeholder content")
        if not contract.get("branches_reviewed"):
            failures.append(prefix + "branches_reviewed must be true")
    navigation = contract.get("navigation")
    if navigation is not None:
        if not isinstance(navigation, dict):
            failures.append(prefix + "navigation must be an object or null")
        else:
            for key in sorted(NAVIGATION_FIELDS):
                if key not in navigation or not is_resolved(navigation.get(key)):
                    failures.append(prefix + f"navigation.{key} unresolved")
                elif contains_placeholder(navigation.get(key)):
                    failures.append(prefix + f"navigation.{key} contains placeholder content")
            if str(navigation.get("mode") or "").lower() == "webview":
                for key in sorted(WEBVIEW_FIELDS):
                    if key not in navigation or not is_resolved(navigation.get(key)):
                        failures.append(prefix + f"navigation.{key} unresolved for WebView")
                    elif contains_placeholder(navigation.get(key)):
                        failures.append(
                            prefix + f"navigation.{key} contains placeholder content"
                        )
    presentation = contract.get("presentation")
    if presentation is not None:
        if not isinstance(presentation, dict):
            failures.append(prefix + "presentation must be an object or null")
        else:
            for key in sorted(PRESENTATION_FIELDS):
                if key not in presentation or not is_resolved(presentation.get(key)):
                    failures.append(prefix + f"presentation.{key} unresolved")
                elif contains_placeholder(presentation.get(key)):
                    failures.append(
                        prefix + f"presentation.{key} contains placeholder content"
                    )
            if presentation.get("kind") not in {
                "anchored-popover", "action-sheet", "modal", "bottom-sheet",
            }:
                failures.append(prefix + "presentation.kind is not a supported overlay family")
    status = str(contract.get("status") or "").lower()
    if status in {"source-review-required", "pending", "draft", ""}:
        failures.append(prefix + f"status={status or 'missing'}")
    if status in {"manual", "degraded", "unsupported", "accepted-difference"} and not contract.get("disposition"):
        failures.append(prefix + f"status={status} requires disposition")

    if stage == "deliver":
        target = contract.get("target_contract")
        if not isinstance(target, dict):
            failures.append(prefix + "target_contract missing")
        else:
            for key in sorted(TARGET_FIELDS):
                if key not in target or not is_resolved(target.get(key)):
                    failures.append(prefix + f"target_contract.{key} unresolved")
            if not target.get("target_evidence"):
                failures.append(prefix + "target_contract.target_evidence empty")
        verification = contract.get("verification") or {}
        if verification.get("static") != "passed":
            failures.append(prefix + "verification.static must be passed")
        if verification.get("runtime") != "passed":
            failures.append(prefix + "verification.runtime must be passed")
        if not verification.get("cases"):
            failures.append(prefix + "verification.cases empty")
    return failures


def validate_document(analysis: dict, document: dict, stage: str) -> dict:
    contracts = document.get("interactions") or []
    failures = []
    covered = set()
    seen = set()
    for contract in contracts:
        identifier = contract.get("interaction_id")
        if identifier in seen:
            failures.append(f"duplicate interaction_id: {identifier}")
        seen.add(identifier)
        if contract.get("delivery_tier", "required") != "required":
            continue
        covered.update(str(item) for item in contract.get("source_ids") or [])
        failures.extend(validate_contract(contract, stage))

    required = required_source_ids(analysis)
    missing = sorted(required - covered)
    if missing:
        failures.append(f"required event/route source_ids without interaction contract: {', '.join(missing)}")
    if required and not contracts:
        failures.append("interaction contract list is empty")

    return {
        "stage": stage,
        "status": "passed" if not failures else "failed",
        "required_source_ids": sorted(required),
        "covered_source_ids": sorted(covered),
        "failures": failures,
    }
def validate_runtime_results(document: dict, results_document: object) -> dict:
    rows = results_document if isinstance(results_document, list) else results_document.get("results", [])
    by_id = {item.get("interaction_id"): item for item in rows}
    required = [
        item for item in document.get("interactions") or []
        if item.get("delivery_tier", "required") == "required"
    ]
    failures = []
    for contract in required:
        identifier = contract.get("interaction_id")
        result = by_id.get(identifier)
        if not result:
            failures.append(f"{identifier}: missing runtime result")
            continue
        if result.get("status") != "passed":
            failures.append(f"{identifier}: runtime status={result.get('status') or 'missing'}")
        cases = result.get("cases") or []
        if not cases:
            failures.append(f"{identifier}: runtime cases empty")
        for index, case in enumerate(cases):
            name = case.get("name") or "<unnamed>"
            if case.get("status") != "passed":
                failures.append(f"{identifier}: case[{index}] {name} not passed")
            if not case.get("evidence"):
                failures.append(f"{identifier}: case[{index}] {name} evidence missing")
    return {
        "status": "passed" if not failures else "failed",
        "contracts": len(required),
        "results": len(rows),
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft or validate interaction parity contracts.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    draft_parser = subparsers.add_parser("draft", help="Draft contracts from source-analysis.")
    draft_parser.add_argument("--source-analysis", required=True)
    draft_parser.add_argument("--output", required=True)

    validate_parser = subparsers.add_parser("validate", help="Validate map/deliver contracts.")
    validate_parser.add_argument("--source-analysis", required=True)
    validate_parser.add_argument("--contracts", required=True)
    validate_parser.add_argument("--stage", choices=("map", "deliver"), default="map")
    validate_parser.add_argument("--report")

    runtime_parser = subparsers.add_parser("runtime", help="Validate captured runtime results.")
    runtime_parser.add_argument("--contracts", required=True)
    runtime_parser.add_argument("--results", required=True)
    runtime_parser.add_argument("--output", required=True)
    args = parser.parse_args()

    if args.command == "draft":
        source_path = Path(args.source_analysis).resolve()
        document = draft_contracts(read_json(source_path), source_path)
        output_path = Path(args.output).resolve()
        write_json(output_path, document)
        print(json.dumps({"output": str(output_path), "interactions": len(document["interactions"])}, ensure_ascii=False))
        return

    if args.command == "validate":
        result = validate_document(
            read_json(Path(args.source_analysis).resolve()),
            read_json(Path(args.contracts).resolve()),
            args.stage,
        )
        if args.report:
            write_json(Path(args.report).resolve(), result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        raise SystemExit(0 if result["status"] == "passed" else 1)

    result = validate_runtime_results(
        read_json(Path(args.contracts).resolve()),
        read_json(Path(args.results).resolve()),
    )
    output_path = Path(args.output).resolve()
    write_json(output_path, result)
    print(json.dumps({**result, "output": str(output_path)}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
