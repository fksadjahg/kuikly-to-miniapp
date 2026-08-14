#!/usr/bin/env python3
"""Validate Taro source integration before final delivery and compiled component graphs after build."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


SOURCE_SUFFIXES = (".js", ".jsx", ".ts", ".tsx")
PIXEL_SOURCE_SUFFIXES = (*SOURCE_SUFFIXES, ".scss", ".css")
RESOLVE_SUFFIXES = ("", ".js", ".jsx", ".ts", ".tsx", ".json", ".scss", ".css")
RPX_TOKEN_RE = re.compile(r"rpx\b", re.I)
INVALID_PX_CASE_TOKEN_RE = re.compile(r"(?<![A-Za-z])(?!PX\b)[Pp][Xx]\b")
NON_PX_LENGTH_LITERAL_RE = re.compile(
    r"(?<![\w.-])-?(?:\d+(?:\.\d+)?|\.\d+)\s*"
    r"(?P<unit>rem|em|vw|vh|vmin|vmax|pt|pc|cm|mm|in|ex|ch)\b",
    re.I,
)
STYLE_COMMENT_OR_STRING_RE = re.compile(
    r"/\*[\s\S]*?\*/|//[^\n]*|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\""
)
STYLE_CLASS_OR_ID_RE = re.compile(r"[.#](?P<name>(?:\\.|[\w-])+)")

BABEL_SCAN = r"""
const fs = require('fs');
const path = require('path');
const root = process.argv[1];
const files = process.argv.slice(2);
const SKIP_KEYS = new Set(['loc', 'start', 'end', 'extra', 'comments', 'tokens']);
let parser;
try {
  parser = require(path.join(root, 'node_modules/@babel/parser'));
} catch (_) {
  parser = require(path.join(root, 'node_modules/babylon'));
}

function walk(node, visit) {
  if (!node || typeof node !== 'object') return;
  visit(node);
  for (const key of Object.keys(node)) {
    if (SKIP_KEYS.has(key)) continue;
    const value = node[key];
    if (Array.isArray(value)) {
      for (const child of value) {
        if (child && typeof child.type === 'string') walk(child, visit);
      }
    } else if (value && typeof value.type === 'string') {
      walk(value, visit);
    }
  }
}

function containsJsx(node) {
  let found = false;
  walk(node, (child) => {
    if (child.type === 'JSXElement' || child.type === 'JSXFragment') found = true;
  });
  return found;
}

function rootObjectName(node) {
  let current = node;
  while (current && (
    current.type === 'MemberExpression' || current.type === 'OptionalMemberExpression'
  )) current = current.object;
  return current && current.type === 'Identifier' ? current.name : null;
}

function templateExpressionRisks(expression) {
  const risks = new Set();
  walk(expression, (node) => {
    if (node.type === 'UnaryExpression' && ['typeof', 'delete', 'void'].includes(node.operator)) {
      risks.add(`JavaScript-only unary operator ${node.operator}`);
    } else if (
      node.type === 'CallExpression' || node.type === 'OptionalCallExpression' ||
      node.type === 'NewExpression'
    ) {
      risks.add('function/new call');
    } else if (
      node.type === 'OptionalMemberExpression' || node.type === 'ChainExpression' ||
      (node.type === 'LogicalExpression' && node.operator === '??')
    ) {
      risks.add('optional/nullish operator');
    } else if (node.type === 'ArrayExpression' || node.type === 'ObjectExpression') {
      risks.add('inline array/object normalization');
    } else if (
      node.type === 'MemberExpression' && ['pageStore', 'store'].includes(rootObjectName(node))
    ) {
      risks.add('whole Store member read');
    }
  });
  return Array.from(risks).sort();
}

function collectTemplateExpressionIssues(ast) {
  const issues = [];
  const seen = new Set();
  function record(test, owner) {
    for (const risk of templateExpressionRisks(test)) {
      const line = (test.loc && test.loc.start && test.loc.start.line) || 1;
      const key = `${line}:${owner}:${risk}`;
      if (seen.has(key)) continue;
      seen.add(key);
      issues.push({ line, owner, risk });
    }
  }
  walk(ast.program, (node) => {
    if (
      node.type === 'IfStatement' &&
      (containsJsx(node.consequent) || containsJsx(node.alternate))
    ) {
      record(node.test, 'JSX-controlling if');
    } else if (
      node.type === 'ConditionalExpression' &&
      (containsJsx(node.consequent) || containsJsx(node.alternate))
    ) {
      record(node.test, 'JSX conditional');
    } else if (node.type === 'LogicalExpression') {
      if (containsJsx(node.right) && !containsJsx(node.left)) {
        record(node.left, 'JSX logical condition');
      } else if (containsJsx(node.left) && !containsJsx(node.right)) {
        record(node.right, 'JSX logical condition');
      }
    }
  });
  return issues;
}

const output = {};
for (const file of files) {
  try {
    const ast = parser.parse(fs.readFileSync(file, 'utf8'), {
      sourceType: 'unambiguous',
      plugins: ['jsx', 'classProperties', 'objectRestSpread', 'dynamicImport', 'decorators-legacy'],
    });
    const imports = [];
    const namedExports = [];
    let hasDefaultExport = false;
    let hasExportAll = false;
    for (const node of ast.program.body) {
      if (node.type === 'ImportDeclaration') {
        imports.push({
          source: node.source.value,
          specifiers: node.specifiers.map((item) => ({
            type: item.type,
            imported: item.imported ? item.imported.name || item.imported.value : null,
            local: item.local ? item.local.name : null,
          })),
        });
      } else if (node.type === 'ExportDefaultDeclaration') {
        hasDefaultExport = true;
      } else if (node.type === 'ExportAllDeclaration') {
        hasExportAll = true;
      } else if (node.type === 'ExportNamedDeclaration') {
        if (node.declaration) {
          if (node.declaration.id && node.declaration.id.name) namedExports.push(node.declaration.id.name);
          for (const decl of node.declaration.declarations || []) {
            if (decl.id && decl.id.name) namedExports.push(decl.id.name);
          }
        }
        for (const item of node.specifiers || []) namedExports.push(item.exported.name || item.exported.value);
        if (node.source) {
          imports.push({
            source: node.source.value,
            specifiers: (node.specifiers || []).map((item) => {
              const imported = item.local ? item.local.name || item.local.value : null;
              return {
                type: imported === 'default' ? 'ImportDefaultSpecifier' : 'ImportSpecifier',
                imported,
                local: item.exported ? item.exported.name || item.exported.value : null,
              };
            }),
          });
        }
      }
    }
    output[file] = {
      imports,
      namedExports,
      hasDefaultExport,
      hasExportAll,
      templateExpressionIssues: collectTemplateExpressionIssues(ast),
    };
  } catch (error) {
    output[file] = { parseError: error.message };
  }
}
process.stdout.write(JSON.stringify(output));
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--miniapp-root", required=True, type=Path)
    parser.add_argument("--target", action="append", default=[], type=Path)
    parser.add_argument("--component-entry", action="append", default=[], type=Path)
    parser.add_argument("--route", action="append", default=[])
    parser.add_argument("--compiled-entry", action="append", default=[])
    parser.add_argument("--validate-wxml", action="store_true")
    parser.add_argument(
        "--no-eslint-fix",
        action="store_true",
        help="validate without first applying the project ESLint's safe automatic fixes",
    )
    return parser.parse_args()


def absolute(root: Path, value: Path) -> Path:
    return value.resolve() if value.is_absolute() else (root / value).resolve()


def collect_sources(root: Path, targets: list[Path], errors: list[str]) -> list[Path]:
    files: set[Path] = set()
    for target_arg in targets:
        target = absolute(root, target_arg)
        if not target.exists():
            errors.append(f"Target does not exist: {target}")
            continue
        if target.is_file():
            if target.suffix in SOURCE_SUFFIXES:
                files.add(target)
            continue
        for path in target.rglob("*"):
            if path.is_file() and path.suffix in SOURCE_SUFFIXES:
                files.add(path.resolve())
    return sorted(files)


def validate_px_only(root: Path, targets: list[Path], errors: list[str]) -> None:
    """转换目标的显式长度只允许大写 PX；比例、时间和角度不属于此门禁。"""
    files: set[Path] = set()
    for target_arg in targets:
        target = absolute(root, target_arg)
        if not target.exists():
            continue
        if target.is_file():
            if target.suffix in PIXEL_SOURCE_SUFFIXES:
                files.add(target)
            continue
        files.update(
            path.resolve()
            for path in target.rglob("*")
            if path.is_file() and path.suffix in PIXEL_SOURCE_SUFFIXES
        )
    for path in sorted(files):
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in RPX_TOKEN_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            errors.append(
                f"Forbidden geometry token in {path}:{line}: {match.group(0)!r}; use uppercase PX"
            )
        for match in INVALID_PX_CASE_TOKEN_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            errors.append(
                f"Forbidden lowercase px or mixed-case pixel token in "
                f"{path}:{line}: {match.group(0)!r}; "
                "use uppercase PX so Taro 2 pxtransform does not rewrite it to rpx"
            )
        for match in NON_PX_LENGTH_LITERAL_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            errors.append(
                f"Forbidden non-PX length literal in {path}:{line}: "
                f"{match.group(0)!r}; use an equivalent uppercase PX value"
            )


def validate_style_encoding_and_selectors(root: Path, targets: list[Path], errors: list[str]) -> None:
    """微信 WXSS 对编码和选择器比 Sass 更严格，源码阶段先拒绝已知晚失败写法。"""
    files: set[Path] = set()
    for target_arg in targets:
        target = absolute(root, target_arg)
        if not target.exists():
            continue
        if target.is_file() and target.suffix in {".scss", ".css"}:
            files.add(target)
        elif target.is_dir():
            files.update(
                path.resolve()
                for path in target.rglob("*")
                if path.is_file() and path.suffix in {".scss", ".css"}
            )
    for path in sorted(files):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(
                f"Invalid UTF-8 stylesheet {path} at byte {exc.start}; WeChat WXSS "
                "compilation will fail"
            )
            continue
        replacement = text.find("\ufffd")
        if replacement >= 0:
            line = text.count("\n", 0, replacement) + 1
            errors.append(
                f"Unicode replacement character in stylesheet {path}:{line}; restore "
                "the original character or replace it with an ASCII-safe identifier"
            )
        masked = STYLE_COMMENT_OR_STRING_RE.sub(
            lambda match: " " * len(match.group(0)),
            text,
        )
        for match in STYLE_CLASS_OR_ID_RE.finditer(masked):
            name = match.group("name")
            if any(ord(char) > 127 for char in name):
                line = text.count("\n", 0, match.start()) + 1
                errors.append(
                    f"Non-ASCII CSS class/id in {path}:{line}: {match.group(0)!r}; "
                    "keep visible copy in data/text but map style identifiers to stable "
                    "ASCII names before Taro emits WXSS"
                )


def validate_maintainability_comments(files: list[Path], errors: list[str]) -> None:
    if not files:
        return
    validator = Path(__file__).with_name("validate_maintainability_comments.py")
    result = subprocess.run(
        [sys.executable, str(validator), *(str(path) for path in files)],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return
    output = result.stderr.strip() or result.stdout.strip() or "maintainability comment validation failed"
    for line in output.splitlines():
        cleaned = line.strip()
        if cleaned:
            errors.append(cleaned.removeprefix("ERROR: ").strip())


def validate_taro2_source_preflight(files: list[Path], errors: list[str]) -> None:
    if not files:
        return
    validator = Path(__file__).with_name("validate_taro2_source.py")
    result = subprocess.run(
        [sys.executable, str(validator), *(str(path) for path in files)],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return
    output = result.stderr.strip() or result.stdout.strip() or "Taro 2 source preflight failed"
    for line in output.splitlines():
        cleaned = line.strip()
        if cleaned:
            errors.append(cleaned.removeprefix("ERROR: ").strip())


def validate_taro2_render_scope(files: list[Path], errors: list[str]) -> None:
    """Reject render patterns known to compile into Taro 2 white screens."""
    validator = Path(__file__).with_name("validate_taro2_render_scope.py")
    for path in files:
        if path.suffix not in {".js", ".jsx"}:
            continue
        result = subprocess.run(
            [sys.executable, str(validator), str(path)],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            continue
        output = result.stderr.strip() or result.stdout.strip() or "Taro 2 render-scope validation failed"
        for line in output.splitlines():
            cleaned = line.strip()
            if cleaned:
                errors.append(cleaned.removeprefix("ERROR: ").strip())


def babel_scan(root: Path, files: list[Path], errors: list[str]) -> dict[str, dict]:
    if not files:
        return {}
    node = shutil.which("node")
    if not node:
        errors.append("node is unavailable; cannot run the target project's Babel parser")
        return {}
    result = subprocess.run(
        [node, "-e", BABEL_SCAN, str(root), *(str(path) for path in files)],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        errors.append(f"Babel parser bootstrap failed: {result.stderr.strip() or result.stdout.strip()}")
        return {}
    try:
        metadata = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        errors.append(f"Babel parser returned invalid JSON: {exc}")
        return {}
    for file, details in metadata.items():
        if details.get("parseError"):
            errors.append(f"Syntax error in {file}: {details['parseError']}")
        for issue in details.get("templateExpressionIssues") or []:
            errors.append(
                f"Unsafe Taro 2 template expression in {file}:{issue.get('line', 1)}: "
                f"{issue.get('owner')} contains {issue.get('risk')}; precompute a final "
                "scalar/list/boolean in JavaScript and let JSX/WXML consume only that value"
            )
    return metadata


def validate_eslint(
    root: Path,
    files: list[Path],
    errors: list[str],
    *,
    apply_fixes: bool = True,
) -> dict[str, int | str | bool]:
    """Apply safe local ESLint fixes, then reject every remaining error or warning."""
    if not files:
        return {"status": "not-applicable", "errors": 0, "warnings": 0, "autofix_attempted": False}
    eslint_configs = [
        root / ".eslintrc",
        root / ".eslintrc.js",
        root / ".eslintrc.json",
        root / "eslint.config.js",
    ]
    eslint_config = next((path for path in eslint_configs if path.is_file()), None)
    if eslint_config is None:
        return {"status": "not-configured", "errors": 0, "warnings": 0, "autofix_attempted": False}
    eslint = root / "node_modules/.bin/eslint"
    if not eslint.exists():
        errors.append(
            f"Project ESLint config exists but local ESLint is unavailable: {eslint}; "
            "install the target project's locked dependencies instead of using npx"
        )
        return {"status": "unavailable", "errors": 0, "warnings": 0, "autofix_attempted": False}
    eslint_args = [
        str(eslint),
        "--config",
        str(eslint_config),
        "--resolve-plugins-relative-to",
        str(root),
        "--format",
        "json",
        "--rule",
        "react/no-multi-comp:error",
        "--rule",
        "react/no-array-index-key:error",
        "--rule",
        (
            'no-restricted-syntax:["error",{"selector":'
            '"VariableDeclarator[id.name=/^render[A-Z]/]",'
            '"message":"Taro generated files must not declare nested renderXxx '
            'components; extract a single default-export component per file"}]'
        ),
        *(str(path) for path in files),
    ]
    if apply_fixes:
        # Only fixes declared safe by the target project's locked ESLint rules are applied.
        subprocess.run(
            [eslint_args[0], "--fix", *eslint_args[1:]],
            cwd=root,
            capture_output=True,
            text=True,
        )
    result = subprocess.run(
        eslint_args,
        cwd=root,
        capture_output=True,
        text=True,
    )
    try:
        reports = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        errors.append(
            "ESLint returned non-JSON output: "
            f"{result.stderr.strip() or result.stdout.strip() or 'unknown ESLint failure'}"
        )
        return {
            "status": "invalid-output",
            "errors": 0,
            "warnings": 0,
            "autofix_attempted": apply_fixes,
        }

    error_count = 0
    warning_count = 0
    for report in reports:
        error_count += int(report.get("errorCount", 0))
        warning_count += int(report.get("warningCount", 0))
        for message in report.get("messages", []):
            severity = "error" if message.get("severity") == 2 else "warning"
            rule = message.get("ruleId") or "parser"
            errors.append(
                f"ESLint {severity} {report.get('filePath')}:{message.get('line', 0)}:"
                f"{message.get('column', 0)} [{rule}] {message.get('message', '')}"
            )
    if result.returncode and not reports:
        errors.append(f"ESLint failed: {result.stderr.strip() or 'unknown failure'}")
    return {
        "status": "passed" if error_count == 0 and warning_count == 0 else "failed",
        "errors": error_count,
        "warnings": warning_count,
        "autofix_attempted": apply_fixes,
    }


def resolve_local(root: Path, source_file: Path, specifier: str) -> Path | None:
    if specifier.startswith("@/"):
        base = root / "src" / specifier[2:]
    elif specifier.startswith("."):
        base = source_file.parent / specifier
    else:
        return None
    for suffix in RESOLVE_SUFFIXES:
        candidate = Path(f"{base}{suffix}")
        if candidate.is_file():
            return candidate.resolve()
    if base.is_dir():
        for suffix in RESOLVE_SUFFIXES[1:]:
            candidate = base / f"index{suffix}"
            if candidate.is_file():
                return candidate.resolve()
    return Path(f"{base}.missing").resolve()


def source_exports(path: Path) -> tuple[bool, set[str]]:
    text = path.read_text(encoding="utf-8")
    has_default = bool(re.search(r"\bexport\s+default\b|\bmodule\.exports\s*=|\bexports\.default\s*=", text))
    names = set(re.findall(r"\bexport\s+(?:const|let|var|class|function)\s+([A-Za-z_$][\w$]*)", text))
    names.update(re.findall(r"\bexports\.([A-Za-z_$][\w$]*)\s*=", text))
    for block in re.findall(r"\bexport\s*\{([^}]+)\}", text, re.S):
        for item in block.split(","):
            clean = re.sub(r"/\*.*?\*/", "", item, flags=re.S).strip()
            if not clean:
                continue
            parts = re.split(r"\s+as\s+", clean)
            names.add(parts[-1].strip())
    return has_default, names


def validate_imports(root: Path, metadata: dict[str, dict], errors: list[str]) -> None:
    for file_name, details in metadata.items():
        if details.get("parseError"):
            continue
        source_file = Path(file_name)
        for item in details.get("imports", []):
            specifier = item["source"]
            resolved = resolve_local(root, source_file, specifier)
            if resolved is None:
                continue
            if not resolved.is_file():
                errors.append(f"Unresolved local import in {source_file}: {specifier}")
                continue
            if resolved.suffix not in SOURCE_SUFFIXES:
                continue
            has_default, named = source_exports(resolved)
            for spec in item.get("specifiers", []):
                if spec["type"] == "ImportDefaultSpecifier" and not has_default:
                    errors.append(f"Default import has no default export: {source_file} -> {resolved}")
                if spec["type"] == "ImportSpecifier" and spec.get("imported") not in named:
                    errors.append(
                        f"Named import {spec.get('imported')} is not exported: {source_file} -> {resolved}"
                    )


def validate_component_entries(root: Path, entries: list[Path], metadata: dict[str, dict], errors: list[str]) -> None:
    for entry_arg in entries:
        entry = absolute(root, entry_arg)
        details = metadata.get(str(entry))
        if not entry.is_file():
            errors.append(f"Component entry does not exist: {entry}")
            continue
        if details is None:
            errors.append(f"Component entry was not included in --target syntax scan: {entry}")
            continue
        if details.get("parseError"):
            continue
        if not details.get("hasDefaultExport"):
            errors.append(f"Taro component entry must have a default export: {entry}")
        extras = details.get("namedExports", [])
        if extras or details.get("hasExportAll"):
            detail = ", ".join(extras) if extras else "export *"
            errors.append(
                f"Taro 2 component entry must be default-export-only; move named exports out of {entry}: {detail}"
            )


def validate_routes(root: Path, routes: list[str], errors: list[str]) -> None:
    app_file = root / "src/app.jsx"
    app_text = app_file.read_text(encoding="utf-8") if app_file.is_file() else ""
    for route in routes:
        normalized = route.strip("/")
        source_entry = root / "src" / normalized
        if not any(Path(f"{source_entry}{suffix}").is_file() for suffix in SOURCE_SUFFIXES):
            errors.append(f"Route source entry does not exist: {normalized}")
        if "/pages/" in normalized:
            package_root, page_part = normalized.split("/pages/", 1)
            if f"root: '{package_root}'" not in app_text or f"'pages/{page_part}'" not in app_text:
                errors.append(f"Subpackage route is not registered in src/app.jsx: {normalized}")
        elif f"'{normalized}'" not in app_text:
            errors.append(f"Route is not registered in src/app.jsx: {normalized}")


def compiled_base(compiled_root: Path, current_dir: Path, reference: str) -> Path | None:
    if reference.startswith(("plugin://", "weplugin://", "wx://")):
        return None
    raw = reference[1:] if reference.startswith("/") else str((current_dir / reference).relative_to(compiled_root))
    return (compiled_root / raw).resolve()


def validate_compiled_graph(root: Path, entries: list[str], errors: list[str]) -> list[Path]:
    compiled_root = (root / "dist/weapp").resolve()
    checked: set[Path] = set()
    queue = [(compiled_root / entry.strip("/")).resolve() for entry in entries]
    while queue:
        base = queue.pop(0)
        if base in checked:
            continue
        checked.add(base)
        for suffix in (".js", ".json", ".wxml"):
            artifact = Path(f"{base}{suffix}")
            if not artifact.is_file() or artifact.stat().st_size == 0:
                errors.append(f"Compiled artifact is missing or empty: {artifact}")
        json_file = Path(f"{base}.json")
        if not json_file.is_file():
            continue
        try:
            config = json.loads(json_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid compiled JSON {json_file}: {exc}")
            continue
        for name, reference in config.get("usingComponents", {}).items():
            child = compiled_base(compiled_root, base.parent, reference)
            if child is None:
                continue
            try:
                child.relative_to(compiled_root)
            except ValueError:
                errors.append(f"Compiled component escapes dist/weapp: {name} -> {reference}")
                continue
            queue.append(child)
    return sorted(checked)


def validate_compiled_wxml(nodes: list[Path], errors: list[str]) -> None:
    validator = Path(__file__).with_name("validate_taro2_wxml_bindings.py")
    for base in nodes:
        wxml = Path(f"{base}.wxml")
        if not wxml.is_file() or wxml.stat().st_size == 0:
            continue
        result = subprocess.run(
            [sys.executable, str(validator), str(wxml)],
            capture_output=True,
            text=True,
        )
        if result.returncode:
            errors.append(
                f"Compiled WXML validation failed for {wxml}: "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )


def main() -> int:
    args = parse_args()
    root = args.miniapp_root.resolve()
    errors: list[str] = []
    targets = list(args.target)
    for entry in args.component_entry:
        if entry not in targets:
            targets.append(entry)
    files = collect_sources(root, targets, errors)
    validate_px_only(root, targets, errors)
    validate_style_encoding_and_selectors(root, targets, errors)
    validate_maintainability_comments(files, errors)
    validate_taro2_source_preflight(files, errors)
    validate_taro2_render_scope(files, errors)
    eslint_result = validate_eslint(root, files, errors, apply_fixes=not args.no_eslint_fix)
    # ESLint may rewrite source, so all syntax and contract evidence must use final bytes.
    metadata = babel_scan(root, files, errors)
    validate_imports(root, metadata, errors)
    validate_component_entries(root, args.component_entry, metadata, errors)
    validate_routes(root, args.route, errors)
    compiled_nodes = validate_compiled_graph(root, args.compiled_entry, errors)
    if args.validate_wxml:
        validate_compiled_wxml(compiled_nodes, errors)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(
        f"Validated pre-delivery source: {len(files)} file(s), "
        f"ESLint {eslint_result['status']} "
        f"({eslint_result['errors']} error(s), {eslint_result['warnings']} warning(s)), "
        f"autofix={'attempted' if eslint_result['autofix_attempted'] else 'skipped'}, "
        f"{len(args.component_entry)} component entry(s), {len(args.route)} route(s), "
        f"{len(compiled_nodes)} compiled node(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
