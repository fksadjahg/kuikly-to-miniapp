#!/usr/bin/env python3
import argparse
import json
import re
from collections import defaultdict, deque
from pathlib import Path


PAGE_RE = re.compile(r"@Page\(([^)]+)\)")
CLASS_RE = re.compile(r"\bclass\s+([A-Za-z0-9_]+)\s*(?::|\()")
PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)", re.MULTILINE)
IMPORT_RE = re.compile(
    r"^\s*import\s+([A-Za-z0-9_.]+(?:\.\*)?)(?:\s+as\s+([A-Za-z0-9_]+))?",
    re.MULTILINE,
)
DECL_RE = re.compile(
    r"\b(?:data\s+class|sealed\s+class|enum\s+class|class|interface|object|typealias)\s+([A-Z][A-Za-z0-9_]*)"
)
FUN_RE = re.compile(
    r"(?:^|\n)\s*(?:internal\s+|private\s+|public\s+|suspend\s+|inline\s+|operator\s+|override\s+)*"
    r"fun\s+(?:[A-Za-z0-9_<>,.*?\s]+\.)?([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
PARAM_RE = re.compile(
    r'(?:pagerData|pageData)\.params\.opt(?:String|Int|Long|Boolean|Double|JSONObject|JSONArray)\("([^"]+)"\)'
)
PARAM_EXTENSION_RE = re.compile(
    r'params\.opt(?:String|Int|Long|Boolean|Double|JSONObject|JSONArray)\("([^"]+)"\)'
)
OBSERVABLE_RE = re.compile(
    r"\b(?:private\s+|internal\s+|protected\s+|public\s+)?(?:var|val)\s+([A-Za-z0-9_]+)[^\n]*?\b(?:observable|observableList|observableSet|observableMap)\b"
)
EVENT_RE = re.compile(
    r"Events\.([A-Z0-9_]+)|eventName\s*=\s*\"([^\"]+)\"|(?:addNotify|postNotify|wgEvent\(\)\.(?:on|emit))\s*\(\s*\"([^\"]+)\""
)
COMPONENT_RE = re.compile(r"^\s*([A-Z][A-Za-z0-9_]+)\s*(?:\([^\n{}]*\))?\s*\{", re.MULTILINE)
METHOD_RE = re.compile(r"override\s+fun\s+([A-Za-z0-9_]+)\s*\(")
WG_CALL_RE = re.compile(r"\bwg\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
ROUTER_CALL_RE = re.compile(
    r"\b(?:openPage|toKuiklyPage|navigateToPage|toH5Page|closePage|closeKuiklyPage)\s*\("
)
MODULE_RE = re.compile(r"\b(?:acquireModule|getModule)<\s*([A-Za-z0-9_]+)\s*>")
NETWORK_RE = re.compile(r"\b(getRequest|postRequest|postFormRequest|requestGet|requestPost|httpRequest)\s*\(")
DIRECTIVE_RE = re.compile(r"\b(vif|velseif|velse|vbind|vfor|vforIndex|vforLazy|renderList|renderLazyList)\b")
ASSET_RE = re.compile(
    r'(?:ImageUri\.(?:commonAssets|pageAssets)|commonAssetPath[ \t]*=|pageAssetPath[ \t]*=|src[ \t]*\()[ \t]*\(?[ \t]*"([^"\r\n]+)"'
)
URL_RE = re.compile(r'"(https?://[^"\s]+)"')
STANDARD_TYPES = {
    "String", "Int", "Long", "Float", "Double", "Boolean", "List", "MutableList",
    "Map", "MutableMap", "Set", "MutableSet", "Pair", "Triple", "Unit", "Any",
    "Array", "JSONObject", "JSONArray", "LinkedHashMap", "HashMap", "ArrayList",
    "HashSet", "StringBuilder", "StringBuffer", "CharSequence", "Number", "Byte",
    "Short", "Char", "Throwable", "Exception", "RuntimeException",
}
STANDARD_TYPES.update({"LinkedHashMap", "StringBuilder"})
GENERIC_PROJECT_SYMBOLS = {
    "Module", "Config", "Constants", "Result", "State", "Event", "Builder",
    "Factory", "Provider", "Controller", "Manager", "Adapter", "Handler",
}

BUILTIN_COMPONENTS = {
    "View", "Text", "RichText", "Span", "ImageSpan", "PlaceholderSpan", "Image",
    "Input", "TextArea", "Button", "List", "Scroller", "PageList", "SliderPage",
    "Tabs", "WaterFallList", "Refresh", "FooterRefresh", "Hover", "Modal",
    "AlertDialog", "ActionSheet", "Switch", "CheckBox", "Slider", "ScrollPicker",
    "DatePicker", "Canvas", "PAG", "APNG", "Video", "Blur", "Mask",
    "ActivityIndicator", "SafeArea", "DialogContainer", "SafeAreaContainer", "Cell",
}
IGNORED_DIRS = {"build", ".gradle", ".kotlin", "node_modules", ".git", "dist"}
FRAMEWORK_IMPORT_PREFIXES = (
    "kotlin.", "kotlinx.", "com.tencent.kuikly.", "com.tencent.kuikly-open.",
    "org.jetbrains.", "java.", "javax.",
)
FRAMEWORK_TYPES = {
    "Attr", "BasePager", "ComposeView", "DeclarativeBaseView", "DivView", "Event",
    "FooterRefreshView", "InputView", "LazyLoopDirectivesView", "ListContentView",
    "ListView", "Pager", "PagerScope", "Ref", "RefreshView", "ViewBuilder",
    "ViewContainer", "ViewRef", "HoverView", "NotifyModule", "PageListView",
    "ScrollerContentView", "ScrollerView", "RelativeOtherView",
    "BorderStyle", "Border", "FlexPositionType", "FlexDirection", "FlexWrap",
    "JustifyContent", "AlignItems", "AlignSelf", "PositionType",
    "FooterRefreshState", "FooterRefreshEndState", "RefreshViewState",
    "PanGestureParams", "ScrollParams", "Page", "Color", "Size",
}
FRAMEWORK_TYPES.update({
    "Page",
    "BorderStyle",
    "FlexPositionType",
    "FooterRefreshEndState",
    "FooterRefreshState",
    "PanGestureParams",
    "RefreshViewState",
    "ScrollParams",
    "RouterModule",
})
LIFECYCLE_NAMES = {
    "body", "created", "pageDidAppear", "pageDidDisappear", "pageWillDestroy",
    "onReceivePagerEvent", "createExternalModules", "viewWillLoad", "viewDidLoad",
    "viewDidLayout", "viewWillUnload", "viewDidUnload", "viewDestroyed",
}
# Broaden beyond View/Model/... so unknown project types surface in coverage gates.
BUSINESS_TYPE_HINT_RE = re.compile(
    r"(?:View|Model|Bean|Helper|Util|Utils|Service|Module|Router|Manager|Repository|"
    r"Api|API|Request|Response|Config|Constants?|Pager|Page|Attr|Event|Scope|"
    r"Adapter|Converter|Tracker|Bridge|Notifier?|Factory|Builder|Delegate|"
    r"Result|Item|Info|Entity|DTO|VO|Params?|Options?|Handler|Controller|Provider|"
    r"Store|State|ViewModel)$"
)
CALLABLE_DENYLIST = {
    "if", "when", "for", "while", "return", "throw", "try", "catch", "finally",
    "else", "null", "true", "false", "this", "super", "is", "as", "in", "out",
    "get", "set", "let", "run", "apply", "also", "with", "repeat", "require",
    "check", "error", "todo", "println", "print", "assert", "lazy", "listof",
    "mutablelistof", "mapof", "mutablemapof", "setof", "mutablesetof", "arrayof",
    "emptylist", "emptymap", "emptyset", "arraylistof", "hashmapof", "hashsetof",
    "sequenceof", "buildlist", "buildmap", "buildset", "measuretimesmillis",
    "synchronized", "inline", "crossinline", "noinline", "suspend", "operator",
    "add", "clear", "remove", "put", "contains", "isempty", "isnotempty", "size",
    "first", "last", "getornull", "map", "flatmap", "filter", "foreach",
    "foreachindexed", "tolist", "toset", "tomap", "tostring", "hashcode", "equals",
    "copy", "component1", "component2", "invoke", "iterator", "hasnext", "next",
    "compareto", "inc", "dec", "unaryminus", "not", "and", "or", "xor",
    "plus", "minus", "times", "div", "rem", "rangeto", "stepto", "until", "downto",
    "coerceatleast", "coerceatmost", "coercein", "take", "drop", "takeif",
    "takeunless", "substring", "trim", "isblank", "isnotblank", "orempty",
    "lowercase", "uppercase", "replace", "startswith", "endswith", "split",
    "join", "jointostring", "sorted", "sortedby", "groupby", "associate",
    "associateby", "associatewith", "maxornull", "minornull", "sum", "count",
    "any", "all", "none", "find", "firstornull", "lastornull", "single",
    "singleornull", "indexof", "containskey", "containsvalue", "keys", "values",
    "entries", "push", "pop", "peek", "offer", "poll", "observe", "bind",
    "unbind", "dispose", "close", "cancel", "launch", "async", "await", "delay",
    "encode", "decode", "serialize", "deserialize", "tojson", "fromjson",
    "valueof", "name", "ordinal", "copyof", "contentequals", "contenthashcode",
}
WEAK_CROSS_PACKAGE_NAMES = {
    "Color", "Size", "Point", "Rect", "Style", "Type", "State", "Result", "Data",
    "Item", "Main", "App", "Config", "Constants", "Utils", "Helper", "Manager",
    "Error", "Exception", "Callback", "Listener", "Event", "Attr", "Builder",
    "Context", "Intent", "Bundle", "View", "Text", "Image", "Button", "List",
    "Status", "Mode", "Kind", "Flag", "Key", "Value", "Pair", "Triple",
}
FRAMEWORK_UNRESOLVED_RE = re.compile(
    r"^(?:I?KR|Kuikly|Pager|Compose|Declarative|Render|Foundation|Observable)"
)
TOPLEVEL_FUN_RE = re.compile(
    r"(?:^|\n)(?![ \t])(?:internal\s+|private\s+|public\s+|suspend\s+|inline\s+|operator\s+)*"
    r"fun\s+(?:[A-Za-z0-9_<>,.*?\s]+\.)?([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
PASCAL_DENYLIST = {
    "If", "When", "For", "Return", "Else", "True", "False", "Null", "This", "Super",
    "Object", "Class", "Interface", "Enum", "Sealed", "Data", "Companion", "Init",
    "Get", "Set", "Lazy", "By", "Where", "Import", "Package", "Fun", "Val", "Var",
}
SOURCE_SET_NAMES = (
    "commonMain", "androidMain", "iosMain", "ohosMain", "jsMain", "appleMain",
    "androidUnitTest", "iosSimulatorArm64Main",
)
HIGH_VALUE_CATEGORIES = {
    "viewmodel", "router", "network", "helper", "service", "component", "page", "bean",
}
# Default completeness ladder used by --auto-escalate / prepare_conversion.
COLLECTION_ESCALATION_LADDER = (
    {"max_depth": 6, "max_external_depth": 3, "max_files": 400},
    {"max_depth": 10, "max_external_depth": 5, "max_files": 800},
    {"max_depth": 14, "max_external_depth": 8, "max_files": 1200},
)
HERITAGE_RE = re.compile(
    r"(?:^|\n)\s*(?:(?:public|private|internal|protected|open|abstract|sealed|data|"
    r"enum|inner|inline|value|annotation|fun|expect|actual)\s+)*"
    r"(?:class|interface|object)\s+[A-Za-z0-9_]+\s*(?:<[^>{]*>)?\s*"
    r"(?:\([^;{]*\))?\s*:\s*([^{]+)",
    re.MULTILINE,
)
EXPECT_DECL_RE = re.compile(
    r"\bexpect\s+(?:class|interface|object|fun|val|var)\s+([A-Za-z0-9_]+)"
)
ACTUAL_DECL_RE = re.compile(
    r"\bactual\s+(?:class|interface|object|fun|val|var)\s+([A-Za-z0-9_]+)"
)
CAMEL_CALL_RE = re.compile(r"\b([a-z][A-Za-z0-9_]*)\s*\(")
STRING_CONTRACT_RE = re.compile(
    r'(?:openPage|toKuiklyPage|navigateToPage|toH5Page|toNativePage|postNotify|addNotify|'
    r'wgEvent\(\)\.(?:on|emit)|eventName\s*=)\s*\(\s*"([^"]+)"'
)


def strip_comments(text):
    """Remove Kotlin comments without corrupting // inside quoted URLs."""
    output = []
    index = 0
    state = "code"
    quote = None
    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""
        if state == "code":
            if char in {'"', "'"}:
                state = "string"
                quote = char
                output.append(char)
                index += 1
            elif char == "/" and next_char == "/":
                state = "line-comment"
                index += 2
            elif char == "/" and next_char == "*":
                state = "block-comment"
                index += 2
            else:
                output.append(char)
                index += 1
        elif state == "string":
            output.append(char)
            if char == "\\" and index + 1 < len(text):
                output.append(text[index + 1])
                index += 2
            elif char == quote:
                state = "code"
                quote = None
                index += 1
            else:
                index += 1
        elif state == "line-comment":
            if char == "\n":
                output.append(char)
                state = "code"
            index += 1
        else:
            if char == "*" and next_char == "/":
                state = "code"
                index += 2
            else:
                if char == "\n":
                    output.append(char)
                index += 1
    return "".join(output)


def source_without_imports(text):
    text = re.sub(r"^\s*(?:package|import)\s+.*$", "", strip_comments(text), flags=re.M)
    # Type-like words inside log tags and user-visible strings are not dependencies.
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', text)


def read_text(path):
    return path.read_text(encoding="utf-8", errors="replace")


def find_project_root(source_path, explicit_root=None):
    if explicit_root:
        return Path(explicit_root).resolve()
    for parent in (source_path.parent, *source_path.parents):
        if parent.name == "kuikly":
            return parent
    for parent in source_path.parents:
        if (parent / "settings.gradle.kts").exists() or (parent / "settings.gradle").exists():
            return parent
    return source_path.parent


def find_feature_root(source_path):
    parts = source_path.parts
    if "features" in parts:
        index = parts.index("features")
        if index + 1 < len(parts):
            return Path(*parts[: index + 2])
    return source_path.parent


def iter_kotlin_files(root):
    for path in root.rglob("*.kt"):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        yield path.resolve()


def package_name(text):
    match = PACKAGE_RE.search(text)
    return match.group(1) if match else ""


def declarations(text):
    values = set(DECL_RE.findall(text))
    values.update(FUN_RE.findall(text))
    return sorted(values)


def relative_path(path, root):
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def build_source_index(project_root):
    by_fqn = {}
    by_simple = defaultdict(set)
    by_toplevel_callable = defaultdict(set)
    by_package = defaultdict(set)
    metadata = {}
    for path in iter_kotlin_files(project_root):
        text = read_text(path)
        package = package_name(text)
        decls = declarations(text)
        callables = toplevel_callables(text)
        metadata[path] = {
            "package": package,
            "declarations": decls,
            "toplevel_callables": sorted(callables),
            "text": text,
        }
        if package:
            by_package[package].add(path)
        for name in decls:
            by_simple[name].add(path)
            if package:
                by_fqn[f"{package}.{name}"] = path
        for name in callables:
            by_toplevel_callable[name].add(path)
    return by_fqn, by_simple, by_toplevel_callable, by_package, metadata


def object_block(text, object_name):
    match = re.search(rf"\bobject\s+{re.escape(object_name)}\s*\{{", strip_comments(text))
    if not match:
        return None
    start = match.end()
    depth = 1
    index = start
    while index < len(text):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start:index]
        index += 1
    return None


def resolve_constant_value(source_path, constant_name, object_name, project_root):
    pattern = re.compile(rf'const\s+val\s+{re.escape(constant_name)}\s*=\s*"([^"]+)"')
    source_text = read_text(source_path)
    imported_configs = [
        import_path
        for import_path, _ in imports_for(source_text)
        if import_path.endswith(".PageConfig")
    ]
    config_paths = list(project_root.rglob("PageConfig.kt"))
    if imported_configs:
        imported_set = set(imported_configs)
        preferred = []
        remaining = []
        for config_path in config_paths:
            config_text = read_text(config_path)
            package = package_name(config_text)
            fqn = f"{package}.PageConfig" if package else "PageConfig"
            (preferred if fqn in imported_set else remaining).append(config_path)
        config_paths = preferred + remaining

    scoped_matches = []
    for config_path in config_paths:
        text = read_text(config_path)
        if object_name:
            block = object_block(text, object_name)
            if block is not None:
                match = pattern.search(block)
                if match:
                    scoped_matches.append((config_path, match.group(1)))
                    if imported_configs:
                        package = package_name(text)
                        if f"{package}.PageConfig" in imported_configs:
                            return match.group(1)
        else:
            match = pattern.search(text)
            if match:
                return match.group(1)
    if len(scoped_matches) == 1:
        return scoped_matches[0][1]
    return None


def normalize_page_id(raw, source_path, project_root):
    value = raw.split(",")[0].strip()
    if value.startswith('"') and value.endswith('"'):
        return value.strip('"')
    parts = [item.strip() for item in value.split(".") if item.strip()]
    constant_name = parts[-1] if parts else value
    object_name = parts[-2] if len(parts) >= 2 else None
    return resolve_constant_value(source_path, constant_name, object_name, project_root) or constant_name


def to_snake(name):
    if "_" in name and name.lower() == name:
        return name
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()


def extract_events(text):
    values = []
    for match in EVENT_RE.findall(text):
        values.extend(candidate for candidate in match if candidate)
    return sorted(set(values))


def extract_components(text):
    ignored = {"If", "When", "For", "Return", "Attr", "Event", "Ref"}
    return sorted({value for value in COMPONENT_RE.findall(text) if value not in ignored})


def imports_for(text):
    return [(path, alias or path.rsplit(".", 1)[-1]) for path, alias in IMPORT_RE.findall(text)]


def category_for(path):
    lowered = [part.lower() for part in path.parts]
    for category in ("viewmodel", "bean", "helper", "router", "network", "components", "component", "service", "track"):
        if category in lowered:
            return "component" if category in {"components", "component"} else category
    if path.name.endswith("Page.kt"):
        return "page"
    return "source"


def line_for_token(text, token):
    match = re.search(rf"\b{re.escape(token)}\b", text)
    if not match:
        return None
    return text.count("\n", 0, match.start()) + 1


def make_edge(source, target, relation, reason, symbol=None, line=None, status="resolved", candidates=None):
    edge = {
        "from": str(source),
        "to": str(target) if target else None,
        "relation": relation,
        "reason": reason,
        "status": status,
    }
    if symbol:
        edge["symbol"] = symbol
    if line:
        edge["source_line"] = line
    if candidates:
        edge["candidates"] = [str(item) for item in candidates]
    return edge


def unexpanded_item(source, reason, blocked_by, target=None, symbol=None, depth=None, external_depth=None):
    next_actions = {
        "max_depth": "Increase --max-depth for this source or manually read and disposition the queued dependency.",
        "max_external_depth": "Increase --max-external-depth for this dependency category or manually inspect the external project implementation.",
        "max_files": "Increase --max-files or narrow the entry/feature scope after recording an exclusion reason.",
    }
    item = {
        "from": str(source),
        "reason": reason,
        "blocked_by": blocked_by,
        "next_action": next_actions.get(blocked_by, "Resolve or disposition this dependency before claiming full source coverage."),
    }
    if target is not None:
        item["to"] = str(target)
    if symbol:
        item["symbol"] = symbol
    if depth is not None:
        item["depth"] = depth
    if external_depth is not None:
        item["external_depth"] = external_depth
    return item


def looks_like_project_type(token):
    if token in BUILTIN_COMPONENTS or token in FRAMEWORK_TYPES or token in STANDARD_TYPES:
        return False
    if token in PASCAL_DENYLIST or FRAMEWORK_UNRESOLVED_RE.match(token):
        return False
    if len(token) < 3:
        return False
    if token.isupper() and len(token) <= 4:
        return False
    if BUSINESS_TYPE_HINT_RE.search(token):
        return True
    # Long compound PascalCase without weak single-token names.
    if token in WEAK_CROSS_PACKAGE_NAMES:
        return False
    return len(token) >= 10 and any(ch.islower() for ch in token) and any(ch.isupper() for ch in token[1:])


def safe_cross_package_resolve(token):
    if token in WEAK_CROSS_PACKAGE_NAMES:
        return False
    return looks_like_project_type(token)


def toplevel_callables(text):
    """Top-level and extension functions only (column-0). Member methods are ignored."""
    names = set()
    for match in TOPLEVEL_FUN_RE.finditer(strip_comments(text)):
        names.add(match.group(1))
    return names


def platform_twin_paths(path):
    parts = list(path.parts)
    for index, part in enumerate(parts):
        if part not in SOURCE_SET_NAMES:
            continue
        twins = []
        for source_set in SOURCE_SET_NAMES:
            if source_set == part:
                continue
            twin = Path(*parts[:index], source_set, *parts[index + 1 :])
            if twin.is_file():
                twins.append(twin.resolve())
        return twins
    return []


def heritage_types(text):
    names = set()
    for clause in HERITAGE_RE.findall(strip_comments(text)):
        for token in re.findall(r"\b[A-Z][A-Za-z0-9_]*\b", clause):
            if token not in PASCAL_DENYLIST and token not in FRAMEWORK_TYPES and token not in STANDARD_TYPES:
                names.add(token)
    return names


def resolve_named_symbol(
    path,
    token,
    body,
    metadata,
    by_simple,
    resolved,
    unresolved,
    ambiguous,
    edges,
    relation,
    reason_prefix,
):
    if token in BUILTIN_COMPONENTS or token in FRAMEWORK_TYPES or token in STANDARD_TYPES or token in PASCAL_DENYLIST:
        return
    if token in metadata[path]["declarations"]:
        return
    current_package = metadata[path]["package"]
    candidates = sorted(by_simple.get(token, set()))
    external_candidates = [item for item in candidates if item != path]
    line = line_for_token(body, token)

    # Declared only in the current file — not a dependency gap.
    if not external_candidates:
        if path in candidates:
            return
        # Kuikly DSL: FriendItem { } is usually fun ViewContainer.*.FriendItem → FriendItemView
        view_alias = f"{token}View"
        alias_candidates = [item for item in sorted(by_simple.get(view_alias, set())) if item != path]
        if len(alias_candidates) == 1:
            reason = f"{reason_prefix} dsl-builder {token} -> {view_alias}"
            resolved.setdefault(alias_candidates[0], reason)
            edges.append(make_edge(
                path, alias_candidates[0], "extends-dsl", reason, symbol=token, line=line,
            ))
            return
        if len(alias_candidates) > 1:
            same_package_alias = [
                item for item in alias_candidates
                if metadata[item]["package"] == current_package
            ]
            if len(same_package_alias) == 1:
                reason = f"{reason_prefix} dsl-builder {token} -> {view_alias}"
                resolved.setdefault(same_package_alias[0], reason)
                edges.append(make_edge(
                    path, same_package_alias[0], "extends-dsl", reason, symbol=token, line=line,
                ))
                return
        if FRAMEWORK_UNRESOLVED_RE.match(token):
            return
        if looks_like_project_type(token) or relation in {"inherits", "acquires-module"}:
            unresolved.add(token)
            edges.append(make_edge(
                path, None, relation, f"unresolved project symbol {token}",
                symbol=token, line=line, status="unresolved",
            ))
        return

    same_package = [item for item in external_candidates if metadata[item]["package"] == current_package]

    if len(same_package) == 1:
        reason = f"{reason_prefix} same-package {token}"
        resolved.setdefault(same_package[0], reason)
        edges.append(make_edge(path, same_package[0], relation, reason, symbol=token, line=line))
        return
    if len(same_package) > 1:
        ambiguous.append({
            "symbol": token,
            "from": str(path),
            "reason": "multiple same-package declarations",
            "candidates": [str(item) for item in sorted(same_package)],
        })
        edges.append(make_edge(
            path, None, relation, f"ambiguous same-package symbol {token}",
            symbol=token, line=line, status="ambiguous", candidates=sorted(same_package),
        ))
        return

    cross_package = external_candidates
    if len(cross_package) == 1:
        if safe_cross_package_resolve(token):
            reason = f"{reason_prefix} cross-package {token}"
            resolved.setdefault(cross_package[0], reason)
            edges.append(make_edge(path, cross_package[0], relation, reason, symbol=token, line=line))
        return
    if len(cross_package) > 1:
        if relation == "project-symbol" and not looks_like_project_type(token):
            return
        ambiguous.append({
            "symbol": token,
            "from": str(path),
            "reason": "multiple project declarations require import/receiver/signature review",
            "candidates": [str(item) for item in cross_package],
        })
        edges.append(make_edge(
            path, None, relation, f"ambiguous project symbol {token}",
            symbol=token, line=line, status="ambiguous", candidates=cross_package,
        ))
        return


def resolve_file_dependencies(path, metadata, by_fqn, by_simple, by_toplevel_callable, by_package):
    text = metadata[path]["text"]
    body = source_without_imports(text)
    resolved = {}
    unresolved = set()
    ambiguous = []
    edges = []
    explicitly_imported = set()

    for import_path, local_name in imports_for(text):
        if import_path.startswith(FRAMEWORK_IMPORT_PREFIXES):
            continue
        if import_path.endswith(".*"):
            package = import_path[:-2]
            for candidate in by_package.get(package, set()):
                for name in metadata[candidate]["declarations"]:
                    if re.search(rf"\b{re.escape(name)}\b", body):
                        reason = f"wildcard import {package} uses {name}"
                        resolved[candidate] = reason
                        edges.append(make_edge(
                            path, candidate, "wildcard-import-uses", reason,
                            symbol=name, line=line_for_token(body, name),
                        ))
            continue
        explicitly_imported.add(local_name)
        candidate = by_fqn.get(import_path)
        if candidate and re.search(rf"\b{re.escape(local_name)}\b", body):
            reason = f"import {import_path}"
            resolved[candidate] = reason
            edges.append(make_edge(
                path, candidate, "imports", reason,
                symbol=local_name, line=line_for_token(body, local_name),
            ))
        elif not candidate and not import_path.startswith(FRAMEWORK_IMPORT_PREFIXES):
            import_package = import_path.rsplit(".", 1)[0] if "." in import_path else ""
            # Kotlin top-level functions, extension builders and properties do
            # not appear in the class-oriented FQN index. If their package is
            # present in the project index, retain the explicit-import
            # contract without falsely reporting an unresolved symbol or
            # recursively pulling every declaration from that package.
            if import_package not in by_package:
                unresolved.add(import_path)

    for token in heritage_types(text):
        resolve_named_symbol(
            path, token, body, metadata, by_simple,
            resolved, unresolved, ambiguous, edges,
            relation="inherits", reason_prefix="inherits",
        )

    for token in set(re.findall(r"\b[A-Z][A-Za-z0-9_]+\b", body)):
        # Explicit import is authoritative; skip reclassification as ambiguous.
        if token in explicitly_imported or token in GENERIC_PROJECT_SYMBOLS:
            continue
        resolve_named_symbol(
            path, token, body, metadata, by_simple,
            resolved, unresolved, ambiguous, edges,
            relation="project-symbol", reason_prefix="project-symbol",
        )

    for token in set(CAMEL_CALL_RE.findall(body)):
        if token.lower() in CALLABLE_DENYLIST or token in explicitly_imported:
            continue
        candidates = sorted(item for item in by_toplevel_callable.get(token, set()) if item != path)
        if len(candidates) == 1:
            reason = f"callable {token}"
            resolved.setdefault(candidates[0], reason)
            edges.append(make_edge(
                path, candidates[0], "calls", reason,
                symbol=token, line=line_for_token(body, token),
            ))
        elif len(candidates) > 1:
            same_package = [
                item for item in candidates
                if metadata[item]["package"] == metadata[path]["package"]
            ]
            if len(same_package) == 1:
                reason = f"callable same-package {token}"
                resolved.setdefault(same_package[0], reason)
                edges.append(make_edge(
                    path, same_package[0], "calls", reason,
                    symbol=token, line=line_for_token(body, token),
                ))
            # Otherwise skip: common helper names across modules stay out of ambiguous flood.

    for token in MODULE_RE.findall(text):
        resolve_named_symbol(
            path, token, body, metadata, by_simple,
            resolved, unresolved, ambiguous, edges,
            relation="acquires-module", reason_prefix="module",
        )

    expect_names = set(EXPECT_DECL_RE.findall(strip_comments(text)))
    if expect_names or re.search(r"\bexpect\s+", strip_comments(text)):
        for twin in platform_twin_paths(path):
            reason = "platform source-set twin"
            resolved.setdefault(twin, reason)
            edges.append(make_edge(path, twin, "platform-impl", reason, symbol=twin.name))
        for name in expect_names:
            actual_files = []
            for candidate in sorted(by_simple.get(name, set())):
                if candidate == path:
                    continue
                if ACTUAL_DECL_RE.search(strip_comments(metadata[candidate]["text"])):
                    actual_files.append(candidate)
            for actual in actual_files:
                reason = f"expect/actual {name}"
                resolved.setdefault(actual, reason)
                edges.append(make_edge(path, actual, "platform-impl", reason, symbol=name))

    for contract in set(STRING_CONTRACT_RE.findall(strip_comments(text))):
        edges.append(make_edge(
            path, None, "string-contract", f"string contract {contract}",
            symbol=contract, line=line_for_token(text, contract), status="dynamic",
        ))

    return resolved, unresolved, ambiguous, edges


def should_force_expand(dependency, next_external_depth, max_external_depth):
    """High-value business deps get one extra external hop before truncation."""
    if next_external_depth < max_external_depth:
        return True
    if next_external_depth > max_external_depth:
        return False
    return category_for(dependency) in HIGH_VALUE_CATEGORIES


def collect_sources(source_path, project_root, max_depth, max_external_depth, max_files, include_feature, source_kind):
    by_fqn, by_simple, by_toplevel_callable, by_package, metadata = build_source_index(project_root)
    if source_path not in metadata:
        text = read_text(source_path)
        metadata[source_path] = {
            "package": package_name(text),
            "declarations": declarations(text),
            "toplevel_callables": sorted(toplevel_callables(text)),
            "text": text,
        }

    feature_root = find_feature_root(source_path)
    collected = {
        source_path: {
            "depth": 0,
            "external_depth": 0,
            "reason": f"requested Kuikly {source_kind} source",
        }
    }
    queue = deque([source_path])
    unresolved = set()
    ambiguous = []
    dependency_edges = []
    unexpanded = []
    truncated = False
    shallow_demo_contracts = (
        source_kind == "page"
        and any(part.lower() in {"demo", "demos", "sample", "samples"} for part in source_path.parts)
    )

    if include_feature:
        for path in sorted(iter_kotlin_files(feature_root)):
            if path == source_path:
                continue
            if len(collected) >= max_files:
                truncated = True
                unexpanded.append(unexpanded_item(
                    source_path, f"same feature root {feature_root.name}", "max_files", target=path,
                ))
                break
            collected[path] = {"depth": 1, "external_depth": 0, "reason": f"same feature root {feature_root.name}"}
            queue.append(path)

    expanded = set()
    while queue:
        current = queue.popleft()
        if current in expanded:
            continue
        expanded.add(current)
        depth = collected[current]["depth"]
        external_depth = collected[current]["external_depth"]
        # Always resolve so unexpanded lists concrete targets instead of silent stops.
        resolved, missing, ambiguous_items, edges = resolve_file_dependencies(
            current, metadata, by_fqn, by_simple, by_toplevel_callable, by_package,
        )
        unresolved.update(missing)
        ambiguous.extend(ambiguous_items)
        dependency_edges.extend(edges)

        at_depth_limit = depth >= max_depth
        for dependency, reason in sorted(resolved.items(), key=lambda item: str(item[0])):
            if dependency == current:
                continue
            dependency_is_feature_local = dependency == feature_root or feature_root in dependency.parents
            next_external_depth = external_depth if dependency_is_feature_local else external_depth + 1
            if dependency in collected:
                continue
            if at_depth_limit:
                truncated = True
                unexpanded.append(unexpanded_item(
                    current, reason, "max_depth", target=dependency,
                    symbol=Path(dependency).name, depth=depth + 1,
                    external_depth=next_external_depth,
                ))
                continue
            if len(collected) >= max_files:
                truncated = True
                unexpanded.append(unexpanded_item(current, reason, "max_files", target=dependency))
                continue
            collected[dependency] = {
                "depth": depth + 1,
                "external_depth": next_external_depth,
                "reason": reason,
            }
            if shallow_demo_contracts and current == source_path:
                continue
            if dependency_is_feature_local or should_force_expand(
                dependency, next_external_depth, max_external_depth,
            ):
                queue.append(dependency)
            else:
                truncated = True
                unexpanded.append(unexpanded_item(
                    current,
                    reason,
                    "max_external_depth",
                    target=dependency,
                    depth=depth + 1,
                    external_depth=next_external_depth,
                ))

    files = []
    for path, info in sorted(collected.items(), key=lambda item: (item[1]["depth"], str(item[0]))):
        meta = metadata[path]
        files.append({
            "path": str(path),
            "relative_path": relative_path(path, project_root),
            "depth": info["depth"],
            "external_depth": info["external_depth"],
            "reason": info["reason"],
            "category": category_for(path),
            "package": meta["package"],
            "declarations": meta["declarations"],
        })
    graph = {
        "nodes": [
            {
                "id": item["path"],
                "relative_path": item["relative_path"],
                "category": item["category"],
                "package": item["package"],
                "declarations": item["declarations"],
                "depth": item["depth"],
                "external_depth": item["external_depth"],
                "reason": item["reason"],
            }
            for item in files
        ],
        "edges": sorted(dependency_edges, key=lambda item: (item["from"], item.get("to") or "", item.get("symbol") or "")),
    }
    return files, metadata, sorted(unresolved), sorted(ambiguous, key=lambda item: (item["symbol"], item["from"])), unexpanded, graph, truncated


def next_escalation_limits(max_depth, max_external_depth, max_files):
    for step in COLLECTION_ESCALATION_LADDER:
        if (
            step["max_depth"] > max_depth
            or step["max_external_depth"] > max_external_depth
            or step["max_files"] > max_files
        ):
            return {
                "max_depth": max(max_depth, step["max_depth"]),
                "max_external_depth": max(max_external_depth, step["max_external_depth"]),
                "max_files": max(max_files, step["max_files"]),
            }
    return None


def collection_limit_blocked(truncated, unexpanded):
    if not truncated and not unexpanded:
        return False
    blockers = {item.get("blocked_by") for item in unexpanded}
    return truncated or bool(blockers & {"max_depth", "max_external_depth", "max_files"})


def aggregate_analysis(source_files, metadata):
    aggregate = {
        "params": set(), "observables": set(), "components": set(), "events": set(),
        "lifecycles": set(), "wg_calls": set(), "modules": set(), "network_calls": set(),
        "directives": set(), "assets": set(), "urls": set(),
    }
    flags = defaultdict(bool)
    for item in source_files:
        path = Path(item["path"])
        text = strip_comments(metadata[path]["text"])
        aggregate["params"].update(PARAM_RE.findall(text))
        aggregate["params"].update(PARAM_EXTENSION_RE.findall(text))
        aggregate["observables"].update(OBSERVABLE_RE.findall(text))
        aggregate["components"].update(extract_components(text))
        aggregate["events"].update(extract_events(text))
        aggregate["lifecycles"].update(name for name in METHOD_RE.findall(text) if name in LIFECYCLE_NAMES)
        aggregate["wg_calls"].update(WG_CALL_RE.findall(text))
        aggregate["modules"].update(MODULE_RE.findall(text))
        aggregate["network_calls"].update(NETWORK_RE.findall(text))
        aggregate["directives"].update(DIRECTIVE_RE.findall(text))
        aggregate["assets"].update(ASSET_RE.findall(text))
        aggregate["urls"].update(URL_RE.findall(text))
        flags["has_event_bus_usage"] |= any(token in text for token in ("wgEvent", "NotifyModule", "addNotify", "postNotify"))
        flags["has_async_logic"] |= any(token in text for token in ("async {", "suspend fun", "lifecycleScope"))
        flags["has_native_bridge"] |= any(token in text for token in ("commonBridge", "appShare(", "toNative(", "acquireModule"))
        flags["has_storage"] |= any(token in text for token in ("SharedPreferencesModule", "MemoryCacheModule"))
        flags["has_complex_media"] |= any(token in text for token in ("Canvas {", "PAG {", "Video {", "APNG {"))
        flags["has_complex_gesture"] |= any(token in text for token in ("pan {", "touchMove {", "Swipeable"))
        flags["has_routing"] |= bool(ROUTER_CALL_RE.search(text) or WG_CALL_RE.search(text))
    return {key: sorted(value) for key, value in aggregate.items()}, dict(flags)


def locate_assets(asset_names, source_path, project_root):
    results = []
    search_roots = []
    for parent in source_path.parents:
        candidate = parent / "assets"
        if candidate.exists():
            search_roots.append(candidate)
    search_roots.extend(path for path in project_root.rglob("assets") if path.is_dir() and not any(part in IGNORED_DIRS for part in path.parts))
    seen = set()
    for name in asset_names:
        matches = []
        if name.startswith(("http://", "https://", "data:", "file://")):
            results.append({"reference": name, "matches": [], "kind": name.split(":", 1)[0], "status": "external"})
            continue
        base_name = Path(name).name
        for root in search_roots:
            for candidate in root.rglob(base_name):
                candidate = candidate.resolve()
                if candidate not in seen:
                    seen.add(candidate)
                    matches.append(str(candidate))
        status = "resolved" if len(matches) == 1 else "unresolved" if not matches else "ambiguous"
        results.append({"reference": name, "matches": sorted(matches), "kind": "asset", "status": status})
    return results


def find_call_sites(source_path, metadata, project_root, class_name, page_id, max_call_sites=30):
    search_terms = [class_name]
    if page_id and page_id != class_name:
        search_terms.append(page_id)
    if class_name.endswith("View"):
        search_terms.append(class_name[:-4])
    collected = []
    for path, meta in sorted(metadata.items(), key=lambda item: str(item[0])):
        if path == source_path:
            continue
        text = strip_comments(meta["text"])
        hits = []
        for term in sorted(set(term for term in search_terms if term)):
            match = re.search(rf"\b{re.escape(term)}\b|\"{re.escape(term)}\"", text)
            if match:
                hits.append({
                    "term": term,
                    "line": text.count("\n", 0, match.start()) + 1,
                })
        if hits:
            collected.append({
                "path": str(path),
                "relative_path": relative_path(path, project_root),
                "category": category_for(path),
                "hits": hits,
            })
            if len(collected) >= max_call_sites:
                break
    return collected


def augment_dependency_graph(graph, project_root, source_path, asset_locations, call_sites):
    node_ids = {node["id"] for node in graph["nodes"]}
    edge_keys = {
        (edge["from"], edge.get("to"), edge["relation"], edge.get("symbol"))
        for edge in graph["edges"]
    }

    def add_node(node):
        if node["id"] not in node_ids:
            graph["nodes"].append(node)
            node_ids.add(node["id"])

    def add_edge(edge):
        key = (edge["from"], edge.get("to"), edge["relation"], edge.get("symbol"))
        if key not in edge_keys:
            graph["edges"].append(edge)
            edge_keys.add(key)

    for call_site in call_sites:
        call_site_path = call_site["path"]
        add_node({
            "id": call_site_path,
            "relative_path": call_site["relative_path"],
            "category": "call-site",
            "package": "",
            "declarations": [],
            "depth": "reverse",
            "external_depth": "reverse",
            "reason": "representative reverse call-site candidate",
        })
        for hit in call_site.get("hits", []):
            add_edge({
                "from": call_site_path,
                "to": str(source_path),
                "relation": "called-by",
                "symbol": hit["term"],
                "source_line": hit["line"],
                "reason": "reverse call-site candidate",
                "status": "candidate",
            })

    for asset in asset_locations:
        asset_id = f"asset:{asset['reference']}"
        add_node({
            "id": asset_id,
            "relative_path": asset["reference"],
            "category": "asset",
            "package": "",
            "declarations": [],
            "depth": "resource",
            "external_depth": "resource",
            "reason": f"resource reference status={asset.get('status')}",
            "matches": asset.get("matches", []),
            "status": asset.get("status"),
        })
        add_edge({
            "from": str(source_path),
            "to": asset_id,
            "relation": "uses-resource",
            "symbol": asset["reference"],
            "reason": f"resource reference status={asset.get('status')}",
            "status": asset.get("status") or "candidate",
        })

    graph["nodes"].sort(key=lambda item: str(item["id"]))
    graph["edges"].sort(key=lambda item: (item["from"], item.get("to") or "", item["relation"], item.get("symbol") or ""))
    return graph


def write_context_bundle(output_path, source_files, metadata, analysis):
    source_label = "Page" if analysis["source_kind"] == "page" else "Component"
    lines = [
        f"# Kuikly {source_label} Source Context Bundle",
        "",
        f"Source kind: `{analysis['source_kind']}`",
        f"Public identity: `{analysis['page_id']}`",
        f"Requested source: `{analysis['source_path']}`",
        f"Collected Kotlin files: {len(source_files)}",
        f"Collection truncated: `{analysis['coverage']['truncated']}`",
        "",
        "Read every source section below before implementing the Taro page.",
        "",
        "## Dependency graph",
        "",
        f"Nodes: {len(analysis.get('dependency_graph', {}).get('nodes', []))}; edges: {len(analysis.get('dependency_graph', {}).get('edges', []))}.",
        "",
    ]
    for edge in analysis.get("dependency_graph", {}).get("edges", []):
        target = edge.get("to") or edge.get("status")
        lines.append(f"- `{relative_path(Path(edge['from']), Path(analysis['project_root']))}` -> `{target}` ({edge['relation']}: {edge.get('symbol') or edge['reason']})")
    lines.extend([
        "",
        "## Coverage gaps",
        "",
        f"- Unresolved project symbols: `{analysis['coverage'].get('unresolved_project_symbols', [])}`",
        f"- Ambiguous project symbols: `{analysis['coverage'].get('ambiguous_project_symbols', [])}`",
        f"- Unexpanded dependencies: `{analysis['coverage'].get('unexpanded_dependencies', [])}`",
        f"- Unresolved assets: `{analysis['coverage'].get('unresolved_assets', [])}`",
        f"- Call-site review: `{analysis['coverage'].get('call_site_review_status')}`",
        "",
        "## Source index",
        "",
    ])
    for index, item in enumerate(source_files, 1):
        lines.append(f"{index}. `{item['relative_path']}` — {item['reason']}")
    for index, item in enumerate(source_files, 1):
        path = Path(item["path"])
        lines.extend([
            "",
            f"## Source {index}: {item['relative_path']}",
            "",
            f"Category: `{item['category']}`; dependency depth: `{item['depth']}`; external depth: `{item['external_depth']}`; reason: {item['reason']}.",
            "",
            "```kotlin",
            metadata[path]["text"].rstrip(),
            "```",
        ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Analyze a Kuikly page/component and its project source dependencies.")
    parser.add_argument("source", help="Path to the Kuikly @Page or ComposeView .kt file")
    parser.add_argument(
        "--source-kind",
        choices=("auto", "page", "component"),
        default="auto",
        help="Source identity. auto detects @Page first, then ComposeView/DeclarativeBaseView.",
    )
    parser.add_argument("--output", help="Optional path to write JSON analysis")
    parser.add_argument("--context-output", help="Optional Markdown bundle containing every collected Kotlin source")
    parser.add_argument("--project-root", help="Kuikly project search root; auto-detected by default")
    parser.add_argument("--max-depth", type=int, default=6, help="Maximum recursive project-import depth")
    parser.add_argument("--max-external-depth", type=int, default=3, help="Maximum recursion outside the page feature root")
    parser.add_argument("--max-files", type=int, default=400, help="Safety limit for collected Kotlin files")
    parser.add_argument("--no-feature-files", action="store_true", help="Do not include every Kotlin file in the page feature directory")
    parser.add_argument(
        "--auto-escalate",
        dest="auto_escalate",
        action="store_true",
        default=True,
        help="When truncated by limits, automatically raise depth/files along the completeness ladder (default)",
    )
    parser.add_argument(
        "--no-auto-escalate",
        dest="auto_escalate",
        action="store_false",
        help="Disable automatic limit escalation",
    )
    args = parser.parse_args()

    source_path = Path(args.source).resolve()
    if not source_path.is_file():
        raise SystemExit(f"Source file does not exist: {source_path}")
    project_root = find_project_root(source_path, args.project_root)
    raw_text = strip_comments(read_text(source_path))
    page_match = PAGE_RE.search(raw_text)
    class_match = CLASS_RE.search(raw_text)
    if not class_match:
        raise SystemExit(f"Could not find a Kuikly class in {source_path}")

    if args.source_kind == "auto":
        if page_match:
            source_kind = "page"
        elif re.search(r"\b(?:ComposeView|DeclarativeBaseView)\s*<", raw_text):
            source_kind = "component"
        else:
            raise SystemExit(
                f"Could not identify {source_path} as @Page, ComposeView, or DeclarativeBaseView. "
                "Pass --source-kind only after reviewing the declaration."
            )
    else:
        source_kind = args.source_kind

    if source_kind == "page" and not page_match:
        raise SystemExit(f"Could not find @Page annotation in {source_path}")

    raw_page_id = page_match.group(1).strip() if page_match else class_match.group(1)
    page_id = (
        normalize_page_id(raw_page_id, source_path, project_root)
        if page_match
        else class_match.group(1)
    )
    demo_or_sample_path = any(
        part.lower() in {"demo", "demos", "sample", "samples"}
        for part in source_path.parts
    )
    include_feature_files = (
        not args.no_feature_files
        and source_kind == "page"
        and not demo_or_sample_path
    )
    max_depth = args.max_depth
    max_external_depth = args.max_external_depth
    max_files = args.max_files
    escalation_steps = []
    while True:
        source_files, metadata, unresolved_symbols, ambiguous_symbols, unexpanded_dependencies, dependency_graph, truncated = collect_sources(
            source_path,
            project_root,
            max_depth,
            max_external_depth,
            max_files,
            include_feature_files,
            source_kind,
        )
        if not args.auto_escalate or not collection_limit_blocked(truncated, unexpanded_dependencies):
            break
        nxt = next_escalation_limits(max_depth, max_external_depth, max_files)
        if not nxt:
            break
        escalation_steps.append({
            "from": {
                "max_depth": max_depth,
                "max_external_depth": max_external_depth,
                "max_files": max_files,
                "truncated": truncated,
                "unexpanded_count": len(unexpanded_dependencies),
                "collected_file_count": len(source_files),
            },
            "to": nxt,
        })
        max_depth = nxt["max_depth"]
        max_external_depth = nxt["max_external_depth"]
        max_files = nxt["max_files"]
    feature_root = find_feature_root(source_path)
    feature_source_files = [
        item for item in source_files
        if Path(item["path"]) == feature_root or feature_root in Path(item["path"]).parents
    ]
    external_source_files = [item for item in source_files if item not in feature_source_files]
    # Shared dependencies stay in the source bundle, but their private state must not
    # masquerade as state owned by the requested business page.
    aggregate, flags = aggregate_analysis(feature_source_files, metadata)
    dependency_aggregate, dependency_flags = aggregate_analysis(source_files, metadata)
    for key, value in dependency_flags.items():
        flags[key] = flags.get(key, False) or value
    custom_components = sorted(set(aggregate["components"]) - BUILTIN_COMPONENTS)
    asset_locations = locate_assets(aggregate["assets"], source_path, project_root)
    unresolved_assets = [
        item for item in asset_locations
        if item.get("status") in {"unresolved", "ambiguous"}
    ]
    call_sites = find_call_sites(source_path, metadata, project_root, class_match.group(1), page_id, max_call_sites=50)
    dependency_graph = augment_dependency_graph(dependency_graph, project_root, source_path, asset_locations, call_sites)

    # 收集候选集用于查漏，入口可达集才允许进入语义、组件和映射阶段。
    # 同 feature 文件不会仅因目录相同而自动成为页面运行依赖。
    file_nodes = {
        str(node.get("id"))
        for node in dependency_graph.get("nodes", [])
        if str(node.get("id") or "").endswith(".kt")
    }
    adjacency = defaultdict(list)
    reachability_parents = {}
    for edge in dependency_graph.get("edges", []):
        edge_from = str(edge.get("from") or "")
        edge_to = str(edge.get("to") or "")
        if (
            edge_from in file_nodes
            and edge_to in file_nodes
            and edge.get("status") in {None, "resolved", "confirmed", "candidate"}
            and edge.get("relation") != "called-by"
        ):
            adjacency[edge_from].append((edge_to, edge))
    reachable = {str(source_path)}
    queue = deque([str(source_path)])
    while queue:
        current = queue.popleft()
        for child, edge in adjacency.get(current, []):
            if child in reachable:
                continue
            reachable.add(child)
            reachability_parents[child] = {
                "from": current,
                "relation": edge.get("relation"),
                "symbol": edge.get("symbol"),
                "source_line": edge.get("source_line"),
            }
            queue.append(child)
    if source_kind == "component":
        for call_site in call_sites:
            candidate = str(call_site.get("path") or "")
            if candidate and candidate in file_nodes:
                reachable.add(candidate)

    entry_reachable_source_files = []
    for item in source_files:
        next_item = dict(item)
        path_value = str(item.get("path"))
        next_item["reachability"] = (
            "entry-reachable" if path_value in reachable else "collected-candidate"
        )
        if path_value == str(source_path):
            next_item["reachability_path"] = []
        elif path_value in reachability_parents:
            next_item["reachability_path"] = [reachability_parents[path_value]]
        else:
            next_item["reachability_path"] = []
        if path_value in reachable:
            entry_reachable_source_files.append(next_item)
    def owned_by_entry(item):
        raw_from = item.get("from") if isinstance(item, dict) else ""
        if not raw_from:
            return False
        origin = Path(raw_from)
        return origin == feature_root or feature_root in origin.parents

    entry_ambiguous_symbols = [
        item for item in ambiguous_symbols if owned_by_entry(item)
    ]
    entry_unexpanded_dependencies = [
        item for item in unexpanded_dependencies if owned_by_entry(item)
    ]
    entry_unresolved_symbols = sorted({
        str(edge.get("symbol"))
        for edge in (dependency_graph.get("edges") or [])
        if edge.get("status") == "unresolved"
        and owned_by_entry({"from": edge.get("from")})
        and edge.get("symbol")
    })
    external_coverage_debt = {
        "policy": (
            "external-framework-owned: public imported contracts are retained in the graph; "
            "private transitive implementation debt outside the entry feature does not block "
            "entry business conversion"
        ),
        "ambiguous_project_symbols": len(ambiguous_symbols) - len(entry_ambiguous_symbols),
        "unresolved_project_symbols": len(unresolved_symbols) - len(entry_unresolved_symbols),
        "unexpanded_dependencies": len(unexpanded_dependencies) - len(entry_unexpanded_dependencies),
    }
    entry_truncated = bool(entry_unexpanded_dependencies)
    requires_call_site_review = source_kind == "component" or bool(aggregate["params"]) or bool(aggregate["events"])
    call_site_review_status = (
        "required-found-candidates" if requires_call_site_review and call_sites
        else "required-missing" if requires_call_site_review
        else "optional-found-candidates" if call_sites
        else "not-required"
    )
    source_text = metadata[source_path]["text"]
    navigation_calls = [
        value.split("(", 1)[0]
        for value in ROUTER_CALL_RE.findall(source_text)
    ]
    static_demo = bool(
        demo_or_sample_path
        and not NETWORK_RE.search(source_text)
        and not PARAM_RE.search(source_text)
        and not PARAM_EXTENSION_RE.search(source_text)
        and all(call in {"closePage", "closeKuiklyPage"} for call in navigation_calls)
    )
    page_profile = {
        "kind": "static-component-demo" if static_demo else "standard",
        "fast_path": static_demo,
        "evidence": {
            "demo_path": demo_or_sample_path,
            "network_calls": bool(NETWORK_RE.search(source_text)),
            "route_params": bool(PARAM_RE.search(source_text) or PARAM_EXTENSION_RE.search(source_text)),
            "navigation_calls": navigation_calls,
        },
    }

    analysis = {
        "page_profile": page_profile,
        "source_kind": source_kind,
        "source_path": str(source_path),
        "project_root": str(project_root),
        "file_name": source_path.name,
        "class_name": class_match.group(1),
        "raw_page_id": raw_page_id,
        "page_id": page_id,
        "suggested_slug": to_snake(page_id or class_match.group(1)),
        "methods": aggregate["lifecycles"],
        "params": aggregate["params"],
        "observables": aggregate["observables"],
        "components": aggregate["components"],
        "events": aggregate["events"],
        "navigation": {
            "wg_calls": aggregate["wg_calls"],
            "has_close_call": any(name.lower().startswith("close") for name in aggregate["wg_calls"]),
        },
        "network_calls": aggregate["network_calls"],
        "modules": aggregate["modules"],
        "directives": aggregate["directives"],
        "assets": asset_locations,
        "urls": aggregate["urls"],
        "source_files": source_files,
        "candidate_source_files": source_files,
        "entry_reachable_source_files": entry_reachable_source_files,
        "dependency_graph": dependency_graph,
        "call_sites": call_sites,
        "dependency_summary": dependency_aggregate,
        "coverage": {
            "collected_file_count": len(source_files),
            "entry_reachable_file_count": len(entry_reachable_source_files),
            "feature_file_count": len(feature_source_files),
            "external_dependency_file_count": len(external_source_files),
            "max_depth": max_depth,
            "max_external_depth": max_external_depth,
            "max_files": max_files,
            "requested_max_depth": args.max_depth,
            "requested_max_external_depth": args.max_external_depth,
            "requested_max_files": args.max_files,
            "auto_escalate": bool(args.auto_escalate),
            "escalation_steps": escalation_steps,
            "included_feature_files": include_feature_files,
            "requires_call_site_review": requires_call_site_review,
            "call_site_review_status": call_site_review_status,
            "truncated": entry_truncated,
            "unresolved_project_symbols": entry_unresolved_symbols,
            "ambiguous_project_symbols": entry_ambiguous_symbols,
            "unexpanded_dependencies": entry_unexpanded_dependencies,
            "external_coverage_debt_disposition": external_coverage_debt,
            "unresolved_assets": unresolved_assets,
            "complete_enough_to_claim_full_context": (
                not entry_truncated
                and not entry_unresolved_symbols
                and not entry_ambiguous_symbols
                and not entry_unexpanded_dependencies
                and not unresolved_assets
                and call_site_review_status != "required-missing"
            ),
        },
        "unsupported_hints": {
            **flags,
            "has_custom_components": bool(custom_components),
            "custom_components": custom_components,
        },
    }

    payload = json.dumps(analysis, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
    else:
        print(payload)
    if args.context_output:
        write_context_bundle(Path(args.context_output).resolve(), source_files, metadata, analysis)


if __name__ == "__main__":
    main()
