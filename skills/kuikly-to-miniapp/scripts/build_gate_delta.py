#!/usr/bin/env python3
"""Build a compact Gate B unresolved-decision delta for scoped Codex repair."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(path: Path | None) -> dict:
    if not path or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def source_id_from_reason(reason: object) -> str | None:
    text = str(reason or "")
    prefix = text.split(":", 1)[0].strip()
    return prefix if "." in prefix or prefix.startswith(("ui-", "interaction")) else None


def build_delta(
    plan: dict, mapping: dict, interactions: dict, gate: dict, task_graph=None
) -> dict:
    items = []
    seen = set()

    def add(kind: str, reason: object, source_id: str | None = None) -> None:
        record = {
            "kind": kind,
            "source_id": source_id or source_id_from_reason(reason),
            "reason": str(reason),
        }
        key = (record["kind"], record["source_id"], record["reason"])
        if key not in seen:
            seen.add(key)
            items.append(record)

    for reason in plan.get("blockers") or []:
        add("planning", reason)
    for entry in mapping.get("mapping_inventory") or []:
        if not isinstance(entry, dict):
            continue
        source_id = str(entry.get("source_id") or "") or None
        status = str(entry.get("status") or "")
        target = entry.get("target")
        contract = entry.get("target_contract")
        if status in {"pending", "blocked", "unresolved", "pending-classification"}:
            add("mapping", f"mapping status={status}", source_id)
        if not target and str(entry.get("mapping_level") or "") not in {
            "unsupported", "manual", "degraded",
        }:
            add("mapping", "target is unresolved", source_id)
        if contract is None or contract == "" or contract == "unresolved":
            add("mapping", "target_contract is unresolved", source_id)
    for contract in interactions.get("interactions") or []:
        if not isinstance(contract, dict):
            continue
        status = str(contract.get("status") or "")
        if status not in {"planned", "pass", "verified"}:
            source_ids = contract.get("source_ids") or [None]
            for source_id in source_ids:
                add(
                    "interaction",
                    f"interaction {contract.get('interaction_id') or '<unknown>'} status={status or 'missing'}",
                    str(source_id) if source_id else None,
                )
    for reason in gate.get("hard_failures") or []:
        add("gate-b", reason)
    for task in (task_graph or {}).get("tasks") or []:
        if isinstance(task, dict) and task.get("status") != "merged":
            add("planning-task", f"task {task.get('id')} status={task.get('status', 'pending')}")

    counts = {}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return {
        "schema_version": 1,
        "status": "ready" if not items else "waiting-codex",
        "policy": "repair only listed unresolved decisions; do not reload canonical JSON wholesale",
        "counts": counts,
        "unresolved_count": len(items),
        "items": items,
        "source_ids": sorted({item["source_id"] for item in items if item.get("source_id")}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--interactions", type=Path)
    parser.add_argument("--gate-report", type=Path)
    parser.add_argument("--task-graph", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    document = build_delta(
        load(args.plan), load(args.mapping), load(args.interactions), load(args.gate_report),
        load(args.task_graph),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "output": str(args.output.resolve()),
        "status": document["status"],
        "unresolved_count": document["unresolved_count"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
