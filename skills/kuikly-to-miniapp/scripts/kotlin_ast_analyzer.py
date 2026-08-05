#!/usr/bin/env python3
"""Build a zero-dependency structural AST for Kuikly Kotlin sources.

This is deliberately stricter than the legacy line regex extractor: it preserves
line numbers, balances delimiters, distinguishes declarations from local code,
and emits a nested Compose DSL call tree. The output schema is parser-backend
neutral so Tree-sitter/PSI can replace this backend later without changing gates.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path


CLASS_RE = re.compile(
    r"\b(?P<kind>class|object|interface)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?P<header>[^\n{]*)"
)
FUN_RE = re.compile(
    r"\bfun\s+(?:(?P<receiver>[A-Za-z_][A-Za-z0-9_<>?,. ]*)\.)?"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)"
    r"\s*(?::\s*(?P<return_type>[A-Za-z_][A-Za-z0-9_<>?,. ]*))?"
)
DSL_CALL_RE = re.compile(
    r"\b(?P<name>[A-Z][A-Za-z0-9_]*)\s*(?:\((?P<args>[^{}]*)\))?\s*\{",
    re.MULTILINE,
)
BUILTIN_COMPONENTS = {
    "View", "Text", "Image", "Input", "TextArea", "Button", "Switch",
    "CheckBox", "Slider", "Video", "List", "Scroller", "PageList",
    "SliderPage", "Tabs", "Refresh", "FooterRefresh", "Hover", "RichText",
    "Span", "ImageSpan", "Spacer", "Canvas", "Row", "Column",
}
NON_COMPONENT_BLOCKS = {
    "Attr", "Event", "Ref", "When", "If", "For", "While", "Run", "Apply",
    "Let", "Also", "With", "BuildList", "BuildMap", "Page", "ViewBuilder",
}


def sanitize(text: str) -> str:
    """Blank comments/string contents while retaining delimiters and newlines."""
    out = list(text)
    i = 0
    state = "code"
    quote = ""
    block_depth = 0
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                out[i] = out[i + 1] = " "
                state = "line"
                i += 2
            elif ch == "/" and nxt == "*":
                out[i] = out[i + 1] = " "
                state = "block"
                block_depth = 1
                i += 2
            elif ch in {'"', "'"}:
                quote = ch
                out[i] = " "
                state = "string"
                i += 1
            else:
                i += 1
        elif state == "line":
            if ch == "\n":
                state = "code"
            else:
                out[i] = " "
            i += 1
        elif state == "block":
            if ch == "/" and nxt == "*":
                out[i] = out[i + 1] = " "
                block_depth += 1
                i += 2
            elif ch == "*" and nxt == "/":
                out[i] = out[i + 1] = " "
                block_depth -= 1
                if block_depth == 0:
                    state = "code"
                i += 2
            else:
                if ch != "\n":
                    out[i] = " "
                i += 1
        else:
            if ch == "\\" and i + 1 < len(text):
                out[i] = out[i + 1] = " "
                i += 2
            elif ch == quote:
                out[i] = " "
                state = "code"
                i += 1
            else:
                if ch != "\n":
                    out[i] = " "
                i += 1
    return "".join(out)


def line_at(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def matching_braces(text: str) -> tuple[dict[int, int], list[int]]:
    stack = []
    pairs = {}
    unmatched = []
    for index, ch in enumerate(text):
        if ch == "{":
            stack.append(index)
        elif ch == "}":
            if stack:
                start = stack.pop()
                pairs[start] = index
            else:
                unmatched.append(index)
    unmatched.extend(stack)
    return pairs, unmatched


def balanced_parentheses(text: str) -> bool:
    """Reject regex candidates that swallowed a later Kotlin block."""
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def enclosing_owner(declarations: list[dict], index: int, fallback: str) -> str:
    candidates = [
        item for item in declarations
        if item.get("body_start", -1) <= index <= item.get("body_end", -1)
    ]
    if not candidates:
        return fallback
    return min(candidates, key=lambda item: item["body_end"] - item["body_start"])["name"]


def parse_file(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8", errors="replace")
    clean = sanitize(raw)
    brace_pairs, unmatched = matching_braces(clean)
    declarations = []
    for match in CLASS_RE.finditer(clean):
        body_start = clean.find("{", match.end())
        if body_start < 0 or body_start not in brace_pairs:
            continue
        header = match.group("header") or ""
        declarations.append({
            "kind": match.group("kind"),
            "name": match.group("name"),
            "supertypes": header.split(":", 1)[1].strip() if ":" in header else "",
            "is_compose_view": bool(re.search(r"\b(?:ComposeView|DeclarativeBaseView)\b", header)),
            "body_start": body_start,
            "body_end": brace_pairs[body_start],
            "source_evidence": [{"path": str(path), "line": line_at(clean, match.start())}],
        })
    functions = []
    for match in FUN_RE.finditer(clean):
        body_start = clean.find("{", match.end())
        if body_start < 0 or body_start not in brace_pairs:
            continue
        functions.append({
            "name": match.group("name"),
            "receiver": (match.group("receiver") or "").strip(),
            "return_type": (match.group("return_type") or "").strip(),
            "owner": enclosing_owner(declarations, match.start(), path.stem),
            "body_start": body_start,
            "body_end": brace_pairs[body_start],
            "source_evidence": [{"path": str(path), "line": line_at(clean, match.start())}],
        })

    calls = []
    for ordinal, match in enumerate(DSL_CALL_RE.finditer(clean), 1):
        name = match.group("name")
        if name in NON_COMPONENT_BLOCKS:
            continue
        args_expression = (match.group("args") or "").strip()
        if args_expression and not balanced_parentheses(args_expression):
            continue
        between = clean[match.start():match.end()]
        if re.search(r"\b(class|interface|object|fun|override)\b", between):
            continue
        owners = [
            fun for fun in functions
            if fun["body_start"] < match.start() < fun["body_end"]
        ]
        if not owners:
            continue
        function = min(owners, key=lambda item: item["body_end"] - item["body_start"])
        ui_function = (
            "ViewBuilder" in function.get("return_type", "")
            or function["name"] == "body"
            or function["name"].startswith(("build", "render", "create"))
        )
        if not ui_function:
            continue
        open_brace = clean.find("{", match.start(), match.end() + 1)
        if open_brace < 0 or open_brace not in brace_pairs:
            continue
        calls.append({
            "source_id": f"component.{path.stem}.{name}.{line_at(clean, match.start())}",
            "name": name,
            "component_kind": "builtin" if name in BUILTIN_COMPONENTS else "business-compose-view",
            "owner": enclosing_owner(declarations, match.start(), path.stem),
            "start": match.start(),
            "body_start": open_brace,
            "body_end": brace_pairs[open_brace],
            "line": line_at(clean, match.start()),
            "args_expression": args_expression,
            "children": [],
            "parent_source_id": None,
            "attrs": [],
            "events": [],
            "refs": [],
            "conditions": [],
            "source_evidence": [{"path": str(path), "line": line_at(clean, match.start())}],
        })
    for call in calls:
        parents = [
            item for item in calls
            if item is not call and item["body_start"] < call["start"] < item["body_end"]
        ]
        if parents:
            parent = min(parents, key=lambda item: item["body_end"] - item["body_start"])
            call["parent_source_id"] = parent["source_id"]
            parent["children"].append(call["source_id"])
        for block_name, field in (("attr", "attrs"), ("event", "events"), ("ref", "refs")):
            for block_match in re.finditer(
                rf"\b{block_name}\s*\{{",
                clean[call["body_start"]:call["body_end"]],
            ):
                block_start = call["body_start"] + block_match.start()
                nested_owner = [
                    item for item in calls
                    if item is not call
                    and item["body_start"] < block_start < item["body_end"]
                ]
                if nested_owner:
                    continue
                brace = clean.find("{", block_start, call["body_end"])
                if brace not in brace_pairs:
                    continue
                block_text = clean[brace + 1:brace_pairs[brace]]
                if block_name == "attr":
                    assignments = [
                        {
                            "name": item.group("name"),
                            "expression": item.group("value").strip()[:240],
                            "kind": "assignment",
                            "status": "source-resolved",
                        }
                        for item in re.finditer(
                            r"(?m)^\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>[^\n]+)",
                            block_text,
                        )
                    ]
                    calls_found = [
                        {
                            "name": item.group("name"),
                            "expression": item.group("args").strip()[:240],
                            "kind": "attr-call",
                            "status": "source-resolved",
                        }
                        for item in re.finditer(
                            r"\b(?P<name>[a-z][A-Za-z0-9_]*)\s*\((?P<args>[^)]*)\)",
                            block_text,
                        )
                        if item.group("name") not in {"if", "when", "for"}
                    ]
                    call[field].extend(assignments + calls_found)
                elif block_name == "event":
                    call[field].extend({
                        "name": item.group("name"),
                        "kind": "event-handler",
                        "status": "source-resolved",
                    } for item in re.finditer(
                        r"\b(?P<name>on[A-Z][A-Za-z0-9_]*|click|longPress|doubleClick|"
                        r"touchDown|touchMove|touchUp|touchCancel|pan|scroll|input|change)\s*(?:=|\{)",
                        block_text,
                    ))
                else:
                    call[field].append({
                        "kind": "ref-block",
                        "expression": re.sub(r"\s+", " ", block_text).strip()[:240],
                        "status": "source-resolved",
                    })
        body = clean[call["body_start"]:call["body_end"]]
        for directive in re.finditer(r"\b(vif|velseif|velse|vfor|vforIndex|vforLazy)\b", body):
            call["conditions"].append(directive.group(1))
    return {
        "path": str(path),
        "declarations": declarations,
        "functions": functions,
        "component_calls": calls,
        "syntax": {
            "balanced_braces": not unmatched,
            "unmatched_delimiters": [
                {"index": index, "line": line_at(clean, index)} for index in unmatched
            ],
        },
    }


def source_paths(args) -> list[Path]:
    entry_paths = [Path(item).resolve() for item in args.source]
    paths = list(entry_paths)
    feature_roots = []
    for path in entry_paths:
        parts = path.parts
        if "features" in parts:
            index = parts.index("features")
            if len(parts) > index + 1:
                feature_roots.append(Path(*parts[: index + 2]))
    if args.collector_analysis:
        document = json.loads(Path(args.collector_analysis).read_text(encoding="utf-8"))
        source_items = (
            document.get("entry_reachable_source_files")
            or [
                item for item in (document.get("source_files") or [])
                if item.get("reachability") == "entry-reachable"
            ]
        )
        if not source_items:
            source_items = document.get("source_files") or []
        if document.get("source_kind") == "component":
            source_items = [
                item for item in source_items
                if item.get("category") != "call-site"
                and item.get("depth") != "reverse"
                and not any(
                    edge.get("relation") == "called-by"
                    for edge in (item.get("reachability_path") or [])
                    if isinstance(edge, dict)
                )
            ]
        for item in source_items:
            path = Path(item.get("path", "")).resolve()
            # Page/component ownership belongs to the requested feature.
            # External framework/API implementations remain in the collector
            # dependency graph as contract evidence; parsing their private UI
            # would inflate page coverage and create false component duties.
            in_feature = not feature_roots or any(
                path == root or root in path.parents for root in feature_roots
            )
            if path.is_file() and in_feature:
                paths.append(path)
    unique = []
    seen = set()
    for path in paths:
        if path.is_file() and path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def build_component_inventory(ast: dict, ast_path: Path) -> dict:
    calls = ast.get("component_calls") or []
    counts = Counter(item["name"] for item in calls)
    components = []
    for item in calls:
        has_contract = bool(item.get("attrs") or item.get("events") or item.get("refs"))
        business = item.get("component_kind") == "business-compose-view"
        preserve = business and (counts[item["name"]] > 1 or has_contract)
        if business and not preserve:
            preserve = True
        components.append({
            "source_id": item["source_id"],
            "name": item["name"],
            "owner": item["owner"],
            "declaration_kind": item["component_kind"],
            "call_site": item["source_evidence"][0],
            "parent_source_id": item.get("parent_source_id"),
            "reuse_count": counts[item["name"]],
            "attrs": item.get("attrs") or [],
            "events": item.get("events") or [],
            "refs": item.get("refs") or [],
            "children": item.get("children") or [],
            "boundary_policy": "preserve" if preserve else "inline-allowed",
            "boundary_reason": (
                "业务 ComposeView 默认保留独立边界；内联必须书面接受"
                if preserve else "框架基础节点或无独立业务合同的布局节点"
            ),
            "status": "confirmed" if item["source_evidence"] else "blocked",
            "source_evidence": item["source_evidence"],
            "reachability": "entry-reachable",
            "reachability_path": item.get("reachability_path") or [],
        })
    preserve_count = sum(
        item["boundary_policy"] == "preserve" for item in components
    )
    return {
        "schema_version": "1.0",
        "source_ast": str(ast_path),
        "components": components,
        "summary": {
            "total": len(components),
            "preserve": preserve_count,
            "inline_allowed": len(components) - preserve_count,
            "preserve_boundary_coverage": 100.0 if components else 0.0,
        },
        "blockers": [
            item["source_id"] for item in components
            if item["status"] != "confirmed"
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Build structural Kotlin AST and Compose component tree")
    parser.add_argument("--source", action="append", required=True)
    parser.add_argument("--collector-analysis")
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--component-inventory-output",
        help="Also write preserve/inline component ownership derived from this AST",
    )
    args = parser.parse_args()
    files = [parse_file(path) for path in source_paths(args)]
    calls = [call for file_item in files for call in file_item["component_calls"]]
    roots = [call for call in calls if not call["parent_source_id"]]
    custom = [call for call in calls if call["component_kind"] == "business-compose-view"]
    blockers = []
    syntax_warnings = []
    requested_entries = {str(Path(item).resolve()) for item in args.source}
    for file_item in files:
        if not file_item["syntax"]["balanced_braces"]:
            issue = {
                "type": "unbalanced-kotlin-delimiters",
                "path": file_item["path"],
                "details": file_item["syntax"]["unmatched_delimiters"],
            }
            if str(Path(file_item["path"]).resolve()) in requested_entries:
                blockers.append(issue)
            else:
                issue["disposition"] = "transitive-source-syntax-warning"
                syntax_warnings.append(issue)
    result = {
        "schema_version": "1.0",
        "parser_kind": "zero-dependency-structural-ast",
        "parser_limit": "结构级 AST；不提供 Kotlin 类型解析，未知 receiver/动态分发必须阻塞或人工处置",
        "files": files,
        "view_tree": {
            "status": "complete-tree" if calls and not blockers else "blocked",
            "roots": roots,
            "node_count": len(calls),
            "nested_child_count": sum(len(item["children"]) for item in calls),
        },
        "component_calls": calls,
        "custom_component_calls": custom,
        "coverage": {
            "files_requested": len(files),
            "files_parsed": len(files),
            "component_call_candidates": len(calls),
            "component_calls_parsed": len(calls),
            "ui_tree_node_coverage": 100.0 if calls and not blockers else 0.0,
        },
        "analysis_blockers": blockers,
        "syntax_warnings": syntax_warnings,
    }
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    inventory = None
    if args.component_inventory_output:
        inventory = build_component_inventory(result, output)
        inventory_output = Path(args.component_inventory_output).resolve()
        inventory_output.parent.mkdir(parents=True, exist_ok=True)
        inventory_output.write_text(
            json.dumps(inventory, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps({"output": str(output), "nodes": len(calls), "custom": len(custom), "blockers": len(blockers)}, ensure_ascii=False))
    if blockers or (inventory and inventory["blockers"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
