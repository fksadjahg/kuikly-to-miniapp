#!/usr/bin/env python3
"""Validate high-signal source↔target contracts without another build/runtime pass.

The checker stays risk-adaptive: simple pages retain the legacy swipe/DTO checks;
collection witnesses and byte-level local-asset checks activate only when the source
analysis contains those contracts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


SWIPE_SOURCE_RE = re.compile(r"\b(PageList|SliderPage)\b")
SWIPE_TARGET_RE = re.compile(r"\b(Swiper|SwiperItem)\b")
FIELD_HINTS = (
    "vos", "currentPeriod", "previousPeriod", "cardList", "iconPath",
    "routePath", "merchantNoticeMsg", "merchantNoticeType", "headButtonMsg",
    "adsPic", "adsType", "countItems", "skillTips", "noticeList",
)
SOURCE_SUFFIXES = {".kt", ".kts"}
TARGET_TEXT_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".scss", ".json"}


def read_json(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_texts(root: Path, suffixes: set[str]) -> str:
    if root.is_file():
        return root.read_text(encoding="utf-8", errors="ignore")
    chunks = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if any(part in {"node_modules", "dist", ".git"} for part in path.parts):
            continue
        chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(chunks)


def source_paths_from_document(document: dict) -> list[Path]:
    values = document.get("analyzed_source_files") or []
    if not values:
        values = document.get("collected_files") or document.get("files") or []
    paths = []
    for item in values:
        value = item if isinstance(item, str) else item.get("path") or item.get("file")
        if value and Path(value).is_file():
            paths.append(Path(value))
    return paths


def field_present(text: str, field: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])", text))


def extract_fallback_witnesses(source: str) -> list[dict]:
    operations = set(re.findall(
        r"\.(filter|filterNot|sortedBy|sortBy|groupBy|distinctBy|distinct)\b", source
    ))
    witnesses = []
    for collection_match in re.finditer(
        r"\.(?:filter|filterNot|any|all|none)\s*\{(?P<body>[^}]*)\}", source
    ):
        for match in re.finditer(
            r"\b(?:it|item|left|right|value|friend)\.([A-Za-z_][A-Za-z0-9_]*)\s*"
            r"(==|!=|>=|<=|>|<)\s*(-?\d+(?:\.\d+)?)", collection_match.group("body")
        ):
            witnesses.append({
                "kind": "numeric-predicate", "field": match.group(1),
                "operator": match.group(2), "value": match.group(3),
            })
    aliases = {
        match.group(1): match.group(2)
        for match in re.finditer(
            r"\bval\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
            r"(?:it|item|value|friend)\.([A-Za-z_][A-Za-z0-9_]*)", source
        )
    }
    for alias, field in aliases.items():
        if re.search(rf"\b{re.escape(alias)}\s*\[\s*0\s*\]", source):
            witnesses.append({"kind": "first-character", "field": field})
    for match in re.finditer(
        r"\.(?:sortedBy|sortBy)\s*\{[^}]*?\.([A-Za-z_][A-Za-z0-9_]*)", source
    ):
        witnesses.append({"kind": "sort-field", "field": match.group(1)})
    risky = bool(witnesses) and (
        len(operations) >= 2 or "groupBy" in operations
        or any(item["kind"] == "first-character" for item in witnesses)
    )
    return witnesses if risky else []


def semantic_witnesses(analysis: dict, source: str) -> list[dict]:
    found = []
    for collection in ("computed", "actions", "public_methods"):
        for item in analysis.get(collection) or []:
            contract = item.get("semantic_transform") if isinstance(item, dict) else None
            if isinstance(contract, dict) and contract.get("requires_target_check"):
                found.extend(contract.get("witnesses") or [])
    if not found:
        found = extract_fallback_witnesses(source)
    return list({json.dumps(item, sort_keys=True): item for item in found}.values())


def witness_present(target: str, witness: dict) -> bool:
    field = re.escape(str(witness.get("field") or ""))
    kind = witness.get("kind")
    if kind == "numeric-predicate":
        operator = {"==": r"==?", "!=": r"!==?"}.get(
            witness.get("operator"), re.escape(str(witness.get("operator") or ""))
        )
        value = re.escape(str(witness.get("value") or ""))
        return bool(re.search(
            rf"(?:\.\s*{field}\b|\[['\"]{field}['\"]\])\s*{operator}\s*{value}\b",
            target,
        ))
    if kind == "first-character":
        return bool(
            re.search(rf"{field}.{{0,220}}(?:\[\s*0\s*\]|\.charAt\(\s*0\s*\))", target, re.S)
            or re.search(rf"(?:\[\s*0\s*\]|\.charAt\(\s*0\s*\)).{{0,220}}{field}", target, re.S)
        )
    if kind == "sort-field":
        return field_present(target, witness.get("field") or "") and bool(
            re.search(r"\.sort\s*\(", target)
        )
    return True


def mapping_index(mapping: dict) -> dict[str, dict]:
    values = mapping.get("mapping_inventory") or []
    return {
        str(item.get("source_id")): item
        for item in values if isinstance(item, dict) and item.get("source_id")
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_assets(analysis: dict, mapping: dict, target_dir: Path, target_text: str) -> tuple[list, list]:
    failures = []
    checks = []
    target_hashes = {}
    for path in target_dir.rglob("*"):
        if path.is_file() and path.suffix not in TARGET_TEXT_SUFFIXES:
            try:
                target_hashes.setdefault(sha256(path), []).append(str(path))
            except OSError:
                continue
    by_id = mapping_index(mapping)
    for item in analysis.get("asset_inventory") or []:
        if not isinstance(item, dict):
            continue
        source_id = str(item.get("source_id") or "asset.unknown")
        kind = item.get("asset_kind")
        contract = (by_id.get(source_id) or {}).get("target_contract") or {}
        strategy = contract.get("mapping_strategy")
        check = {"source_id": source_id, "asset_kind": kind, "strategy": strategy}
        if kind in {"page_assets", "common_assets"}:
            strategy = strategy or "copy-local"
            local_value = contract.get("local_path") or item.get("local_path")
            check["strategy"] = strategy
            if not local_value:
                check.update({"passed": None, "status": "pending-source-resolution"})
                checks.append(check)
                continue
            local_path = Path(str(local_value))
            if strategy == "copy-local":
                if not local_path.is_file():
                    failures.append(f"{source_id}: local source asset is missing: {local_path}")
                    check["passed"] = False
                else:
                    matches = target_hashes.get(sha256(local_path), [])
                    check.update({"passed": bool(matches), "target_matches": matches})
                    if not matches:
                        failures.append(
                            f"{source_id}: target has no byte-identical copy of local asset {local_path.name}"
                        )
            elif strategy in {"direct-url", "reuse-equivalent-url"}:
                token = str(contract.get("target_asset") or "")
                check["passed"] = bool(token and token in target_text)
                if not check["passed"]:
                    failures.append(f"{source_id}: declared equivalent asset URL is absent from target")
        elif kind == "cdn":
            token = str(contract.get("target_asset") or "")
            if not token:
                raw = str(item.get("resolved_source_ref") or item.get("source_ref") or "")
                match = re.search(r"https?://[^\"'\s)]+", raw)
                token = match.group(0) if match else ""
            if token:
                check["passed"] = token in target_text
                if not check["passed"]:
                    failures.append(f"{source_id}: source CDN asset URL is absent from target")
        checks.append(check)
    return failures, checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="Kuikly feature directory or single .kt file")
    parser.add_argument("--collector-analysis", help="Collector analysis.json")
    parser.add_argument("--source-analysis", help="Semantic source-analysis.json")
    parser.add_argument("--mapping", help="Resolved mapping inventory")
    parser.add_argument("--miniapp-root", help="Miniapp root (reserved for contract evidence)")
    parser.add_argument("--target", required=True)
    parser.add_argument("--output", help="Write report JSON")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    target_dir = Path(args.target).expanduser().resolve()
    if not target_dir.exists():
        print(f"target not found: {target_dir}", file=sys.stderr)
        return 2
    analysis = read_json(Path(args.source_analysis).expanduser().resolve()) if args.source_analysis else {}
    collector = read_json(Path(args.collector_analysis).expanduser().resolve()) if args.collector_analysis else {}
    paths = source_paths_from_document(analysis) or source_paths_from_document(collector)
    source_text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in paths)
    if args.source:
        source_text += "\n" + read_texts(Path(args.source).expanduser().resolve(), SOURCE_SUFFIXES)
    warnings = []
    if not source_text.strip():
        if analysis:
            warnings.append(
                "source-analysis has no readable analyzed_source_files; legacy swipe/DTO "
                "checks skipped, structured semantic/asset contracts still evaluated"
            )
        else:
            print("no source text; pass --source, --source-analysis or --collector-analysis", file=sys.stderr)
            return 2

    target_text = read_texts(target_dir, TARGET_TEXT_SUFFIXES)
    failures = []
    if SWIPE_SOURCE_RE.search(source_text) and not SWIPE_TARGET_RE.search(target_text):
        failures.append("source uses PageList/SliderPage but target has no Swiper/SwiperItem")
    missing_fields = [
        field for field in FIELD_HINTS
        if field_present(source_text, field) and not field_present(target_text, field)
    ]
    if missing_fields:
        failures.append("source DTO/request fields missing from target: " + ", ".join(missing_fields))

    witnesses = semantic_witnesses(analysis, source_text)
    witness_checks = []
    for witness in witnesses:
        passed = witness_present(target_text, witness)
        witness_checks.append({**witness, "passed": passed})
        if not passed:
            failures.append("collection-transform witness missing from target: " + json.dumps(witness, ensure_ascii=False))

    asset_failures, asset_checks = validate_assets(
        analysis, read_json(Path(args.mapping).expanduser().resolve()) if args.mapping else {},
        target_dir, target_text,
    )
    failures.extend(asset_failures)
    report = {
        "source": str(args.source or ""), "source_analysis": str(args.source_analysis or ""),
        "collector_analysis": str(args.collector_analysis or ""), "mapping": str(args.mapping or ""),
        "target": str(target_dir), "semantic_witnesses": witness_checks,
        "asset_checks": asset_checks, "failures": failures, "warnings": warnings,
        "passed": not failures,
    }
    if args.output:
        write_json(Path(args.output).expanduser().resolve(), report)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif failures:
        print("Source↔target contract check FAILED:\n  - " + "\n  - ".join(failures))
    else:
        print("Source↔target contract check passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
