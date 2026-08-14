#!/usr/bin/env python3
"""Fast source-only checks for conversion mistakes that fail late in Taro 2."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


SOURCE_SUFFIXES = {".js", ".jsx", ".ts", ".tsx"}
TARO_COMPONENT_NAMES = {
    "Ad", "Audio", "Block", "Button", "Camera", "Canvas", "Checkbox",
    "CheckboxGroup", "CoverImage", "CoverView", "Form", "Icon", "Image",
    "Input", "Label", "ListView", "Map", "MovableArea", "MovableView",
    "Navigator", "Picker", "PickerView", "PickerViewColumn", "Progress",
    "Radio", "RadioGroup", "RichText", "ScrollView", "Slider", "Swiper",
    "SwiperItem", "Switch", "Text", "Textarea", "Video", "View", "WebView",
}
IMPORT_RE = re.compile(
    r"(?m)^\s*import\s+(?P<spec>[\s\S]*?)\s+from\s+['\"](?P<source>[^'\"]+)['\"]\s*;?"
)
REST_PROPS_RE = re.compile(
    r"\b(?:const|let|var)\s*\{[^{};]*\.\.\.[A-Za-z_$][\w$]*[^{};]*\}\s*=\s*this\.props\b"
)
GLOBAL_ESLINT_DISABLE_RE = re.compile(r"(?m)^\s*(?://|/\*)\s*eslint-disable(?!-next-line|-line)\b")
RENDER_PROP_JSX_RE = re.compile(
    r"\b(?:render[A-Z][\w$]*|[A-Za-z_$][\w$]*(?:View|Slot|Content))\s*=\s*"
    r"\{\s*(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>\s*(?:\(\s*)?<"
)
LOCAL_DEFAULT_REEXPORT_RE = re.compile(
    r"(?m)^\s*export\s*\{[^}\n]*\bdefault\s+as\s+[A-Z][A-Za-z0-9_$]*[^}\n]*\}"
    r"\s*from\s*['\"]\.[^'\"]+['\"]\s*;?"
)
UNAUTHENTICATED_INTERNAL_H5_TOKENS = ("getNetBaseUrl", "pagesRoute.webview")
CROSS_SUBPACKAGE_IMPORT_RE = re.compile(r"['\"]@/package-[^/'\"]+/")
COMMON_APPS_EMPTY_HIDE_RE = re.compile(
    r"item\.code\s*===\s*MODULE_CODES\.commonApps[\s\S]{0,160}?"
    r"(?:commonApps|this\.commonApps)\.length\s*>\s*0"
)
OBSERVABLE_FIELD_RE = re.compile(
    r"@observable(?:\.[A-Za-z_$][\w$]*)?\s+"
    r"(?:public\s+|private\s+|protected\s+|readonly\s+|static\s+)*"
    r"(?P<name>[A-Za-z_$][\w$]*)"
)
ARRAY_IS_ARRAY_RE = re.compile(
    r"Array\.isArray\(\s*(?:this\.)?(?P<name>[A-Za-z_$][\w$]*)\s*\)"
)
NUMERIC_METRIC_TRUTHY_FALLBACK_RE = re.compile(
    r"(?:\.\s*|\[\s*['\"])(?P<name>"
    r"currentPeriod|previousPeriod|mainData|subData|diffPercent|"
    r"(?:[A-Za-z_$][\w$]*(?:Count|Amount|Total|Price|Quantity|Number|Num))"
    r")(?:(?=['\"]\s*\])|\b)"
    r"(?:['\"]\s*\])?\s*\|\|\s*(['\"])--\2"
)
CLASS_COMPONENT_RE = re.compile(
    r"\bclass\s+(?P<name>[A-Z][A-Za-z0-9_$]*)\s+extends\s+"
    r"(?:(?:Taro|React)\.)?(?:Pure)?Component\b"
)
FUNCTION_COMPONENT_RE = re.compile(
    r"\bfunction\s+(?P<name>[A-Z][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{"
    r"(?=[\s\S]{0,4000}?\breturn\s*(?:\(\s*)?<)"
)
ARROW_COMPONENT_RE = re.compile(
    r"\b(?:const|let|var)\s+(?P<name>[A-Z][A-Za-z0-9_$]*)\s*=\s*"
    r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>\s*"
    r"(?:(?:\(\s*)?<|\{(?=[\s\S]{0,4000}?\breturn\s*(?:\(\s*)?<))"
)


def line_for(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def imported_local_names(spec: str) -> set[str]:
    names = set()
    spec = spec.strip()
    if spec and not spec.startswith(("{", "*")):
        names.add(spec.split(",", 1)[0].strip())
    named = re.search(r"\{(?P<body>[\s\S]*?)\}", spec)
    if named:
        for part in named.group("body").split(","):
            token = part.strip()
            if not token:
                continue
            names.add(re.split(r"\s+as\s+", token)[-1].strip())
    namespace = re.search(r"\*\s+as\s+([A-Za-z_$][\w$]*)", spec)
    if namespace:
        names.add(namespace.group(1))
    return names


def validate_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    errors = []
    imported_pascal_names = set()
    for match in IMPORT_RE.finditer(text):
        source = match.group("source")
        if source == "@tarojs/components":
            continue
        if source.startswith((".", "@/")):
            imported_pascal_names.update(
                name for name in imported_local_names(match.group("spec"))
                if re.fullmatch(r"[A-Z][A-Za-z0-9_$]*", name)
            )
        collisions = imported_local_names(match.group("spec")) & TARO_COMPONENT_NAMES
        for name in sorted(collisions):
            if re.search(rf"<\s*{re.escape(name)}\b", text):
                errors.append(
                    f"{path}:{line_for(text, match.start())}: local component import {name!r} "
                    "collides with a Taro built-in; alias it (for example WgRadio)"
                )
    code_without_imports = list(text)
    for match in IMPORT_RE.finditer(text):
        code_without_imports[match.start():match.end()] = " " * (match.end() - match.start())
    callable_text = "".join(code_without_imports)
    for pattern in (CLASS_COMPONENT_RE, FUNCTION_COMPONENT_RE, ARROW_COMPONENT_RE):
        imported_pascal_names.update(match.group("name") for match in pattern.finditer(text))
    for name in sorted(imported_pascal_names):
        direct_call = next(
            (
                match
                for match in re.finditer(
                    rf"(?<![\w$.]){re.escape(name)}\s*\(", callable_text
                )
                if not re.search(
                    r"\b(?:new|function)\s*$", callable_text[:match.start()]
                )
            ),
            None,
        )
        if direct_call:
            errors.append(
                f"{path}:{line_for(text, direct_call.start())}: PascalCase JSX view "
                f"{name!r} is called as a plain function; Taro 2 may lower a JSX view to a "
                "class and throw 'Cannot call a class as a function'. Render it as "
                f"<{name} /> or rename a non-component helper to camelCase"
            )
    for match in REST_PROPS_RE.finditer(text):
        errors.append(
            f"{path}:{line_for(text, match.start())}: rest destructuring from this.props is unsafe "
            "for Taro 2; enumerate the forwarded props explicitly"
        )
    for match in GLOBAL_ESLINT_DISABLE_RE.finditer(text):
        errors.append(
            f"{path}:{line_for(text, match.start())}: file/global eslint-disable hides conversion "
            "regressions; use a narrowly scoped eslint-disable-next-line with a reason"
        )
    for match in RENDER_PROP_JSX_RE.finditer(text):
        errors.append(
            f"{path}:{line_for(text, match.start())}: JSX-returning render/slot prop is unreliable "
            "in Taro 2; pass stable data and render children at the call site"
        )
    for match in LOCAL_DEFAULT_REEXPORT_RE.finditer(text):
        errors.append(
            f"{path}:{line_for(text, match.start())}: re-exporting a local default component "
            "through a named API barrel is unsafe in a Taro 2 build graph; import the view "
            "entry directly and keep constants/controllers in the barrel"
        )
    if all(token in text for token in UNAUTHENTICATED_INTERNAL_H5_TOKENS):
        errors.append(
            f"{path}:1: same-origin internal H5 is routed through the plain WebView; "
            "classify the destination and use the project's authenticated WebView contract "
            "so miniapp identity is injected instead of falling back to Official Account OAuth"
        )
    cross_package = CROSS_SUBPACKAGE_IMPORT_RE.search(text)
    if "/kuikly-page/" in path.as_posix() and cross_package:
        errors.append(
            f"{path}:{line_for(text, cross_package.start())}: a kuikly-page subpackage cannot "
            "import JS from another package-* subpackage; reuse a main-package adapter or "
            "navigate to that subpackage's public page contract"
        )
    common_apps_hide = COMMON_APPS_EMPTY_HIDE_RE.search(text)
    if common_apps_hide:
        errors.append(
            f"{path}:{line_for(text, common_apps_hide.start())}: COMMON_APPS must not disappear "
            "when its fetched list is empty; preserve the module and its native 全部应用 fallback"
        )
    observable_fields = {match.group("name") for match in OBSERVABLE_FIELD_RE.finditer(text)}
    for match in ARRAY_IS_ARRAY_RE.finditer(text):
        if match.group("name") not in observable_fields:
            continue
        errors.append(
            f"{path}:{line_for(text, match.start())}: Array.isArray rejects MobX "
            f"ObservableArray field {match.group('name')!r}; normalize observable/array-like "
            "collections at the data boundary (for example with slice/Array.from) and "
            "preserve empty/populated behavior"
        )
    for match in NUMERIC_METRIC_TRUTHY_FALLBACK_RE.finditer(text):
        errors.append(
            f"{path}:{line_for(text, match.start())}: numeric metric "
            f"{match.group('name')!r} uses a truthy fallback to '--', so valid 0 becomes "
            "missing data; normalize null/undefined/empty string explicitly and preserve "
            "numeric or string zero"
        )
    return errors


def collect(paths: list[Path]) -> list[Path]:
    files = set()
    for value in paths:
        path = value.expanduser().resolve()
        if path.is_file() and path.suffix in SOURCE_SUFFIXES:
            files.add(path)
        elif path.is_dir():
            files.update(
                item.resolve() for item in path.rglob("*")
                if item.is_file() and item.suffix in SOURCE_SUFFIXES
            )
    return sorted(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    files = collect(args.paths)
    errors = [error for path in files for error in validate_file(path)]
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Validated Taro 2 source preflight: {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
