#!/usr/bin/env python3
"""Sync mapping target_evidence from implemented Taro files.

Optimization #4: after writing Store/JSX, backfill mapping evidence so Gate C /
adversarial checks see implemented items instead of stale pending rows.

Hardening (workbench empty-shell regression):
- Do not treat directory paths as evidence targets.
- Prefer identifier / word-boundary hits over short substring false positives
  (e.g. needle ``business`` matching cache key ``workbench_business_data``).
- Never mark ``implemented`` from generic 3–5 letter tokens alone.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple


GENERIC_NEEDLES = {
    "business",
    "config",
    "module",
    "modules",
    "data",
    "list",
    "item",
    "items",
    "view",
    "page",
    "store",
    "index",
    "loading",
    "error",
    "title",
    "name",
    "value",
    "type",
    "code",
    "link",
    "url",
    "icon",
    "text",
    "card",
    "order",
    "apps",
    "todo",
    "state",
    "props",
    "result",
    "cache",
    "request",
    "response",
    "unknown",
    "pending",
    "mapped",
    "status",
    "target",
    "source",
    "handle",
    "render",
    "style",
    "class",
    "workbench",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def load_target_files(target_dir: Path) -> Dict[str, str]:
    files = {}
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix not in {".js", ".jsx", ".ts", ".tsx", ".scss", ".css", ".json"}:
            continue
        if path.name in {
            "conversion-report.md",
            "interaction-contracts.json",
            "adversarial-gap.json",
            "adversarial-gap.md",
        }:
            continue
        try:
            files[str(path.relative_to(target_dir))] = path.read_text(
                encoding="utf-8", errors="ignore"
            )
        except OSError:
            continue
    return files


def symbol_tokens(value: str) -> List[str]:
    text = str(value or "")
    parts = []
    parts.append(text)
    parts.append(text.split("/")[-1])
    parts.append(text.split(".")[-1])
    # source_id like visual.workbench_main_view.kingkong_view
    if "." in text:
        parts.extend(text.split("."))
    if "_" in text:
        camel = "".join(
            part.capitalize() if i else part for i, part in enumerate(text.split("_"))
        )
        parts.append(camel)
        parts.append("".join(p.capitalize() for p in text.split("_")))
    # CamelCase → keep original
    for part in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", text):
        parts.append(part)
    return parts


def candidate_needles(entry: dict) -> List[str]:
    needles = []
    for key in ("target", "source", "source_id", "name"):
        value = entry.get(key)
        if not value or value in {"n/a-framework-noise", "unknown"}:
            continue
        needles.extend(symbol_tokens(str(value)))
    cleaned = []
    seen = set()
    for item in needles:
        item = item.strip()
        if len(item) < 4:
            continue
        lower = item.lower()
        # Directory-only / package path fragments are not symbol evidence.
        if "/" in item and not re.search(r"\.(js|jsx|ts|tsx|scss|css)$", item):
            continue
        if lower in GENERIC_NEEDLES and len(item) < 12:
            continue
        if item in seen:
            continue
        seen.add(item)
        cleaned.append(item)
    # Prefer longer, more specific needles first.
    cleaned.sort(key=lambda value: (-len(value), value.lower()))
    return cleaned


def line_has_symbol(line: str, needle: str) -> bool:
    """Require identifier-ish match; reject pure substring inside longer tokens."""
    if len(needle) >= 16 and needle in line:
        return True
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(needle)}(?![A-Za-z0-9_])"
    )
    return bool(pattern.search(line))


def find_evidence(files: Dict[str, str], needles: List[str], limit: int = 5) -> List[str]:
    hits = []
    for rel, text in files.items():
        lines = text.splitlines()
        for idx, line in enumerate(lines, start=1):
            for needle in needles:
                if line_has_symbol(line, needle):
                    snippet = line.strip()
                    if len(snippet) > 160:
                        snippet = snippet[:157] + "..."
                    hits.append(f"{rel}:{idx}: {snippet}")
                    break
            if len(hits) >= limit:
                return hits
    return hits


def is_file_target(target) -> bool:
    if not target or not isinstance(target, str):
        return False
    text = target.strip()
    if text in {"unknown", "n/a-framework-noise"}:
        return False
    # Directory-only targets (no file suffix) are insufficient evidence anchors.
    if text.endswith("/") or ("/" in text and not re.search(r"\.[A-Za-z0-9]+$", text.split(":")[0])):
        # allow `index.jsx` style; reject bare `pages/workbench`
        leaf = text.rstrip("/").split("/")[-1]
        if "." not in leaf:
            return False
    return True


def maybe_mark_implemented(entry: dict, evidence: List[str]) -> None:
    if not evidence:
        return
    existing = entry.get("target_evidence") or []
    if not isinstance(existing, list):
        existing = [existing]
    merged = list(existing)
    for item in evidence:
        if item not in merged:
            merged.append(item)
    entry["target_evidence"] = merged

    verification = entry.get("verification") or []
    if not isinstance(verification, list):
        verification = [verification]
    if "static-source-evidence" not in verification:
        verification.append("static-source-evidence")
    entry["verification"] = verification

    status = str(entry.get("status") or "").lower()
    if status in {"", "pending", "mapped", "in-progress", "planned", "inherited"}:
        entry["status"] = "implemented"
    target = entry.get("target")
    if (target in (None, "", "unknown") or not is_file_target(target)) and evidence:
        first = evidence[0].split(":", 1)[0]
        entry["target"] = first


def main():
    parser = argparse.ArgumentParser(description="Backfill mapping target_evidence from target dir.")
    parser.add_argument("--mapping", required=True, help="Work-directory mapping inventory JSON")
    parser.add_argument("--target", required=True, help="Implemented page/component directory")
    parser.add_argument("--output", help="Default: overwrite --mapping")
    parser.add_argument(
        "--only-pending",
        action="store_true",
        help="Only touch entries with empty target_evidence or pending status",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print summary without writing",
    )
    args = parser.parse_args()

    mapping_path = Path(args.mapping).expanduser().resolve()
    target_dir = Path(args.target).expanduser().resolve()
    document = read_json(mapping_path)
    files = load_target_files(target_dir)
    if not files:
        raise SystemExit(f"no target source files under {target_dir}")

    updated = 0
    scanned = 0
    skipped_generic = 0
    for entry in iter_mapping_entries(document.get("mapping_inventory", document)):
        if not isinstance(entry, dict):
            continue
        scanned += 1
        if args.only_pending:
            evidence_empty = not entry.get("target_evidence")
            status = str(entry.get("status") or "").lower()
            if not evidence_empty and status not in {"", "pending", "mapped", "in-progress"}:
                continue
        if entry.get("delivery_tier") == "noise" and entry.get("mapping_level") == "unsupported":
            continue
        needles = candidate_needles(entry)
        if not needles:
            skipped_generic += 1
            continue
        evidence = find_evidence(files, needles)
        before = list(entry.get("target_evidence") or [])
        maybe_mark_implemented(entry, evidence)
        after = list(entry.get("target_evidence") or [])
        if after != before:
            updated += 1

    document.setdefault("evidence_sync", {})
    document["evidence_sync"] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target": str(target_dir),
        "files_scanned": len(files),
        "entries_scanned": scanned,
        "entries_updated": updated,
        "entries_skipped_no_symbol_needle": skipped_generic,
        "policy": "symbol-boundary-v2",
    }

    result = {
        "mapping": str(mapping_path),
        "target": str(target_dir),
        "files_scanned": len(files),
        "entries_scanned": scanned,
        "entries_updated": updated,
        "entries_skipped_no_symbol_needle": skipped_generic,
        "dry_run": bool(args.dry_run),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.dry_run:
        return
    output = Path(args.output).expanduser().resolve() if args.output else mapping_path
    write_json(output, document)


if __name__ == "__main__":
    main()
