#!/usr/bin/env python3
"""Validate required Chinese maintainability comments in converted Taro files."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


SOURCE_SUFFIXES = (".js", ".jsx", ".ts", ".tsx")
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")
HEADER_HINTS = ("kuikly", "迁移", "来源", "source")
METHOD_PATTERNS = (
    re.compile(r"^\s*(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*\{"),
    re.compile(r"^\s*([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^;]*\)\s*=>\s*\{"),
    re.compile(r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^;]*\)\s*=>\s*\{"),
    re.compile(r"^\s*function\s+([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*\{"),
)
INTERESTING_NAME_RE = re.compile(
    r"^(?:"
    r"componentDid|componentWill|onLoad|onShow|onReady|onHide|onUnload|created|mounted|"
    r"render[A-Z]|handle[A-Z]|on[A-Z]|fetch[A-Z]|load[A-Z]|request[A-Z]|get[A-Z]|"
    r"open[A-Z]|jump[A-Z]|navigate[A-Z]|go[A-Z]|submit[A-Z]|retry[A-Z]|confirm[A-Z]|"
    r"normalize[A-Z]|adapter?[A-Z]|adapt[A-Z]|transform[A-Z]|convert[A-Z]|bridge[A-Z]|"
    r"compat[A-Z]|fix[A-Z]|settle[A-Z]|sync[A-Z]|init[A-Z]|update[A-Z]|refresh[A-Z]|"
    r"render$|created$|mounted$|destroyed$|normalize$|adapt$|compat$|bridge$|settle$"
    r")"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Files or directories to validate")
    return parser.parse_args()


def collect_files(paths: list[Path]) -> list[Path]:
    files: set[Path] = set()
    for path in paths:
        resolved = path.resolve()
        if not resolved.exists():
            continue
        if resolved.is_file() and resolved.suffix in SOURCE_SUFFIXES:
            files.add(resolved)
            continue
        if resolved.is_dir():
            for child in resolved.rglob("*"):
                if child.is_file() and child.suffix in SOURCE_SUFFIXES:
                    files.add(child.resolve())
    return sorted(files)


def has_chinese(text: str) -> bool:
    return bool(CHINESE_RE.search(text))


def header_comment_ok(lines: list[str]) -> bool:
    header_window = "\n".join(lines[:40]).lower()
    return has_chinese(header_window) and any(hint in header_window for hint in HEADER_HINTS)


def comment_context(lines: list[str], index: int) -> str:
    start = max(0, index - 6)
    snippet = []
    for pos in range(start, index):
        line = lines[pos].rstrip()
        stripped = line.strip()
        if not stripped:
            if snippet:
                break
            continue
        if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*") or stripped.endswith("*/"):
            snippet.append(stripped)
            continue
        if snippet:
            break
    return "\n".join(snippet)


def interesting_method_name(line: str) -> str | None:
    for pattern in METHOD_PATTERNS:
        match = pattern.match(line)
        if match:
            return match.group(1)
    return None


def should_check_method(name: str) -> bool:
    return bool(INTERESTING_NAME_RE.match(name))


def validate_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    errors: list[str] = []
    if not has_chinese(text):
        errors.append(f"{path}: missing Chinese maintainability comments")
        return errors
    if not header_comment_ok(lines):
        errors.append(f"{path}: missing Chinese file-level Kuikly source/migration comment near the top")

    for idx, line in enumerate(lines):
        name = interesting_method_name(line)
        if not name or not should_check_method(name):
            continue
        context = comment_context(lines, idx)
        if not context:
            errors.append(f"{path}:{idx + 1}: method `{name}` is missing an immediately preceding responsibility comment")
            continue
        if not has_chinese(context):
            errors.append(f"{path}:{idx + 1}: method `{name}` comment must include Chinese intent/constraint text")
    return errors


def main() -> int:
    args = parse_args()
    files = collect_files(list(args.paths))
    errors: list[str] = []
    if not files:
        print("No source files found for maintainability-comment validation.", file=sys.stderr)
        return 1
    for file in files:
        errors.extend(validate_file(file))
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Validated maintainability comments for {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
