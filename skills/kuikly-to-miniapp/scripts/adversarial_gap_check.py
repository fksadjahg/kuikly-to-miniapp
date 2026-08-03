#!/usr/bin/env python3
"""Adversarial gap check: required source_ids − implemented mapping entries.

Optimization #7: second-pass agent/script that only asks “what is still missing?”
before Gate C. Exit 2 when required gaps remain.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Set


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

IMPLEMENTED = {
    "done",
    "implemented",
    "verified",
    "build-verified",
    "runtime-verified",
    "accepted-difference",
}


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


def item_name(item) -> str:
    if isinstance(item, str):
        return item
    for key in ("id", "name", "source", "source_call", "component", "reference", "feature_id"):
        if isinstance(item, dict) and item.get(key):
            return str(item[key])
    return "unknown"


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
        if value.get("source_id") or (
            value.get("category") and value.get("target") is not None
        ):
            yield value
        else:
            for child in value.values():
                yield from iter_mapping_entries(child)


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
            identifier = raw.get("feature_id") if isinstance(raw, dict) else None
            identifier = identifier or feature_id(category, name)
            tier = raw.get("delivery_tier") if isinstance(raw, dict) else "required"
            tier = tier or "required"
            if tier not in tiers:
                continue
            out[identifier] = {
                "source_id": identifier,
                "category": category,
                "name": name,
                "delivery_tier": tier,
            }
    return sorted(out.values(), key=lambda item: item["source_id"])


def is_implemented(entry: dict) -> bool:
    status = str(entry.get("status") or "").lower()
    if status in IMPLEMENTED:
        return True
    if entry.get("mapping_level") in {"unsupported", "manual", "degraded"} and (
        entry.get("disposition") or entry.get("decision") or status == "accepted-difference"
    ):
        # dispositioned non-implementation still closes the adversarial gap for that source_id
        if status in {"accepted-difference", "manual", "degraded", "unsupported"} or entry.get(
            "disposition"
        ):
            return True
    evidence = entry.get("target_evidence") or []
    if evidence and status in {"pending", "mapped", "in-progress", "implemented"}:
        # evidence present but status lagging: treat as weak-implemented for gap list soft mode
        return status == "implemented"
    return False


def main():
    parser = argparse.ArgumentParser(description="Adversarial source − implemented gap check.")
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument(
        "--tiers",
        default="required,supporting",
        help="Comma list of delivery tiers to enforce (default: required,supporting)",
    )
    parser.add_argument("--report-out", help="Write gap report JSON")
    parser.add_argument(
        "--markdown-out",
        help="Optional Chinese markdown missing list for second-agent handoff",
    )
    parser.add_argument(
        "--require-evidence",
        action="store_true",
        help="Also fail when mapped/implemented rows lack target_evidence",
    )
    args = parser.parse_args()

    analysis = read_json(Path(args.source_analysis).expanduser().resolve())
    mapping = read_json(Path(args.mapping).expanduser().resolve())
    tiers = {item.strip() for item in args.tiers.split(",") if item.strip()}
    features = discover_features(analysis, tiers)
    entries = list(iter_mapping_entries(mapping.get("mapping_inventory", mapping)))
    by_id = {}
    for entry in entries:
        source_id = entry.get("source_id") or feature_id(
            entry.get("category", "unknown"), entry.get("source") or "unknown"
        )
        by_id[source_id] = entry

    missing = []
    weak = []
    implemented = []
    for feature in features:
        source_id = feature["source_id"]
        entry = by_id.get(source_id)
        if entry is None:
            missing.append(
                {
                    "source_id": source_id,
                    "category": feature.get("category"),
                    "name": feature.get("name"),
                    "reason": "no mapping entry",
                }
            )
            continue
        if not is_implemented(entry):
            missing.append(
                {
                    "source_id": source_id,
                    "category": feature.get("category"),
                    "name": feature.get("name"),
                    "reason": f"status={entry.get('status') or 'missing'}; not implemented",
                    "mapping_level": entry.get("mapping_level"),
                    "target": entry.get("target"),
                }
            )
            continue
        if args.require_evidence and not entry.get("target_evidence") and entry.get(
            "mapping_level"
        ) not in {"unsupported", "manual", "degraded"}:
            weak.append(
                {
                    "source_id": source_id,
                    "reason": "implemented/mapped without target_evidence",
                    "target": entry.get("target"),
                }
            )
            continue
        implemented.append(source_id)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tiers": sorted(tiers),
        "counts": {
            "source_features": len(features),
            "implemented": len(implemented),
            "missing": len(missing),
            "weak_evidence": len(weak),
        },
        "missing": missing,
        "weak_evidence": weak,
        "passed": not missing and not weak,
    }

    report_out = (
        Path(args.report_out).expanduser().resolve()
        if args.report_out
        else Path(args.source_analysis).expanduser().resolve().with_name("adversarial-gap.json")
    )
    write_json(report_out, report)

    if args.markdown_out:
        lines = [
            "# 对抗审缺口清单",
            "",
            f"- 检查档位: `{', '.join(sorted(tiers))}`",
            f"- 源能力: {report['counts']['source_features']}",
            f"- 已实现: {report['counts']['implemented']}",
            f"- 缺失: {report['counts']['missing']}",
            f"- 弱证据: {report['counts']['weak_evidence']}",
            "",
            "## 缺失项",
            "",
        ]
        if not missing:
            lines.append("无。")
        else:
            lines.append("| source_id | category | reason |")
            lines.append("|---|---|---|")
            for item in missing:
                lines.append(
                    f"| `{item['source_id']}` | {item.get('category') or '—'} | {item.get('reason')} |"
                )
        if weak:
            lines.extend(["", "## 弱证据", ""])
            for item in weak:
                lines.append(f"- `{item['source_id']}`: {item['reason']}")
        Path(args.markdown_out).expanduser().resolve().write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
