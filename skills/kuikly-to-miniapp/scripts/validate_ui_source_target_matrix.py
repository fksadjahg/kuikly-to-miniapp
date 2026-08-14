#!/usr/bin/env python3
"""Validate every Kuikly UI node and visual fact against target JSX/SCSS source."""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


STATIC_LENGTHS = {"height", "width", "fontSize", "borderRadius", "padding", "margin"}
NON_EXACT = {"dynamic", "platform", "accepted-difference"}
MAPPING_COMPLETE = {
    "implemented", "verified", "equivalent", "accepted-difference", "done", "complete"
}
JSX_CLASS_RE = re.compile(
    r"className\s*=\s*(?:[\"'](?P<quoted>[^\"']+)[\"']|\{\s*`(?P<template>[^`]*)`\s*\})"
)
RPX_LITERAL_RE = re.compile(r"(?<![\w-])-?(?:\d+(?:\.\d+)?|\.\d+)\s*rpx\b", re.I)
INVALID_PX_CASE_TOKEN_RE = re.compile(r"(?<![A-Za-z])(?!PX\b)[Pp][Xx]\b")
EXECUTABLE_UI_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".css", ".scss"}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def flatten_nodes(view_tree):
    result = []

    def visit(node):
        if not isinstance(node, dict):
            return
        result.append(node)
        for child in node.get("children") or []:
            visit(child)

    for root in (view_tree or {}).get("roots") or []:
        visit(root)
    return result


def rows(document):
    value = document.get("rows") if isinstance(document, dict) else document
    return value if isinstance(value, list) else []


def mapping_entries(document):
    """Flatten either the canonical mapping inventory or its legacy list form."""
    root = document.get("mapping_inventory", document)
    if isinstance(root, list):
        return root
    result = []
    if isinstance(root, dict):
        for value in root.values():
            if isinstance(value, list):
                result.extend(value)
    return result


def structured_evidence(item):
    for evidence in (item or {}).get("target_evidence") or []:
        if isinstance(evidence, dict) and evidence.get("target_file"):
            return evidence
    return {}


def draft_matrix(analysis, mapping, output):
    """Create or refresh the exhaustive matrix while preserving reviewed target evidence."""
    by_id = {str(item.get("source_id")): item for item in mapping_entries(mapping)}
    existing = {}
    if output.is_file():
        old = load_json(output)
        existing = {
            str(row.get("source_id")): row
            for row in rows(old)
            if isinstance(row, dict)
        }

    matrix_rows = []
    gaps = []
    nodes = flatten_nodes(analysis.get("view_tree"))
    constraints = analysis.get("visual_constraints") or []
    for node in nodes:
        identifier = str(node.get("id") or node.get("source_id") or "")
        preserved = existing.get(identifier, {})
        row = {
            "source_id": identifier,
            "kind": "node",
            "source_component": node.get("component"),
            "source_parent": node.get("parent"),
            "source_location": node.get("source_location"),
            "source_conditions": node.get("conditions") or [],
            "source_content": node.get("content_inputs") or [],
            "source_attrs": node.get("attr_inputs") or [],
            "target_file": preserved.get("target_file", ""),
            "target_locator": preserved.get("target_locator", ""),
            "conditions": preserved.get("conditions", []),
            "content": preserved.get("content", []),
            "attrs": preserved.get("attrs", []),
        }
        complete = bool(row["target_file"] and row["target_locator"])
        complete = complete and len(row["conditions"]) >= len(row["source_conditions"])
        complete = complete and len(row["content"]) >= len(row["source_content"])
        complete = complete and len(row["attrs"]) >= len(row["source_attrs"])
        row["planned_complete"] = complete
        if not complete:
            gaps.append(identifier)
        matrix_rows.append(row)

    for constraint in constraints:
        identifier = str(constraint.get("source_id") or constraint.get("id") or "")
        item = by_id.get(identifier)
        preserved = existing.get(identifier, {})
        evidence = structured_evidence(item)
        row = {
            "source_id": identifier,
            "kind": "visual",
            "ui_node": constraint.get("ui_node"),
            "constraint": constraint.get("constraint"),
            "source_expression": constraint.get("expression"),
            "source_evidence": constraint.get("evidence") or [],
            "target_file": preserved.get("target_file", evidence.get("target_file", "")),
            "target_locator": preserved.get(
                "target_locator", evidence.get("target_locator", "")
            ),
            "target_property": preserved.get(
                "target_property", evidence.get("target_property", "")
            ),
            "target_value": preserved.get("target_value", evidence.get("target_value", "")),
            "conversion": preserved.get("conversion", evidence.get("conversion", "identity")),
            "rationale": preserved.get("rationale", evidence.get("rationale", "")),
            "mapping_status": (item or {}).get("status", "missing"),
        }
        compose_presence = constraint.get("constraint") == "compose-view-presence"
        complete = bool(row["target_file"] and row["target_locator"])
        if not compose_presence:
            complete = complete and bool(row["target_property"] and row["target_value"])
        if row["conversion"] in NON_EXACT:
            complete = complete and bool(row["rationale"])
        row["planned_complete"] = complete
        if not complete or not item or item.get("status") not in MAPPING_COMPLETE:
            gaps.append(identifier)
        matrix_rows.append(row)

    summary = {
        "ui_nodes": len(nodes),
        "visual_constraints": len(constraints),
        "rows": len(matrix_rows),
        "planned_complete": len(matrix_rows) - len(gaps),
    }
    return {
        "schema_version": "2.0-source-target-pixel-contract",
        "summary": summary,
        "rows": matrix_rows,
        "gaps": gaps,
        "passed": bool(matrix_rows) and not gaps,
    }


def first_number(value):
    match = re.search(r"(?<![\w.])-?\d+(?:\.\d+)?", str(value or ""))
    return float(match.group(0)) if match else None


def numeric_values(value):
    return [
        float(item)
        for item in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?", str(value or ""))
    ]


def read_design_width(miniapp_root: Path | None):
    if miniapp_root is None:
        return None
    config = miniapp_root / "config" / "index.js"
    if not config.is_file():
        return None
    match = re.search(
        r"\bdesignWidth\s*:\s*(?P<value>\d+(?:\.\d+)?)",
        config.read_text(encoding="utf-8"),
    )
    return float(match.group("value")) if match else None


def resolve_target_file(target: Path, raw_path, miniapp_root: Path | None = None):
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = (
            miniapp_root / candidate
            if miniapp_root is not None and candidate.parts[:1] == ("src",)
            else target / candidate
        )
    try:
        resolved = candidate.resolve()
        allowed_roots = [target.resolve()]
        if miniapp_root is not None:
            allowed_roots.append(miniapp_root.resolve())
        if not any(
            resolved == root or root in resolved.parents
            for root in allowed_roots
        ):
            return None
    except (OSError, ValueError):
        return None
    return resolved


def selector_block(text, selector):
    if not selector:
        return text
    opening = re.search(rf"{re.escape(selector)}\s*\{{", text)
    if not opening:
        return None
    depth = 1
    index = opening.end()
    while index < len(text) and depth:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
        index += 1
    return text[opening.end(): index - 1] if depth == 0 else None


def source_fact_value(constraint):
    if constraint.get("source_value") is not None:
        return first_number(constraint.get("source_value"))
    return first_number(constraint.get("expression"))


def validate_evidence(row, target, errors, miniapp_root=None):
    source_id = str(row.get("source_id") or "missing")
    target_file = resolve_target_file(target, row.get("target_file"), miniapp_root)
    if not target_file or not target_file.is_file():
        errors.append(f"{source_id}: target_file missing/outside target")
        return None
    if target_file.suffix.lower() not in EXECUTABLE_UI_SUFFIXES:
        errors.append(
            f"{source_id}: target_file {target_file.name!r} is not executable UI/style "
            "evidence; point to real JSX/TSX/SCSS/CSS instead of an evidence manifest"
        )
        return None
    if re.search(r"(?:^|[-_])(?:ui[-_])?evidence(?:[-_.]|$)", target_file.name, re.I):
        errors.append(
            f"{source_id}: target_file {target_file.name!r} is an evidence index, not "
            "the rendered node/style implementation; point to real JSX/TSX/SCSS/CSS"
        )
        return None
    text = target_file.read_text(encoding="utf-8")
    locator = str(row.get("target_locator") or "")
    if not locator or locator not in text:
        errors.append(f"{source_id}: target_locator {locator!r} not found in {target_file}")
        return None
    for condition in row.get("conditions") or []:
        expression = str(condition.get("target_expression") or "")
        if not expression or expression not in text:
            errors.append(f"{source_id}: condition target_expression {expression!r} not found")
    for content in row.get("content") or []:
        expression = str(content.get("target_expression") or "")
        if not expression or expression not in text:
            errors.append(f"{source_id}: content target_expression {expression!r} not found")
    for attr in row.get("attrs") or []:
        expression = str(attr.get("target_expression") or "")
        if not expression or expression not in text:
            errors.append(f"{source_id}: attr target_expression {expression!r} not found")
    return text


def validate_style(row, constraint, text, scale, tolerance, errors):
    source_id = str(row.get("source_id"))
    conversion = str(row.get("conversion") or "identity")
    if conversion in NON_EXACT:
        if not row.get("rationale"):
            errors.append(f"{source_id}: {conversion} conversion requires rationale")
        target_expression = str(row.get("target_expression") or "")
        if not target_expression or target_expression not in text:
            errors.append(
                f"{source_id}: {conversion} conversion requires executable target_expression"
            )
        if conversion == "accepted-difference":
            for field in ("accepted_by", "acceptance_evidence", "impact"):
                if not str(row.get(field) or "").strip():
                    errors.append(
                        f"{source_id}: accepted-difference requires explicit {field}"
                    )
            if str(row.get("accepted_by") or "").strip().lower() in {
                "codex", "assistant", "agent", "auto", "automatic",
            }:
                errors.append(
                    f"{source_id}: accepted-difference cannot be self-approved by the converter"
                )
        return
    prop = str(row.get("target_property") or "")
    target_value = row.get("target_value")
    if not prop or target_value is None:
        errors.append(f"{source_id}: exact style row requires target_property and target_value")
        return
    render_channel = str(row.get("render_channel") or "scss-uppercase-px")
    semantic = str(
        row.get("source_semantic")
        or ("font-metric" if constraint.get("constraint") == "fontSize" else "geometry")
    )
    if render_channel == "scss-uppercase-px":
        block = selector_block(text, str(row.get("target_locator") or ""))
        if block is None:
            errors.append(f"{source_id}: selector block not found")
            return
        declaration = re.search(
            rf"(?:^|[;{{\s]){re.escape(prop)}\s*:\s*([^;}}]+)", block, re.MULTILINE
        )
        if not declaration:
            errors.append(f"{source_id}: CSS property {prop!r} not found in selector")
            return
        actual = declaration.group(1).strip()
        if str(target_value).replace(" ", "") != actual.replace(" ", ""):
            errors.append(
                f"{source_id}: declared target_value={target_value!r}, actual CSS={actual!r}"
            )
    elif render_channel == "jsx-inline":
        target_expression = str(row.get("target_expression") or "")
        if not target_expression or target_expression not in text:
            errors.append(
                f"{source_id}: jsx-inline style requires a present target_expression"
            )
            return
    else:
        errors.append(f"{source_id}: unsupported render_channel={render_channel!r}")
        return
    source_values = numeric_values(
        constraint.get("source_value")
        if constraint.get("source_value") is not None
        else constraint.get("expression")
    )
    target_values = numeric_values(target_value)
    if constraint.get("constraint") in STATIC_LENGTHS and source_values:
        if not target_values:
            errors.append(f"{source_id}: numeric source fact requires numeric target_value")
            return
        if len(source_values) != len(target_values):
            errors.append(
                f"{source_id}: pixel contract value count mismatch; "
                f"source={source_values}, target={target_values}"
            )
            return
        for index, (source_value, actual_target) in enumerate(
            zip(source_values, target_values), 1
        ):
            preserve_source_unit = (
                conversion == "identity"
                or render_channel in {"jsx-inline", "scss-uppercase-px"}
            )
            expected = source_value if preserve_source_unit else source_value * scale
            if not math.isclose(actual_target, expected, abs_tol=tolerance):
                errors.append(
                    f"{source_id}: pixel contract mismatch at value {index}; "
                    f"source={source_value}dp, expected={expected:g} "
                    f"for {render_channel}/{semantic} at scale={scale:g}, "
                    f"actual={actual_target:g}"
                )
        units = re.findall(r"-?\d+(?:\.\d+)?\s*([A-Za-z%]+)", str(target_value))
        expected_unit = "PX"
        wrong_units = [unit for unit in units if unit != expected_unit]
        if not units or wrong_units:
            errors.append(
                f"{source_id}: {render_channel} {semantic} requires uppercase {expected_unit}; "
                f"target_value={target_value!r}"
            )


def validate_target_px_source(target, errors):
    """转换目标源码固定长度统一写 PX；禁止 rpx 和小写 px 绕过矩阵。"""
    for path in sorted(target.rglob("*")):
        if path.suffix not in {".js", ".jsx", ".ts", ".tsx", ".css", ".scss"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for match in RPX_LITERAL_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            errors.append(
                f"target source uses forbidden rpx literal: "
                f"{path.relative_to(target)}:{line} {match.group(0)!r}; use uppercase PX"
            )
        for match in INVALID_PX_CASE_TOKEN_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            errors.append(
                f"target source uses forbidden lowercase px or mixed-case pixel token: "
                f"{path.relative_to(target)}:{line} {match.group(0)!r}; use uppercase PX"
            )


def validate_reverse_target_coverage(target, matrix_rows, errors):
    node_locators = []
    for row in matrix_rows:
        identifier = str(row.get("source_id") or "")
        if row.get("kind") == "node" or identifier.startswith("ui."):
            node_locators.append(str(row.get("target_locator") or ""))
    uncovered = []
    for path in sorted(target.rglob("*")):
        if path.suffix not in {".js", ".jsx", ".tsx"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for match in JSX_CLASS_RE.finditer(text):
            value = match.group("quoted") or match.group("template") or ""
            # Template expressions contain state/prop identifiers, not rendered class names.
            value = re.sub(r"\$\{[^}]*\}", " ", value)
            for class_name in re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", value):
                if class_name in {"true", "false"}:
                    continue
                if not any(class_name in locator for locator in node_locators):
                    line = text.count("\n", 0, match.start()) + 1
                    uncovered.append(f"{path.relative_to(target)}:{line} class={class_name}")
    for item in sorted(set(uncovered)):
        errors.append(f"target-visible-node has no source UI row: {item}")


def validate_node_locator_cardinality(matrix_rows, errors):
    """Reject fake UI coverage where unrelated source nodes share one generic locator.

    A repeated locator is only legitimate when rows explicitly declare the same
    ``shared_render_group`` (for example one mapped loop template). Without that
    declaration, every source UI node needs distinct executable target evidence.
    """
    grouped = {}
    for row in matrix_rows:
        identifier = str(row.get("source_id") or "")
        if row.get("kind") != "node" and not identifier.startswith("ui."):
            continue
        target_file = str(row.get("target_file") or "")
        locator = str(row.get("target_locator") or "")
        if not target_file or not locator:
            continue
        grouped.setdefault((target_file, locator), []).append(row)
    for (target_file, locator), duplicate_rows in grouped.items():
        if len(duplicate_rows) < 2:
            continue
        groups = {
            str(row.get("shared_render_group") or "").strip()
            for row in duplicate_rows
        }
        if len(groups) == 1 and "" not in groups:
            continue
        identifiers = [str(row.get("source_id") or "") for row in duplicate_rows]
        errors.append(
            "many-to-one UI evidence is not executable node coverage: "
            f"{target_file} locator={locator!r} is reused by {len(identifiers)} "
            f"source nodes ({', '.join(identifiers[:8])}); give each node a distinct "
            "locator or declare one reviewed shared_render_group"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Require source-backed target evidence for every UI node and visual fact"
    )
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--draft", action="store_true", help="create/refresh the matrix")
    parser.add_argument("--mapping", help="resolved mapping inventory used by --draft")
    parser.add_argument("--matrix", help="matrix to validate")
    parser.add_argument("--target", help="target source directory to validate")
    parser.add_argument("--output", required=True)
    parser.add_argument("--miniapp-root")
    parser.add_argument("--design-width", type=float)
    parser.add_argument("--reference-viewport", type=float, default=375.0)
    parser.add_argument("--tolerance", type=float, default=0.01)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    analysis = load_json(Path(args.source_analysis).resolve())
    output = Path(args.output).resolve()
    if args.draft:
        if not args.mapping:
            parser.error("--draft requires --mapping")
        result = draft_matrix(
            analysis,
            load_json(Path(args.mapping).resolve()),
            output,
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps({"output": str(output), **result["summary"]}, ensure_ascii=False))
        if args.strict and not result["passed"]:
            raise SystemExit(1)
        return
    for required in ("matrix", "target"):
        if not getattr(args, required):
            parser.error(f"validation requires --{required.replace('_', '-')}")
    matrix_path = Path(args.matrix).resolve()
    matrix = load_json(matrix_path)
    target = Path(args.target).resolve()
    matrix_rows = rows(matrix)
    by_id = {}
    duplicates = []
    for row in matrix_rows:
        identifier = str(row.get("source_id") or "")
        if identifier in by_id:
            duplicates.append(identifier)
        by_id[identifier] = row

    nodes = flatten_nodes(analysis.get("view_tree"))
    constraints = analysis.get("visual_constraints") or []
    errors = [f"duplicate matrix row: {item}" for item in duplicates]
    covered_nodes = 0
    covered_constraints = 0
    miniapp_root = Path(args.miniapp_root).resolve() if args.miniapp_root else None
    detected_design_width = read_design_width(miniapp_root)
    design_width = args.design_width or detected_design_width
    if design_width is None:
        errors.append(
            "design width is unknown; pass --miniapp-root or --design-width"
        )
        design_width = 750.0
    scale = design_width / args.reference_viewport

    for node in nodes:
        identifier = str(node.get("id") or node.get("source_id") or "")
        row = by_id.get(identifier)
        if not row:
            errors.append(f"{identifier}: UI node has no matrix row")
            continue
        text = validate_evidence(row, target, errors, miniapp_root)
        if text is None:
            continue
        source_conditions = node.get("conditions") or []
        if len(row.get("conditions") or []) < len(source_conditions):
            errors.append(
                f"{identifier}: {len(source_conditions)} source condition(s), "
                f"{len(row.get('conditions') or [])} mapped"
            )
            continue
        source_content = node.get("content_inputs") or []
        if len(row.get("content") or []) < len(source_content):
            errors.append(
                f"{identifier}: {len(source_content)} source content input(s), "
                f"{len(row.get('content') or [])} mapped"
            )
            continue
        source_attrs = node.get("attr_inputs") or []
        if len(row.get("attrs") or []) < len(source_attrs):
            errors.append(
                f"{identifier}: {len(source_attrs)} source attr input(s), "
                f"{len(row.get('attrs') or [])} mapped"
            )
            continue
        covered_nodes += 1

    for constraint in constraints:
        identifier = str(constraint.get("source_id") or constraint.get("id") or "")
        row = by_id.get(identifier)
        if not row:
            errors.append(f"{identifier}: visual constraint has no matrix row")
            continue
        text = validate_evidence(row, target, errors, miniapp_root)
        before = len(errors)
        if text is not None and constraint.get("constraint") != "compose-view-presence":
            validate_style(row, constraint, text, scale, args.tolerance, errors)
        if text is not None and len(errors) == before:
            covered_constraints += 1

    validate_target_px_source(target, errors)
    validate_reverse_target_coverage(target, matrix_rows, errors)
    validate_node_locator_cardinality(matrix_rows, errors)

    summary = {
        "ui_nodes": len(nodes),
        "ui_nodes_covered": covered_nodes,
        "visual_constraints": len(constraints),
        "visual_constraints_covered": covered_constraints,
        "design_width": design_width,
        "design_width_source": (
            "argument"
            if args.design_width is not None
            else "miniapp-config"
            if detected_design_width is not None
            else "missing"
        ),
        "reference_viewport": args.reference_viewport,
        "scale": scale,
    }
    result = {
        "schema_version": "2.0-source-target-pixel-contract",
        "matrix": str(matrix_path),
        "target": str(target),
        "summary": summary,
        "errors": errors,
        "passed": bool(nodes) and bool(constraints) and not errors,
        "evidence_mode": "source-target-static",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.strict and not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
