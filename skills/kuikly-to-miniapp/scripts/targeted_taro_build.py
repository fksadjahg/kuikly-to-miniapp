#!/usr/bin/env python3
"""Build one converted Taro page/component in an isolated minimal app graph."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


SOURCE_SUFFIXES = (".jsx", ".js", ".tsx", ".ts")
TARO_RENDER_SCOPE_WARNING = "请先把 this.props 解构出来才进行使用"
WXML_CLASS_ATTRIBUTE = re.compile(r'\bclass="([^"]*)"')
CLASS_TOKEN = re.compile(r"\b[A-Za-z_][\w-]*-[\w-]+\b")
WXSS_CLASS_SELECTOR = re.compile(r"\.([A-Za-z_][\w-]*)")
WXSS_COMMENT_OR_STRING = re.compile(
    r"/\*[\s\S]*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\""
)
WXSS_CLASS_OR_ID = re.compile(r"[.#](?P<name>(?:\\.|[\w-])+)")
FORWARDED_CLASS_PROP = re.compile(
    r"[\"']className[\"']\s*:\s*[\"']([^\"']+)[\"']"
)
COMPILED_PROPS_ACCESS = re.compile(r"\bthis\.__props\.([A-Za-z_$][\w$]*)")
SOURCE_DIRECT_PROP = re.compile(r"\bthis\.props\.([A-Za-z_$][\w$]*)")
SOURCE_PROPS_DESTRUCTURE = re.compile(
    r"\b(?:const|let|var)\s*\{([^;{}]+)\}\s*=\s*this\.props\b"
)
SOURCE_FUNCTION_PROPS = re.compile(
    r"(?:\bfunction\s+[A-Za-z_$][\w$]*\s*|(?:\bconst\s+)?[A-Za-z_$][\w$]*\s*=\s*)?"
    r"\(\s*\{(.*?)\}\s*\)\s*=>"
)
SOURCE_DEFAULT_PROPS = re.compile(r"\bdefaultProps\s*=\s*\{([\s\S]*?)\n\s*\};")
EMPTY_COMPILED_CALLBACK = re.compile(
    r"\b(anonymousFunc\d+)\s*=\s*function\s+\1\s*\([^)]*\)\s*\{\s*\}"
)


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def resolve_entry(target: Path) -> Path:
    if target.is_file() and target.suffix in SOURCE_SUFFIXES:
        return target
    if target.is_dir():
        for name in ("index.jsx", "index.js", "index.tsx", "index.ts"):
            candidate = target / name
            if candidate.is_file():
                return candidate
    raise SystemExit(f"target has no Taro entry: {target}")


def without_suffix(path: Path) -> str:
    return path.with_suffix("").as_posix()


def detect_kind(relative_entry: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    return "page" if "pages" in relative_entry.parts else "component"


def app_config(relative_entry: Path, kind: str) -> str:
    target_route = without_suffix(relative_entry)
    pages = ["__kuikly_target__/index"]
    subpackages = []
    if kind == "page":
        parts = relative_entry.parts
        if "pages" in parts and parts.index("pages") > 0:
            page_index = parts.index("pages")
            root = Path(*parts[:page_index]).as_posix()
            page = without_suffix(Path(*parts[page_index:]))
            subpackages.append({"root": root, "pages": [page]})
        else:
            pages.append(target_route)
    config = {
        "pages": pages,
        "window": {"navigationBarTitleText": "Kuikly Target Build"},
    }
    if subpackages:
        config["subPackages"] = subpackages
    return json.dumps(config, ensure_ascii=False, indent=8)


def app_source(relative_entry: Path, kind: str) -> str:
    config = app_config(relative_entry, kind)
    return f"""import Taro, {{ Component }} from '@tarojs/taro';
import {{ View }} from '@tarojs/components';
import './app.scss';

class TargetBuildApp extends Component {{
    config = {config};

    render() {{
        return <View />;
    }}
}}

Taro.render(<TargetBuildApp />, document.getElementById('app'));
"""


def harness_source(relative_entry: Path, kind: str) -> str:
    if kind == "component":
        target_import = "../" + without_suffix(relative_entry)
        body = f"""import TargetComponent from '{target_import}';

export default class TargetBuildPage extends Component {{
    config = {{ navigationBarTitleText: 'Component Target Build' }};

    render() {{
        return <View><TargetComponent /></View>;
    }}
}}
"""
    else:
        body = """export default class TargetBuildPage extends Component {
    config = { navigationBarTitleText: 'Page Target Build' };

    render() {
        return <View />;
    }
}
"""
    return """import Taro, { Component } from '@tarojs/taro';
import { View } from '@tarojs/components';
""" + body


def prepare_project(project: Path, miniapp_root: Path, entry: Path, kind: str) -> Path:
    source_root = miniapp_root / "src"
    relative_entry = entry.relative_to(source_root)
    for name in ("node_modules", "package.json", "project.config.json"):
        source = miniapp_root / name
        if source.exists():
            (project / name).symlink_to(source, target_is_directory=source.is_dir())
    # config/index.js 用 __dirname 生成 src 别名；必须复制到隔离项目内，否则
    # Taro 会把 usingComponents 写成指向宿主源码的越界相对路径。
    config_root = miniapp_root / "config"
    if config_root.is_dir():
        shutil.copytree(config_root, project / "config")

    # 页面可能复用任意 src 别名依赖。复制完整源码树，既保留隔离构建语义，也避免
    # Taro 2 在别名目标缺失时只抛出不含模块名的 ``path must be string`` 错误。
    # 不能用源码软链接：Taro 会解析成宿主绝对路径并把 WXML 输出到隔离目录外。
    shutil.copytree(source_root, project / "src")
    write_text(project / "src" / "app.jsx", app_source(relative_entry, kind))
    write_text(
        project / "src" / "app.scss",
        "@import '@assets/styles/iconfont.scss';\n",
    )
    write_text(
        project / "src" / "__kuikly_target__" / "index.jsx",
        harness_source(relative_entry, kind),
    )
    return relative_entry


def expected_artifact(output_root: Path, relative_entry: Path) -> Path:
    return output_root / relative_entry.with_suffix("")


def verify_artifact(base: Path) -> list[str]:
    missing = []
    for suffix in (".js", ".json", ".wxml"):
        artifact = Path(f"{base}{suffix}")
        if not artifact.is_file() or artifact.stat().st_size == 0:
            missing.append(str(artifact))
    return missing


def taro_compile_warnings(output: str) -> list[str]:
    """Promote Taro's non-zero-quality render-scope warning to a build blocker."""
    return [
        line.strip()
        for line in output.splitlines()
        if TARO_RENDER_SCOPE_WARNING in line
    ]


def wxml_classes(base: Path) -> set[str]:
    path = Path(f"{base}.wxml")
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8")
    return {
        token
        for attribute in WXML_CLASS_ATTRIBUTE.findall(text)
        for token in CLASS_TOKEN.findall(attribute)
    }


def wxss_classes(base: Path) -> set[str]:
    path = Path(f"{base}.wxss")
    if not path.is_file():
        return set()
    return set(WXSS_CLASS_SELECTOR.findall(path.read_text(encoding="utf-8")))


def wxss_syntax_safety(base: Path) -> list[str]:
    """Catch WXSS bytes/selectors that Taro emits but WeChat DevTools rejects later."""
    path = Path(f"{base}.wxss")
    if not path.is_file():
        return []
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{path} is not valid UTF-8 at byte {exc.start}"]
    failures = []
    replacement = text.find("\ufffd")
    if replacement >= 0:
        line = text.count("\n", 0, replacement) + 1
        failures.append(f"{path}:{line} contains Unicode replacement character U+FFFD")
    masked = WXSS_COMMENT_OR_STRING.sub(lambda match: " " * len(match.group(0)), text)
    for match in WXSS_CLASS_OR_ID.finditer(masked):
        name = match.group("name")
        if any(ord(char) > 127 for char in name):
            line = text.count("\n", 0, match.start()) + 1
            failures.append(
                f"{path}:{line} contains non-ASCII selector identifier "
                f"{match.group(0)!r}; WeChat WXSS can reject the first UTF-8 byte"
            )
    return failures


def wxml_forwards_class_name(base: Path) -> bool:
    path = Path(f"{base}.wxml")
    if not path.is_file():
        return False
    return any(
        "className" in attribute
        for attribute in WXML_CLASS_ATTRIBUTE.findall(path.read_text(encoding="utf-8"))
    )


def forwarded_class_tokens(base: Path) -> set[str]:
    path = Path(f"{base}.js")
    if not path.is_file():
        return set()
    return {
        token
        for value in FORWARDED_CLASS_PROP.findall(path.read_text(encoding="utf-8"))
        for token in CLASS_TOKEN.findall(value)
    }


def misplaced_component_styles(
    owner_base: Path, dependency_base: Path, unique_dynamic_consumer: bool = False
) -> list[str]:
    """Find child-internal classes defined only in a parent custom component WXSS."""
    misplaced = sorted(
        (wxml_classes(dependency_base) & wxss_classes(owner_base))
        - wxss_classes(dependency_base)
    )
    failures = []
    if misplaced:
        failures.append(
            f"{dependency_base}.wxml uses classes defined only in parent custom-component "
            f"WXSS {owner_base}.wxss: {', '.join(misplaced)}; move/import the styles into "
            "the child component because WeChat style isolation blocks parent WXSS"
        )
    if unique_dynamic_consumer and wxml_forwards_class_name(dependency_base):
        forwarded = sorted(
            (forwarded_class_tokens(owner_base) & wxss_classes(owner_base))
            - wxss_classes(dependency_base)
        )
        if forwarded:
            failures.append(
                f"{owner_base}.js forwards className to {dependency_base}.wxml but the "
                f"classes exist only in parent WXSS: {', '.join(forwarded)}; copy/import "
                "the size/layout rules into the child because WeChat style isolation can "
                "otherwise collapse the rendered component to zero size"
            )
    return failures


def component_base(output_root: Path, owner_json: Path, reference: str) -> Path | None:
    """Resolve one local usingComponents entry to its compiled artifact base."""
    if not reference or reference.startswith(("plugin://", "dynamicLib://", "ext://")):
        return None
    raw = reference.split("?", 1)[0]
    candidate = output_root / raw.lstrip("/") if raw.startswith("/") else owner_json.parent / raw
    if candidate.suffix in {".js", ".json", ".wxml"}:
        candidate = candidate.with_suffix("")
    candidate = candidate.resolve()
    try:
        candidate.relative_to(output_root.resolve())
    except ValueError as exc:
        raise ValueError(f"usingComponents path escapes build output: {reference}") from exc
    return candidate


def verify_component_graph(output_root: Path, entry_base: Path) -> tuple[list[dict], list[str]]:
    """Require every reachable local component to have JS/JSON/WXML and a real parent tag."""
    checks = []
    failures = []
    queue = [entry_base.resolve()]
    visited = set()
    while queue:
        owner_base = queue.pop(0)
        if owner_base in visited:
            continue
        visited.add(owner_base)
        owner_json = Path(f"{owner_base}.json")
        owner_wxml = Path(f"{owner_base}.wxml")
        missing_owner = verify_artifact(owner_base)
        owner_wxss_failures = wxss_syntax_safety(owner_base)
        checks.append({
            "component": str(owner_base),
            "artifacts_present": not missing_owner,
            "missing": missing_owner,
            "wxss_syntax_safety_passed": not owner_wxss_failures,
            "wxss_syntax_safety_failures": owner_wxss_failures,
        })
        failures.extend(missing_owner)
        failures.extend(owner_wxss_failures)
        if missing_owner or not owner_json.is_file():
            continue
        try:
            document = json.loads(owner_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"unreadable component JSON {owner_json}: {exc}")
            continue
        wxml_text = owner_wxml.read_text(encoding="utf-8") if owner_wxml.is_file() else ""
        resolved_local_dependencies = []
        for reference in (document.get("usingComponents") or {}).values():
            try:
                candidate = component_base(output_root, owner_json, str(reference))
            except ValueError:
                continue
            if candidate is not None:
                resolved_local_dependencies.append(candidate)
        dynamic_class_consumers = sum(
            1 for candidate in resolved_local_dependencies
            if wxml_forwards_class_name(candidate)
        )
        for alias, reference in (document.get("usingComponents") or {}).items():
            try:
                dependency = component_base(output_root, owner_json, str(reference))
            except ValueError as exc:
                failures.append(str(exc))
                continue
            if dependency is None:
                continue
            tag_present = bool(re.search(rf"<{re.escape(str(alias))}(?:\s|/|>)", wxml_text))
            checks.append({
                "owner": str(owner_base),
                "alias": str(alias),
                "reference": str(reference),
                "compiled_component": str(dependency),
                "tag_present": tag_present,
            })
            if not tag_present:
                failures.append(
                    f"registered component tag <{alias}> is absent from {owner_wxml}"
                )
            dependency_missing = verify_artifact(dependency)
            failures.extend(dependency_missing)
            dependency_wxss_failures = wxss_syntax_safety(dependency)
            failures.extend(dependency_wxss_failures)
            if not dependency_missing and not dependency_wxss_failures:
                style_failures = misplaced_component_styles(
                    owner_base, dependency, dynamic_class_consumers == 1
                ) \
                    if document.get("component") is True else []
                failures.extend(style_failures)
                checks.append({
                    "owner": str(owner_base),
                    "compiled_component": str(dependency),
                    "style_scope_passed": not style_failures,
                    "style_scope_failures": style_failures,
                })
                queue.append(dependency)
    return checks, sorted(set(failures))


def missing_component_owner_styles(output_root: Path, entry_base: Path) -> list[str]:
    """Reject a custom component whose internal classes only exist outside its WXSS.

    The previous graph check compared parent and child component classes, but missed
    the common page -> first custom-component case: the page owned all SCSS while the
    child owning those WXML nodes emitted no WXSS at all.
    """
    failures = []
    queue = [entry_base.resolve()]
    visited = set()
    while queue:
        owner = queue.pop(0)
        if owner in visited:
            continue
        visited.add(owner)
        owner_json = Path(f"{owner}.json")
        if not owner_json.is_file():
            continue
        try:
            document = json.loads(owner_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        owner_classes = wxml_classes(owner)
        local_classes = wxss_classes(owner)
        if document.get("component") is True and owner_classes and not local_classes:
            failures.append(
                f"{owner}.wxml owns classed internal nodes but {owner}.wxss has no "
                "matching class rules; page/ancestor WXSS cannot style custom-component "
                "internals under WeChat style isolation"
            )
        for reference in (document.get("usingComponents") or {}).values():
            try:
                child = component_base(output_root, owner_json, str(reference))
            except ValueError:
                child = None
            if child is not None:
                queue.append(child)
    return sorted(set(failures))


def compiled_wxml_safety(graph_checks: list[dict]) -> list[str]:
    """Run the canonical WXML directive validator for every reachable artifact.

    Taro can exit successfully while emitting JavaScript-only expressions such as
    ``typeof`` into ``wx:if``. WeChat rejects those expressions later, so the target
    build must validate the complete reachable WXML graph before reporting success.
    """
    validator = Path(__file__).with_name("validate_taro2_wxml_bindings.py")
    bases = sorted({
        Path(value)
        for item in graph_checks
        for value in (item.get("component"), item.get("compiled_component"))
        if value
    })
    failures = []
    for base in bases:
        wxml = Path(f"{base}.wxml")
        if not wxml.is_file():
            continue
        result = subprocess.run(
            [sys.executable, str(validator), str(wxml)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        if result.returncode:
            failures.append((result.stdout or "").strip() or f"unsafe compiled WXML: {wxml}")
    return failures


def _object_field_names(fields: str) -> set[str]:
    names = set()
    for raw in fields.split(","):
        field = raw.strip()
        if not field or field.startswith("..."):
            continue
        original = field.split("=", 1)[0].strip().split(":", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z_$][\w$]*", original):
            names.add(original)
    return names


def source_prop_names(target: Path) -> set[str]:
    """Collect public prop names written in the converted target source graph."""
    files = [target] if target.is_file() else sorted(
        child for child in target.rglob("*") if child.suffix in SOURCE_SUFFIXES
    )
    names = set()
    for path in files:
        text = path.read_text(encoding="utf-8")
        names.update(SOURCE_DIRECT_PROP.findall(text))
        for pattern in (SOURCE_PROPS_DESTRUCTURE, SOURCE_FUNCTION_PROPS):
            for match in pattern.finditer(text):
                names.update(_object_field_names(match.group(1)))
        for match in SOURCE_DEFAULT_PROPS.finditer(text):
            names.update(
                re.findall(r"(?m)^\s*([A-Za-z_$][\w$]*)\s*:", match.group(1))
            )
    return names


def compiled_runtime_safety(output_root: Path, target: Path) -> list[str]:
    """Reject Taro-success output whose _createData reads phantom props or empty callbacks."""
    # A page entry commonly delegates most render work to sibling custom
    # components.  Scanning only index.jsx makes every legitimate child prop
    # look "phantom" in the compiled graph.  Treat a file target as the root of
    # its page/component directory so source and compiled scopes match.
    if target.is_file():
        target = target.parent
    source_contract_root = target
    for ancestor in (target, *target.parents):
        if ancestor.name == "src":
            source_contract_root = ancestor
            break
    source_props = source_prop_names(source_contract_root)
    compiled_props = set()
    empty_callbacks = []
    for path in sorted(output_root.rglob("*.js")):
        text = path.read_text(encoding="utf-8")
        compiled_props.update(COMPILED_PROPS_ACCESS.findall(text))
        empty_callbacks.extend(
            f"{path}: {match.group(1)}" for match in EMPTY_COMPILED_CALLBACK.finditer(text)
        )
    failures = []
    phantom_props = sorted(compiled_props - source_props)
    if phantom_props:
        failures.append(
            "compiled _createData reads prop name(s) absent from target source contracts: "
            + ", ".join(phantom_props)
            + "; Taro 2 likely rewrote a renamed props destructure and the component can white-screen"
        )
    if empty_callbacks:
        failures.append(
            "compiled Taro helper callback body is empty: " + ", ".join(empty_callbacks[:20])
            + "; move callback forwarding to stable class methods"
        )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--target", required=True, help="Converted page/component entry or directory")
    parser.add_argument("--kind", choices=("auto", "page", "component"), default="auto")
    parser.add_argument("--output-root", required=True, help="Isolated weapp output directory")
    parser.add_argument("--manifest", help="Optional target-build evidence JSON")
    parser.add_argument("--prepare-only", action="store_true", help="Create/inspect the isolated graph without invoking Taro")
    args = parser.parse_args()

    miniapp_root = Path(args.miniapp_root).expanduser().resolve()
    source_root = miniapp_root / "src"
    entry = resolve_entry(Path(args.target).expanduser().resolve())
    try:
        relative_entry = entry.relative_to(source_root)
    except ValueError as exc:
        raise SystemExit(f"target must be under {source_root}: {entry}") from exc
    kind = detect_kind(relative_entry, args.kind)
    output_root = Path(args.output_root).expanduser().resolve()
    if output_root in {miniapp_root, source_root, Path("/")} or miniapp_root in output_root.parents:
        raise SystemExit("output-root must be an isolated directory outside the miniapp source tree")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="kuikly-target-taro-") as temp_value:
        project = Path(temp_value)
        relative_entry = prepare_project(project, miniapp_root, entry, kind)
        if args.prepare_only:
            payload = {
                "status": "prepared",
                "kind": kind,
                "target": str(entry),
                "relative_entry": relative_entry.as_posix(),
                "app_config": json.loads(app_config(relative_entry, kind)),
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        taro = project / "node_modules" / ".bin" / "taro"
        if not taro.is_file():
            raise SystemExit(f"Taro executable is missing: {miniapp_root / 'node_modules/.bin/taro'}")
        command = [str(taro), "build", "--type", "weapp"]
        result = subprocess.run(
            command,
            cwd=project,
            env={**os.environ, "KUIKLY_TARGET_BUILD": "1"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        print(result.stdout or "", end="")
        if result.returncode:
            raise SystemExit(result.returncode)
        scope_warnings = taro_compile_warnings(result.stdout or "")
        if scope_warnings:
            raise SystemExit(
                "target build contains Taro render-scope warning(s): "
                + "; ".join(scope_warnings)
            )
        generated = project / "dist" / "weapp"
        if not generated.is_dir():
            raise SystemExit(f"target build did not create {generated}")
        if output_root.exists():
            shutil.rmtree(output_root)
        output_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(generated, output_root)

    artifact_base = expected_artifact(output_root, relative_entry)
    graph_checks, missing = verify_component_graph(output_root, artifact_base)
    missing.extend(missing_component_owner_styles(output_root, artifact_base))
    wxml_safety_failures = compiled_wxml_safety(graph_checks)
    missing.extend(wxml_safety_failures)
    runtime_safety_failures = compiled_runtime_safety(output_root, Path(args.target).resolve())
    missing.extend(runtime_safety_failures)
    if missing:
        raise SystemExit("target build component graph invalid: " + ", ".join(missing))
    payload = {
        "schema_version": 1,
        "status": "passed",
        "scope": "target-only",
        "kind": kind,
        "target": str(entry),
        "relative_entry": relative_entry.as_posix(),
        "output_root": str(output_root),
        "compiled_entry": str(artifact_base),
        "component_graph_checks": graph_checks,
        "component_graph_nodes": len({
            item.get("component") or item.get("compiled_component")
            for item in graph_checks
        }),
        "compiled_runtime_safety": {
            "passed": not runtime_safety_failures,
            "failures": runtime_safety_failures,
        },
        "compiled_wxml_safety": {
            "passed": not wxml_safety_failures,
            "failures": wxml_safety_failures,
        },
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    if args.manifest:
        manifest = Path(args.manifest).expanduser().resolve()
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
