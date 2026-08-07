#!/usr/bin/env python3
"""Compare source component boundaries with mapping, JSX and compiled graph."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


IMPLEMENTED = {"implemented", "equivalent", "verified", "done", "complete", "accepted-difference"}
PRESERVE_LEVELS = {"reuse-component", "new-component", "platform-adapter", "reuse", "project-adapter"}
INLINE_COMPONENT_ALIASES = {
    "View": {"View"},
    "Row": {"View"},
    "Column": {"View"},
    "List": {"ScrollView"},
    "Scroller": {"ScrollView"},
    "Hover": {"View"},
    "Image": {"Image"},
    "Text": {"Text"},
    "Input": {"Input"},
}


def mapping_entries(document):
    root = document.get("mapping_inventory", document)
    if isinstance(root, list):
        return [item for item in root if isinstance(item, dict)]
    entries = []
    if isinstance(root, dict):
        for value in root.values():
            if isinstance(value, list):
                entries.extend(item for item in value if isinstance(item, dict))
    return entries


def read_targets(target: Path):
    files = [path for path in target.rglob("*") if path.suffix in {".js", ".jsx", ".ts", ".tsx"}]
    text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in files)
    imports = set(re.findall(r"\bimport\s+([A-Z][A-Za-z0-9_]*)\b", text))
    jsx = set(re.findall(r"<([A-Z][A-Za-z0-9_]*)\b", text))
    helpers = set(re.findall(r"\b(render[A-Z][A-Za-z0-9_]*)\s*\(", text))
    return files, text, imports, jsx, helpers


def compiled_components(compiled: Path | None):
    names = set()
    if not compiled or not compiled.exists():
        return names
    build_root = next(
        (item for item in [compiled, *compiled.parents] if (item / "app.json").is_file()),
        None,
    )
    queue = list(compiled.rglob("*.json")) if compiled.is_dir() else [compiled.with_suffix(".json")]
    seen = set()
    while queue:
        path = queue.pop(0)
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        using_components = data.get("usingComponents") or {}
        names.update(using_components.keys())
        for reference in using_components.values():
            if not isinstance(reference, str) or reference.startswith("plugin://"):
                continue
            if reference.startswith("/") and build_root is not None:
                child = build_root / reference.lstrip("/")
            else:
                child = path.parent / reference
            child_json = child if child.suffix == ".json" else child.with_suffix(".json")
            queue.append(child_json.resolve())
    return names


def compiled_render_exists(compiled: Path | None) -> bool:
    """内联原子不会出现在 usingComponents；非空 WXML 才是其编译图证据。"""
    if not compiled or not compiled.exists():
        return False
    candidates = list(compiled.rglob("*.wxml")) if compiled.is_dir() else [compiled.with_suffix(".wxml")]
    return any(path.is_file() and path.stat().st_size > 0 for path in candidates)


def has_symbol(text: str, name: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text))


def normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def compiled_name_matches(component_name: str, compiled_names) -> bool:
    needle = normalize_token(component_name)
    if not needle:
        return False
    for item in compiled_names:
        hay = normalize_token(item)
        if needle == hay or needle in hay or hay in needle:
            return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--compiled-target")
    parser.add_argument("--output", required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    inventory = json.loads(Path(args.inventory).read_text(encoding="utf-8"))
    mappings = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    by_id = {str(item.get("source_id")): item for item in mapping_entries(mappings)}
    target = Path(args.target).resolve()
    files, text, imports, jsx, helpers = read_targets(target)
    compiled = compiled_components(Path(args.compiled_target).resolve() if args.compiled_target else None)
    compiled_target = Path(args.compiled_target).resolve() if args.compiled_target else None
    compiled_render = compiled_render_exists(compiled_target)
    rows = []
    violations = []
    for component in inventory.get("components") or []:
        source_id = component["source_id"]
        mapping = by_id.get(source_id)
        level = str((mapping or {}).get("mapping_level") or "")
        target_name = str((mapping or {}).get("target") or "")
        target_evidence = (mapping or {}).get("target_evidence") or []
        preserve = component.get("boundary_policy") == "preserve"
        inline_allowed = component.get("boundary_policy") == "inline-allowed"
        mapping_ok = inline_allowed or (bool(mapping) and (
            (mapping.get("status") in IMPLEMENTED)
            or mapping.get("status") == "planned"
        ))
        boundary_ok = not preserve or level in PRESERVE_LEVELS
        inline_aliases = INLINE_COMPONENT_ALIASES.get(component["name"], {component["name"]})
        inline_owner = re.sub(r"View$", "", str(component.get("owner") or ""))
        inline_source_present = inline_allowed and any(
            has_symbol(text, alias) or alias in jsx for alias in inline_aliases
        )
        # 入口依赖的 WGButton/WGImage 内部原子由已复用的父组件承接，不会再次出现在当前 JSX。
        if inline_allowed and not inline_source_present and inline_owner:
            inline_source_present = (
                inline_owner in text and compiled_name_matches(inline_owner, compiled)
            )
        source_present = inline_source_present or (bool(target_name) and (
            has_symbol(text, component["name"])
            or any(has_symbol(text, token) for token in re.findall(r"[A-Z][A-Za-z0-9_]+", target_name))
            or bool(target_evidence)
        ))
        compiled_ok = bool(compiled) and (
            component["name"] in compiled
            or compiled_name_matches(component["name"], compiled)
        )
        if inline_allowed or level in {"platform-adapter", "project-adapter"}:
            compiled_ok = source_present and compiled_render
        if level in {"composed-inline", "composed", "direct"} and not preserve:
            compiled_ok = source_present and compiled_render
        if not mapping_ok:
            violations.append(f"{source_id}: missing or non-planned/non-implemented mapping")
        if not boundary_ok:
            violations.append(f"{source_id}: preserve boundary cannot use {level or 'empty'}")
        if not source_present:
            violations.append(f"{source_id}: target source component/render evidence missing")
        if not compiled_ok:
            violations.append(f"{source_id}: compiled component/render graph evidence missing")
        rows.append({
            "source_id": source_id,
            "boundary_policy": component.get("boundary_policy"),
            "mapping_level": level,
            "mapping_ok": mapping_ok,
            "boundary_ok": boundary_ok,
            "target_source_present": source_present,
            "compiled_component_present": compiled_ok,
        })
    total = len(rows)
    def percentage(key):
        # An empty source component inventory is fully covered, not a 0% failure.
        return round(100.0 * sum(bool(row[key]) for row in rows) / total, 2) if total else 100.0
    result = {
        "schema_version": "1.0",
        "inventory": str(Path(args.inventory).resolve()),
        "target": str(target),
        "target_files": [str(path) for path in files],
        "summary": {
            "source_components": total,
            "mapped_coverage": percentage("mapping_ok"),
            "preserve_boundary_coverage": percentage("boundary_ok"),
            "target_source_coverage": percentage("target_source_present"),
            "compiled_component_graph_coverage": percentage("compiled_component_present"),
        },
        "rows": rows,
        "violations": violations,
        "passed": not violations and all(
            value == 100.0 for key, value in {
                "mapped": percentage("mapping_ok"),
                "boundary": percentage("boundary_ok"),
                "source": percentage("target_source_present"),
                "compiled": percentage("compiled_component_present"),
            }.items()
        ),
    }
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), **result["summary"], "violations": len(violations)}, ensure_ascii=False))
    if args.strict and not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
