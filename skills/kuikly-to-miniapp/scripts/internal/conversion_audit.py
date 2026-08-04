#!/usr/bin/env python3
"""Update a conversion report and generate its Chinese Markdown audit.

The final mapping inventory is the semantic bridge. Static target scanning adds
file evidence, but never promotes a feature to implemented merely because a
similar identifier occurs in JavaScript or JSX.
"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path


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

IMPLEMENTED_STATUSES = {
    "done",
    "implemented",
    "verified",
    "build-verified",
    "runtime-verified",
    "accepted-difference",
}

PENDING_STATUSES = {"pending", "partial", "blocked", "unresolved"}

VISUAL_CATEGORIES = {"asset", "component", "layout", "style", "ui", "visual"}
ALLOWED_MAPPING_LEVELS = {
    "direct", "reuse", "composed", "project-adapter",
    "degraded", "manual", "unsupported", "reuse-component",
    "new-component", "composed-inline", "platform-adapter",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value):
    value = str(value or "unknown")
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return value or "unknown"


def semantic_name(value):
    value = str(value or "unknown")
    value = re.sub(r"\(.*$", "", value)
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", value)
    return tokens[-1] if tokens else value


def feature_id(category, name):
    return f"{slug(category)}.{slug(semantic_name(name))}"


def evidence_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def item_name(item):
    if isinstance(item, str):
        return item
    for key in ("id", "name", "source", "source_call", "component", "reference"):
        if item.get(key):
            return str(item[key])
    return "unknown"


def item_contract(item):
    if not isinstance(item, dict):
        return {}
    ignored = {
        "id", "name", "source", "source_call", "component", "reference",
        "evidence", "source_evidence", "target_evidence", "verification",
        "status", "mapping_level", "target", "decision", "differences",
        "execution_links", "category",
    }
    if isinstance(item.get("contract"), dict):
        return item["contract"]
    return {key: value for key, value in item.items() if key not in ignored}


def iter_mapping_entries(value):
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and (item.get("source_id") or item.get("source") or item.get("category")):
                yield item
            else:
                yield from iter_mapping_entries(item)
    elif isinstance(value, dict):
        if value.get("source_id") or value.get("source") or value.get("category"):
            yield value
        else:
            for child in value.values():
                yield from iter_mapping_entries(child)


def normalize_mapping(mapping_document):
    root = mapping_document.get("mapping_inventory", mapping_document)
    entries = []
    seen = set()
    for raw in iter_mapping_entries(root):
        category = raw.get("category", "unknown")
        source = raw.get("source") or raw.get("source_id") or "unknown"
        source_id = raw.get("source_id") or feature_id(category, source)
        key = (source_id, str(raw.get("target")))
        if key in seen:
            continue
        seen.add(key)
        entries.append({
            "source_id": source_id,
            "source": source,
            "category": category,
            "mapping_level": raw.get("mapping_level", "manual"),
            "target": raw.get("target"),
            "decision": raw.get("decision", ""),
            "target_contract": raw.get("target_contract", {}),
            "status": raw.get("status", "pending"),
            "verification": raw.get("verification", []),
            "source_evidence": evidence_list(raw.get("source_evidence")),
            "target_evidence": evidence_list(raw.get("target_evidence")),
            "execution_links": raw.get("execution_links", []),
            "differences": raw.get("differences", []),
        })
    return entries


def validate_mapping_contract(entries):
    required = (
        "source_id",
        "source",
        "category",
        "mapping_level",
        "target",
        "decision",
        "status",
    )
    failures = []
    for index, item in enumerate(entries, start=1):
        missing = [key for key in required if not item.get(key) or item.get(key) == "unknown"]
        if item.get("mapping_level") not in ALLOWED_MAPPING_LEVELS:
            missing.append(
                "mapping_level(valid direct/reuse/composed/project-adapter/"
                "reuse-component/new-component/composed-inline/platform-adapter/"
                "degraded/manual/unsupported)"
            )
        if not item.get("source_evidence"):
            missing.append("source_evidence")
        if not item.get("target_evidence"):
            missing.append("target_evidence")
        if not item.get("verification"):
            missing.append("verification")
        if item.get("category") in {"param", "method", "event", "lifecycle", "request", "handle"}:
            if not isinstance(item.get("target_contract"), dict) or not item.get("target_contract"):
                missing.append("target_contract(non-empty contract required for callable/stateful capability)")
        if missing:
            failures.append({
                "index": index,
                "source_id": item.get("source_id"),
                "missing": missing,
            })
    return failures


def validate_source_analysis_quality(analysis):
    failures = []
    analysis_status = str(analysis.get("analysis_status") or "").lower()
    if analysis_status != "complete":
        failures.append(f"source analysis status is {analysis_status or 'missing'}, expected complete")
    coverage = analysis.get("source_coverage") or analysis.get("coverage") or {}
    if not isinstance(coverage, dict) or not coverage:
        failures.append("source coverage is missing")
    else:
        if coverage.get("truncated") is not False:
            failures.append("source coverage must explicitly declare truncated=false")
        if coverage.get("truncated") is True:
            failures.append("source coverage is truncated")
        for key in ("unexpanded_dependencies", "ambiguous_project_symbols", "unresolved_assets"):
            value = coverage.get(key)
            if value:
                failures.append(f"coverage.{key} is not empty")
        if coverage.get("call_site_review_status") == "required-missing":
            failures.append("component call-site review is required but missing")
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
    blocking_unresolved = [
        item for item in unresolved_values
        if not is_dispositioned_unresolved(item)
    ]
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
        failures.append(
            "source analysis has no source capability objects; mapping entries cannot substitute source facts"
        )

    identity = analysis.get("identity") or {}
    source_kind = str(analysis.get("source_kind") or analysis.get("kind") or "").lower()
    if not source_kind:
        source_kind = str(identity.get("kind") or "").lower()
    if source_kind == "component":
        # ComposeAttr fields are mutable inside Kuikly components, so the
        # analyzer stores them in state while they remain the public Attr API.
        attr_fields = [
            item for item in (analysis.get("state") or [])
            if isinstance(item, dict)
            and str(item.get("owner") or "").endswith("Attr")
        ]
        if not analysis.get("params") and not attr_fields:
            failures.append("component source analysis has no per-field params/Attr inventory")
        if not analysis.get("events"):
            failures.append("component source analysis has no event inventory")
        if not analysis.get("view_tree") and not analysis.get("visual_constraints"):
            failures.append("component source analysis has no UI tree or visual constraints")
        if (analysis.get("state") or analysis.get("events")) and not analysis.get("execution_edges"):
            failures.append("component source analysis has state/events but no execution edges")
    return failures


def is_dispositioned_unresolved(item):
    if not isinstance(item, dict):
        return False
    status = str(item.get("status") or item.get("resolution_status") or "").lower()
    mapping_level = str(item.get("mapping_level") or "").lower()
    disposition = item.get("disposition") or item.get("manual_decision") or item.get("decision")
    accepted = item.get("accepted_by") or item.get("accepted_reason")
    if status in {"manual", "manual-decision", "degraded", "unsupported", "accepted-difference", "documented-difference"}:
        return True
    if mapping_level in {"manual", "degraded", "unsupported"}:
        return True
    return bool(disposition or accepted)


def build_source_inventory(analysis, mappings, source_path):
    features = {}
    for collection, category in SOURCE_COLLECTIONS.items():
        values = analysis.get(collection, [])
        if isinstance(values, dict):
            values = list(values.values())
        for raw in values or []:
            name = item_name(raw)
            identifier = raw.get("feature_id") if isinstance(raw, dict) else None
            identifier = identifier or feature_id(category, name)
            evidence = []
            if isinstance(raw, dict):
                evidence = evidence_list(raw.get("evidence") or raw.get("source_evidence"))
            features[identifier] = {
                "id": identifier,
                "category": category,
                "name": name,
                "contract": item_contract(raw),
                "evidence": evidence,
                "status": "confirmed",
            }

    identity = analysis.get("identity", {})
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "path": str(source_path),
            "kind": analysis.get("source_kind") or analysis.get("kind"),
            "class": analysis.get("class_name") or identity.get("source_class"),
            "public_id": analysis.get("page_id") or identity.get("public_id"),
        },
        "coverage": analysis.get("source_coverage") or analysis.get("coverage", {}),
        "features": sorted(features.values(), key=lambda item: item["id"]),
        "feature_count": len(features),
    }


def scan_target_files(target_paths, miniapp_root):
    allowed = {".js", ".jsx", ".ts", ".tsx", ".scss", ".json", ".wxml", ".wxss"}
    files = []
    for target in target_paths:
        path = target if target.is_absolute() else miniapp_root / target
        if path.is_file() and path.suffix in allowed:
            candidates = [path]
        elif path.is_dir():
            candidates = [
                item for item in path.rglob("*")
                if item.is_file()
                and item.suffix in allowed
                and "conversion-audit" not in item.parts
            ]
        else:
            candidates = []
        for item in candidates:
            try:
                relative = str(item.relative_to(miniapp_root))
            except ValueError:
                relative = str(item)
            files.append({"path": relative, "size": item.stat().st_size})
    unique = {item["path"]: item for item in files}
    return [unique[key] for key in sorted(unique)]


def build_target_inventory(mappings, target_files):
    features = []
    for mapping in mappings:
        status = mapping["status"]
        implemented = bool(mapping["target"]) and status in IMPLEMENTED_STATUSES
        features.append({
            "id": mapping["source_id"],
            "category": mapping["category"],
            "name": str(mapping["target"] or mapping["source"]),
            "contract": mapping["target_contract"] if isinstance(mapping["target_contract"], dict) else {},
            "implementation_status": "implemented" if implemented else status,
            "mapping_level": mapping["mapping_level"],
            "evidence": mapping["target_evidence"],
            "verification": mapping["verification"],
        })
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "features": features,
        "feature_count": len(features),
        "scanned_files": target_files,
        "scan_note": "File scanning supplies evidence only; implementation status comes from the reviewed mapping inventory.",
    }


def verification_passed(value):
    if isinstance(value, dict):
        values = list(value.values())
    elif isinstance(value, list):
        values = value
    else:
        values = [value]
    text = " ".join(str(item).lower() for item in values)
    return any(token in text for token in ("runtime-verified", "runtime passed", "devtools passed"))


def visual_verification_passed(value):
    if isinstance(value, dict):
        values = list(value.values())
    elif isinstance(value, list):
        values = value
    else:
        values = [value]
    text = " ".join(str(item).lower() for item in values)
    return any(token in text for token in (
        "visual-verified", "visual passed", "screenshot passed",
        "screenshot-comparison passed", "视觉验证通过", "截图对比通过",
    ))


def verification_status(value):
    text = str(value or "").strip().lower()
    if any(token in text for token in ("fail", "error", "blocked", "失败", "错误", "阻断")):
        return "失败"
    if any(token in text for token in ("pass", "verified", "success", "done", "通过", "成功", "完成")):
        return "通过"
    return "待验证"


def verification_rows(mapping_document):
    verification = mapping_document.get("verification", {})
    if not isinstance(verification, dict):
        verification = {}
    groups = (
        ("最终代码语法", (("pre_delivery_syntax",),)),
        ("import/export契约", (("pre_delivery_import_export",),)),
        ("Taro组件入口", (("pre_delivery_component_entries",),)),
        ("新增路由源码与注册", (("pre_delivery_routes",),)),
        ("Taro微信小程序构建", (("build_weapp", "weapp_build"),)),
        ("编译页面JS非空", (("compiled_page_js_non_empty", "compiled_output"),)),
        ("编译页面WXML非空", (("compiled_page_wxml_non_empty", "compiled_output"),)),
        ("Taro 2 render作用域", (("taro2_render_scope",),)),
        ("WXML响应式绑定", (("compiled_wxml_bindings",),)),
        ("递归组件产物图", (("compiled_component_graph",),)),
        ("render辅助模板可达", (("render_helpers_declared_and_invoked",),)),
        ("非空数据列表", (("non_empty_fixture",),)),
        ("真实路由与非白屏", (("runtime_route_opened",), ("runtime_no_white_screen",))),
        ("运行时无未捕获异常", (("runtime_console_no_uncaught_error",),)),
        ("Loading全部分支闭环", (("loading_settles_all_branches",),)),
        ("微信开发者工具", (("wechat_devtools",),)),
        ("iOS真机", (("ios_device",),)),
        ("Android真机", (("android_device",),)),
    )
    rows = []
    for label, requirements in groups:
        values = []
        for aliases in requirements:
            values.append(next((verification[key] for key in aliases if key in verification), "pending"))
        statuses = [verification_status(value) for value in values]
        if "失败" in statuses:
            status = "失败"
        elif statuses and all(item == "通过" for item in statuses):
            status = "通过"
        else:
            status = "待验证"
        rows.append({"label": label, "status": status, "evidence": "；".join(map(str, values))})
    return rows


def average_score(values):
    return round(sum(values) / len(values), 1) if values else None


def result_score(result):
    return {
        "equivalent": 100,
        "accepted-difference": 50,
        "partial": 50,
        "contract-mismatch": 50,
        "missing": 0,
    }.get(result)


def build_accuracy_summary(source_inventory, mappings, counts, results, mapping_document):
    mapping_by_id = {item["source_id"]: item for item in mappings}
    mapped = sum(1 for item in mappings if item.get("mapping_level") in ALLOWED_MAPPING_LEVELS)
    implemented = sum(
        1 for item in mappings
        if item.get("target") and item.get("status") in IMPLEMENTED_STATUSES
    )
    verified = sum(1 for item in mappings if verification_passed(item.get("verification")))

    functional_results = [item for item in results if item["category"] not in VISUAL_CATEGORIES]
    functional_pending = [item for item in functional_results if item["result"] == "unverified"]
    functional_values = [result_score(item["result"]) for item in functional_results]
    functional_values = [value for value in functional_values if value is not None]
    provisional_functional = average_score(functional_values)
    functional_score = None if functional_pending else provisional_functional

    visual_results = [item for item in results if item["category"] in VISUAL_CATEGORIES]
    visual_values = []
    visual_pending = []
    for item in visual_results:
        mapping = mapping_by_id.get(item["id"], {})
        if item["result"] == "missing":
            visual_values.append(0)
        elif item["result"] in {"partial", "contract-mismatch", "accepted-difference"} or mapping.get("mapping_level") == "degraded":
            visual_values.append(50)
        elif visual_verification_passed(mapping.get("verification")):
            visual_values.append(100)
        else:
            visual_pending.append(item)
    provisional_visual = average_score(visual_values)
    visual_score = None if visual_pending or not visual_results else provisional_visual

    overall_score = None
    if functional_score is not None and visual_score is not None:
        overall_score = round(functional_score * 0.7 + visual_score * 0.3, 1)

    degraded = [
        item for item in mappings
        if item.get("mapping_level") == "degraded" or item.get("status") == "accepted-difference"
    ]
    manual_or_device = [
        item for item in mappings
        if item.get("mapping_level") == "manual" or not verification_passed(item.get("verification"))
    ]
    check_rows = verification_rows(mapping_document)
    failed_checks = [item for item in check_rows if item["status"] == "失败"]
    pending_checks = [item for item in check_rows if item["status"] == "待验证"]

    reasons = []
    for item in results:
        if item["result"] in {"missing", "partial", "contract-mismatch"}:
            reasons.append({
                "id": item["id"],
                "reason": {
                    "missing": "源功能没有目标实现",
                    "partial": "目标实现不完整或仍被阻塞",
                    "contract-mismatch": "源端与目标端契约不一致",
                }[item["result"]],
                "target": item.get("target"),
                "evidence": item.get("target_evidence") or item.get("source_evidence"),
            })
    for item in degraded:
        reasons.append({
            "id": item["source_id"],
            "reason": "该能力采用降级实现，无法达到源页面完全一致的功能或视觉效果",
            "target": item.get("target"),
            "evidence": item.get("target_evidence") or item.get("source_evidence"),
        })
    for item in results:
        if item["result"] == "unverified":
            reasons.append({
                "id": item["id"],
                "reason": "目标代码已声明或实现，但缺少开发者工具、自动化用例或真机运行证据",
                "target": item.get("target"),
                "evidence": item.get("target_evidence") or item.get("source_evidence"),
            })
    for item in failed_checks:
        reasons.append({"id": item["label"], "reason": "校验失败", "target": None, "evidence": [item["evidence"]]})
    for item in pending_checks:
        reasons.append({"id": item["label"], "reason": "校验尚未完成", "target": None, "evidence": [item["evidence"]]})

    visual_inventory_missing = not visual_results
    if visual_inventory_missing:
        reasons.append({
            "id": "visual.no-inventory",
            "reason": (
                "源能力清单中没有可独立评分的视觉项（visual/layout/style/asset/ui），"
                "无法计算视觉准确度；通常表示 view_tree 未抽出 ComposeView/"
                "visual_constraints，禁止把空壳页当完成交付"
            ),
            "target": None,
            "evidence": [],
        })
    elif visual_pending:
        reasons.append({
            "id": "visual.pending-evidence",
            "reason": "缺少同账号、同数据、同视口的源端与小程序截图对比，视觉准确度保持待验证",
            "target": None,
            "evidence": [],
        })

    # Empty visual inventory is a hard delivery blocker for page conversions —
    # previously it only nulled visual_score and still allowed "almost done" reports.
    blockers = bool(
        counts["missing"]
        or counts["partial"]
        or counts["contract-mismatch"]
        or failed_checks
        or visual_inventory_missing
    )
    evidence_pending = bool(counts["unverified"] or pending_checks or visual_pending)
    score_below_gate = any(
        score is not None and score < 80
        for score in (functional_score, visual_score, overall_score)
    )
    delivery_passed = not blockers and not evidence_pending and not score_below_gate and overall_score is not None

    low_score_reasons = []
    if functional_score is not None and functional_score < 80:
        low_score_reasons.append(f"功能准确度为 {functional_score}，低于 80 分")
    if visual_score is not None and visual_score < 80:
        low_score_reasons.append(f"视觉准确度为 {visual_score}，低于 80 分")
    if overall_score is not None and overall_score < 80:
        low_score_reasons.append(f"综合准确度为 {overall_score}，低于 80 分")
    if functional_score is None:
        low_score_reasons.append("功能准确度缺少完整运行证据，当前只能提供静态或部分验证结果")
    if visual_score is None:
        low_score_reasons.append("视觉准确度缺少有效截图对比证据")

    return {
        "discovered": source_inventory["feature_count"],
        "mapped": mapped,
        "implemented": implemented,
        "verified": verified,
        "counts": counts,
        "functional_score": functional_score,
        "provisional_functional_score": provisional_functional,
        "visual_score": visual_score,
        "provisional_visual_score": provisional_visual,
        "overall_score": overall_score,
        "functional_pending_count": len(functional_pending),
        "visual_pending_count": len(visual_pending),
        "degraded": degraded,
        "manual_or_device": manual_or_device,
        "verification_rows": check_rows,
        "low_score_reasons": reasons,
        "score_gate_reasons": low_score_reasons,
        "delivery_passed": delivery_passed,
        "delivery_verdict": "满足交付门禁" if delivery_passed else "不满足交付门禁",
    }


def compare(source_inventory, target_inventory, mappings):
    targets = {item["id"]: item for item in target_inventory["features"]}
    mapping_by_id = {item["source_id"]: item for item in mappings}
    results = []
    counts = {key: 0 for key in ("equivalent", "missing", "partial", "contract-mismatch", "unverified", "accepted-difference")}

    for source in source_inventory["features"]:
        identifier = source["id"]
        target = targets.get(identifier)
        mapping = mapping_by_id.get(identifier)
        if not target or not mapping or not mapping.get("target"):
            result = "missing"
            differences = []
        elif mapping["status"] in PENDING_STATUSES:
            result = "partial"
            differences = mapping["differences"]
        elif mapping["differences"] and mapping["status"] != "accepted-difference":
            result = "contract-mismatch"
            differences = mapping["differences"]
        elif mapping["status"] == "accepted-difference":
            result = "accepted-difference"
            differences = mapping["differences"]
        elif not verification_passed(mapping["verification"]):
            result = "unverified"
            differences = []
        else:
            result = "equivalent"
            differences = []
        counts[result] += 1
        results.append({
            "id": identifier,
            "category": source["category"],
            "name": source["name"],
            "result": result,
            "target": mapping.get("target") if mapping else None,
            "differences": differences,
            "source_evidence": source["evidence"],
            "target_evidence": target.get("evidence", []) if target else [],
            "verification": target.get("verification", []) if target else [],
        })
    return counts, results


def display_score(value, provisional):
    if value is not None:
        return f"{value} 分"
    if provisional is not None:
        return f"待验证（当前暂定 {provisional} 分，不作为交付分数）"
    return "待验证（证据不足，无法评分）"


def markdown_table_for_mappings(items, empty_text="无。"):
    if not items:
        return [empty_text, ""]
    lines = [
        "| 功能编号 | 源能力 | 映射类型 | 目标实现 | 说明 |",
        "|---|---|---|---|---|",
    ]
    for item in items:
        decision = str(item.get("decision") or "—").replace("|", "\\|")
        target = str(item.get("target") or "—").replace("|", "\\|")
        lines.append(
            f"| `{item.get('source_id', 'unknown')}` | {item.get('source', '—')} | "
            f"{item.get('mapping_level', '—')} | {target} | {decision} |"
        )
    lines.append("")
    return lines


def markdown_report(source_inventory, counts, results, summary):
    category_labels = {
        "asset": "资源",
        "cleanup": "清理",
        "component": "组件",
        "event": "事件",
        "integration": "集成",
        "lifecycle": "生命周期",
        "method": "方法",
        "param": "参数",
        "platform": "平台",
        "state": "状态",
        "style": "样式",
        "unknown": "未分类",
    }
    lines = [
        "# Kuikly → Taro 转换验收报告",
        "",
        f"源对象：`{source_inventory['source'].get('public_id') or source_inventory['source'].get('class') or 'unknown'}`",
        "",
        "## 一、能力覆盖汇总",
        "",
        f"- 原页面共发现能力：**{summary['discovered']} 项**",
        f"- 已映射：**{summary['mapped']} 项**",
        f"- 已实现：**{summary['implemented']} 项**",
        f"- 已验证：**{summary['verified']} 项**",
        f"- 缺失：**{counts['missing']} 项**",
        f"- 部分实现：**{counts['partial']} 项**",
        f"- 契约不一致：**{counts['contract-mismatch']} 项**",
        f"- 降级或已接受差异：**{len(summary['degraded'])} 项**",
        f"- 已实现但待运行验证：**{counts['unverified']} 项**",
        "",
    ]
    groups = (
        ("missing", "未实现"),
        ("partial", "部分实现"),
        ("contract-mismatch", "契约差异"),
        ("accepted-difference", "已接受差异"),
        ("unverified", "待运行验证"),
        ("equivalent", "已验证等价"),
    )
    for key, title in groups:
        items = [item for item in results if item["result"] == key]
        lines.extend([f"## 二.{groups.index((key, title)) + 1} {title}", ""])
        if not items:
            lines.extend(["无。", ""])
            continue
        lines.extend(["| 功能编号 | 类别 | 源功能 | 目标实现 | 说明 |", "|---|---|---|---|---|"])
        for item in items:
            differences = item["differences"]
            if differences:
                note = "；".join(map(str, differences))
            elif key == "unverified":
                note = "源码审查和微信小程序构建已通过，尚未完成开发者工具或真机运行验证。"
            elif key == "equivalent":
                note = "运行验证已通过。"
            else:
                note = "请根据映射清单处理。"
            note = note.replace("|", "\\|") or "—"
            category = category_labels.get(item["category"], item["category"])
            lines.append(f"| `{item['id']}` | {category} | {item['name']} | {item['target'] or '—'} | {note} |")
        lines.append("")

    lines.extend(["## 三、降级能力", ""])
    lines.extend(markdown_table_for_mappings(summary["degraded"]))

    lines.extend(["## 四、需人工或真机验证", ""])
    lines.extend(markdown_table_for_mappings(summary["manual_or_device"]))

    lines.extend([
        "## 五、构建和WXML检查",
        "",
        "| 检查项 | 结果 | 证据 |",
        "|---|---|---|",
    ])
    for row in summary["verification_rows"]:
        evidence = str(row["evidence"]).replace("|", "\\|")
        lines.append(f"| {row['label']} | {row['status']} | {evidence} |")
    lines.append("")

    lines.extend([
        "## 六、准确度",
        "",
        f"- 功能准确度：**{display_score(summary['functional_score'], summary['provisional_functional_score'])}**",
        f"- 视觉准确度：**{display_score(summary['visual_score'], summary['provisional_visual_score'])}**",
        f"- 综合准确度：**{summary['overall_score'] if summary['overall_score'] is not None else '待验证'}**",
        "",
        "说明：功能准确度必须基于运行或确定性测试证据；视觉准确度必须基于同账号、同数据、同视口的截图对比。缺少证据时保持待验证，不根据代码相似度猜分。",
        "",
        "### 低于80分或无法评分的原因",
        "",
    ])
    if summary["score_gate_reasons"]:
        lines.extend([f"- {item}" for item in summary["score_gate_reasons"]])
    else:
        lines.append("- 无。")
    if summary["low_score_reasons"]:
        lines.extend([f"- `{item['id']}`：{item['reason']}" for item in summary["low_score_reasons"]])
    lines.append("")

    lines.extend([
        "## 七、交付门禁",
        "",
        f"- 结论：**{summary['delivery_verdict']}**",
        "- 最低分数门槛：功能、视觉和综合准确度均不得低于80分。",
        "- 强制门禁：不能存在缺失、部分实现、未接受契约差异、失败检查或关键待验证项。",
        "",
    ])
    lines.extend([
        "## 八、判定规则",
        "",
        "“未实现”表示没有目标映射；“部分实现”表示映射尚未完成或被阻塞；“契约差异”表示存在尚未接受的行为差异；“待运行验证”表示静态实现已完成，但缺少开发者工具或真机运行证据。",
        "",
    ])
    return "\n".join(lines)


def markdown_blocked_report(source_value, failures):
    lines = [
        "# Kuikly → Taro 转换验收报告",
        "",
        f"源对象：`{source_value}`",
        "",
        "## 结论",
        "",
        "**不满足交付门禁**。本次未进入 Kuikly 与小程序语义等价评分，因为源端语义分析尚未达到审计要求。",
        "",
        "## 阻塞原因",
        "",
    ]
    lines.extend(f"- {item}" for item in failures)
    lines.extend([
        "",
        "## 需要先修复的层",
        "",
        "1. 回到 Source Collector，补齐依赖图、调用点审阅、未展开依赖和资源解析。",
        "2. 回到 Analyzer，重新生成或人工修订最终 `source-analysis.json`，确保未知语义进入 `analysis_blockers` 并被解决；`unresolved` 只保留已确认的 Taro 差异/人工决策项，且必须有 disposition。",
        "3. 补全工作区 `mapping-inventory.resolved.json`，逐项覆盖 Kuikly 源能力；无法等价实现的能力使用 `manual`、`degraded`、`unsupported` 或 `accepted-difference` 记录差异和人工决策，再重新执行 `finalize_conversion_report.py --strict`。",
        "",
        "说明：工程构建或 WXML 校验通过，只能证明小程序代码形态正确；源分析不干净时，不能判断小程序是否完整实现 Kuikly 已有能力。",
        "",
    ])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Audit work-directory mapping evidence and generate Chinese conversion-report.md.")
    parser.add_argument("--source-analysis", required=True, help="Final source analysis or final IR JSON")
    parser.add_argument("--mapping", required=True, help="Final mapping inventory or conversion-report JSON")
    parser.add_argument("--source", help="Kuikly source path; defaults to the analysis identity")
    parser.add_argument("--miniapp-root", required=True, help="Miniapp project root")
    parser.add_argument("--target", action="append", default=[], help="Target file/directory, repeatable")
    parser.add_argument("--compiled-target", action="append", default=[], help="Compiled target file/directory, repeatable")
    parser.add_argument("--output-md", help="Markdown output; defaults next to --mapping as conversion-report.md")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero unless the full delivery gate passes")
    args = parser.parse_args()

    analysis_path = Path(args.source_analysis).expanduser().resolve()
    mapping_path = Path(args.mapping).expanduser().resolve()
    miniapp_root = Path(args.miniapp_root).expanduser().resolve()
    output_md = (
        Path(args.output_md).expanduser().resolve()
        if args.output_md
        else mapping_path.with_name("conversion-report.md")
    )
    output_md.parent.mkdir(parents=True, exist_ok=True)

    mapping_document = read_json(mapping_path)
    analysis = read_json(analysis_path)
    identity = analysis.get("identity", {})
    source_value = args.source or analysis.get("source_path") or identity.get("source_path") or "unknown"
    source_quality_failures = validate_source_analysis_quality(analysis)
    if source_quality_failures:
        generated_at = datetime.now(timezone.utc).isoformat()
        mapping_document["audit"] = {
            "schema_version": "2.0",
            "generated_at": generated_at,
            "delivery_passed": False,
            "delivery_verdict": "不满足交付门禁",
            "blocked_stage": "source-analysis",
            "blockers": source_quality_failures,
            "summary": {
                "discovered": None,
                "mapped": None,
                "implemented": None,
                "verified": None,
                "functional_score": None,
                "visual_score": None,
                "overall_score": None,
                "delivery_passed": False,
                "delivery_verdict": "不满足交付门禁",
            },
        }
        write_json(mapping_path, mapping_document)
        output_md.write_text(markdown_blocked_report(source_value, source_quality_failures), encoding="utf-8")
        print(json.dumps({
            "json_report": str(mapping_path),
            "markdown_report": str(output_md),
            "blocked_stage": "source-analysis",
            "blockers": source_quality_failures,
            "delivery_passed": False,
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)
    mappings = normalize_mapping(mapping_document)
    if not mappings:
        raise SystemExit("No mapping entries found. Complete mapping_inventory before generating an audit.")
    contract_failures = validate_mapping_contract(mappings)
    if contract_failures:
        preview = "\n".join(
            f"- entry #{item['index']} ({item['source_id']}): missing {', '.join(item['missing'])}"
            for item in contract_failures[:20]
        )
        extra = "" if len(contract_failures) <= 20 else f"\n... and {len(contract_failures) - 20} more"
        raise SystemExit(
            "Invalid mapping_inventory. Every Kuikly source capability must have a complete "
            "semantic mapping entry before audit:\n" + preview + extra
        )

    source_inventory = build_source_inventory(analysis, mappings, Path(source_value))
    target_paths = [Path(item).expanduser() for item in args.target + args.compiled_target]
    target_files = scan_target_files(target_paths, miniapp_root)
    target_inventory = build_target_inventory(mappings, target_files)
    counts, results = compare(source_inventory, target_inventory, mappings)
    accuracy = build_accuracy_summary(source_inventory, mappings, counts, results, mapping_document)
    generated_at = datetime.now(timezone.utc).isoformat()
    mapping_document["audit"] = {
        "schema_version": "2.0",
        "generated_at": generated_at,
        "score_threshold": 80,
        "source_inventory": source_inventory,
        "target_inventory": target_inventory,
        "comparison": {"counts": counts, "items": results},
        "summary": accuracy,
    }
    write_json(mapping_path, mapping_document)
    output_md.write_text(markdown_report(source_inventory, counts, results, accuracy), encoding="utf-8")

    result = {
        "mapping_evidence": str(mapping_path),
        "markdown_report": str(output_md),
        "counts": counts,
        "summary": {
            "discovered": accuracy["discovered"],
            "mapped": accuracy["mapped"],
            "implemented": accuracy["implemented"],
            "verified": accuracy["verified"],
            "functional_score": accuracy["functional_score"],
            "visual_score": accuracy["visual_score"],
            "overall_score": accuracy["overall_score"],
            "delivery_passed": accuracy["delivery_passed"],
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.strict and not accuracy["delivery_passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
