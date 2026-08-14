#!/usr/bin/env python3
"""Reject compiled WXML patterns that can cause stale data or blank sections."""

import argparse
import re
from pathlib import Path


UNSAFE_STORE_BINDING = re.compile(r"\b(?:store|pageStore)\s*\.")
INVALID_CONDITIONAL_LOOP = re.compile(
    r"<[^>]*(?:wx:(?:else|elif)[^>]*wx:for|wx:for[^>]*wx:(?:else|elif))[^>]*>"
)
RENDER_TEMPLATE_DECLARATION = re.compile(
    r'<template\s+name=["\'](render[A-Za-z0-9_]*)["\']'
)
SLOT_IN_ATTRIBUTE = re.compile(r"=\s*[\"'][^\"']*<slot\b", re.IGNORECASE)
WXML_TAG_IN_ATTRIBUTE = re.compile(
    r'(?:=\s*"[^"]*<\s*/?[A-Za-z][\w:-]*(?:\s|/?>))'
    r"|(?:=\s*'[^']*<\s*/?[A-Za-z][\w:-]*(?:\s|/?>))",
    re.IGNORECASE,
)
AUTO_EVENT_BINDING = re.compile(
    r'\b(?:bind|catch)[a-z]+=["\'](anonymousFunc\d+)["\']'
)
TEMP_SELF_REFERENCE = re.compile(
    r'["\'](?P<name>anonymousState__temp\d+)["\']\s*:\s*(?P=name)\b'
)
DIRECTIVE_EXPRESSION = re.compile(
    r'\bwx:(?P<directive>if|elif)\s*=\s*(?P<quote>["\'])'
    r'\{\{(?P<expression>.*?)\}\}(?P=quote)',
    re.DOTALL,
)
FALLBACK_LITERAL_MEMBER = re.compile(
    r"\([^()]*\|\|\s*(?:\[\s*\]|\{\s*\})\s*\)\s*"
    r"(?:\.[A-Za-z_$][\w$]*|\[)"
)
FUNCTION_CALL = re.compile(
    r"(?<![.\w$])(?P<name>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*\("
)
UNSUPPORTED_DIRECTIVE_KEYWORD = re.compile(
    r"\b(?P<keyword>typeof|instanceof|delete|void|new)\b"
)
UNSUPPORTED_DIRECTIVE_OPERATOR = re.compile(r"(?P<operator>\?\.|\?\?)")
QUOTED_STRING = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' ''', re.VERBOSE)


def has_template_invocation(text, name):
    return re.search(
        rf'<template\s+is=["\']{re.escape(name)}["\']',
        text,
    ) is not None


def main():
    parser = argparse.ArgumentParser(
        description="Validate that compiled Taro 2 WXML uses flattened observable values."
    )
    parser.add_argument("wxml", help="Compiled page WXML file")
    args = parser.parse_args()
    path = Path(args.wxml).resolve()
    if not path.is_file():
        raise SystemExit(f"Compiled WXML does not exist: {path}")

    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise SystemExit(f"{path}: compiled WXML is empty; the page/component can render blank.")

    for directive in DIRECTIVE_EXPRESSION.finditer(text):
        expression = QUOTED_STRING.sub("", directive.group("expression"))
        unsupported_keyword = UNSUPPORTED_DIRECTIVE_KEYWORD.search(expression)
        if unsupported_keyword:
            line = text.count("\n", 0, directive.start()) + 1
            raise SystemExit(
                f"{path}:{line}: compiled wx:{directive.group('directive')} contains "
                f"JavaScript-only keyword `{unsupported_keyword.group('keyword')}`. "
                "Precompute a final field/boolean in render; WXML must not execute "
                "JavaScript type/runtime operators."
            )
        unsupported_operator = UNSUPPORTED_DIRECTIVE_OPERATOR.search(expression)
        if unsupported_operator:
            line = text.count("\n", 0, directive.start()) + 1
            raise SystemExit(
                f"{path}:{line}: compiled wx:{directive.group('directive')} contains "
                f"unsupported operator `{unsupported_operator.group('operator')}`. "
                "Normalize nullability and precompute a final boolean in render."
            )
        unsafe_expression = FALLBACK_LITERAL_MEMBER.search(
            expression
        )
        if unsafe_expression:
            line = text.count("\n", 0, directive.start()) + 1
            raise SystemExit(
                f"{path}:{line}: compiled wx:{directive.group('directive')} contains "
                f"`{unsafe_expression.group(0)}`-style fallback/member evaluation. "
                "Taro 2 leaked JavaScript normalization into WXML; normalize the value "
                "and precompute a simple boolean in render (for example `sourceList` and "
                "`hasSources`), then bind the directive to that boolean."
            )
        function_call = FUNCTION_CALL.search(expression)
        if function_call:
            line = text.count("\n", 0, directive.start()) + 1
            raise SystemExit(
                f"{path}:{line}: compiled wx:{directive.group('directive')} calls "
                f"`{function_call.group('name')}(...)`. WXML directives must consume "
                "a final field/boolean instead of executing a JavaScript function; "
                "precompute the value in render and rebuild."
            )

    match = UNSAFE_STORE_BINDING.search(text)
    if match:
        line = text.count("\n", 0, match.start()) + 1
        raise SystemExit(
            f"{path}:{line}: compiled WXML reads `{match.group(0)}` from a whole MobX "
            "Store object; destructure observable/computed values in render methods so "
            "Taro emits independent template fields."
        )

    match = INVALID_CONDITIONAL_LOOP.search(text)
    if match:
        line = text.count("\n", 0, match.start()) + 1
        raise SystemExit(
            f"{path}:{line}: compiled WXML places `wx:for` and `wx:else/wx:elif` "
            "on the same node. Wrap the mapped JSX collection in a stable View so "
            "Taro emits the conditional directive on the wrapper."
        )

    match = SLOT_IN_ATTRIBUTE.search(text)
    if match:
        line = text.count("\n", 0, match.start()) + 1
        raise SystemExit(
            f"{path}:{line}: compiled WXML writes `<slot />` inside an attribute value "
            "(commonly `class=\"{{<slot />}}\"`). Do not use `children`/slot as a JSX "
            "attribute condition; render children only as a node and pass an explicit "
            "boolean prop such as `customAreaVisible` for className/style/condition logic."
        )

    match = WXML_TAG_IN_ATTRIBUTE.search(text)
    if match:
        line = text.count("\n", 0, match.start()) + 1
        raise SystemExit(
            f"{path}:{line}: compiled WXML writes a WXML tag inside an attribute "
            "value. Taro 2 commonly emits this when a JSX-valued temporary participates "
            "in a conditional expression (for example `content ? <View /> : null`). "
            "Return each static JSX branch directly from the render helper instead."
        )

    unused_templates = sorted(
        name
        for name in set(RENDER_TEMPLATE_DECLARATION.findall(text))
        if not has_template_invocation(text, name)
    )
    if unused_templates:
        raise SystemExit(
            f"{path}: render helper template(s) are declared but never invoked: "
            f"{', '.join(unused_templates)}. Taro 2 can build successfully while the "
            "corresponding runtime section stays blank; keep JSX helpers named render* "
            "and call them from the rendered tree."
        )

    compiled_js = path.with_suffix(".js")
    if compiled_js.is_file():
        js_text = compiled_js.read_text(encoding="utf-8")
        self_reference = TEMP_SELF_REFERENCE.search(js_text)
        if self_reference:
            raise SystemExit(
                f"{compiled_js}: compiled JS reads undefined temporary value "
                f"`{self_reference.group('name')}` while creating page data. Expand the "
                "corresponding JSX helper/list item in the main render tree."
            )

        bound_handlers = set(AUTO_EVENT_BINDING.findall(text))
        empty_handlers = []
        for handler in sorted(bound_handlers):
            empty_method = re.compile(
                rf'["\']key["\']\s*:\s*["\']{re.escape(handler)}["\']\s*,\s*'
                rf'["\']value["\']\s*:\s*function\s+{re.escape(handler)}\s*\([^)]*\)\s*\{{\s*\}}'
            )
            if empty_method.search(js_text):
                empty_handlers.append(handler)
        if empty_handlers:
            raise SystemExit(
                f"{compiled_js}: WXML-bound generated event handler(s) compile to an "
                f"empty function: {', '.join(empty_handlers)}. Taro 2 can lose event "
                "parameters passed through render helpers; bind stable class handlers "
                "directly in the main JSX tree."
            )

    print(
        "Validated Taro 2 WXML bindings, directives, helper reachability, and compiled "
        f"JS temporary/event safety: {path}"
    )


if __name__ == "__main__":
    main()
