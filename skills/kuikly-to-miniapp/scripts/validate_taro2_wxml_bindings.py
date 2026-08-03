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

    print(f"Validated Taro 2 WXML bindings, directives, and helper reachability: {path}")


if __name__ == "__main__":
    main()
