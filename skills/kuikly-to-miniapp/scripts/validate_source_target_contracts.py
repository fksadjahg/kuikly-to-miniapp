#!/usr/bin/env python3
"""Static contracts that symbol-level mapping cannot prove.

Catches two recurring conversion failures:
1) Source uses PageList / SliderPage for swipe pages, but target never mounts Swiper.
2) Source response/DTO field names (vos, currentPeriod, cardList, ...) never appear
   in the target Store/JSX, so UI modules render empty even though Gate B is green.

Usage:
  python3 validate_source_target_contracts.py \\
    --source /path/to/kuikly/feature/dir \\
    --target /path/to/miniapp/pages/slug
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


SWIPE_SOURCE_RE = re.compile(r"\b(PageList|SliderPage)\b")
SWIPE_TARGET_RE = re.compile(r"\b(Swiper|SwiperItem)\b")

# High-signal DTO / request fields that agents often invent synonyms for.
FIELD_HINTS = (
    "vos",
    "currentPeriod",
    "previousPeriod",
    "cardList",
    "iconPath",
    "routePath",
    "merchantNoticeMsg",
    "merchantNoticeType",
    "headButtonMsg",
    "adsPic",
    "adsType",
    "countItems",
    "skillTips",
    "noticeList",
)


def read_texts(root: Path, suffixes: set[str]) -> str:
    chunks = []
    if root.is_file():
        return root.read_text(encoding="utf-8", errors="ignore")
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if any(part in {"node_modules", "dist", ".git"} for part in path.parts):
            continue
        try:
            chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    return "\n".join(chunks)


def load_collector_sources(analysis_path: Path) -> str:
    data = json.loads(analysis_path.read_text(encoding="utf-8"))
    chunks = []
    for item in data.get("collected_files") or data.get("files") or []:
        path = None
        if isinstance(item, str):
            path = Path(item)
        elif isinstance(item, dict):
            path = Path(item.get("path") or item.get("file") or "")
        if path and path.is_file():
            chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(chunks)


def field_present_in_source(source: str, field: str) -> bool:
    # Prefer data-class / JSON key style evidence.
    patterns = [
        rf"\bval\s+{re.escape(field)}\b",
        rf"\bvar\s+{re.escape(field)}\b",
        rf'"{re.escape(field)}"',
        rf"\bput\(\s*\"{re.escape(field)}\"",
        rf"\boptString\(\s*\"{re.escape(field)}\"",
        rf"\barrayValue\(\s*\"{re.escape(field)}\"",
    ]
    return any(re.search(pattern, source) for pattern in patterns)


def field_present_in_target(target: str, field: str) -> bool:
    # Identifier or string literal is enough; synonyms do not count.
    return bool(
        re.search(rf"(?<![A-Za-z0-9_]){re.escape(field)}(?![A-Za-z0-9_])", target)
        or f'"{field}"' in target
        or f"'{field}'" in target
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate source↔target field/swipe contracts")
    parser.add_argument("--source", help="Kuikly feature directory or single .kt file")
    parser.add_argument("--collector-analysis", help="Optional analysis.json with collected file paths")
    parser.add_argument("--target", required=True, help="Implemented miniapp page/component directory")
    parser.add_argument("--json", action="store_true", help="Print machine-readable report")
    args = parser.parse_args()

    target_dir = Path(args.target).expanduser().resolve()
    if not target_dir.exists():
        print(f"target not found: {target_dir}", file=sys.stderr)
        return 2

    source_text = ""
    if args.collector_analysis:
        source_text += load_collector_sources(Path(args.collector_analysis).expanduser().resolve())
    if args.source:
        source_text += "\n" + read_texts(Path(args.source).expanduser().resolve(), {".kt", ".kts"})
    if not source_text.strip():
        print("no source text; pass --source and/or --collector-analysis", file=sys.stderr)
        return 2

    target_text = read_texts(target_dir, {".js", ".jsx", ".ts", ".tsx"})
    failures = []
    warnings = []

    if SWIPE_SOURCE_RE.search(source_text) and not SWIPE_TARGET_RE.search(target_text):
        failures.append(
            "source uses PageList/SliderPage but target has no Swiper/SwiperItem; "
            "swipe pages were likely flattened to a static row"
        )

    missing_fields = []
    for field in FIELD_HINTS:
        if field_present_in_source(source_text, field) and not field_present_in_target(target_text, field):
            missing_fields.append(field)
    if missing_fields:
        failures.append(
            "source DTO/request fields missing from target (likely empty UI modules): "
            + ", ".join(missing_fields)
        )

    # Soft hint: mapping-rules already require composed PageList→Swiper; keep as warning if only
    # PageList appears in comments.
    report = {
        "source": str(args.source or ""),
        "collector_analysis": str(args.collector_analysis or ""),
        "target": str(target_dir),
        "failures": failures,
        "warnings": warnings,
        "passed": not failures,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if failures:
            print("Source↔target contract check FAILED:")
            for item in failures:
                print(f"  - {item}")
        else:
            print("Source↔target contract check passed")
        for item in warnings:
            print(f"  warning: {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
