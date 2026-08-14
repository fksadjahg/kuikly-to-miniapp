#!/usr/bin/env python3
"""Require every Codex implementation-queue item to have fresh target evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def queue_source_ids(plan: dict) -> list[str]:
    source_ids = []
    for item in plan.get("implementation_queue") or []:
        values = item.get("source_ids") or [item.get("source_id")]
        for value in values:
            text = str(value or "").strip()
            if text and text not in source_ids:
                source_ids.append(text)
    return source_ids


def queue_hash(plan: dict) -> str:
    payload = json.dumps(
        plan.get("implementation_queue") or [],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def draft_document(plan: dict, matrix: dict | None = None) -> dict:
    source_ids = queue_source_ids(plan)
    matrix_rows = {}
    for row in (matrix or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        source_id = str(row.get("source_id") or "").strip()
        if source_id and source_id not in matrix_rows:
            matrix_rows[source_id] = row
    items = []
    for source_id in source_ids:
        matrix_row = matrix_rows.get(source_id) or {}
        target_file = str(matrix_row.get("target_file") or "").strip()
        locator = str(matrix_row.get("target_locator") or "").strip()
        evidence = (
            [{"target_file": target_file, "locator": locator}]
            if target_file and locator else []
        )
        items.append({
            "source_id": source_id,
            "status": "implemented" if evidence else "pending",
            "evidence": evidence,
        })
    return {
        "schema_version": 1,
        "queue_hash": queue_hash(plan),
        "status": "complete" if all(item["status"] == "implemented" for item in items) else "pending",
        "items": items,
    }


def resolve_evidence_file(target: Path, value: object) -> Path | None:
    text = str(value or "").strip()
    if not text:
        return None
    path = Path(text)
    path = path.resolve() if path.is_absolute() else (target / path).resolve()
    try:
        path.relative_to(target)
    except ValueError:
        return None
    return path


def validate(plan: dict, receipt: dict, target: Path) -> list[str]:
    failures = []
    expected_ids = queue_source_ids(plan)
    expected_hash = queue_hash(plan)
    if receipt.get("queue_hash") != expected_hash:
        failures.append("implementation receipt queue_hash is stale or missing")
    rows = {
        str(item.get("source_id")): item
        for item in receipt.get("items") or []
        if isinstance(item, dict) and item.get("source_id")
    }
    missing = [source_id for source_id in expected_ids if source_id not in rows]
    if missing:
        failures.append("implementation receipt is missing source_id(s): " + ", ".join(missing))
    extras = sorted(set(rows) - set(expected_ids))
    if extras:
        failures.append("implementation receipt contains stale source_id(s): " + ", ".join(extras))

    for source_id in expected_ids:
        row = rows.get(source_id)
        if not row:
            continue
        if row.get("status") != "implemented":
            failures.append(f"{source_id}: implementation status must be implemented")
            continue
        evidence = row.get("evidence") or []
        if not isinstance(evidence, list) or not evidence:
            failures.append(f"{source_id}: implementation evidence must be non-empty")
            continue
        row_valid = False
        for item in evidence:
            if not isinstance(item, dict):
                continue
            path = resolve_evidence_file(target, item.get("target_file"))
            locator = str(item.get("locator") or "")
            if not path or not path.is_file() or not locator:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if locator in text:
                row_valid = True
                break
        if not row_valid:
            failures.append(
                f"{source_id}: no evidence locator resolves inside a UTF-8 target source file"
            )
    if receipt.get("status") != "complete":
        failures.append("implementation receipt status must be complete")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--draft", action="store_true")
    parser.add_argument(
        "--ui-matrix",
        help="Populate a fresh draft from deterministic generator source-target rows",
    )
    args = parser.parse_args()

    plan_path = Path(args.plan).resolve()
    target = Path(args.target).resolve()
    receipt_path = Path(args.receipt).resolve()
    plan = read_json(plan_path)
    if args.draft:
        matrix = read_json(Path(args.ui_matrix).resolve()) if args.ui_matrix else None
        if matrix is not None or not receipt_path.exists():
            write_json(receipt_path, draft_document(plan, matrix))
        print(json.dumps({
            "receipt": str(receipt_path),
            "queue_items": len(queue_source_ids(plan)),
            "status": read_json(receipt_path).get("status"),
        }, ensure_ascii=False))
        return
    if not receipt_path.is_file():
        raise SystemExit(f"implementation receipt is missing: {receipt_path}")
    receipt = read_json(receipt_path)
    failures = validate(plan, receipt, target)
    result = {
        "receipt": str(receipt_path),
        "queue_items": len(queue_source_ids(plan)),
        "passed": not failures,
        "failures": failures,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
