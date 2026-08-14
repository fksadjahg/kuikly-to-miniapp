#!/usr/bin/env python3
"""Safely hoist direct render* this.props/state/pageStore member reads.

Only deterministic ``this.<owner>.<identifier>`` reads are rewritten. Bare owner
uses, computed properties, write targets, and other Taro 2 render footguns remain
validator failures for Codex repair.

JSX-returning ``build*`` helpers are discovered too, but their owner reads are not
considered automatically repairable: Taro 2 promotes them to ``renderBuild*`` and
requires values to be passed from the main render method.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import validate_taro2_render_scope as validator


OWNERS = ("props", "state", "pageStore")
READ = re.compile(r"\bthis\.(props|state|pageStore)\.([A-Za-z_$][\w$]*)\b")
LOCAL_DECLARATION = re.compile(
    r"\b(?:const|let|var)\s+(?:\{[^{}]*\}|([A-Za-z_$][\w$]*))"
)
DESTRUCTURE = {
    owner: re.compile(
        rf"\bconst\s*\{{(?P<fields>[^{{}};]*)\}}\s*=\s*this\.{owner}\s*;?"
    )
    for owner in OWNERS
}


def code_mask(text: str) -> str:
    chars = list(text)
    index = 0
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    while index < len(chars):
        char = chars[index]
        next_char = chars[index + 1] if index + 1 < len(chars) else ""
        if line_comment:
            if char == "\n":
                line_comment = False
            else:
                chars[index] = " "
            index += 1
            continue
        if block_comment:
            chars[index] = " "
            if char == "*" and next_char == "/":
                chars[index + 1] = " "
                block_comment = False
                index += 2
            else:
                index += 1
            continue
        if quote:
            chars[index] = " "
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char == "/" and next_char == "/":
            chars[index] = chars[index + 1] = " "
            line_comment = True
            index += 2
            continue
        if char == "/" and next_char == "*":
            chars[index] = chars[index + 1] = " "
            block_comment = True
            index += 2
            continue
        if char in ("'", '"', "`"):
            chars[index] = " "
            quote = char
        index += 1
    return "".join(chars)


def line_indent(text: str, opening: int) -> str:
    line_start = text.rfind("\n", 0, opening) + 1
    method_indent = re.match(r"[ \t]*", text[line_start:opening]).group(0)
    return method_indent + "  "


def field_names(raw: str) -> set[str]:
    names = set()
    for value in raw.split(","):
        item = value.strip()
        if not item or item.startswith("..."):
            continue
        name = re.split(r"[:=]", item, maxsplit=1)[0].strip()
        if re.fullmatch(r"[A-Za-z_$][\w$]*", name):
            names.add(name)
    return names


def rewrite_method(text: str, opening: int, closing: int) -> tuple[str, bool]:
    body = text[opening + 1:closing]
    masked = code_mask(body)
    declared = {
        match.group(1)
        for match in LOCAL_DECLARATION.finditer(masked)
        if match.group(1)
    }
    reads = {owner: set() for owner in OWNERS}
    replacements = []
    for match in READ.finditer(masked):
        # Assignment to the direct member is not a safe automatic rewrite.
        tail = masked[match.end():]
        if re.match(r"\s*(?:=(?!=)|\+\+|--|\+=|-=|\*=|/=)", tail):
            continue
        owner, field = match.groups()
        if field in declared:
            continue
        reads[owner].add(field)
        replacements.append((match.start(), match.end(), field))
    if not replacements:
        return text, False

    for start, end, value in reversed(replacements):
        body = body[:start] + value + body[end:]

    insertions = []
    for owner in OWNERS:
        if not reads[owner]:
            continue
        existing = DESTRUCTURE[owner].search(body)
        if existing:
            known = field_names(existing.group("fields"))
            additions = sorted(reads[owner] - known)
            if additions:
                raw = existing.group("fields").strip()
                merged = ", ".join(filter(None, [raw, *additions]))
                body = body[:existing.start("fields")] + f" {merged} " + body[existing.end("fields"):]
        else:
            insertions.append(
                f"const {{ {', '.join(sorted(reads[owner]))} }} = this.{owner};"
            )
    if insertions:
        indent = line_indent(text, opening)
        prefix = "\n" + "\n".join(indent + item for item in insertions)
        body = prefix + body
    return text[:opening + 1] + body + text[closing:], True


def fix_file(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    changed = False
    # Reverse order keeps earlier method offsets stable.
    methods = list(validator.iter_render_methods(text))
    for name, _parameters, opening, closing, _body in reversed(methods):
        if name.startswith("build"):
            continue
        text, method_changed = rewrite_method(text, opening, closing)
        changed = changed or method_changed
    if changed:
        path.write_text(text, encoding="utf-8")
    return changed


def source_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    return sorted(path for path in target.rglob("*") if path.suffix in {".js", ".jsx"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="JS/JSX file or page/component directory")
    args = parser.parse_args()
    target = Path(args.target).resolve()
    if not target.exists():
        raise SystemExit(f"Target does not exist: {target}")
    changed = [path for path in source_files(target) if fix_file(path)]
    remaining = []
    for path in source_files(target):
        remaining.extend((path, *item) for item in validator.validate_file(path))
    if remaining:
        for path, line, method, message in remaining:
            print(f"{path}:{line}: {method} {message}.")
        raise SystemExit(
            "Applied deterministic member-read fixes, but non-automatic render-scope "
            "issues remain and require Codex repair."
        )
    print(f"Fixed Taro 2 render scope in {len(changed)} file(s): {target}")


if __name__ == "__main__":
    main()
