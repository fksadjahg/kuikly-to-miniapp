#!/usr/bin/env python3
"""Generate a conservative Taro 2 page from an approved Kuikly conversion plan.

The generator is intentionally closed-world: unsupported dynamic Kotlin
expressions fail before any target file is written.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


COMPONENTS = {
    "View": "View", "Text": "Text", "Image": "Image", "List": "ScrollView",
    "Scroller": "ScrollView", "Input": "Input", "TextArea": "Textarea",
    "Hover": "View",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def class_name(node_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", node_id.lower()).strip("-")


def js_value(value: object) -> str:
    if isinstance(value, (bool, int, float)) or value is None:
        return json.dumps(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    text = str(value).strip()
    if text in {"true", "false", "null", "[]", "{}"} or re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return text
    if (
        len(text) >= 2
        and text[0] == text[-1]
        and text[0] in {"'", '"'}
    ):
        return json.dumps(text[1:-1], ensure_ascii=False)
    raise ValueError(f"unsupported dynamic expression: {text}")


def content(node: dict, kind: str) -> str | None:
    values = [
        item.get("resolved_expression", item.get("expression"))
        for item in node.get("content_inputs") or []
        if item.get("kind") == kind
    ]
    return js_value(values[0]) if values else None


def jsx_node(node: dict, level: int, custom: set[str]) -> list[str]:
    indent = " " * level
    source_component = str(node.get("component") or "View")
    component = COMPONENTS.get(source_component)
    if component is None:
        component = re.sub(r"[^A-Za-z0-9]", "", source_component)
        custom.add(component)
    attrs = [f"className='{class_name(str(node.get('id') or source_component))}'"]
    image = content(node, "image")
    if image is not None:
        attrs.append(f"src={{{image}}}")
        attrs.append("mode='aspectFill'")
    if component == "ScrollView":
        attrs.append("scrollY")
    opening = f"{indent}<{component} {' '.join(attrs)}>"
    lines = [f"{indent}{{/* Kuikly: {node.get('id')} */}}", opening]
    text = content(node, "text")
    if text is not None:
        lines.append(f"{indent}  {{{text}}}")
    for child in node.get("children") or []:
        lines.extend(jsx_node(child, level + 2, custom))
    lines.append(f"{indent}</{component}>")
    conditions = node.get("conditions") or []
    if conditions:
        raise ValueError(f"{node.get('id')}: conditional UI needs a resolved target expression")
    return lines


def pixel_values(expression: str) -> list[str]:
    values = re.findall(r"-?\d+(?:\.\d+)?", expression)
    return [f"{float(value):g}PX" for value in values]


def css_value(constraint: str, expression: str) -> str | None:
    values = pixel_values(expression)
    if constraint in {"height", "width", "fontSize", "borderRadius", "padding", "margin", "position"}:
        return " ".join(values) if values else None
    if constraint == "opacity":
        found = re.findall(r"-?\d+(?:\.\d+)?", expression)
        return found[0] if found else None
    if constraint in {"alignItems", "justifyContent"}:
        match = re.search(r"\(([^)]*)\)", expression)
        if not match:
            return None
        token = match.group(1).split(".")[-1].strip().lower()
        return {"center": "center", "start": "flex-start", "end": "flex-end",
                "spacebetween": "space-between"}.get(token)
    if constraint in {"color", "backgroundColor"}:
        match = re.search(r"0x([0-9a-fA-F]{6,8})", expression)
        if match:
            value = match.group(1)[-6:]
            return f"#{value}"
        quoted = re.search(r"""['"]([^'"]+)['"]""", expression)
        return quoted.group(1) if quoted else None
    return None


def generate_scss(analysis: dict) -> str:
    by_node: dict[str, list[tuple[str, str]]] = {}
    names = {
        "backgroundColor": "background-color", "fontSize": "font-size",
        "fontWeight": "font-weight", "borderRadius": "border-radius",
        "alignItems": "align-items", "justifyContent": "justify-content",
    }
    for item in analysis.get("visual_constraints") or []:
        node = item.get("ui_node")
        value = css_value(str(item.get("constraint")), str(item.get("expression") or ""))
        if node and value:
            prop = names.get(item.get("constraint"), item.get("constraint"))
            by_node.setdefault(str(node), []).append((str(prop), value))
    blocks = [".kuikly-page {\n  min-height: 100%;\n}"]
    for node, declarations in by_node.items():
        body = "\n".join(f"  {prop}: {value};" for prop, value in declarations)
        blocks.append(f".{class_name(node)} {{\n{body}\n}}")
    return "\n\n".join(blocks) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--source-analysis")
    parser.add_argument("--register-route", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    plan = read_json(Path(args.plan).resolve())
    if plan.get("status") != "ready" or plan.get("blockers"):
        raise SystemExit("Gate B plan is not ready; refusing to generate business code")
    analysis_path = Path(args.source_analysis or plan["source_analysis"]).resolve()
    analysis = read_json(analysis_path)
    target = Path(plan["target"]["source_dir"]).resolve()
    outputs = [target / "index.jsx", target / "index.scss"]
    if not args.force and any(path.exists() for path in outputs):
        raise SystemExit(f"target already contains generated files: {target}; pass --force to replace them")

    state_lines = []
    for state in analysis.get("state") or []:
        name = state.get("name") or str(state.get("id", "state")).split(".")[-1]
        initial = state.get("initial_value", state.get("default"))
        state_lines.append(f"      {name}: {js_value(initial)},")

    custom: set[str] = set()
    tree_lines = []
    for root in (analysis.get("view_tree") or {}).get("roots") or []:
        tree_lines.extend(jsx_node(root, 10, custom))
    if not tree_lines:
        raise SystemExit("confirmed UI tree has no roots")
    if custom:
        raise SystemExit(
            "preserved custom components require a dedicated generated implementation: "
            + ", ".join(sorted(custom))
        )

    class_base = re.sub(r"[^A-Za-z0-9]", "", plan["target"]["slug"].title()) + "Page"
    component_imports = sorted(set(COMPONENTS.values()))
    jsx = "\n".join([
        "import Taro from '@tarojs/taro';",
        f"import {{ {', '.join(component_imports)} }} from '@tarojs/components';",
        "import './index.scss';",
        "",
        f"class {class_base} extends Taro.PureComponent {{",
        "  constructor(props) {",
        "    super(props);",
        "    this.state = {",
        *(state_lines or ["      // No page-local observable state."]),
        "    };",
        "  }",
        "",
        "  render() {",
        "    return (",
        "      <View className='kuikly-page'>",
        *tree_lines,
        "      </View>",
        "    );",
        "  }",
        "}",
        "",
        f"export default {class_base};",
        "",
    ])
    target.mkdir(parents=True, exist_ok=True)
    (target / "index.jsx").write_text(jsx, encoding="utf-8")
    (target / "index.scss").write_text(generate_scss(analysis), encoding="utf-8")
    manifest = {
        "schema_version": "1.0",
        "generator": "generate_taro_from_ir.py",
        "plan": str(Path(args.plan).resolve()),
        "source_analysis": str(analysis_path),
        "outputs": [str(path) for path in outputs],
        "custom_components_requiring_implementation": sorted(custom),
    }
    (target / "generation-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    rows = []
    stack = list((analysis.get("view_tree") or {}).get("roots") or [])
    while stack:
        node = stack.pop()
        stack.extend(node.get("children") or [])
        rows.append({
            "source_id": node["id"],
            "target_file": "index.jsx",
            "target_locator": f"className='{class_name(node['id'])}'",
            "content": [
                {"target_expression": item.get("resolved_expression", item.get("expression"))}
                for item in node.get("content_inputs") or []
            ],
        })
    for item in analysis.get("visual_constraints") or []:
        value = css_value(str(item.get("constraint")), str(item.get("expression") or ""))
        if value and item.get("ui_node"):
            rows.append({
                "source_id": item["id"],
                "target_file": "index.scss",
                "target_locator": f".{class_name(item['ui_node'])}",
                "target_property": item.get("constraint"),
                "target_value": value,
                "conversion": "identity",
                "render_channel": "scss-uppercase-px",
            })
    (target / "ui-source-target-matrix.json").write_text(
        json.dumps({"schema_version": "1.0", "rows": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if args.register_route:
        miniapp_root = Path(plan["target"]["miniapp_root"])
        page_path = plan["target"].get("page_path") or f"pages/{plan['target']['slug']}/index"
        subprocess.run([
            sys.executable, str(Path(__file__).resolve().parent / "register_route.py"),
            "--app-file", str(miniapp_root / "src" / "app.jsx"),
            "--package-root", plan["target"]["package_root"],
            "--page-path", page_path,
        ], check=True)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
