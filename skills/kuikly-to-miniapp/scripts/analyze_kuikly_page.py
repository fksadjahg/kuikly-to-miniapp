#!/usr/bin/env python3
import argparse
import gzip
import hashlib
import json
import os
import re
import tempfile
from collections import defaultdict, deque
from pathlib import Path


PAGE_RE = re.compile(r"@Page\(([^)]+)\)")
CLASS_RE = re.compile(r"\bclass\s+([A-Za-z0-9_]+)\s*(?::|\()")
PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)", re.MULTILINE)
IMPORT_RE = re.compile(
    r"^\s*import\s+([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*(?:\.\*)?)(?:\s+as\s+([A-Za-z0-9_]+))?",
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
ASSET_SYMBOL_RE = re.compile(
    r"ImageUri\.(?:commonAssets|pageAssets)\s*\(\s*"
    r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?P<name>[A-Z][A-Z0-9_]*)"
)
ASSET_PARAMETER_CALL_RE = re.compile(
    r"ImageUri\.(?:commonAssets|pageAssets)\s*\(\s*(?P<name>[a-z_][A-Za-z0-9_]*)\s*\)"
)
STRING_CONSTANT_RE = re.compile(
    r"(?m)^\s*(?:(?:private|internal|protected|public)\s+)?(?:const\s+)?val\s+"
    r"(?P<name>[A-Z][A-Z0-9_]*)\s*(?::\s*String)?\s*=\s*[\"'](?P<value>[^\"']+)[\"']"
)
URL_RE = re.compile(r'"(https?://[^"\s]+)"')
STANDARD_TYPES = {
    "String", "Int", "Long", "Float", "Double", "Boolean", "List", "MutableList",
    "Map", "MutableMap", "Set", "MutableSet", "Pair", "Triple", "Unit", "Any",
    "Array", "JSONObject", "JSONArray", "LinkedHashMap", "HashMap", "ArrayList",
    "HashSet", "StringBuilder", "StringBuffer", "CharSequence", "Number", "Byte",
    "Short", "Char", "Throwable", "Exception", "RuntimeException",
    "IllegalArgumentException",
}
STANDARD_TYPES.update({"LinkedHashMap", "StringBuilder"})
GENERIC_PROJECT_SYMBOLS = {
    "Module", "Config", "Constants", "Result", "State", "Event", "Builder",
    "Factory", "Provider", "Controller", "Manager", "Adapter", "Handler",
    "TAttr", "TEvent",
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
    "InputAttr", "ReplaceWith",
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
INDEX_CACHE_SCHEMA_VERSION = 1
COLLECTION_MODEL_VERSION = "2.0-wide-index-narrow-materialization"
# source-context.md is now an agent navigation index. Raw Kotlin is materialized
# later as capability-scoped packets, each with its own 64 KiB budget.
MAX_SOURCE_CONTEXT_BYTES = 16 * 1024
MAX_CAPABILITY_PACKET_BYTES = 64 * 1024
MAX_CANDIDATE_REACHABLE_RATIO = 4.0
COMPONENT_REPRESENTATIVE_CALL_SITES = 2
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
QUALIFIED_TYPE_RE = re.compile(
    r"\b((?:[a-z_][A-Za-z0-9_]*\.)+[A-Z][A-Za-z0-9_]*)\b"
)
QUALIFIED_CALL_RE = re.compile(
    r"\b((?:[a-z_][A-Za-z0-9_]*\.)+([a-z][A-Za-z0-9_]*))\s*\("
)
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


def top_level_declarations(text):
    """Return only declarations that can legally be imported by file FQN.

    DECL_RE deliberately sees nested classes as well. Indexing those nested
    names as ``package.Name`` makes an unrelated bare symbol look globally
    resolvable (for example a framework ``Module`` can point at another
    file's nested ``Module``). Kotlin imports cannot address such a symbol by
    that FQN, so the dependency index must be scope-aware.
    """
    cleaned = strip_comments(text)
    matches = sorted(
        [*DECL_RE.finditer(cleaned), *FUN_RE.finditer(cleaned)],
        key=lambda item: item.start(),
    )
    values = set()
    depth = 0
    cursor = 0
    quote = None
    escaped = False
    for match in matches:
        while cursor < match.start():
            char = cleaned[cursor]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
            elif char in {'"', "'"}:
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth = max(0, depth - 1)
            cursor += 1
        if depth == 0:
            values.add(match.group(1))
    return sorted(values)


def relative_path(path, root):
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def source_index_manifest(project_root):
    manifest = []
    for path in sorted(iter_kotlin_files(project_root)):
        stat = path.stat()
        manifest.append({
            "path": str(path),
            "mtime_ns": stat.st_mtime_ns,
            "size": stat.st_size,
        })
    return manifest


def default_index_cache_path(project_root):
    cache_key = hashlib.sha256(str(project_root.resolve()).encode("utf-8")).hexdigest()[:20]
    return Path("/tmp/kuikly-to-miniapp/.cache/kotlin-index") / f"{cache_key}.json.gz"


def source_index_parser_fingerprint():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def load_cached_metadata(cache_path, project_root, manifest):
    if not cache_path.is_file():
        return None
    try:
        with gzip.open(cache_path, "rt", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if (
        document.get("schema_version") != INDEX_CACHE_SCHEMA_VERSION
        or document.get("project_root") != str(project_root.resolve())
        or document.get("parser_fingerprint") != source_index_parser_fingerprint()
        or document.get("manifest") != manifest
    ):
        return None
    metadata = {}
    for item in document.get("metadata") or []:
        path = Path(item["path"])
        metadata[path] = {
            "package": item.get("package") or "",
            "declarations": item.get("declarations") or [],
            "index_declarations": item.get("index_declarations") or [],
            "toplevel_callables": item.get("toplevel_callables") or [],
            "text": item.get("text") or "",
        }
    return metadata if len(metadata) == len(manifest) else None


def write_cached_metadata(cache_path, project_root, manifest, metadata):
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema_version": INDEX_CACHE_SCHEMA_VERSION,
        "parser_fingerprint": source_index_parser_fingerprint(),
        "project_root": str(project_root.resolve()),
        "manifest": manifest,
        "metadata": [
            {"path": str(path), **value}
            for path, value in sorted(metadata.items(), key=lambda item: str(item[0]))
        ],
    }
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{cache_path.name}.", suffix=".tmp", dir=cache_path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        with gzip.open(temporary_path, "wt", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, separators=(",", ":"))
        os.replace(temporary_path, cache_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def source_indices_from_metadata(metadata):
    by_fqn = {}
    by_simple = defaultdict(set)
    by_toplevel_callable = defaultdict(set)
    by_package = defaultdict(set)
    for path, item in metadata.items():
        package = item["package"]
        if package:
            by_package[package].add(path)
        for name in item["index_declarations"]:
            by_simple[name].add(path)
            if package:
                by_fqn[f"{package}.{name}"] = path
        for name in item["toplevel_callables"]:
            by_toplevel_callable[name].add(path)
    return by_fqn, by_simple, by_toplevel_callable, by_package, metadata


def build_source_index(project_root, cache_path=None):
    project_root = project_root.resolve()
    cache_path = Path(cache_path).resolve() if cache_path else default_index_cache_path(project_root)
    manifest = source_index_manifest(project_root)
    metadata = load_cached_metadata(cache_path, project_root, manifest)
    cache_status = "hit" if metadata is not None else "miss"
    if metadata is None:
        metadata = {}
        for entry in manifest:
            path = Path(entry["path"])
            text = read_text(path)
            metadata[path] = {
                "package": package_name(text),
                "declarations": declarations(text),
                "index_declarations": top_level_declarations(text),
                "toplevel_callables": sorted(toplevel_callables(text)),
                "text": text,
            }
        write_cached_metadata(cache_path, project_root, manifest, metadata)
    indices = source_indices_from_metadata(metadata)
    return (*indices, {
        "status": cache_status,
        "path": str(cache_path),
        "file_count": len(manifest),
        "schema_version": INDEX_CACHE_SCHEMA_VERSION,
    })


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
            if (
                token not in PASCAL_DENYLIST
                and token not in FRAMEWORK_TYPES
                and token not in STANDARD_TYPES
                and token not in GENERIC_PROJECT_SYMBOLS
            ):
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

    # A bare Kotlin symbol cannot resolve to another package without an
    # explicit import, alias, wildcard import or receiver/signature evidence.
    # Global uniqueness is repository trivia, not a language-level edge.
    cross_package = external_candidates
    if len(cross_package) == 1:
        if looks_like_project_type(token) or relation in {"inherits", "acquires-module"}:
            unresolved.add(token)
            edges.append(make_edge(
                path, None, relation, f"cross-package symbol {token} requires import evidence",
                symbol=token, line=line, status="unresolved", candidates=cross_package,
            ))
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
        # Record framework imports too. They are authoritative language-level
        # bindings and must not be re-resolved against project declarations.
        explicitly_imported.add(local_name)
        if import_path.startswith(FRAMEWORK_IMPORT_PREFIXES):
            continue
        if import_path.endswith(".*"):
            package = import_path[:-2]
            for candidate in by_package.get(package, set()):
                for name in metadata[candidate]["index_declarations"]:
                    if re.search(rf"\b{re.escape(name)}\b", body):
                        explicitly_imported.add(name)
                        reason = f"wildcard import {package} uses {name}"
                        resolved[candidate] = reason
                        edges.append(make_edge(
                            path, candidate, "wildcard-import-uses", reason,
                            symbol=name, line=line_for_token(body, name),
                        ))
            continue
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
            callable_candidates = [
                item for item in by_toplevel_callable.get(local_name, set())
                if metadata[item]["package"] == import_package
            ]
            if len(callable_candidates) == 1 and re.search(rf"\b{re.escape(local_name)}\b", body):
                reason = f"import {import_path}"
                resolved[callable_candidates[0]] = reason
                edges.append(make_edge(
                    path, callable_candidates[0], "imports", reason,
                    symbol=local_name, line=line_for_token(body, local_name),
                ))
            else:
                # import package.Object.member / package.Outer.Inner: resolve
                # the nearest importable owner instead of treating the member
                # name as a repository-global symbol.
                owner_fqn = import_package
                owner = None
                while "." in owner_fqn and owner is None:
                    owner = by_fqn.get(owner_fqn)
                    owner_fqn = owner_fqn.rsplit(".", 1)[0]
                if owner and re.search(rf"\b{re.escape(local_name)}\b", body):
                    reason = f"import owner {import_path}"
                    resolved[owner] = reason
                    edges.append(make_edge(
                        path, owner, "imports-owner", reason,
                        symbol=local_name, line=line_for_token(body, local_name),
                    ))
                elif import_package not in by_package:
                    unresolved.add(import_path)

    # Kotlin also permits fully-qualified references without an import. This
    # is language evidence and must remain resolvable after removing the old
    # repository-global uniqueness heuristic.
    for fqn in set(QUALIFIED_TYPE_RE.findall(body)):
        candidate = by_fqn.get(fqn)
        if candidate and candidate != path:
            symbol = fqn.rsplit(".", 1)[-1]
            reason = f"fully-qualified reference {fqn}"
            resolved[candidate] = reason
            explicitly_imported.add(symbol)
            edges.append(make_edge(
                path, candidate, "fully-qualified", reason,
                symbol=symbol, line=line_for_token(body, fqn),
            ))

    for fqn, callable_name in set(QUALIFIED_CALL_RE.findall(body)):
        callable_package = fqn.rsplit(".", 1)[0]
        candidates = [
            item for item in by_toplevel_callable.get(callable_name, set())
            if metadata[item]["package"] == callable_package
        ]
        if len(candidates) == 1 and candidates[0] != path:
            reason = f"fully-qualified callable {fqn}"
            resolved[candidates[0]] = reason
            explicitly_imported.add(callable_name)
            edges.append(make_edge(
                path, candidates[0], "fully-qualified-call", reason,
                symbol=callable_name, line=line_for_token(body, fqn),
            ))

    for token in heritage_types(text):
        if token in explicitly_imported:
            continue
        resolve_named_symbol(
            path, token, body, metadata, by_simple,
            resolved, unresolved, ambiguous, edges,
            relation="inherits", reason_prefix="inherits",
        )

    for token in set(re.findall(r"\b[A-Z][A-Za-z0-9_]+\b", body)):
        # Explicit import is authoritative; skip reclassification as ambiguous.
        if token in explicitly_imported or token in GENERIC_PROJECT_SYMBOLS:
            continue
        # A qualified member such as TextColor.BlackColor, ApiPaths.GET_FOO,
        # PageConfig.InventoryManage or wg.TransitionAnimation is resolved by
        # its receiver/owner. The member name is not a standalone Kotlin type.
        if re.search(rf"\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*{re.escape(token)}\b", body):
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
        # Otherwise skip: a bare callable in another package requires an
        # explicit import, which was resolved above.

    for token in MODULE_RE.findall(text):
        if token in explicitly_imported:
            continue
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


def collect_sources(
    source_path,
    project_root,
    max_depth,
    max_external_depth,
    max_files,
    include_feature,
    source_kind,
    source_index,
):
    by_fqn, by_simple, by_toplevel_callable, by_package, metadata = source_index
    if source_path not in metadata:
        text = read_text(source_path)
        metadata[source_path] = {
            "package": package_name(text),
            "declarations": declarations(text),
            "index_declarations": top_level_declarations(text),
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

    # A same-feature scan is discovery evidence, not a Kotlin reachability edge.
    # Older collector versions seeded every sibling into this queue and then
    # recursively expanded each sibling's imports. That made unrelated pages,
    # dialogs and ViewModels look like entry responsibility. The caller still
    # builds a complete feature candidate index from the repository metadata,
    # but only dependencies resolved from the requested entry enter this queue.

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
            elif source_kind == "component":
                # Component collection intentionally treats a fully collected
                # external direct dependency as a contract leaf. Recursing
                # through that leaf's private graph is page-level ownership
                # and was the main source of core-wide overcollection.
                collected[dependency]["boundary_leaf"] = True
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
            "contract_boundary_leaf": bool(info.get("boundary_leaf")),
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
    constant_values = defaultdict(set)
    for item in source_files:
        path = Path(item["path"])
        text = strip_comments(metadata[path]["text"])
        for match in STRING_CONSTANT_RE.finditer(text):
            constant_values[match.group("name")].add(match.group("value"))
    unique_constants = {
        name: next(iter(values)) for name, values in constant_values.items()
        if len(values) == 1
    }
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
        aggregate["assets"].update(
            unique_constants[match.group("name")]
            for match in ASSET_SYMBOL_RE.finditer(text)
            if match.group("name") in unique_constants
        )
        for parameter_match in ASSET_PARAMETER_CALL_RE.finditer(text):
            parameter_name = parameter_match.group("name")
            aggregate["assets"].update(
                match.group(1)
                for match in re.finditer(
                    rf"\b{re.escape(parameter_name)}\s*=\s*[\"']([^\"']+)[\"']",
                    text,
                )
            )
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


CALL_SITE_SIGNAL_PATTERNS = {
    "attr-config": re.compile(r"\battr\s*\{|\.attr\s*\{"),
    "event-config": re.compile(r"\bevent\s*\{|\.event\s*\{"),
    "imperative-ref": re.compile(r"\b(?:ref|viewRef|controller)\s*\{"),
    "callback": re.compile(r"\b(?:onClick|onConfirm|onCancel|onDismiss|onChange|onSelect)\b"),
    "conditional": re.compile(r"\b(?:vif|velseif|velse|when|if)\b"),
    "collection": re.compile(r"\b(?:vfor|renderList|forEach|map)\b"),
}


def matching_brace(text, opening):
    """Return the closing brace for a Kotlin block while ignoring quoted braces."""
    depth = 0
    quote = None
    escaped = False
    for index in range(opening, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return None


def kotlin_named_blocks(text, pattern):
    """Collect named Kotlin declarations that own a braced body."""
    blocks = []
    for match in pattern.finditer(text):
        opening = text.find("{", match.end())
        if opening < 0:
            continue
        closing = matching_brace(text, opening)
        if closing is None:
            continue
        blocks.append({
            "name": match.group(1),
            "start": match.start(),
            "opening": opening,
            "closing": closing,
        })
    return blocks


def component_class_match(text):
    """Return the declared ComposeView class, not an earlier Attr/model class."""
    class_pattern = re.compile(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)")
    matches = list(class_pattern.finditer(text))
    for index, match in enumerate(matches):
        limit = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        declaration = text[match.start():limit]
        opening = declaration.find("{")
        header = declaration[:opening] if opening >= 0 else declaration
        if re.search(r"\b(?:ComposeView|DeclarativeBaseView)\s*<", header):
            return match
    return None


def component_builder_terms(text, class_name):
    """Find public ViewContainer DSL names that add the selected component class."""
    function_pattern = re.compile(
        r"\bfun\s+(?:[A-Za-z0-9_<>,.*?\s]+\.)?([A-Za-z_][A-Za-z0-9_]*)\s*\("
    )
    terms = []
    for function in kotlin_named_blocks(text, function_pattern):
        header = text[function["start"]:function["opening"]]
        body = text[function["opening"]:function["closing"] + 1]
        if "ViewContainer" not in header:
            continue
        if not re.search(rf"\baddChild\s*\(\s*{re.escape(class_name)}\s*\(", body):
            continue
        terms.append(function["name"])
    return sorted(set(terms))


def wrapper_descriptors(meta, search_terms):
    """Find helper functions whose bodies wrap a direct component invocation."""
    text = strip_comments(meta["text"])
    function_pattern = re.compile(
        r"\bfun\s+(?:[A-Za-z0-9_<>,.*?\s]+\.)?([A-Za-z_][A-Za-z0-9_]*)\s*\("
    )
    owner_pattern = re.compile(r"\b(?:object|class)\s+([A-Z][A-Za-z0-9_]*)[^\n{]*")
    owner_blocks = kotlin_named_blocks(text, owner_pattern)
    descriptors = []
    for function in kotlin_named_blocks(text, function_pattern):
        body = text[function["opening"]:function["closing"] + 1]
        matched_terms = [
            term for term in search_terms
            if re.search(rf"\b{re.escape(term)}\b", body)
        ]
        if not matched_terms:
            continue
        owners = [
            owner["name"] for owner in owner_blocks
            if owner["opening"] < function["start"] < owner["closing"]
        ]
        descriptors.append({
            "function": function["name"],
            "owners": owners[-1:],
            "source_terms": sorted(set(matched_terms)),
        })
    return descriptors


def find_indirect_wrapper_call_sites(
    metadata,
    project_root,
    source_path,
    direct_candidates,
    search_terms,
):
    """Discover callers that reach a component through a one-hop public wrapper."""
    descriptors = []
    direct_paths = {Path(item["path"]) for item in direct_candidates}
    for direct_path in direct_paths:
        meta = metadata.get(direct_path)
        if not meta:
            continue
        for descriptor in wrapper_descriptors(meta, search_terms):
            descriptors.append({
                **descriptor,
                "package": meta.get("package") or "",
                "wrapper_path": str(direct_path),
            })
    if not descriptors:
        return []

    collected = []
    for path, meta in sorted(metadata.items(), key=lambda item: str(item[0])):
        if path == source_path or path in direct_paths:
            continue
        raw_text = strip_comments(meta["text"])
        text = re.sub(r"^\s*(?:package|import)\s+.*$", "", raw_text, flags=re.M)
        hits = []
        chains = []
        first_match_start = None
        for descriptor in descriptors:
            function_name = descriptor["function"]
            owner_names = descriptor["owners"]
            matched = None
            if owner_names:
                visible_owners = visible_source_terms(
                    raw_text,
                    meta.get("package") or "",
                    descriptor["package"],
                    owner_names,
                )
                for owner in sorted(visible_owners):
                    matched = re.search(
                        rf"\b{re.escape(owner)}\s*\.\s*{re.escape(function_name)}\s*\(",
                        text,
                    )
                    if matched:
                        break
            else:
                visible_functions = visible_source_terms(
                    raw_text,
                    meta.get("package") or "",
                    descriptor["package"],
                    [function_name],
                )
                if function_name in visible_functions:
                    matched = re.search(rf"\b{re.escape(function_name)}\s*\(", text)
            if not matched:
                continue
            if first_match_start is None or matched.start() < first_match_start:
                first_match_start = matched.start()
            owner_prefix = f"{owner_names[0]}." if owner_names else ""
            hits.append({
                "term": f"{owner_prefix}{function_name}",
                "line": text.count("\n", 0, matched.start()) + 1,
            })
            chains.append({
                "wrapper_path": descriptor["wrapper_path"],
                "wrapper_symbol": f"{owner_prefix}{function_name}",
                "source_terms": descriptor["source_terms"],
            })
        if not hits:
            continue
        usage_block = call_site_usage_block(text, first_match_start or 0, hits[0]["line"])
        score, coverage_signals = rank_call_site(path, usage_block, hits)
        collected.append({
            "path": str(path),
            "relative_path": relative_path(path, project_root),
            "category": category_for(path),
            "hits": hits,
            "score": score,
            "coverage_signals": coverage_signals,
            "evidence_excerpt": usage_block,
            "call_depth": 2,
            "wrapper_chain": chains,
        })
    return collected


def rank_call_site(path, text, hits):
    signals = sorted(
        name for name, pattern in CALL_SITE_SIGNAL_PATTERNS.items() if pattern.search(text)
    )
    lowered_parts = {part.lower() for part in path.parts}
    if lowered_parts & {"demo", "demos", "sample", "samples"}:
        signals.append("demo")
    stem_token = re.sub(r"[^a-z0-9]", "", path.stem.lower())
    term_tokens = []
    for hit in hits:
        token = re.sub(r"[^a-z0-9]", "", hit["term"].rsplit(".", 1)[-1].lower())
        if token.endswith("view"):
            token = token[:-4]
        term_tokens.append(token)
        if token.startswith("k") and len(token) > 1:
            term_tokens.append(token[1:])
    if "demo" in signals and any(token and token in stem_token for token in term_tokens):
        signals.append("dedicated-demo")
    score = (len(hits) * 10) + (len(set(signals)) * 6)
    if "demo" in signals:
        score += 20
    if "dedicated-demo" in signals:
        score += 24
    if path.name.endswith("Page.kt"):
        score += 4
    return score, sorted(set(signals))


def call_site_excerpt(text, line, radius=3):
    lines = text.splitlines()
    start = max(0, int(line or 1) - radius - 1)
    end = min(len(lines), int(line or 1) + radius)
    return "\n".join(lines[start:end]).strip()


def call_site_usage_block(text, start, fallback_line, max_chars=6000):
    opening = text.find("{", start, min(len(text), start + 500))
    if opening < 0:
        return call_site_excerpt(text, fallback_line)
    depth = 0
    quote = None
    escaped = False
    for index in range(opening, min(len(text), opening + max_chars)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1].strip()
    return text[start:min(len(text), start + max_chars)].strip()


def select_representative_call_sites(candidates, limit):
    remaining = [dict(item) for item in candidates]
    selected = []
    covered_signals = set()
    while remaining and len(selected) < limit:
        remaining.sort(
            key=lambda item: (
                -len(set(item["coverage_signals"]) - covered_signals),
                -item["score"],
                item["relative_path"],
            )
        )
        chosen = remaining.pop(0)
        chosen["selection_rank"] = len(selected) + 1
        chosen["selection_reason"] = (
            "maximizes uncovered public-contract usage signals, then deterministic score"
        )
        selected.append(chosen)
        covered_signals.update(chosen["coverage_signals"])
    selected_paths = {item["path"] for item in selected}
    annotated_candidates = []
    for item in candidates:
        next_item = dict(item)
        next_item["selected"] = item["path"] in selected_paths
        annotated_candidates.append(next_item)
    return selected, annotated_candidates


def visible_source_terms(raw_text, caller_package, source_package, search_terms):
    visible = set(search_terms) if caller_package == source_package else set()
    for import_path, alias in imports_for(raw_text):
        if import_path == f"{source_package}.*":
            visible.update(search_terms)
            continue
        if not import_path.startswith(source_package + "."):
            continue
        imported_name = import_path.rsplit(".", 1)[-1]
        if imported_name in search_terms:
            visible.add(alias or imported_name)
    return visible


def find_call_sites(
    source_path,
    metadata,
    project_root,
    class_name,
    page_id,
    source_kind,
    source_package,
    source_text,
    max_call_sites=30,
):
    search_terms = [class_name]
    if page_id and page_id != class_name:
        search_terms.append(page_id)
    if class_name.endswith("View"):
        search_terms.append(class_name[:-4])
    if source_kind == "component":
        search_terms.extend(component_builder_terms(source_text, class_name))
    collected = []
    for path, meta in sorted(metadata.items(), key=lambda item: str(item[0])):
        if path == source_path:
            continue
        raw_text = strip_comments(meta["text"])
        text = re.sub(r"^\s*(?:package|import)\s+.*$", "", raw_text, flags=re.M)
        visible_terms = visible_source_terms(
            raw_text, meta.get("package") or "", source_package, search_terms
        )
        hits = []
        first_match_start = None
        candidate_terms = visible_terms if source_kind == "component" else search_terms
        for term in sorted(set(term for term in candidate_terms if term)):
            match = re.search(rf"\b{re.escape(term)}\b|\"{re.escape(term)}\"", text)
            if match:
                if first_match_start is None:
                    first_match_start = match.start()
                hits.append({
                    "term": term,
                    "line": text.count("\n", 0, match.start()) + 1,
                })
        if hits:
            usage_block = call_site_usage_block(
                text, first_match_start or 0, hits[0]["line"]
            )
            score, coverage_signals = rank_call_site(path, usage_block, hits)
            collected.append({
                "path": str(path),
                "relative_path": relative_path(path, project_root),
                "category": category_for(path),
                "hits": hits,
                "score": score,
                "coverage_signals": coverage_signals,
                "evidence_excerpt": usage_block,
            })
    indirect = find_indirect_wrapper_call_sites(
        metadata,
        project_root,
        source_path,
        collected,
        search_terms,
    ) if source_kind == "component" else []
    return select_representative_call_sites(collected + indirect, max_call_sites)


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
                "via": call_site.get("wrapper_chain") or [],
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


def render_context_bundle(source_files, metadata, analysis):
    source_label = "Page" if analysis["source_kind"] == "page" else "Component"
    lines = [
        f"# Kuikly {source_label} Source Context Bundle",
        "",
        f"Source kind: `{analysis['source_kind']}`",
        f"Public identity: `{analysis['page_id']}`",
        f"Requested source: `{analysis['source_path']}`",
        f"Entry-responsibility Kotlin files: {len(source_files)}",
        f"Collection truncated: `{analysis['coverage']['truncated']}`",
        f"Indexed candidates: `{analysis['coverage'].get('candidate_index_count')}`",
        f"Context bytes: `{analysis['coverage'].get('source_context_bytes', 'calculating')}` / `{MAX_SOURCE_CONTEXT_BYTES}`",
        "",
        "This file is a navigation index, not a raw-source bundle. Do not load every",
        "candidate or canonical JSON into Agent context. Read the capability packet",
        "manifest, then open only the packet/source IDs assigned to the current stage.",
        "",
        "## Canonical artifacts",
        "",
        "- Full dependency and candidate evidence: `analysis.json`",
        "- Capability packet index: `source-slices/manifest.json`",
        "- Context/token budget: `context-budget.json`",
        "- Raw-source read ledger: `source-read-ledger.json`",
        "",
        "## Dependency graph summary",
        "",
        f"Nodes: {len(analysis.get('dependency_graph', {}).get('nodes', []))}; edges: {len(analysis.get('dependency_graph', {}).get('edges', []))}. Query `analysis.json` by path/symbol; do not inject it whole.",
        "",
    ]
    lines.extend([
        "",
        "## Coverage gaps",
        "",
        f"- Unresolved project symbols: `{len(analysis['coverage'].get('unresolved_project_symbols') or [])}`",
        f"- Ambiguous project symbols: `{len(analysis['coverage'].get('ambiguous_project_symbols') or [])}`",
        f"- Unexpanded dependencies: `{len(analysis['coverage'].get('unexpanded_dependencies') or [])}`",
        f"- Unresolved assets: `{len(analysis['coverage'].get('unresolved_assets') or [])}`",
        f"- Call-site review: `{analysis['coverage'].get('call_site_review_status')}`",
        f"- Contract boundary review: `{analysis['coverage'].get('contract_boundary_review_status')}`",
        f"- Contract boundary leaves: `{len(analysis['coverage'].get('contract_boundary_leaves') or [])}`",
        f"- Collection blockers: `{len(analysis['coverage'].get('collection_blockers') or [])}`",
        "",
        "## Entry-responsibility source index",
        "",
    ])
    call_site_candidates = analysis.get("call_site_candidates") or []
    if call_site_candidates:
        lines.extend(["## Call-site candidate index", ""])
        for item in call_site_candidates[:8]:
            lines.extend([
                (
                    f"- `{item['relative_path']}` selected=`{item.get('selected')}` "
                    f"score=`{item.get('score')}` signals=`{item.get('coverage_signals')}`"
                ),
            ])
        if len(call_site_candidates) > 8:
            lines.append(f"- … {len(call_site_candidates) - 8} more; query by call-site path on demand.")
        lines.append("")
    for index, item in enumerate(source_files[:16], 1):
        lines.append(
            f"{index}. `{item['relative_path']}` — category=`{item['category']}`; "
            f"depth=`{item['depth']}`; reason={item['reason']}"
        )
    if len(source_files) > 16:
        lines.append(
            f"- … {len(source_files) - 16} more responsibility/contract files; "
            "query `analysis.json.entry_reachable_source_files` or the capability manifest on demand."
        )
    candidate_only = analysis.get("candidate_dispositions") or []
    lines.extend([
        "",
        "## Candidate-only summary",
        "",
        f"Candidate-only files: `{len(candidate_only)}`. They remain searchable in `analysis.json` but their raw source must not enter Agent context without a confirmed dependency edge.",
        "",
    ])
    for item in candidate_only[:16]:
        lines.append(f"- `{item['relative_path']}` — `{item['disposition']}`")
    if len(candidate_only) > 16:
        lines.append(f"- … {len(candidate_only) - 16} more; query `analysis.json.candidate_dispositions` on demand.")
    return "\n".join(lines) + "\n"


def write_context_bundle(output_path, content):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")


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
    parser.add_argument("--context-output", help="Optional bounded Markdown navigation index; never contains Kotlin raw source")
    parser.add_argument("--project-root", help="Kuikly project search root; auto-detected by default")
    parser.add_argument("--max-depth", type=int, default=None, help="Maximum recursive project-import depth (page: 6; component: 3)")
    parser.add_argument("--max-external-depth", type=int, default=None, help="Maximum recursion outside the page feature root (page: 3; component: 1)")
    parser.add_argument("--max-files", type=int, default=None, help="Safety limit for collected Kotlin files (page: 400; component: 40)")
    parser.add_argument(
        "--index-cache",
        help="Optional shared gzip JSON cache for the project Kotlin symbol index",
    )
    parser.add_argument("--no-feature-files", action="store_true", help="Do not include every Kotlin file in the page feature directory")
    parser.add_argument(
        "--auto-escalate",
        dest="auto_escalate",
        action="store_true",
        default=None,
        help="When truncated by limits, raise depth/files along the completeness ladder (page default; component opt-in)",
    )
    parser.add_argument(
        "--no-auto-escalate",
        dest="auto_escalate",
        action="store_false",
        help="Disable automatic limit escalation",
    )
    parser.add_argument(
        "--accept-contract-boundaries",
        action="store_true",
        help=(
            "Mark collected component contract leaves reviewed. Use only after checking every "
            "listed leaf does not require private transitive behavior for this conversion."
        ),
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

    if source_kind == "component":
        compose_class_match = component_class_match(raw_text)
        if not compose_class_match:
            raise SystemExit(f"Could not find a ComposeView class in {source_path}")
        class_match = compose_class_match

    if source_kind == "page" and not page_match:
        raise SystemExit(f"Could not find @Page annotation in {source_path}")

    default_limits = (
        {"max_depth": 3, "max_external_depth": 1, "max_files": 40}
        if source_kind == "component"
        else {"max_depth": 6, "max_external_depth": 3, "max_files": 400}
    )
    requested_max_depth = args.max_depth if args.max_depth is not None else default_limits["max_depth"]
    requested_max_external_depth = args.max_external_depth if args.max_external_depth is not None else default_limits["max_external_depth"]
    requested_max_files = args.max_files if args.max_files is not None else default_limits["max_files"]
    auto_escalate = args.auto_escalate if args.auto_escalate is not None else source_kind == "page"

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
    max_depth = requested_max_depth
    max_external_depth = requested_max_external_depth
    max_files = requested_max_files
    escalation_steps = []
    source_index_result = build_source_index(project_root, args.index_cache)
    source_index = source_index_result[:5]
    source_index_cache = source_index_result[5]
    while True:
        source_files, metadata, unresolved_symbols, ambiguous_symbols, unexpanded_dependencies, dependency_graph, truncated = collect_sources(
            source_path,
            project_root,
            max_depth,
            max_external_depth,
            max_files,
            include_feature_files,
            source_kind,
            source_index,
        )
        if not auto_escalate or not collection_limit_blocked(truncated, unexpanded_dependencies):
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
    forward_source_files = list(source_files)
    feature_root = find_feature_root(source_path)
    forward_paths = {item["path"] for item in forward_source_files}
    candidate_source_files = [
        {
            **item,
            "discovery_status": "resolved-from-entry",
            "materialization": "responsibility-or-contract",
        }
        for item in forward_source_files
    ]
    candidate_dispositions = []
    if include_feature_files:
        # Keep the old broad feature scan as a lightweight shadow index. It is
        # useful for detecting missed resolver edges, but directory membership
        # alone is never enough to materialize raw source or assign business
        # responsibility.
        for candidate_path in sorted(iter_kotlin_files(feature_root)):
            path_value = str(candidate_path)
            if path_value in forward_paths:
                continue
            meta = metadata[candidate_path]
            candidate = {
                "path": path_value,
                "relative_path": relative_path(candidate_path, project_root),
                "depth": "candidate",
                "external_depth": 0,
                "reason": f"same feature root {feature_root.name}; no confirmed entry edge",
                "category": category_for(candidate_path),
                "package": meta["package"],
                "declarations": meta["declarations"],
                "contract_boundary_leaf": False,
                "discovery_status": "candidate-only",
                "materialization": "index-only",
            }
            candidate_source_files.append(candidate)
            candidate_dispositions.append({
                "path": path_value,
                "relative_path": candidate["relative_path"],
                "disposition": "indexed-not-materialized",
                "reason": "same feature membership is discovery evidence, not an entry reachability edge",
                "promotion_rule": (
                    "materialize only after import/same-package/call/DSL/contract evidence "
                    "connects this file to an entry-responsibility symbol"
                ),
            })
    feature_source_files = [
        item for item in forward_source_files
        if Path(item["path"]) == feature_root or feature_root in Path(item["path"]).parents
    ]
    external_source_files = [item for item in forward_source_files if item not in feature_source_files]
    contract_boundary_leaves = [
        {
            "path": item["path"],
            "reason": item["reason"],
            "depth": item["depth"],
            "external_depth": item["external_depth"],
            "disposition": "collected-contract-leaf",
            "promotion_rule": (
                "expand when conversion depends on private state, side effects, error/settle order, "
                "platform implementation, or behavior not stated by the public source contract"
            ),
        }
        for item in external_source_files
        if item.get("contract_boundary_leaf")
    ]
    contract_boundary_review_status = (
        "reviewed" if contract_boundary_leaves and args.accept_contract_boundaries
        else "required-missing" if contract_boundary_leaves
        else "not-required"
    )
    # Candidate graph facts may include shared transitive dependencies, but their
    # private state must not masquerade as state owned by the requested page.
    aggregate, flags = aggregate_analysis(feature_source_files, metadata)
    dependency_aggregate, dependency_flags = aggregate_analysis(forward_source_files, metadata)
    for key, value in dependency_flags.items():
        flags[key] = flags.get(key, False) or value
    custom_components = sorted(set(aggregate["components"]) - BUILTIN_COMPONENTS)
    asset_locations = locate_assets(aggregate["assets"], source_path, project_root)
    unresolved_assets = [
        item for item in asset_locations
        if item.get("status") in {"unresolved", "ambiguous"}
    ]
    call_site_limit = COMPONENT_REPRESENTATIVE_CALL_SITES if source_kind == "component" else 30
    call_sites, call_site_candidates = find_call_sites(
        source_path,
        metadata,
        project_root,
        class_match.group(1),
        page_id,
        source_kind,
        metadata[source_path]["package"],
        raw_text,
        max_call_sites=call_site_limit,
    )
    dependency_graph = augment_dependency_graph(dependency_graph, project_root, source_path, asset_locations, call_sites)
    existing_source_paths = {item["path"] for item in source_files}
    for call_site in call_sites:
        if call_site["path"] in existing_source_paths:
            continue
        source_files.append({
            "path": call_site["path"],
            "relative_path": call_site["relative_path"],
            "depth": "reverse",
            "external_depth": "reverse",
            "reason": f"representative call-site rank {call_site['selection_rank']}",
            "category": "call-site",
            "package": metadata[Path(call_site["path"])]["package"],
            "declarations": metadata[Path(call_site["path"])]["declarations"],
            "contract_boundary_leaf": False,
        })
        existing_source_paths.add(call_site["path"])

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
    graph_reachable = set(reachable)
    if source_kind == "page":
        # A page owns its feature-local implementation plus the first external
        # contract it actually references. Private imports behind BasePager,
        # shared UI components, routers, or network engines remain searchable
        # graph candidates until Analyzer promotes a concrete behavior edge.
        # This prevents one shared facade from materializing an entire core.
        feature_owned_paths = {
            path_value for path_value in graph_reachable
            if Path(path_value) == feature_root or feature_root in Path(path_value).parents
        }
        responsibility_paths = set(feature_owned_paths) | {str(source_path)}
        for edge in dependency_graph.get("edges", []):
            edge_from = str(edge.get("from") or "")
            edge_to = str(edge.get("to") or "")
            if (
                edge_from in feature_owned_paths
                and edge_to in file_nodes
                and edge.get("status") in {None, "resolved", "confirmed", "candidate"}
                and edge.get("relation") != "called-by"
            ):
                responsibility_paths.add(edge_to)
        reachable = responsibility_paths
    if source_kind == "component":
        for call_site in call_sites:
            candidate = str(call_site.get("path") or "")
            if candidate and candidate in file_nodes:
                reachable.add(candidate)

    selected_call_sites_by_path = {item["path"]: item for item in call_sites}
    entry_reachable_source_files = []
    for item in source_files:
        next_item = dict(item)
        path_value = str(item.get("path"))
        if (
            source_kind == "page"
            and path_value in reachable
            and not (Path(path_value) == feature_root or feature_root in Path(path_value).parents)
        ):
            next_item["contract_boundary_leaf"] = True
        next_item["reachability"] = (
            "entry-reachable" if path_value in reachable else "collected-candidate"
        )
        if path_value == str(source_path):
            next_item["reachability_path"] = []
        elif path_value in reachability_parents:
            next_item["reachability_path"] = [reachability_parents[path_value]]
        elif path_value in selected_call_sites_by_path:
            next_item["reachability_path"] = [{
                "from": path_value,
                "relation": "called-by",
                "symbol": selected_call_sites_by_path[path_value]["hits"][0]["term"],
                "source_line": selected_call_sites_by_path[path_value]["hits"][0]["line"],
            }]
        else:
            next_item["reachability_path"] = []
        if path_value in reachable:
            entry_reachable_source_files.append(next_item)
    responsibility_paths = {item["path"] for item in entry_reachable_source_files}
    responsibility_feature_files = [
        item for item in entry_reachable_source_files
        if Path(item["path"]) == feature_root or feature_root in Path(item["path"]).parents
    ]
    responsibility_external_files = [
        item for item in entry_reachable_source_files
        if item not in responsibility_feature_files and item.get("depth") != "reverse"
    ]
    for item in candidate_source_files:
        path_value = str(item.get("path") or "")
        if path_value in responsibility_paths:
            item["discovery_status"] = "resolved-from-entry"
            item["materialization"] = "responsibility-or-contract"
            if (
                source_kind == "page"
                and not (Path(path_value) == feature_root or feature_root in Path(path_value).parents)
            ):
                item["contract_boundary_leaf"] = True
        else:
            was_resolved = item.get("discovery_status") == "resolved-from-entry"
            item["discovery_status"] = "candidate-only"
            item["materialization"] = "index-only"
            if was_resolved:
                candidate_dispositions.append({
                    "path": path_value,
                    "relative_path": item.get("relative_path"),
                    "disposition": "indexed-behind-contract-boundary",
                    "reason": (
                        "reachable only through private imports of an external contract; "
                        "not page responsibility without a promoted behavior edge"
                    ),
                    "promotion_rule": (
                        "promote when Analyzer proves private state, side effects, error/settle order, "
                        "platform implementation, or another behavior needed by the page"
                    ),
                })
    if source_kind == "page":
        contract_boundary_leaves = [
            {
                "path": item["path"],
                "reason": item["reason"],
                "depth": item["depth"],
                "external_depth": item["external_depth"],
                "disposition": "materialized-public-contract",
                "promotion_rule": (
                    "promote a specific indexed dependency when this file's public contract is "
                    "insufficient to explain page-visible behavior"
                ),
            }
            for item in entry_reachable_source_files
            if item.get("contract_boundary_leaf")
            or not (
                Path(item["path"]) == feature_root
                or feature_root in Path(item["path"]).parents
            )
        ]
        # Page boundary leaves are fully materialized and Analyzer-visible;
        # their private transitive imports stay indexed. This is a mechanical
        # responsibility policy, not evidence of manual review or a waiver of
        # unresolved behavior.
        contract_boundary_review_status = (
            "policy-bounded-first-external-contract" if contract_boundary_leaves else "not-required"
        )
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
        "required-selected-representatives" if requires_call_site_review and call_sites
        else "required-missing" if requires_call_site_review
        else "optional-selected-representatives" if call_sites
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

    forward_reachable_count = sum(
        1 for item in entry_reachable_source_files if item["path"] in forward_paths
    )
    candidate_count = len(candidate_source_files)
    candidate_reachable_ratio = round(
        candidate_count / max(1, forward_reachable_count), 3
    )
    collection_blockers = []
    reachable_forward_paths = {
        item["path"] for item in entry_reachable_source_files
        if item["path"] in forward_paths
    }
    materialized_without_entry_edge = [
        item for item in candidate_source_files
        if item.get("materialization") != "index-only"
        and item["path"] not in reachable_forward_paths
    ]
    if materialized_without_entry_edge:
        collection_blockers.append({
            "kind": "unreachable-source-materialized",
            "materialized_without_entry_edge": len(materialized_without_entry_edge),
            "entry_reachable_count": forward_reachable_count,
            "allowed_count": 0,
            "paths": [item["path"] for item in materialized_without_entry_edge[:40]],
            "next_action": (
                "move files without confirmed dependency edges to candidate_source_files; "
                "raw source may be materialized only after a concrete promotion edge"
            ),
        })
    all_call_site_signals = {
        signal
        for item in call_site_candidates
        for signal in item.get("coverage_signals") or []
    }
    selected_call_site_signals = {
        signal
        for item in call_sites
        for signal in item.get("coverage_signals") or []
    }
    call_site_signal_gaps = sorted(all_call_site_signals - selected_call_site_signals)
    if source_kind == "component" and call_site_signal_gaps:
        collection_blockers.append({
            "kind": "representative-call-site-coverage-incomplete",
            "missing_signals": call_site_signal_gaps,
            "selected_limit": COMPONENT_REPRESENTATIVE_CALL_SITES,
            "next_action": (
                "review candidate excerpts and adjust representative ranking or explicitly "
                "classify uncovered usage modes before Gate A"
            ),
        })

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
        "collection_model": COLLECTION_MODEL_VERSION,
        "source_files": source_files,
        "candidate_source_files": candidate_source_files,
        "candidate_dispositions": candidate_dispositions,
        "entry_reachable_source_files": entry_reachable_source_files,
        "dependency_graph": dependency_graph,
        "call_sites": call_sites,
        "call_site_candidates": call_site_candidates,
        "dependency_summary": dependency_aggregate,
        "coverage": {
            "collected_file_count": len(source_files),
            "entry_reachable_file_count": len(entry_reachable_source_files),
            "forward_entry_reachable_file_count": forward_reachable_count,
            "candidate_index_count": candidate_count,
            "candidate_only_count": len(candidate_dispositions),
            "materialized_without_entry_edge_count": len(materialized_without_entry_edge),
            "candidate_reachable_ratio": candidate_reachable_ratio,
            "candidate_reachable_ratio_limit": MAX_CANDIDATE_REACHABLE_RATIO,
            "collection_blockers": collection_blockers,
            "source_context_limit_bytes": MAX_SOURCE_CONTEXT_BYTES,
            "capability_packet_limit_bytes": MAX_CAPABILITY_PACKET_BYTES,
            "source_index_cache": source_index_cache,
            "representative_call_site_limit": call_site_limit,
            "call_site_candidate_count": len(call_site_candidates),
            "selected_call_site_count": len(call_sites),
            "call_site_signal_gaps": call_site_signal_gaps,
            "feature_file_count": len(responsibility_feature_files),
            "external_dependency_file_count": len(responsibility_external_files),
            "indexed_transitive_external_count": max(
                0, len(external_source_files) - len(responsibility_external_files)
            ),
            "contract_boundary_leaves": contract_boundary_leaves,
            "contract_boundary_review_status": contract_boundary_review_status,
            "contract_boundaries_accepted": bool(
                contract_boundary_leaves and args.accept_contract_boundaries
            ),
            "max_depth": max_depth,
            "max_external_depth": max_external_depth,
            "max_files": max_files,
            "requested_max_depth": requested_max_depth,
            "requested_max_external_depth": requested_max_external_depth,
            "requested_max_files": requested_max_files,
            "auto_escalate": bool(auto_escalate),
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
            "dependency_closure": {
                "algorithm": "entry-frontier-fixed-point",
                "fixed_point_reached": bool(
                    not entry_unexpanded_dependencies
                    and not entry_unresolved_symbols
                    and not entry_ambiguous_symbols
                ),
                "status": (
                    "closed"
                    if not entry_unexpanded_dependencies
                    and not entry_unresolved_symbols
                    and not entry_ambiguous_symbols
                    else "blocked"
                ),
                "unresolved_business_edge_count": (
                    len(entry_unexpanded_dependencies)
                    + len(entry_unresolved_symbols)
                    + len(entry_ambiguous_symbols)
                ),
            },
            "complete_enough_to_claim_full_context": (
                not entry_truncated
                and not entry_unresolved_symbols
                and not entry_ambiguous_symbols
                and not entry_unexpanded_dependencies
                and not unresolved_assets
                and call_site_review_status != "required-missing"
                and contract_boundary_review_status != "required-missing"
                and not collection_blockers
            ),
        },
        "unsupported_hints": {
            **flags,
            "has_custom_components": bool(custom_components),
            "custom_components": custom_components,
        },
    }

    context_content = ""
    context_bundle_mode = "navigation-index"
    for _ in range(3):
        context_content = render_context_bundle(entry_reachable_source_files, metadata, analysis)
        context_bytes = len(context_content.encode("utf-8"))
        analysis["coverage"]["source_context_bytes"] = context_bytes
        analysis["coverage"]["source_context_bundle_mode"] = context_bundle_mode
        context_blockers = [
            item
            for item in analysis["coverage"]["collection_blockers"]
            if item.get("kind") != "source-context-too-large"
        ]
        if context_bytes > MAX_SOURCE_CONTEXT_BYTES:
            context_blockers.append({
                "kind": "source-context-too-large",
                "actual_bytes": context_bytes,
                "max_bytes": MAX_SOURCE_CONTEXT_BYTES,
                "next_action": (
                    "shrink navigation samples/counts; keep full candidate/dependency facts "
                    "in canonical JSON and raw source only in capability packets"
                ),
            })
        analysis["coverage"]["collection_blockers"] = context_blockers
        if context_blockers:
            analysis["coverage"]["complete_enough_to_claim_full_context"] = False

    payload = json.dumps(analysis, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
    else:
        print(payload)
    if args.context_output:
        write_context_bundle(Path(args.context_output).resolve(), context_content)


if __name__ == "__main__":
    main()
