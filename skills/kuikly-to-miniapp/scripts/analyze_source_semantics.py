#!/usr/bin/env python3
"""Build a source-semantic analysis from collected Kuikly source artifacts.

This analyzer is intentionally conservative. It extracts evidence-backed
objects and relations that are useful for mapping, and records unresolved items
whenever regex/static heuristics cannot prove a business semantic.
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path


PARAM_RE = re.compile(
    r'(?P<source>(?:pagerData|pageData)?\.?params\.opt(?P<type>String|Int|Long|Boolean|Double|JSONObject|JSONArray)\(\s*"(?P<name>[^"]+)"(?:\s*,\s*(?P<default>[^)\n]+))?\))'
)
ATTR_FIELD_RE = re.compile(r"\b(?:var|val)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*(?P<type>[A-Za-z0-9_<>,.?]+))?\s*(?:=\s*(?P<default>[^\n]+))?")
OBSERVABLE_RE = re.compile(
    r"^(?P<indent>[ ]{0,4})(?:(?:private|internal|protected|public)\s+)?(?P<kind>var|val)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*(?P<type>[A-Za-z0-9_<>,.?]+))?[^\n]*?\b(?P<delegate>observable(?:List|Set|Map)?)\s*(?:<(?P<generic>[^>]+)>)?\s*\((?P<initial>[^)]*)\)",
    re.MULTILINE,
)
MUTABLE_FIELD_RE = re.compile(
    r"^[ ]{0,4}(?:private\s+|internal\s+|protected\s+|public\s+)?(?P<kind>var|val)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*(?P<type>[^=\n]+?))?\s*(?:=\s*(?P<initial>.+))?$",
    re.MULTILINE,
)
FUN_RE = re.compile(
    r"(?:^|\n)\s*(?P<mods>(?:(?:private|internal|protected|public|override|suspend|inline|operator)\s+)*)fun\s+(?P<receiver>[A-Za-z0-9_<>,.*? ]+\.)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\((?P<params>[^)]*)\)\s*(?::\s*(?P<returns>[^{=\n]+))?",
    re.MULTILINE,
)
GETTER_RE = re.compile(
    r"\bval\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*(?P<type>[A-Za-z0-9_<>,.?]+))?\s*get\(\)\s*=\s*(?P<expr>[^\n]+)"
)
SIMPLE_VALUE_RE = re.compile(
    r"(?m)^\s*(?:(?:private|internal|protected|public)\s+)?(?:const\s+)?val\s+"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*[^=\n]+)?=\s*(?P<expr>[^\n]+)"
)
STATIC_SYMBOL_RE = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Z0-9_]*")
LOCAL_ASSET_CALL_RE = re.compile(
    r"ImageUri\.(?P<kind>pageAssets|commonAssets)\s*\(\s*[\"'](?P<name>[^\"']+)[\"']"
)
LOCAL_ASSET_SYMBOL_CALL_RE = re.compile(
    r"ImageUri\.(?P<kind>pageAssets|commonAssets)\s*\(\s*"
    r"(?P<symbol>(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Z0-9_]*)"
)
ASSIGN_RE = re.compile(r"\b(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?P<op>=|\+=|-=|\*=|/=)")
COLLECTION_WRITE_RE = re.compile(r"\b(?P<name>[A-Za-z_][A-Za-z0-9_]*)\.(?P<op>add|addAll|clear|remove|removeAt|set|put|putAll)\s*\(")
NETWORK_RE = re.compile(r"\b(?P<call>getRequest|postRequest|postFormRequest|requestGet|requestPost|httpRequest|elegantNetWorkRequest)\s*\((?P<args>[^)]*)\)")
ROUTE_RE = re.compile(
    r"\b(?P<call>openPage|toKuiklyPage|navigateToPage|toH5Page|toNativePage|closePage|closeKuiklyPage|toH5CommonPage)\s*\((?P<args>[^)]*)\)"
    r"|\bwg\.(?P<wg>openPage|toKuiklyPage|toH5Page|toNativePage|closePage|closeKuiklyPage)\s*\((?P<wg_args>[^)]*)\)"
    # 领域路由：FriendsRouterUtil.toNewFans() / XxxRouterUtil.toYyy(...)
    r"|\b(?P<router>(?:[A-Za-z_][A-Za-z0-9_]*)?RouterUtil)\.(?P<router_method>to[A-Za-z0-9_]+|open[A-Za-z0-9_]+)\s*\((?P<router_args>[^)]*)\)"
)
STORAGE_RE = re.compile(
    r"\bwg\.(?P<operation>getStorage[A-Za-z0-9_]*|setStorage[A-Za-z0-9_]*|removeStorage[A-Za-z0-9_]*)\s*\("
)
CAPABILITY_RE = re.compile(
    r"\bwg\.(?P<operation>vibrateLong|vibrateShort|showToast|showLoading|hideLoading|"
    r"startQrScan|setWindowTitle|setNavigationBarTitle)\s*\("
)
ROUTE_HASH_CONST_RE = re.compile(
    r"\b(?P<name>ROUTE_H5_[A-Z0-9_]+|H5_ROUTE_[A-Z0-9_]+)\s*=\s*(?P<value>\"[^\"]+\"|'[^']+')"
)
MODULE_RE = re.compile(r"\b(?P<call>acquireModule|getModule)<\s*(?P<module>[A-Za-z0-9_]+)\s*>")
EVENT_BUS_RE = re.compile(r"\b(?P<call>addNotify|postNotify|wgEvent\(\)\.(?:on|emit|off))\s*\(\s*(?P<event>\"[^\"]+\"|[A-Za-z0-9_.]+)?")
UI_START_RE = re.compile(
    r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*\.)?"
    r"(?P<name>[A-Z][A-Za-z0-9_]+)\s*(?:\([^{}]*\))?\s*\{"
)
DIRECTIVE_RE = re.compile(r"\b(?P<name>vif|velseif|velse|vbind|vfor|vforIndex|vforLazy|renderList|renderLazyList)\s*(?:\((?P<args>[^)]*)\))?")
EVENT_HANDLER_RE = re.compile(
    r"\b(?P<name>on[A-Z][A-Za-z0-9_]*|click|doubleClick|longPress|pan|"
    r"touchDown|touchMove|touchUp|touchCancel|refresh|loadMore)\s*\{"
)
LIFECYCLES = {
    "created", "body", "pageDidAppear", "pageDidDisappear", "pageWillDestroy",
    "onReceivePagerEvent", "createExternalModules", "viewWillLoad", "viewDidLoad",
    "viewDidLayout", "viewWillUnload", "viewDidUnload", "viewDestroyed",
}
STANDARD_NAMES = {
    "String", "Int", "Long", "Float", "Double", "Boolean", "List", "Map",
    "Set", "Pair", "Unit", "Any", "JSONObject", "JSONArray", "ViewBuilder",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slug(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value or "unknown"))
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "unknown"


def read_text(path):
    return path.read_text(encoding="utf-8", errors="replace")


def strip_comments(text):
    output = []
    i = 0
    state = "code"
    quote = None
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if state == "code":
            if ch in {'"', "'"}:
                quote = ch
                state = "string"
                output.append(ch)
                i += 1
            elif ch == "/" and nxt == "/":
                state = "line"
                i += 2
            elif ch == "/" and nxt == "*":
                state = "block"
                i += 2
            else:
                output.append(ch)
                i += 1
        elif state == "string":
            output.append(ch)
            if ch == "\\" and i + 1 < len(text):
                output.append(text[i + 1])
                i += 2
            elif ch == quote:
                state = "code"
                i += 1
            else:
                i += 1
        elif state == "line":
            if ch == "\n":
                output.append(ch)
                state = "code"
            i += 1
        else:
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
            else:
                if ch == "\n":
                    output.append(ch)
                i += 1
    return "".join(output)


def line_at(text, index):
    return text.count("\n", 0, index) + 1


def evidence(path, text, index, note):
    return {"path": str(path), "line": line_at(text, index), "note": note}


def find_block(text, start_index):
    brace = text.find("{", start_index)
    if brace < 0:
        return ""
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[brace + 1:i]
    return text[brace + 1:]


def find_block_bounds(text, start_index):
    brace = text.find("{", start_index)
    if brace < 0:
        return start_index, start_index
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return brace, index + 1
    return brace, len(text)


def find_matching(text, start_index, opening, closing):
    depth = 0
    for index in range(start_index, len(text)):
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return index + 1
    return len(text)


def collect_class_spans(text):
    matches = list(re.finditer(
        r"\b(?:(?:data|sealed|open|abstract|internal|private|public)\s+)*class\s+"
        r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)",
        text,
    ))
    spans = []
    for index, match in enumerate(matches):
        next_class = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        cursor = match.end()
        paren = text.find("(", cursor, next_class)
        header_end = cursor
        if paren >= 0:
            header_end = find_matching(text, paren, "(", ")")
            spans.append((match.start(), header_end, match.group("name"), "constructor"))
        brace = text.find("{", header_end, next_class)
        if brace >= 0:
            _, body_end = find_block_bounds(text, brace)
            spans.append((match.start(), body_end, match.group("name"), "body"))
    return spans


def class_owner_at(spans, index, fallback):
    candidates = [
        (end - start, name)
        for start, end, name, _ in spans
        if start <= index <= end
    ]
    return min(candidates)[1] if candidates else fallback


def owner_for(path, analysis):
    source = Path(analysis.get("source_path", ""))
    return analysis.get("class_name") if path == source else path.stem


def relevant_source_paths(analysis, include_all_collected=False):
    if include_all_collected:
        return {item["path"] for item in analysis.get("source_files", [])}
    reachable_items = analysis.get("entry_reachable_source_files") or []
    if reachable_items:
        if analysis.get("source_kind") == "component":
            # 代表调用方只用于证明 Attr/Event/ref/挂载合同。Collector 会把它们放进
            # source-context 和 mounting_paths，但调用方自己的状态、路由与生命周期
            # 不能变成被转换组件的业务责任。
            reachable_items = [
                item
                for item in reachable_items
                if item.get("category") != "call-site"
                and item.get("depth") != "reverse"
                and not any(
                    edge.get("relation") == "called-by"
                    for edge in item.get("reachability_path") or []
                    if isinstance(edge, dict)
                )
            ]
        return {item["path"] for item in reachable_items}
    source_path = analysis.get("source_path")
    graph = analysis.get("dependency_graph", {})
    file_nodes = {
        node["id"]
        for node in graph.get("nodes", [])
        if isinstance(node.get("id"), str) and node["id"].endswith(".kt")
    }
    adjacency = defaultdict(list)
    reverse_call_sites = set()
    for edge_item in graph.get("edges", []):
        src = edge_item.get("from")
        dst = edge_item.get("to")
        if not src or not dst:
            continue
        if edge_item.get("relation") == "called-by" and dst == source_path and src in file_nodes:
            reverse_call_sites.add(src)
            continue
        if src in file_nodes and dst in file_nodes and edge_item.get("status") in {None, "resolved", "candidate", "confirmed"}:
            adjacency[src].append(dst)
    seen = set()
    stack = [source_path] if source_path else []
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(path for path in adjacency.get(current, []) if path not in seen)
    return seen or {item["path"] for item in analysis.get("source_files", [])}


def load_sources(analysis, include_all_collected=False):
    allowed_paths = relevant_source_paths(analysis, include_all_collected)
    if not include_all_collected and analysis.get("source_kind") == "page":
        source_path = Path(analysis.get("source_path") or "")
        parts = source_path.parts
        if "features" in parts:
            index = parts.index("features")
            feature_root = Path(*parts[: index + 2])
            # Semantic objects belong to the requested feature. External
            # framework/router/API sources remain in dependency_graph as
            # contract evidence, but their private states and helpers must not
            # masquerade as capabilities owned by this page.
            allowed_paths = {
                value
                for value in allowed_paths
                if Path(value) == feature_root or feature_root in Path(value).parents
            }
        else:
            allowed_paths = {str(source_path)}
    sources = []
    loaded = set()
    for item in analysis.get("source_files", []):
        path = Path(item["path"])
        if str(path) not in allowed_paths:
            continue
        if not path.is_file():
            continue
        raw = read_text(path)
        loaded.add(str(path))
        sources.append({"path": path, "meta": item, "text": strip_comments(raw)})
    for path_value in sorted(allowed_paths - loaded):
        path = Path(path_value)
        if not path.is_file():
            continue
        raw = read_text(path)
        sources.append({
            "path": path,
            "meta": {
                "path": str(path),
                "relative_path": str(path),
                "category": "call-site-or-graph-node",
                "reason": "present in dependency graph but not source_files",
            },
            "text": strip_comments(raw),
        })
    return sources


def collect_functions(sources):
    functions = []
    for source in sources:
        text = source["text"]
        class_spans = collect_class_spans(text)
        for match in FUN_RE.finditer(text):
            name = match.group("name")
            body_start, body_end = find_block_bounds(text, match.end())
            body = text[body_start + 1:body_end - 1] if body_end > body_start else ""
            normalized_params = re.sub(r"\s+", "", match.group("params").strip())
            declaration_line = line_at(text, match.start())
            functions.append({
                "id": (
                    f"{source['path']}:{declaration_line}::"
                    f"{source['path'].stem}.{name}({normalized_params})"
                ),
                "name": name,
                "owner": class_owner_at(class_spans, match.start(), source["path"].stem),
                "path": source["path"],
                "declaration_line": declaration_line,
                "params": match.group("params").strip(),
                "return_type": (match.group("returns") or "Unit").strip(),
                "receiver": (match.group("receiver") or "").rstrip("."),
                "modifiers": match.group("mods").split(),
                "body": body,
                "start_offset": match.start(),
                "end_offset": body_end,
                "evidence": [evidence(source["path"], text, match.start(), "function declaration")],
            })
    unique = {}
    for fun in functions:
        unique[fun["id"]] = fun
    return list(unique.values())


def collect_public_methods(functions):
    """Emit externally callable Kotlin functions as independent API contracts."""
    methods = []
    for fun in functions:
        if any(modifier in {"private", "internal", "protected"} for modifier in fun["modifiers"]):
            continue
        owner = fun["owner"]
        name = fun["name"]
        location = f"{slug(str(fun['path']))}.line_{fun['declaration_line']}"
        signature = slug(fun["params"] or "no_args")
        methods.append({
            "id": f"method.{slug(owner)}.{slug(name)}.{signature}.{location}",
            "feature_id": f"method.{slug(owner)}.{slug(name)}.{signature}.{location}",
            "name": name,
            "owner": owner,
            "receiver": fun["receiver"],
            "params": fun["params"],
            "return_type": fun["return_type"],
            "has_callback_parameter": "->" in fun["params"],
            "modifiers": fun["modifiers"],
            "evidence": fun["evidence"],
        })
    return methods


def enclosing_function(functions, path, text, index):
    candidates = []
    for fun in functions:
        if fun["path"] != path:
            continue
        start = fun.get("start_offset", 0)
        end = fun.get("end_offset", start)
        if start <= index <= end:
            candidates.append((end - start, fun))
    return sorted(candidates, key=lambda item: item[0])[0][1] if candidates else None


def extract_params(sources, analysis):
    params = {}
    framework_defaults = {
        "String": '""', "Int": "0", "Long": "0", "Boolean": "false",
        "Double": "0.0", "JSONObject": "null", "JSONArray": "null",
    }
    for source in sources:
        text = source["text"]
        for match in PARAM_RE.finditer(text):
            name = match.group("name")
            item = params.setdefault(name, {
                "id": f"param.{name}",
                "name": name,
                "type": match.group("type"),
                "nullable": match.group("type") in {"JSONObject", "JSONArray"},
                "default": (
                    match.group("default") or framework_defaults.get(match.group("type"), "framework-default")
                ).strip(),
                "owner": owner_for(source["path"], analysis),
                "read_sites": [],
                "use_sites": [],
                "providers": [],
                "status": "confirmed",
                "evidence": [],
            })
            item["read_sites"].append({"path": str(source["path"]), "line": line_at(text, match.start())})
            item["evidence"].append(evidence(source["path"], text, match.start(), match.group("source")))
    for call_site in analysis.get("call_sites", []):
        for param in params.values():
            param["providers"].append(call_site["relative_path"])
    return sorted(params.values(), key=lambda item: item["name"])


def normalize_initializer(value):
    text = str(value or "").strip()
    return re.sub(r",\s*$", "", text).strip()


def infer_kotlin_type(initial, constants):
    expression = normalize_initializer(initial)
    resolved_initial = normalize_initializer(constants.get(expression, expression))
    if re.fullmatch(r"-?\d+[lL]", resolved_initial):
        return "Long", resolved_initial
    if re.fullmatch(r"-?\d+", resolved_initial):
        return "Int", resolved_initial
    if re.fullmatch(r"-?\d+(?:\.\d+)?f", resolved_initial, re.I):
        return "Float", resolved_initial
    if re.fullmatch(r"-?\d+\.\d+", resolved_initial):
        return "Double", resolved_initial
    if resolved_initial in {"true", "false"}:
        return "Boolean", resolved_initial
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"', resolved_initial):
        return "String", resolved_initial
    if resolved_initial.startswith("wgRes."):
        return "String", resolved_initial
    if resolved_initial.startswith(("wgCommonRes.", "wgRaw.")):
        return "String", resolved_initial
    if resolved_initial.startswith(("ColorManager.", "Color(", "Color.")):
        return "Color", resolved_initial
    if resolved_initial.startswith("mutableMapOf"):
        return "MutableMap", resolved_initial
    if resolved_initial.startswith("mutableListOf"):
        return "MutableList", resolved_initial
    if resolved_initial.startswith("mutableSetOf"):
        return "MutableSet", resolved_initial
    empty_collection = re.match(r"empty(List|Set|Map)<([^>]+)>\s*\(?", resolved_initial)
    if empty_collection:
        kind, generic = empty_collection.groups()
        return f"{kind}<{generic}>", f"empty{kind}<{generic}>()"
    constructor = re.match(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(", resolved_initial)
    if constructor:
        return constructor.group(1).split(".")[-1], resolved_initial
    enum_member = re.fullmatch(
        r"([A-Za-z_][A-Za-z0-9_.]*)\.[A-Z][A-Z0-9_]*(?:\.value)?",
        resolved_initial,
    )
    if enum_member:
        return "String" if resolved_initial.endswith(".value") else enum_member.group(1).split(".")[-1], resolved_initial
    generic_constructor = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*<(.+)>\s*\(", resolved_initial)
    if generic_constructor:
        return f"{generic_constructor.group(1)}<{generic_constructor.group(2)}>", resolved_initial
    return "unknown", resolved_initial


def extract_state(sources, analysis, functions):
    state = {}
    constants = {}
    for source in sources:
        for match in re.finditer(
            r"\b(?:const\s+)?val\s+([A-Z][A-Z0-9_]*)\s*(?::[^=\n]+)?=\s*([^\n]+)",
            source["text"],
        ):
            constants[match.group(1)] = normalize_initializer(match.group(2))
    for source in sources:
        text = source["text"]
        class_spans = collect_class_spans(text)
        fallback_owner = owner_for(source["path"], analysis)
        for match in OBSERVABLE_RE.finditer(text):
            if enclosing_function(functions, source["path"], text, match.start()):
                continue
            name = match.group("name")
            owner = class_owner_at(class_spans, match.start(), fallback_owner)
            initial = normalize_initializer(match.group("initial")) or "framework-default"
            typ = match.group("type") or match.group("generic") or "unknown"
            if typ == "unknown":
                typ, initial = infer_kotlin_type(initial, constants)
            identifier = f"state.{owner}.{name}"
            state[identifier] = {
                "id": identifier,
                "name": name,
                "owner": owner,
                "kind": match.group("delegate"),
                "type": typ.strip(),
                "nullable": "?" in typ,
                "initial_value": initial,
                "declaration_phase": "property-initializer",
                "write_sites": [],
                "read_sites": [],
                "scope": "page-or-component",
                "status": "confirmed",
                "evidence": [evidence(source["path"], text, match.start(), "observable declaration")],
            }
        for match in MUTABLE_FIELD_RE.finditer(text):
            if enclosing_function(functions, source["path"], text, match.start()):
                continue
            name = match.group("name")
            owner = class_owner_at(class_spans, match.start(), fallback_owner)
            identifier = f"state.{owner}.{name}"
            if identifier in state or name in STANDARD_NAMES:
                continue
            initial = normalize_initializer(match.group("initial"))
            if not initial and re.search(r"^\s*(?:get|set)\s*\(", text[match.end():match.end() + 240], re.MULTILINE):
                initial = "custom-accessor"
            if not initial and match.group("kind") == "val":
                continue
            typ = (match.group("type") or "unknown").strip().rstrip(",").strip()
            # Primary-constructor properties are initialized by their required
            # constructor argument even when there is no '=' expression.
            if not initial and typ != "unknown" and re.search(
                rf"(?:class|data\s+class)\s+{re.escape(owner)}\s*\([^)]*\b{re.escape(name)}\s*:",
                text,
                re.S,
            ):
                initial = "required-constructor-argument"
            if typ == "unknown":
                typ, initial = infer_kotlin_type(initial, constants)
            state[identifier] = {
                "id": identifier,
                "name": name,
                "owner": owner,
                "kind": "mutable-field" if match.group("kind") == "var" else "value-field",
                "type": typ,
                "nullable": "?" in (match.group("type") or ""),
                "initial_value": initial or "unresolved",
                "declaration_phase": "property-initializer",
                "write_sites": [],
                "read_sites": [],
                "scope": "owner-local",
                "status": "candidate",
                "evidence": [evidence(source["path"], text, match.start(), "field declaration")],
            }
    by_name = defaultdict(list)
    for item in state.values():
        by_name[item["name"]].append(item)
    for source in sources:
        text = source["text"]
        class_spans = collect_class_spans(text)
        fallback_owner = owner_for(source["path"], analysis)
        for match in ASSIGN_RE.finditer(text):
            name = match.group("name")
            for item in by_name.get(name, []):
                if item["owner"] == class_owner_at(class_spans, match.start(), fallback_owner):
                    item["write_sites"].append({"path": str(source["path"]), "line": line_at(text, match.start()), "op": match.group("op")})
        for match in COLLECTION_WRITE_RE.finditer(text):
            name = match.group("name")
            for item in by_name.get(name, []):
                if item["owner"] == class_owner_at(class_spans, match.start(), fallback_owner):
                    item["write_sites"].append({"path": str(source["path"]), "line": line_at(text, match.start()), "op": match.group("op")})
        for name, items in by_name.items():
            for read in re.finditer(rf"\b{re.escape(name)}\b", text):
                for item in items:
                    if item["owner"] == class_owner_at(class_spans, read.start(), fallback_owner):
                        item["read_sites"].append({"path": str(source["path"]), "line": line_at(text, read.start())})
    return sorted(state.values(), key=lambda item: item["id"])


def state_dependencies(expr, state_names):
    return sorted(name for name in state_names if re.search(rf"\b{re.escape(name)}\b", expr))


def semantic_witnesses(body):
    """Extract cheap, high-signal witnesses for collection-transform parity checks."""
    operations = sorted(set(re.findall(
        r"\.(filter|filterNot|sortedBy|sortBy|groupBy|distinctBy|distinct)\b", body
    )))
    witnesses = []
    for collection_match in re.finditer(
        r"\.(?:filter|filterNot|any|all|none)\s*\{(?P<body>[^}]*)\}", body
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
            r"(?:it|item|value|friend)\.([A-Za-z_][A-Za-z0-9_]*)", body
        )
    }
    for alias, field in aliases.items():
        if re.search(rf"\b{re.escape(alias)}\s*\[\s*0\s*\]", body):
            witnesses.append({"kind": "first-character", "field": field})
    for match in re.finditer(
        r"\.(?:sortedBy|sortBy)\s*\{[^}]*?\.([A-Za-z_][A-Za-z0-9_]*)", body
    ):
        witnesses.append({"kind": "sort-field", "field": match.group(1)})
    unique = {json.dumps(item, sort_keys=True): item for item in witnesses}
    return {
        "collection_operations": operations,
        "witnesses": list(unique.values()),
        "requires_target_check": bool(unique) and (
            len(operations) >= 2
            or "groupBy" in operations
            or any(item["kind"] == "first-character" for item in unique.values())
        ),
    }


def extract_computed(sources, functions, state_items):
    state_names = {item["name"] for item in state_items}
    computed = []
    for source in sources:
        text = source["text"]
        for match in GETTER_RE.finditer(text):
            expr = match.group("expr").strip()
            deps = state_dependencies(expr, state_names)
            computed.append({
                "id": (
                    f"computed.{source['path'].stem}.{match.group('name')}."
                    f"{slug(str(source['path']))}.line_{line_at(text, match.start())}"
                ),
                "name": match.group("name"),
                "owner": source["path"].stem,
                "type": (match.group("type") or "unknown").strip(),
                "expression": expr,
                "direct_dependencies": deps,
                "transitive_dependencies": deps,
                "consumers": [],
                "cached": False,
                "has_side_effects": False,
                "status": "confirmed" if deps else "unresolved",
                "evidence": [evidence(source["path"], text, match.start(), "getter computed")],
            })
    for fun in functions:
        if not (fun["name"].startswith(("is", "get", "show", "has", "can")) or any(token in fun["body"] for token in (".filter", ".map", ".sorted", ".groupBy"))):
            continue
        deps = state_dependencies(fun["body"], state_names)
        if not deps:
            continue
        has_side_effects = bool(
            ASSIGN_RE.search(fun["body"])
            or COLLECTION_WRITE_RE.search(fun["body"])
            or NETWORK_RE.search(fun["body"])
            or ROUTE_RE.search(fun["body"])
            or EVENT_BUS_RE.search(fun["body"])
            or STORAGE_RE.search(fun["body"])
            or CAPABILITY_RE.search(fun["body"])
        )
        if has_side_effects:
            continue
        computed.append({
            "id": (
                f"computed.{fun['owner']}.{fun['name']}."
                f"{slug(fun['params'] or 'no_args')}.{slug(str(fun['path']))}."
                f"line_{fun['declaration_line']}"
            ),
            "name": fun["name"],
            "owner": fun["owner"],
            "type": fun["return_type"],
            "expression": "function-body",
            "direct_dependencies": deps,
            "transitive_dependencies": deps,
            "consumers": [],
            "cached": False,
            "has_side_effects": False,
            "status": "confirmed",
            "semantic_transform": semantic_witnesses(fun["body"]),
            "evidence": fun["evidence"],
        })
    return list({item["id"]: item for item in computed}.values())


def extract_actions_and_lifecycle(functions, state_items):
    state_names = {item["name"] for item in state_items}
    lifecycles = []
    actions = []
    edges = []
    function_names = {fun["name"] for fun in functions}
    for fun in functions:
        reads = state_dependencies(fun["body"], state_names)
        writes = sorted({m.group("name") for m in ASSIGN_RE.finditer(fun["body"]) if m.group("name") in state_names})
        calls = sorted(name for name in function_names if name != fun["name"] and re.search(rf"\b{re.escape(name)}\s*\(", fun["body"]))
        item = {
            "id": f"{'lifecycle' if fun['name'] in LIFECYCLES else 'action'}.{fun['owner']}.{fun['name']}",
            "name": fun["name"],
            "owner": fun["owner"],
            "params": fun["params"],
            "return_type": fun["return_type"],
            "phase": fun["name"] if fun["name"] in LIFECYCLES else "callable",
            "repeatability": "repeatable" if fun["name"] in {"pageDidAppear", "pageDidDisappear", "viewDidLayout"} else "once-or-callback",
            "reads_state": reads,
            "writes_state": writes,
            "calls": calls,
            "has_super_call": bool(re.search(r"\bsuper\.", fun["body"])),
            "cleanup_pair": "pageWillDestroy/viewDestroyed" if fun["name"] in {"created", "viewDidLoad", "viewWillLoad"} else "unresolved",
            "semantic_transform": semantic_witnesses(fun["body"]),
            "evidence": fun["evidence"],
        }
        for state in reads:
            edges.append(edge(item["id"], f"state.*.{state}", "reads", fun["evidence"][0], "confirmed"))
        for state in writes:
            edges.append(edge(item["id"], f"state.*.{state}", "writes", fun["evidence"][0], "confirmed"))
        for call in calls:
            edges.append(edge(item["id"], f"action.*.{call}", "calls", fun["evidence"][0], "confirmed"))
        if fun["name"] in LIFECYCLES:
            lifecycles.append(item)
        else:
            actions.append(item)
    return lifecycles, actions, edges


def edge(src, dst, relation, ev, status="confirmed", condition="always"):
    return {"from": src, "to": dst, "relation": relation, "condition": condition, "status": status, "source_location": ev}


def extract_requests(sources, functions, state_items):
    requests = []
    edges = []
    state_names = {item["name"] for item in state_items}
    for source in sources:
        text = source["text"]
        for match in NETWORK_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            body = fun["body"] if fun else text[max(0, match.start() - 300): match.end() + 800]
            call = match.group("call")
            args = match.group("args").strip()
            url = args.split(",", 1)[0].strip() if args else "unresolved"
            method = "GET" if "get" in call.lower() else "POST" if "post" in call.lower() else "unresolved"
            ev = evidence(source["path"], text, match.start(), "network call")
            req_id = f"request.{source['path'].stem}.{line_at(text, match.start())}.{call}"
            writes = sorted({m.group("name") for m in ASSIGN_RE.finditer(body) if m.group("name") in state_names})
            has_finally = "finally" in body
            requests.append({
                "id": req_id,
                "triggered_by": [fun["name"]] if fun else ["unresolved"],
                "transport": method,
                "url": url or "unresolved",
                "params": extract_request_params(body),
                "response_type": infer_response_type(body),
                "before": state_writes_near(body, state_names, before=True),
                "branches": {
                    "success": branch_hits(body, ("success", "onSuccess", "data")),
                    "business_failure": branch_hits(body, ("errcode", "errorCode", "message", "msg", "fail")),
                    "network_failure": branch_hits(body, ("catch", "onFailure", "Exception", "Throwable")),
                    "timeout": branch_hits(body, ("timeout", "Timeout")),
                    "auth": branch_hits(body, ("401", "auth", "login", "token")),
                    "cancel_or_stale": branch_hits(body, ("cancel", "stale", "requestId", "isDestroyed")),
                },
                "settle": (
                    state_writes_near(body, state_names, before=False)
                    if has_finally or "loading" in body
                    else ["not-present-in-source"]
                ),
                "state_writes": writes,
                "evidence": [ev],
                "status": "confirmed",
            })
            if fun:
                edges.append(edge(f"action.{fun['owner']}.{fun['name']}", req_id, "requests", ev))
            for state in writes:
                edges.append(edge(req_id, f"state.*.{state}", "writes", ev, condition="request branch"))
    return requests, edges


def extract_request_params(body):
    params = []
    for method in ("urlParams", "bodyParams", "params", "param"):
        for match in re.finditer(rf"\b{method}\s*\(([^)]*)\)", body):
            params.append({"source": method, "expression": match.group(1).strip()})
    return params


def infer_response_type(body):
    match = re.search(r"\.send\s*<\s*([A-Za-z0-9_<>.]+)\s*>", body)
    return match.group(1) if match else "unresolved"


def branch_hits(body, tokens):
    hits = []
    for token in tokens:
        if token in body:
            hits.append(token)
    return hits or ["not-handled-explicitly-in-source"]


def state_writes_near(body, state_names, before):
    writes = []
    segment = body[: max(0, len(body) // 2)] if before else body[max(0, len(body) // 2):]
    for match in ASSIGN_RE.finditer(segment):
        if match.group("name") in state_names:
            writes.append(f"{match.group('name')} {match.group('op')}")
    return sorted(set(writes))


def extract_event_body_contract(body, state_names):
    writes = sorted({
        match.group("name")
        for match in ASSIGN_RE.finditer(body)
        if match.group("name") in state_names
    })
    callbacks = sorted(set(re.findall(
        r"\b([A-Za-z_][A-Za-z0-9_.]*)\s*\?\.\s*invoke\s*\(",
        body,
    )))
    ignored = {
        "if", "when", "let", "also", "apply", "run", "with", "invoke",
        "setTimeout", "attr", "event", "text", "color", "width", "height",
    }
    calls = []
    for name in re.findall(r"\b([A-Za-z_][A-Za-z0-9_.]*)\s*\(", body):
        leaf = name.split(".")[-1]
        if leaf in ignored or leaf[0].isupper():
            continue
        if name not in calls:
            calls.append(name)
    actions = [f"write-state:{name}" for name in writes]
    actions.extend(f"emit-callback:{name}" for name in callbacks)
    actions.extend(f"call:{name}" for name in calls if name not in callbacks)
    results = [f"state-updated:{name}" for name in writes]
    results.extend(f"callback-emitted:{name}" for name in callbacks)
    results.extend(
        f"navigation-or-effect:{name}"
        for name in calls
        if re.search(r"(Router|navigate|open|close|show|hide|track|to[A-Z])", name)
    )
    guards = [
        re.sub(r"\s+", " ", line.strip())
        for line in body.splitlines()
        if re.search(r"\b(if|when|return)\b", line)
    ]
    return actions, results, guards


def extract_ui_and_lists(sources, functions, state_items):
    """Extract UI tree + lists.

    Critical: track brace *depth*, do not pop the UI stack on every `}`.
    Kotlin DSL nests `attr { }` / `event { }` inside `View { }` — naive
    per-`}` pops flattened the tree into sibling roots (empty children),
    which erased visual hierarchy and starved Gate B of visual source_ids.
    """
    state_names = {item["name"] for item in state_items}
    roots = []
    lists = []
    events = []
    edges = []
    visual_constraints = []
    node_counter = 0
    nested_children = 0
    for source in sources:
        text = source["text"]
        stack = []
        attr_scopes = []
        depth = 0
        source_offset = 0
        for line_number, raw_line in enumerate(text.splitlines(keepends=True), 1):
            line = raw_line.rstrip("\r\n")
            start = UI_START_RE.match(line)
            if start:
                node_counter += 1
                component = start.group("name")
                node_id = f"ui.{source['path'].stem}.{node_counter}"
                reads = sorted(name for name in state_names if re.search(rf"\b{re.escape(name)}\b", line))
                node = {
                    "id": node_id,
                    "component": component,
                    "owner": source["path"].stem,
                    "source_location": {"path": str(source["path"]), "line": line_number},
                    "parent": stack[-1]["id"] if stack else None,
                    "children": [],
                    "attr_inputs": [],
                    "conditions": [],
                    "content_inputs": [],
                    "state_reads": reads,
                    "events": [],
                    "ref": None,
                    "status": "confirmed",
                    "_open_depth": depth,
                }
                if stack:
                    stack[-1]["children"].append(node)
                    nested_children += 1
                else:
                    roots.append(node)
                stack.append(node)
                for state in reads:
                    edges.append(edge(node_id, f"state.*.{state}", "reads", node["source_location"]))
                # Business ComposeView / page-level modules become visual constraints.
                if component not in {"View", "Text", "Image", "List", "Scroller", "Hover", "Input", "TextArea"}:
                    visual_constraints.append({
                        "id": f"visual.{source['path'].stem}.{component}.{line_number}",
                        "component": component,
                        "owner": source["path"].stem,
                        "constraint": "compose-view-presence",
                        "evidence": [{"path": str(source["path"]), "line": line_number}],
                        "ui_node": node_id,
                    })
            if stack and re.search(r"\battr\s*\{", line):
                attr_scopes.append({"node": stack[-1], "open_depth": depth})
            if attr_scopes and not re.search(r"\battr\s*\{", line):
                assignment = re.search(
                    r"^\s*(?:this\.)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.+?)\s*$",
                    line,
                )
                if assignment and not assignment.group("value").startswith("="):
                    attr_scopes[-1]["node"]["attr_inputs"].append({
                        "name": assignment.group("name"),
                        "expression": assignment.group("value")[:160],
                        "line": line_number,
                    })
            directive = DIRECTIVE_RE.search(line)
            if directive and stack:
                stack[-1]["conditions"].append({"directive": directive.group("name"), "expression": directive.group("args") or "", "line": line_number})
                if directive.group("name") in {"vfor", "vforIndex", "vforLazy", "renderList", "renderLazyList"}:
                    lists.append({
                        "id": f"list.{source['path'].stem}.{line_number}",
                        "container": stack[-1]["id"],
                        "directive": directive.group("name"),
                        "source": directive.group("args") or "unresolved",
                        "item_type": "unresolved",
                        "key": (
                            "index-order-in-source"
                            if directive.group("name") in {"vfor", "vforIndex", "renderList"}
                            else "unresolved"
                        ),
                        "refresh": (
                            "not-present-in-source"
                            if directive.group("name") in {"vfor", "vforIndex"}
                            else "unresolved"
                        ),
                        "pagination": (
                            "not-present-in-source"
                            if directive.group("name") in {"vfor", "vforIndex"}
                            else "unresolved"
                        ),
                        "data_chain": [],
                        "row_component": stack[-1]["component"],
                        "evidence": [{"path": str(source["path"]), "line": line_number}],
                    })
            handler = EVENT_HANDLER_RE.search(line)
            if handler and stack:
                event_body = find_block(text, source_offset + handler.start())
                actions, observable_results, guards = extract_event_body_contract(
                    event_body, state_names
                )
                event_item = {
                    "id": f"event.{source['path'].stem}.{line_number}.{handler.group('name')}",
                    "source_node": stack[-1]["id"],
                    "event_name": handler.group("name"),
                    "payload_type": (
                        "none"
                        if handler.group("name") in {
                            "click", "doubleClick", "longPress",
                            "touchDown", "touchUp", "touchCancel",
                        }
                        else "event-payload"
                    ),
                    "handler": "inline-or-closure",
                    "guards": guards,
                    "actions": actions,
                    "side_effects": observable_results,
                    "observable_results": observable_results,
                    "source_review": {
                        "status": "structured-confirmed",
                        "method": "balanced event body extraction",
                    },
                    "evidence": [{"path": str(source["path"]), "line": line_number}],
                }
                stack[-1]["events"].append(event_item["id"])
                events.append(event_item)
                edges.append(edge(stack[-1]["id"], event_item["id"], "emits", event_item["evidence"][0], condition="user-event"))
            # Scan attr-style geometry for visual constraints while inside a UI node.
            if stack:
                for content_kind, content_re in (
                    ("text", re.compile(r"\btext\s*\((?P<value>[^)]*)\)")),
                    ("image", re.compile(r"\b(?:src|image|imageUri)\s*\((?P<value>[^)]*)\)")),
                ):
                    for content_match in content_re.finditer(line):
                        stack[-1]["content_inputs"].append({
                            "kind": content_kind,
                            "expression": content_match.group("value").strip()[:160],
                            "line": line_number,
                        })
                image_assignment = re.search(
                    r"^\s*(?P<name>url|commonAssetPath|pageAssetPath|iconName)\s*=\s*(?P<value>.+?)\s*$",
                    line,
                )
                image_call = re.search(
                    r"\b(?P<name>iconName|commonAssetPath|pageAssetPath)\s*\((?P<value>[^)]*)\)",
                    line,
                )
                image_input = image_assignment or image_call
                if image_input:
                    stack[-1]["content_inputs"].append({
                        "kind": "image",
                        "attribute": image_input.group("name"),
                        "expression": image_input.group("value").strip()[:160],
                        "line": line_number,
                    })
                for attr_name, attr_re in (
                    ("backgroundColor", re.compile(r"\bbackgroundColor\s*\(([^)]*)\)")),
                    ("color", re.compile(r"(?<!background)\bcolor\s*\(([^)]*)\)")),
                    # Geometry may be a literal, a local calculation (cellSize), or a
                    # runtime expression (ctx.flexNode.styleWidth).  Restricting these
                    # patterns to numeric literals made Gate A report a false-complete
                    # visual inventory for responsive components and their demos.
                    ("fontSize", re.compile(r"\bfontSize\s*\(([^)]*)\)")),
                    ("lineHeight", re.compile(r"\blineHeight\s*\(([^)]*)\)")),
                    ("fontWeight", re.compile(r"\bfontWeight\s*\(([^)]*)\)")),
                    ("borderRadius", re.compile(r"\bborderRadius\s*\(([^)]*)\)")),
                    ("size", re.compile(r"\bsize\s*\(([^)]*)\)")),
                    ("height", re.compile(r"\b(?:minHeight|maxHeight|height)\s*\(([^)]*)\)")),
                    ("width", re.compile(r"\b(?:minWidth|maxWidth|width)\s*\(([^)]*)\)")),
                    ("flex", re.compile(r"\bflex\s*\(([^)]*)\)")),
                    ("flexDirection", re.compile(r"\bflexDirection(?:[A-Z][A-Za-z]*)?\s*\(([^)]*)\)")),
                    ("flexWrap", re.compile(r"\bflexWrap\s*\(([^)]*)\)")),
                    ("padding", re.compile(r"\bpadding(?:Left|Right|Top|Bottom)?\s*\(([^)]*)\)")),
                    ("margin", re.compile(r"\bmargin(?:Left|Right|Top|Bottom)?\s*\(([^)]*)\)")),
                    ("alignItems", re.compile(r"\balignItems(?:[A-Z][A-Za-z]*)?\s*\(([^)]*)\)")),
                    ("justifyContent", re.compile(r"\bjustifyContent(?:[A-Z][A-Za-z]*)?\s*\(([^)]*)\)")),
                    ("allCenter", re.compile(r"\ballCenter\s*\(([^)]*)\)")),
                    ("textAlign", re.compile(r"\btextAlign(?:[A-Z][A-Za-z]*)?\s*\(([^)]*)\)")),
                    ("lines", re.compile(r"\blines\s*\(([^)]*)\)")),
                    ("position", re.compile(r"\b(?:absolutePosition|positionAbsolute)\s*\(([^)]*)\)")),
                    ("border", re.compile(r"\bborder(?:Top|Right|Bottom|Left)?\s*\(([^)]*)\)")),
                    ("opacity", re.compile(r"\bopacity\s*\(([^)]*)\)")),
                ):
                    for attr_match in attr_re.finditer(line):
                        visual_constraints.append({
                            "id": (
                                f"visual.{stack[-1]['id']}.{attr_name}."
                                f"{line_number}.{attr_match.start()}"
                            ),
                            "component": stack[-1]["component"],
                            "owner": stack[-1]["owner"],
                            "constraint": attr_name,
                            "expression": attr_match.group(0).strip()[:160],
                            "evidence": [{"path": str(source["path"]), "line": line_number}],
                            "ui_node": stack[-1]["id"],
                        })
            depth += line.count("{") - line.count("}")
            while attr_scopes and depth <= attr_scopes[-1]["open_depth"]:
                attr_scopes.pop()
            while stack and depth <= stack[-1]["_open_depth"]:
                finished = stack.pop()
                finished.pop("_open_depth", None)
            source_offset += len(raw_line)
        while stack:
            finished = stack.pop()
            finished.pop("_open_depth", None)

    status = "complete-tree" if nested_children > 0 else "candidate-tree"
    return (
        {"roots": roots, "status": status, "nested_child_count": nested_children},
        lists,
        events,
        edges,
        visual_constraints,
    )


def build_asset_symbol_table(sources):
    """Collect uniquely-resolved Kotlin value/getter expressions by terminal symbol."""
    candidates = defaultdict(set)
    for source in sources:
        text = strip_comments(source["text"])
        for pattern in (GETTER_RE, SIMPLE_VALUE_RE):
            for match in pattern.finditer(text):
                candidates[match.group("name")].add(match.group("expr").strip())
    return {
        name: next(iter(values))
        for name, values in candidates.items()
        if len(values) == 1
    }


def resolve_asset_expression(expression, symbols, max_depth=6):
    current = str(expression or "unresolved").strip()
    chain = []
    seen = set()
    for _ in range(max_depth):
        if not STATIC_SYMBOL_RE.fullmatch(current):
            break
        symbol = current.rsplit(".", 1)[-1]
        if symbol in seen or symbol not in symbols:
            break
        seen.add(symbol)
        chain.append(symbol)
        current = symbols[symbol].strip()
    return current, chain


def collector_asset_matches(collector_assets):
    index = defaultdict(set)
    for item in collector_assets or []:
        if not isinstance(item, dict):
            continue
        reference = str(item.get("reference") or "")
        for value in item.get("matches") or []:
            path = value.get("path") if isinstance(value, dict) else value
            if path:
                index[reference].add(str(path))
    return index


def build_visual_content_inventories(view_tree, sources=None, collector_assets=None):
    """Project visible media/copy from the confirmed UI tree.

    These are source inventories, not target decisions. Expressions remain verbatim so
    later mapping can resolve wgRes, pageAssets, CDN and dynamic branches without guessing.
    """
    assets = []
    symbols = build_asset_symbol_table(sources or [])
    local_matches = collector_asset_matches(collector_assets)
    copy_matrix = []
    stack = list((view_tree or {}).get("roots") or [])
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        stack.extend(node.get("children") or [])
        node_id = str(node.get("id") or "ui.unknown")
        component = str(node.get("component") or "")
        location = node.get("source_location") or {}
        conditions = node.get("conditions") or []
        inputs = node.get("content_inputs") or []
        image_inputs = [item for item in inputs if item.get("kind") == "image"]
        text_inputs = [item for item in inputs if item.get("kind") == "text"]

        if component.lower() in {"image", "wgimage", "icon", "pag", "apng", "video"}:
            if not image_inputs:
                image_inputs = [{"expression": "unresolved", "line": location.get("line")}]
            for index, item in enumerate(image_inputs):
                expression = str(item.get("expression") or "unresolved")
                attribute = str(item.get("attribute") or "")
                resolved_expression, resolution_chain = resolve_asset_expression(
                    expression, symbols
                )
                lowered = resolved_expression.lower()
                if "http://" in lowered or "https://" in lowered:
                    kind = "cdn"
                elif attribute == "pageAssetPath" or "pageassets" in lowered or "page_assets" in lowered:
                    kind = "page_assets"
                elif attribute == "commonAssetPath" or "commonassets" in lowered or "common_assets" in lowered:
                    kind = "common_assets"
                elif attribute == "iconName" or component.lower() == "icon" or "iconunicode" in lowered:
                    kind = "iconfont"
                elif component.lower() in {"pag", "apng"}:
                    kind = component.lower()
                else:
                    kind = "other"
                asset_call = LOCAL_ASSET_CALL_RE.search(resolved_expression)
                asset_name = asset_call.group("name") if asset_call else None
                if asset_call:
                    kind = "page_assets" if asset_call.group("kind") == "pageAssets" else "common_assets"
                symbolic_call = LOCAL_ASSET_SYMBOL_CALL_RE.search(resolved_expression)
                if not asset_name and symbolic_call:
                    argument, argument_chain = resolve_asset_expression(
                        symbolic_call.group("symbol"), symbols
                    )
                    resolution_chain.extend(argument_chain)
                    literal = re.fullmatch(r"[\"']([^\"']+)[\"']", argument)
                    if literal:
                        asset_name = literal.group(1)
                        resolved_expression = resolved_expression.replace(
                            symbolic_call.group("symbol"), argument, 1
                        )
                    kind = (
                        "page_assets" if symbolic_call.group("kind") == "pageAssets"
                        else "common_assets"
                    )
                if not asset_name and attribute in {"pageAssetPath", "commonAssetPath"}:
                    literal = re.fullmatch(r"[\"']([^\"']+)[\"']", resolved_expression)
                    asset_name = literal.group(1) if literal else None
                # Helper parameter forwarding: resolve every literal supplied
                # to the parameter at reachable call sites. This retains an
                # atomic inventory entry per real local asset instead of
                # treating ImageUri.pageAssets(imagePath) as unknowable.
                dynamic_parameter_assets = []
                dynamic_match = re.search(
                    r"ImageUri\.(pageAssets|commonAssets)\s*\(\s*([a-z_][A-Za-z0-9_]*)\s*\)?",
                    resolved_expression,
                )
                if not asset_name and dynamic_match:
                    parameter_name = dynamic_match.group(2)
                    for source in sources or []:
                        for literal_match in re.finditer(
                            rf"\b{re.escape(parameter_name)}\s*=\s*[\"']([^\"']+)[\"']",
                            source["text"],
                        ):
                            dynamic_parameter_assets.append(literal_match.group(1))
                    dynamic_parameter_assets = sorted(set(dynamic_parameter_assets))
                    if len(dynamic_parameter_assets) == 1:
                        asset_name = dynamic_parameter_assets[0]
                    if dynamic_parameter_assets:
                        kind = "page_assets" if dynamic_match.group(1) == "pageAssets" else "common_assets"
                matches = sorted(local_matches.get(asset_name, set())) if asset_name else []
                local_path = matches[0] if len(matches) == 1 else None
                unresolved_static_symbol = (
                    kind == "other" and bool(STATIC_SYMBOL_RE.fullmatch(resolved_expression))
                )
                local_resolution_missing = kind in {"page_assets", "common_assets"} and not local_path
                status = (
                    "source-review-required"
                    if expression == "unresolved" or unresolved_static_symbol or local_resolution_missing
                    else "source-resolved"
                )
                assets.append({
                    "source_id": f"asset.{node_id}.{index}",
                    "ui_node": node_id,
                    "asset_kind": kind,
                    "source_ref": expression,
                    "resolved_source_ref": resolved_expression,
                    "resolution_chain": resolution_chain,
                    "asset_name": asset_name,
                    "source_attribute": attribute or None,
                    "component": component,
                    "local_path": local_path,
                    "local_copy_required": kind in {"page_assets", "common_assets"},
                    "conditions": conditions,
                    "status": status,
                    "source_evidence": [{
                        "path": location.get("path"),
                        "line": item.get("line") or location.get("line"),
                    }],
                })
                if len(dynamic_parameter_assets) > 1:
                    base = assets.pop()
                    for dynamic_index, dynamic_name in enumerate(dynamic_parameter_assets):
                        dynamic_matches = sorted(local_matches.get(dynamic_name, set()))
                        dynamic_path = dynamic_matches[0] if len(dynamic_matches) == 1 else None
                        next_asset = dict(base)
                        next_asset.update({
                            "source_id": f"asset.{node_id}.{index}.{dynamic_index}",
                            "resolved_source_ref": resolved_expression.replace(
                                dynamic_match.group(2), f'"{dynamic_name}"', 1
                            ),
                            "resolution_chain": resolution_chain + [
                                f"parameter:{dynamic_match.group(2)}={dynamic_name}"
                            ],
                            "asset_name": dynamic_name,
                            "local_path": dynamic_path,
                            "status": "source-resolved" if dynamic_path else "source-review-required",
                        })
                        assets.append(next_asset)

        if component.lower() in {"text", "richtext", "link"} or text_inputs:
            branches = []
            for item in text_inputs:
                branches.append({
                    "condition": conditions or ["always"],
                    "text": str(item.get("expression") or '""'),
                    "color": "from-visual-constraints",
                    "attached_ui": [],
                    "source_line": item.get("line") or location.get("line"),
                })
            if not branches:
                branches.append({
                    "condition": conditions or ["always"],
                    "text": '""',
                    "color": "from-visual-constraints",
                    "attached_ui": [],
                    "source_line": location.get("line"),
                })
            copy_matrix.append({
                "source_id": f"copy.{node_id}",
                "ui_node": node_id,
                "owner": node.get("owner"),
                "branches": branches,
                "default_branch_present": not bool(conditions),
                "status": "source-review-required" if conditions else "source-resolved",
                "source_evidence": [{
                    "path": location.get("path"),
                    "line": location.get("line"),
                }],
            })
    return assets, copy_matrix


def extract_routes_modules_events(sources, functions):
    routes = []
    modules = []
    bus_events = []
    effects = []
    storage = []
    edges = []
    hash_constants = {}
    for source in sources:
        text = source["text"]
        for match in ROUTE_HASH_CONST_RE.finditer(text):
            hash_constants[match.group("name")] = match.group("value").strip("\"'")
        for match in ROUTE_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            route_id = f"route.{source['path'].stem}.{line_at(text, match.start())}"
            ev = evidence(source["path"], text, match.start(), "route call")
            if match.groupdict().get("router"):
                helper = f"{match.group('router')}.{match.group('router_method')}"
                destination = (match.group("router_args") or "").strip() or "unresolved"
                # 尝试用同文件 ROUTE_H5_* 常量补全 destination，供 mapping target_contract 使用。
                for const_name, const_val in hash_constants.items():
                    method = match.group("router_method") or ""
                    hint = method.replace("to", "", 1)
                    if hint and hint.lower() in const_name.lower().replace("_", ""):
                        destination = const_val
                        break
            else:
                helper = match.group("call") or f"wg.{match.group('wg')}"
                destination = (match.group("args") or match.group("wg_args") or "unresolved").strip()
            raw_args = (
                match.groupdict().get("router_args")
                or match.groupdict().get("args")
                or match.groupdict().get("wg_args")
                or ""
            )
            destination_match = re.search(
                r"(?:pageHash|pageId|url|route)\s*=\s*([^,\n]+)",
                raw_args,
            )
            if destination_match:
                destination = destination_match.group(1)
            if destination == "unresolved" and "RouterUtil." in str(helper):
                destination = f"helper-contract:{helper}"
            helper_lower = str(helper or "").lower()
            navigation_mode = (
                "navigateBack"
                if "close" in helper_lower
                else "navigateTo"
            )
            if navigation_mode == "navigateBack" and destination == "unresolved":
                # A close operation targets the current stack, not a named page.
                destination = "current-page-stack"
            params = [
                {"name": name, "expression": value.strip()}
                for name, value in re.findall(
                    r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^,\n]+)",
                    raw_args,
                )
                if name not in {"pageHash", "pageId", "url", "route"}
            ]
            routes.append({
                "id": route_id,
                "trigger": fun["name"] if fun else "unresolved",
                "helper": helper,
                "destination": destination,
                "params": params,
                "navigation_mode": navigation_mode,
                "callback_or_close_result": (
                    "callback-present"
                    if re.search(r"\b(callback|onResult|resultCallback)\b", raw_args)
                    else "none-in-source"
                ),
                "evidence": [ev],
            })
            if fun:
                edges.append(edge(f"action.{fun['owner']}.{fun['name']}", route_id, "navigates", ev))
        for match in MODULE_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            module_id = f"module.{match.group('module')}"
            ev = evidence(source["path"], text, match.start(), "module acquisition")
            nearby = text[match.end():match.end() + 240]
            module_name = match.group("module")
            close_method = re.search(r"\.\s*(closePage|closeKuiklyPage)\s*\(", nearby)
            is_router_close = module_name == "RouterModule" and bool(close_method)
            modules.append({
                "id": module_id,
                "name": module_name,
                "method": close_method.group(1) if is_router_close else "unresolved",
                "purpose": "navigate back from current page" if is_router_close else "unresolved",
                "input": [],
                "output": "none-in-source" if is_router_close else "unresolved",
                "permission_failure_cancel": "not-required" if is_router_close else "unresolved",
                "platform_difference": "map to Taro.navigateBack" if is_router_close else "unresolved",
                "evidence": [ev],
            })
            if fun:
                edges.append(edge(f"action.{fun['owner']}.{fun['name']}", module_id, "acquires-module", ev))
        for match in EVENT_BUS_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            event_id = f"bus_event.{source['path'].stem}.{line_at(text, match.start())}"
            ev = evidence(source["path"], text, match.start(), "event bus call")
            nearby = text[match.start(): match.start() + 800]
            is_subscription = "on" in match.group("call") or "add" in match.group("call")
            owner_cleanup_proven = bool(
                is_subscription
                and re.search(
                    r"fun\s+(?:onDestroyPager|pageWillDestroy|viewDestroyed|viewDidUnload)\b[\s\S]{0,1200}"
                    r"(?:cleanupWgEvents|off\s*\(|removeListener|unsubscribe|cancel)",
                    text,
                )
            )
            callback_body = find_block(text, match.start())
            callback_writes = sorted({
                item.group("name") for item in ASSIGN_RE.finditer(callback_body)
            })
            callback_actions = [f"write-state:{name}" for name in callback_writes]
            bus_events.append({
                "id": event_id,
                "event_name": (match.group("event") or "unresolved").strip(),
                "operation": match.group("call"),
                "payload_type": (
                    "JSONObject?"
                    if re.search(r"\bdata\?\.(?:opt|json|string|int|boolean|double)", nearby)
                    else "source-payload-unused"
                ),
                "owner": source["path"].stem,
                "cleanup": (
                    "owner-lifecycle-cleanup"
                    if owner_cleanup_proven
                    else "unresolved" if is_subscription else "not-required"
                ),
                "actions": callback_actions,
                "observable_results": [
                    f"state-updated:{name}" for name in callback_writes
                ],
                "source_review": {
                    "status": "structured-confirmed",
                    "method": "balanced event-bus callback extraction",
                },
                "evidence": [ev],
            })
            relation = "subscribes" if is_subscription else "emits"
            if fun:
                edges.append(edge(f"action.{fun['owner']}.{fun['name']}", event_id, relation, ev))
        for match in STORAGE_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            item_id = f"storage.{source['path'].stem}.{line_at(text, match.start())}"
            ev = evidence(source["path"], text, match.start(), "storage call")
            operation = match.group("operation")
            storage.append({
                "id": item_id,
                "operation": operation,
                "owner": source["path"].stem,
                "access": "read" if operation.startswith("get") else "write",
                "evidence": [ev],
            })
            if fun:
                edges.append(edge(
                    f"action.{fun['owner']}.{fun['name']}",
                    item_id,
                    "reads-storage" if operation.startswith("get") else "writes-storage",
                    ev,
                ))
        for match in CAPABILITY_RE.finditer(text):
            fun = enclosing_function(functions, source["path"], text, match.start())
            item_id = f"capability.{source['path'].stem}.{line_at(text, match.start())}"
            ev = evidence(source["path"], text, match.start(), "platform capability call")
            modules.append({
                "id": item_id,
                "name": match.group("operation"),
                "trigger": fun["name"] if fun else "unresolved",
                "method": match.group("operation"),
                "purpose": "user-visible platform capability",
                "input": [],
                "output": "platform-result",
                "permission_failure_cancel": "requires mapping review",
                "platform_difference": "requires miniapp adapter review",
                "evidence": [ev],
            })
            if fun:
                edges.append(edge(
                    f"action.{fun['owner']}.{fun['name']}",
                    item_id,
                    "uses-capability",
                    ev,
                ))
        for token in ("setTimeout", "async", "launch", "bindValueChange", "animateToAttr"):
            for match in re.finditer(rf"\b{token}\b", text):
                ev = evidence(source["path"], text, match.start(), f"{token} effect")
                effects.append({
                    "id": f"effect.{source['path'].stem}.{line_at(text, match.start())}.{token}",
                    "type": token,
                    "owner": source["path"].stem,
                    "created_at": "unresolved",
                    "handle": "unresolved",
                    "cleanup": "unresolved",
                    "late_write_guard": "unresolved",
                    "evidence": [ev],
                })
    def unique(items):
        return list({item["id"]: item for item in items}.values())

    return (
        unique(routes),
        unique(modules),
        unique(bus_events),
        unique(effects),
        unique(storage),
        edges,
    )


def build_cleanup(effects, lifecycle):
    cleanup_names = {item["name"] for item in lifecycle if item["name"] in {"pageWillDestroy", "viewDestroyed", "viewWillUnload", "viewDidUnload"}}
    rows = []
    for item in effects:
        status = "unresolved"
        cleanup = item.get("cleanup", "unresolved")
        if cleanup_names and cleanup != "not-required":
            status = "needs-pairing-review"
        rows.append({
            "effect": item["id"],
            "owner": item["owner"],
            "created_at": item.get("created_at", "unresolved"),
            "handle": item.get("handle", "unresolved"),
            "cleanup": cleanup,
            "status": status,
        })
    return rows


def build_unresolved(analysis, params, state, computed, requests, lists, routes, modules, bus_events, effects, cleanup):
    unresolved = []
    coverage = analysis.get("coverage", {})
    if not coverage.get("complete_enough_to_claim_full_context", False):
        unresolved.append({
            "id": "source.coverage",
            "question": "Is the collected source context complete enough for final mapping?",
            "why_unresolved": "collector coverage is incomplete or has unresolved/ambiguous/unexpanded items",
            "searched_evidence": ["analysis.coverage"],
            "risk": "mapping may omit source behavior",
            "next_action": "Resolve source coverage gates, rerun source collector, then rerun semantic analyzer.",
        })
    for item in params:
        if item["type"] == "unknown" or item["default"] == "framework-default":
            unresolved.append(unresolved_item(f"param.{item['name']}", "parameter type/default/provider needs confirmation", item["evidence"]))
    for item in state:
        if item["type"] == "unknown" or item["initial_value"] == "unresolved" or not item["read_sites"]:
            unresolved.append(unresolved_item(item["id"], "state type, initial value, or consumer is not fully proven", item["evidence"]))
    for item in computed:
        if item["status"] == "unresolved" or item.get("has_side_effects"):
            unresolved.append(unresolved_item(item["id"], "computed dependencies are missing or expression has side effects", item["evidence"]))
    for item in requests:
        for branch, values in item["branches"].items():
            if values == ["unresolved"]:
                unresolved.append(unresolved_item(f"{item['id']}.{branch}", f"request {branch} branch is unresolved", item["evidence"]))
        if not item["settle"]:
            unresolved.append(unresolved_item(f"{item['id']}.settle", "request settle/finally behavior is unresolved", item["evidence"]))
    for item in lists:
        if item["key"] == "unresolved" or item["refresh"] == "unresolved" or item["pagination"] == "unresolved":
            unresolved.append(unresolved_item(item["id"], "list key/refresh/pagination requires semantic review", item["evidence"]))
    for collection, label in ((routes, "route"), (modules, "module"), (bus_events, "event bus"), (effects, "effect")):
        for item in collection:
            text = json.dumps(item, ensure_ascii=False)
            if "unresolved" in text:
                unresolved.append(unresolved_item(item["id"], f"{label} behavior contains unresolved fields", item.get("evidence", [])))
    for row in cleanup:
        if row["status"] != "paired" and row["cleanup"] != "not-required":
            unresolved.append({
                "id": f"cleanup.{row['effect']}",
                "question": "Is this effect paired with cleanup?",
                "why_unresolved": "cleanup pairing was not proven",
                "searched_evidence": [row["effect"]],
                "risk": "leak, duplicate subscription, stale callback, or late state write",
                "next_action": "Inspect destroy/unload lifecycle and framework ownership.",
            })
    return dedupe_unresolved(unresolved)


def unresolved_item(identifier, question, evidence_items):
    return {
        "id": identifier,
        "question": question,
        "why_unresolved": "static analyzer could not prove this semantic from collected evidence",
        "searched_evidence": evidence_items,
        "risk": "mapping may be incomplete or behavior may diverge",
        "next_action": "Inspect full source block and dependency graph edge, then accept or resolve.",
    }


def dedupe_unresolved(items):
    seen = set()
    result = []
    for item in items:
        key = item["id"]
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def markdown_report(result):
    lines = [
        "# Kuikly 源端语义分析",
        "",
        f"- 分析状态：`{result['analysis_status']}`",
        f"- 源对象：`{result['identity'].get('public_id') or result['identity'].get('class')}`",
        f"- 参数：{len(result['params'])}",
        f"- 状态：{len(result['state'])}",
        f"- 计算状态：{len(result['computed'])}",
        f"- 生命周期：{len(result['lifecycle'])}",
        f"- Action：{len(result['actions'])}",
        f"- 请求：{len(result['requests'])}",
        f"- UI 根节点：{len(result['view_tree'].get('roots', []))}",
        f"- UI 树状态：`{result['view_tree'].get('status')}`"
        f"（nested_child_count={result['view_tree'].get('nested_child_count', 0)}）",
        f"- 视觉约束：{len(result.get('visual_constraints') or [])}",
        f"- 列表：{len(result['lists'])}",
        f"- 路由：{len(result['routes'])}",
        f"- Module/平台能力：{len(result['platform_capabilities'])}",
        f"- unresolved：{len(result['unresolved'])}",
        "",
        "## 执行关系摘要",
        "",
    ]
    if result["execution_edges"]:
        for item in result["execution_edges"][:120]:
            lines.append(f"- `{item['from']}` --{item['relation']}--> `{item['to']}` ({item['status']})")
    else:
        lines.append("- 暂无已确认执行边。")
    lines.extend(["", "## Unresolved", ""])
    if result["unresolved"]:
        for item in result["unresolved"][:120]:
            lines.append(f"- `{item['id']}`：{item['question']}；下一步：{item['next_action']}")
    else:
        lines.append("- 无。")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Analyze collected Kuikly source semantics for mapping.")
    parser.add_argument("--analysis", required=True, help="Source collector analysis.json")
    parser.add_argument("--context", help="source-context.md path; checked for existence and recorded")
    parser.add_argument("--output", required=True, help="source-analysis.json output")
    parser.add_argument("--markdown-output", help="source-analysis.md output")
    parser.add_argument(
        "--include-all-collected",
        action="store_true",
        help="Analyze every collected source file instead of the entry-reachable dependency subgraph.",
    )
    args = parser.parse_args()

    analysis_path = Path(args.analysis).resolve()
    collector_analysis = read_json(analysis_path)
    context_path = Path(args.context).resolve() if args.context else None
    if context_path and not context_path.is_file():
        raise SystemExit(f"source context does not exist: {context_path}")

    sources = load_sources(collector_analysis, args.include_all_collected)
    functions = collect_functions(sources)
    public_methods = collect_public_methods(functions)
    params = extract_params(sources, collector_analysis)
    state = extract_state(sources, collector_analysis, functions)
    computed = extract_computed(sources, functions, state)
    lifecycle, actions, lifecycle_edges = extract_actions_and_lifecycle(functions, state)
    requests, request_edges = extract_requests(sources, functions, state)
    view_tree, lists, ui_events, ui_edges, visual_constraints = extract_ui_and_lists(
        sources, functions, state
    )
    asset_inventory, copy_matrix = build_visual_content_inventories(
        view_tree, sources, collector_analysis.get("assets") or []
    )
    routes, modules, bus_events, effects, storage_items, capability_edges = extract_routes_modules_events(sources, functions)
    cleanup = build_cleanup(effects, lifecycle)
    execution_edges = lifecycle_edges + request_edges + ui_edges + capability_edges

    coverage = collector_analysis.get("coverage", {})
    analysis_status = (
        "incomplete-source"
        if not coverage.get("complete_enough_to_claim_full_context", False)
        else "unresolved"
    )
    identity = {
        "source_path": collector_analysis.get("source_path"),
        "kind": collector_analysis.get("source_kind"),
        "class": collector_analysis.get("class_name"),
        "public_id": collector_analysis.get("page_id"),
        "project_root": collector_analysis.get("project_root"),
        "source_context": str(context_path) if context_path else None,
    }
    result = {
        "schema_version": "1.0",
        "analysis_status": analysis_status,
        "identity": identity,
        "mounting_paths": collector_analysis.get("call_sites", []),
        "params": params,
        "state": state,
        "computed": computed,
        "handles": [item for item in state if item["kind"] in {"mutable-field", "value-field"} and re.search(r"(ref|controller|job|timer|token|handle)", item["name"], re.I)],
        "lifecycle": lifecycle,
        "public_methods": public_methods,
        "actions": actions,
        "requests": requests,
        "effects": effects,
        "view_tree": view_tree,
        "visual_constraints": visual_constraints,
        "asset_inventory": asset_inventory,
        "copy_matrix": copy_matrix,
        "lists": lists,
        "events": ui_events + bus_events,
        "routes": routes,
        "platform_capabilities": modules,
        "storage_and_cache": storage_items,
        "cleanup": cleanup,
        "execution_edges": execution_edges,
        "declared_but_unreached": [
            item for item in actions
            if not any(edge_item["to"].endswith(f".{item['name']}") for edge_item in execution_edges)
        ],
        "unresolved": [],
        "source_coverage": coverage,
        "source_dependency_graph": collector_analysis.get("dependency_graph", {}),
        "analyzed_source_files": [str(item["path"]) for item in sources],
        "collector_analysis": str(analysis_path),
    }
    result["analysis_blockers"] = [
        {
            "id": f"{item['source_id']}.source_ref",
            "question": "Resolve the reachable media/icon source expression and asset kind.",
            "why_blocked": "visible media node exists but its source was not captured in the UI attr scope",
            "searched_evidence": item.get("source_evidence") or [],
            "risk": "target may render a missing/wrong image or substitute text",
            "next_action": "inspect the component Attr/call site and fill source_ref, asset_kind and local/CDN disposition",
        }
        for item in asset_inventory
        if item.get("status") == "source-review-required"
    ]
    result["analysis_blockers"].extend(
        {
            "id": f"{item['source_id']}.default_branch",
            "question": "Confirm every visible copy branch, including the default/empty branch.",
            "why_blocked": "conditional text node has no proven default branch in the extracted copy matrix",
            "searched_evidence": item.get("source_evidence") or [],
            "risk": "target copy or empty-state visibility may diverge",
            "next_action": "inspect the surrounding vif/when/velse chain and complete branches/default_branch_present",
        }
        for item in copy_matrix
        if not item.get("default_branch_present")
    )
    result["unresolved"] = build_unresolved(
        collector_analysis, params, state, computed, requests, lists, routes,
        modules, bus_events, effects, cleanup,
    )
    if coverage.get("complete_enough_to_claim_full_context", False) and not result["unresolved"]:
        result["analysis_status"] = "complete"

    output_path = Path(args.output).resolve()
    write_json(output_path, result)
    if args.markdown_output:
        md_path = Path(args.markdown_output).resolve()
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(markdown_report(result), encoding="utf-8")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
