#!/usr/bin/env python3
"""Reject Taro 2 render/build helpers that leak instance fields into _createData.

Also rejects known compile/runtime footguns from conversion-pitfalls.md §17–20:
- this._xxx list hacks in render*
- compound nested map sources: (x || []).map / .concat(...).map
- JSX let-init then reassign: let node = <...>
- map callback tuple destructure: .map(([a, b]) =>
- JSX-bearing switch/case dispatch that Taro 2 transforms unreliably
- object props read without an empty-object default during component registration
- renamed props destructuring that Taro 2 can compile back to a non-existent prop
- callback props forwarded from render-helper parameters and compiled as empty functions
- index-zero reads in render without a preceding length guard
- fallback literals followed by member access in render conditions: (x || []).length
- whole-state aliases such as `const state = this.state` that compile to circular page data
- JavaScript-only control expressions (typeof/calls/store objects) that leak into wx:if
"""

import argparse
import re
from pathlib import Path


METHOD_PATTERNS = (
    re.compile(
        r"(?<![\w$])((?:render|build)[A-Za-z0-9_]*)\s*=\s*"
        r"(?:async\s*)?\(([^)]*)\)\s*=>\s*\{"
    ),
    re.compile(r"(?<![\w$])((?:render|build)[A-Za-z0-9_]*)\s*\(([^)]*)\)\s*\{"),
)
INSTANCE_FIELDS = "state|props|pageStore"
SAFE_ALIAS = re.compile(
    rf"\b(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{{[^;]*?\}})\s*=\s*"
    rf"this\.(?:{INSTANCE_FIELDS})\s*;?"
)
STORE_OBJECT_ALIAS = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*this\.pageStore\s*;?"
)
WHOLE_STATE_ALIAS = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*this\.state(?![\w$.])\s*;?"
)
UNSAFE_ACCESS = re.compile(rf"\bthis\.(?:{INSTANCE_FIELDS})\b")
UNSAFE_NESTED_REF = re.compile(r"\bref\s*=\s*\{")
CHILDREN_IN_JSX_ATTRIBUTE = re.compile(
    r"\b[A-Za-z_$][\w$:-]*\s*=\s*\{[^}\n]*(?:\bchildren\b|this\.props\.children\b)",
    re.DOTALL,
)
# pitfalls §17: this._faqList etc. become free identifiers in _createData
UNSAFE_THIS_UNDERSCORE = re.compile(r"\bthis\._[A-Za-z_$]")
# pitfalls §18: compound map sources
COMPOUND_OR_EMPTY_MAP = re.compile(r"\([^)]*\|\|\s*\[\s*\][^)]*\)\s*\.map\s*\(")
CONCAT_THEN_MAP = re.compile(r"\.concat\s*\([^)]*\)\s*\.map\s*\(")
FALLBACK_LITERAL_MEMBER = re.compile(
    r"\([^()]*\|\|\s*(?:\[\s*\]|\{\s*\})\s*\)\s*"
    r"(?:\.[A-Za-z_$][\w$]*|\[)"
)
# pitfalls §19: JSX initial assignment on let
JSX_LET_INIT = re.compile(r"\blet\s+[A-Za-z_$][\w$]*\s*=\s*<")
# pitfalls §20: tuple destructure in map callback
MAP_TUPLE_DESTRUCTURE = re.compile(r"\.map\s*\(\s*\(\s*\[")
# Taro 2 can leave a helper template's wx:for source null when the same helper
# switches between an early JSX return and a later mapped JSX branch.
EARLY_JSX_RETURN = re.compile(r"\bif\s*\([^)]*\)\s*return\s*(?:\(\s*)?<")
MAP_CALL = re.compile(r"\.map\s*\(")
NULL_RETURN = re.compile(r"\breturn\s+null\s*;?")
JSX_RETURN = re.compile(r"\breturn\s*(?:\(\s*)?<")
# pitfalls §23: onClick arrow closes over list row *variable* (not string literals like 'tag').
# Scope stops at first `}` so we do not span into later JSX `{item.key}` attributes.
CLICK_CLOSES_ROW_PARAM = re.compile(
    r"onClick=\{\(\)\s*=>[^}]*"
    r"(?<!['\"`])\b(?:item|friend|group|tag|row|letter)\b(?!['\"`])",
)
PROPS_DESTRUCTURE = re.compile(
    r"\b(?:const|let|var)\s*\{(?P<fields>(?:[^;{}]|\{\})+)\}\s*=\s*this\.props\s*;?"
)
NULL_DEFAULT_PROP = re.compile(
    r"(?P<name>[A-Za-z_$][\w$]*)\s*:\s*(?:null|void\s+0|undefined)"
)
RENAMED_PROP_FIELD = re.compile(
    r"^\s*(?P<source>[A-Za-z_$][\w$]*)\s*:\s*(?P<alias>[A-Za-z_$][\w$]*)\s*$"
)
RENAMED_PROP_CALLBACK = re.compile(
    r"\bon[A-Za-z0-9_$]*\s*=\s*\{\s*"
    r"(?P<alias>[A-Za-z_$][\w$]*)\.[A-Za-z_$][\w$]*\s*\}"
)
CALLBACK_PROP_FROM_LOCAL = re.compile(
    r"\b(?P<prop>on[A-Z][A-Za-z0-9_$]*)\s*=\s*\{\s*(?P=prop)\s*\}"
)
INDEX_ZERO_READ = re.compile(
    r"\b(?P<expression>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+)\s*\[\s*0\s*\]"
)
SWITCH_START = re.compile(r"\bswitch\s*\([^)]*\)\s*\{")
JSX_CASE = re.compile(r"\b(?:case\b[^:]*|default)\s*:[\s\S]*?\breturn\s*(?:\(\s*)?<")
IF_START = re.compile(r"\bif\s*\(")
JSX_RETURN_TAIL = re.compile(r"\s*(?:\{\s*)?return\s*(?:\(\s*)?<")
UNSAFE_TEMPLATE_KEYWORD = re.compile(r"\b(?:typeof|instanceof|delete|void|new)\b")
UNSAFE_TEMPLATE_CALL = re.compile(
    r"(?<![.\w$])[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*\s*\("
)
UNSAFE_STORE_MEMBER = re.compile(r"\b(?:pageStore|store)\s*\.")
WHOLE_STORE_PARAMETER = re.compile(r"(?:^|,)\s*(?:pageStore|store)\s*(?:,|$)")


def find_matching_delimiter(text, opening, open_char, close_char):
    depth = 0
    quote = None
    escaped = False
    line_comment = False
    block_comment = False
    index = opening

    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""

        if line_comment:
            if char == "\n":
                line_comment = False
            index += 1
            continue
        if block_comment:
            if char == "*" and next_char == "/":
                block_comment = False
                index += 2
            else:
                index += 1
            continue
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue

        if char == "/" and next_char == "/":
            line_comment = True
            index += 2
            continue
        if char == "/" and next_char == "*":
            block_comment = True
            index += 2
            continue
        if char in ("'", '"', "`"):
            quote = char
            index += 1
            continue
        if char == open_char:
            depth += 1
        elif char == close_char:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def find_matching_brace(text, opening):
    return find_matching_delimiter(text, opening, "{", "}")


def iter_jsx_if_conditions(body):
    for match in IF_START.finditer(body):
        opening = match.end() - 1
        closing = find_matching_delimiter(body, opening, "(", ")")
        if closing is None or not JSX_RETURN_TAIL.match(body, closing + 1):
            continue
        yield match, body[opening + 1:closing]


def iter_render_methods(text):
    matches = []
    for pattern in METHOD_PATTERNS:
        matches.extend(pattern.finditer(text))
    for match in sorted(matches, key=lambda item: item.start()):
        opening = match.end() - 1
        closing = find_matching_brace(text, opening)
        if closing is not None:
            yield match.group(1), match.group(2), opening, closing, text[opening + 1:closing]


def add_error(errors, text, opening, match, method_name, message):
    absolute_index = opening + 1 + match.start()
    line = text.count("\n", 0, absolute_index) + 1
    errors.append((line, method_name, message))


def validate_file(path):
    text = path.read_text(encoding="utf-8")
    errors = []
    nullable_default_props = {
        match.group("name")
        for block in re.finditer(r"\bdefaultProps\s*=\s*\{([\s\S]*?)\}\s*;?", text)
        for match in NULL_DEFAULT_PROP.finditer(block.group(1))
    }
    for method_name, parameters, opening, _closing, body in iter_render_methods(text):
        nullable = NULL_RETURN.search(body)
        if nullable and JSX_RETURN.search(body):
            add_error(
                errors,
                text,
                opening,
                nullable,
                method_name,
                "mixes `return null` with a JSX return; Taro 2 can promote the helper "
                "to a reusable WXML template whose null invocation still emits an empty/zero-width "
                "node — move the condition and JSX into the main render tree",
            )
        # Taro 2 internally promotes JSX-returning buildFoo() methods to helpers named
        # renderBuildFoo(). Even a local `const {...} = this.props` can still trigger
        # the compiler warning, so build* helpers must receive render-owned values as
        # parameters and contain no template owner access at all.
        if method_name.startswith("build"):
            build_access = UNSAFE_ACCESS.search(body)
            if build_access:
                add_error(
                    errors,
                    text,
                    opening,
                    build_access,
                    method_name,
                    "reads this.props/state/pageStore inside a JSX build* helper; Taro 2 "
                    "promotes it to renderBuild* and can warn even after local destructuring — "
                    "destructure in render() and pass plain values into the helper",
                )

        if method_name != "render" and WHOLE_STORE_PARAMETER.search(parameters):
            store_parameter = re.search(r"\b(?:pageStore|store)\b", body) or re.match(r"", body)
            add_error(
                errors,
                text,
                opening,
                store_parameter,
                method_name,
                "accepts a whole Store object as a JSX render-helper parameter; Taro 2 can "
                "serialize member reads into WXML (for example `pageStore.refreshing`) — "
                "compute final scalar/list/boolean values in render and pass only those values",
            )

        store_alias = STORE_OBJECT_ALIAS.search(body)
        if store_alias:
            add_error(
                errors,
                text,
                opening,
                store_alias,
                method_name,
                f"aliases the whole MobX Store as `{store_alias.group(1)}`; Taro 2 can "
                "serialize that stable object reference into WXML and leave observable "
                "fields such as loading stale, so destructure every render-used value "
                "from this.pageStore instead",
            )
        state_alias = WHOLE_STATE_ALIAS.search(body)
        if state_alias:
            add_error(
                errors,
                text,
                opening,
                state_alias,
                method_name,
                f"aliases the whole component state as `{state_alias.group(1)}`; Taro 2 can "
                "emit `Object.assign(this.__state, { state: this.__state })`, creating a "
                "circular page-data object that WeChat serializes until `Maximum call stack "
                "size exceeded` — destructure every render-used state field instead "
                "(conversion-pitfalls §43.1)",
            )
        body_without_aliases = SAFE_ALIAS.sub("", body)
        access = UNSAFE_ACCESS.search(body_without_aliases)
        if access:
            field = access.group(0).split(".", 1)[1]
            add_error(
                errors,
                text,
                opening,
                access,
                method_name,
                f"directly reads this.{field}; destructure it first, for example "
                "`const { items } = this.pageStore` or `const { activeId } = this.state`",
            )

        underscore = UNSAFE_THIS_UNDERSCORE.search(body)
        if underscore:
            add_error(
                errors,
                text,
                opening,
                underscore,
                method_name,
                "uses this._* inside render*; Taro 2 can drop `this.` and throw "
                "ReferenceError: _xxx is not defined — put lists on Store @computed "
                "or local consts after destructure (conversion-pitfalls §17)",
            )

        for pattern, message in (
            (
                COMPOUND_OR_EMPTY_MAP,
                "maps over a compound `(... || [])` expression; assign to a local "
                "variable first or split an inner render* helper (conversion-pitfalls §18)",
            ),
            (
                CONCAT_THEN_MAP,
                "maps over `.concat(...)` inline; assign the concatenated array to a "
                "local/computed variable first (conversion-pitfalls §18)",
            ),
            (
                FALLBACK_LITERAL_MEMBER,
                "uses a fallback literal followed by member access such as "
                "`(sources || []).length`; Taro 2 can leak that JavaScript expression "
                "into wx:if/wx:elif — normalize the collection and precompute a simple "
                "boolean before JSX (conversion-pitfalls §41.3)",
            ),
            (
                JSX_LET_INIT,
                "initializes a let-binding with JSX; Taro 2 requires "
                "`let node = null` then if-assign JSX (conversion-pitfalls §19)",
            ),
            (
                MAP_TUPLE_DESTRUCTURE,
                "uses `.map(([a, b]) =>` tuple destructuring; use object items and "
                "`item.key` instead (conversion-pitfalls §20)",
            ),
            (
                CLICK_CLOSES_ROW_PARAM,
                "onClick arrow closes over item/friend/group in a render* helper; "
                "Taro 2 can reuse the binding so every row navigates to the last item — "
                "use data-* + dataset handler (conversion-pitfalls §23)",
            ),
        ):
            hit = pattern.search(body)
            if hit:
                add_error(errors, text, opening, hit, method_name, message)

        for if_match, condition in iter_jsx_if_conditions(body):
            issue = None
            if UNSAFE_TEMPLATE_KEYWORD.search(condition):
                issue = "contains a JavaScript-only operator such as `typeof`"
            elif UNSAFE_TEMPLATE_CALL.search(condition):
                issue = "calls a function"
            elif UNSAFE_STORE_MEMBER.search(condition):
                issue = "reads a whole Store object member"
            elif FALLBACK_LITERAL_MEMBER.search(condition):
                issue = "normalizes and reads a fallback literal"
            if issue:
                add_error(
                    errors,
                    text,
                    opening,
                    if_match,
                    method_name,
                    f"uses a JSX-controlling if condition that {issue}; Taro 2 can copy "
                    "that expression verbatim into wx:if and make WeChat WXML compilation "
                    "fail — precompute a final local boolean and branch only on that identifier "
                    "(conversion-pitfalls §41.3)",
                )

        early_return = EARLY_JSX_RETURN.search(body)
        if early_return and MAP_CALL.search(body[early_return.end():]):
            add_error(
                errors,
                text,
                opening,
                early_return,
                method_name,
                "combines an early JSX return with a later `.map()` branch; Taro 2 can "
                "compile the inactive wx:for source as null and crash in `wfor` with "
                "`hasOwnProperty of null` — move the condition to the caller or split "
                "the branches into stable render helpers (conversion-pitfalls §29)",
            )

        for switch_match in SWITCH_START.finditer(body):
            switch_opening = switch_match.end() - 1
            switch_closing = find_matching_brace(body, switch_opening)
            if switch_closing is None:
                continue
            jsx_case = JSX_CASE.search(body[switch_opening + 1:switch_closing])
            if jsx_case:
                add_error(
                    errors,
                    text,
                    opening,
                    switch_match,
                    method_name,
                    "contains JSX-returning switch/case dispatch; the Taro 2 transformer "
                    "requires fragile per-case braces and can fail compilation — replace "
                    "it with sequential guarded `if` returns (conversion-pitfalls §30)",
                )
                break

        for destructure in PROPS_DESTRUCTURE.finditer(body):
            for raw_field in destructure.group("fields").split(","):
                field = raw_field.strip()
                renamed = RENAMED_PROP_FIELD.match(field)
                if renamed:
                    callback_access = next(
                        (
                            match for match in RENAMED_PROP_CALLBACK.finditer(
                                body, destructure.end()
                            )
                            if match.group("alias") == renamed.group("alias")
                        ),
                        None,
                    )
                    if not callback_access:
                        continue
                    absolute_match = re.compile(
                        rf"\b{re.escape(renamed.group('source'))}\s*:"
                    ).search(
                        body,
                        destructure.start("fields"),
                        destructure.end("fields"),
                    )
                    add_error(
                        errors,
                        text,
                        opening,
                        absolute_match or destructure,
                        method_name,
                        f"renames prop `{renamed.group('source')}` to "
                        f"`{renamed.group('alias')}` inside render; Taro 2 can emit "
                        f"`this.__props.{renamed.group('alias')}` even though the real prop is "
                        f"`{renamed.group('source')}` — keep the original prop name and use "
                        "stable class-method adapters for callbacks",
                    )
                    continue
                if not field or "=" in field or ":" in field or field.startswith("..."):
                    continue
                name = field.split()[0]
                member_read = re.search(rf"\b{re.escape(name)}\s*\.", body[destructure.end():])
                if member_read:
                    absolute_match = re.compile(rf"\b{re.escape(name)}\b").search(
                        body,
                        destructure.start("fields"),
                        destructure.end("fields"),
                    )
                    add_error(
                        errors,
                        text,
                        opening,
                        absolute_match or destructure,
                        method_name,
                        f"reads object prop `{name}.*` without a destructuring default; "
                        f"Taro 2 custom components may run _createData with empty props, "
                        f"so use `{name} = {{}}` (conversion-pitfalls §27)",
                    )

            for raw_field in destructure.group("fields").split(","):
                field = raw_field.strip()
                match = re.fullmatch(
                    r"(?P<name>[A-Za-z_$][\w$]*)\s*=\s*\{\s*\}", field
                )
                if not match or match.group("name") not in nullable_default_props:
                    continue
                name = match.group("name")
                member_read = re.search(
                    rf"\b{re.escape(name)}\s*\.", body[destructure.end():]
                )
                if member_read:
                    add_error(
                        errors,
                        text,
                        opening,
                        destructure,
                        method_name,
                        f"uses `{name} = {{}}` but defaultProps declares `{name}: null`; "
                        "JavaScript destructuring defaults only replace undefined, so a "
                        f"real null still crashes `{name}.*` — normalize with "
                        f"`const safe{name[:1].upper() + name[1:]} = {name} || {{}}`",
                    )

        if method_name != "render":
            callback_forward = CALLBACK_PROP_FROM_LOCAL.search(body)
            if callback_forward:
                add_error(
                    errors,
                    text,
                    opening,
                    callback_forward,
                    method_name,
                    f"forwards callback prop `{callback_forward.group('prop')}` from a "
                    "render-helper parameter; Taro 2 can replace that callback with an empty "
                    "anonymousFunc in compiled JS — pass a stable `this.handle*` class method",
                )

        for index_read in INDEX_ZERO_READ.finditer(body):
            expression = index_read.group("expression")
            prior = body[:index_read.start()]
            guarded = re.search(
                rf"\b{re.escape(expression)}\.length\s*(?:>|!==|!=|>=)\s*0\b",
                prior,
            )
            if guarded:
                continue
            add_error(
                errors,
                text,
                opening,
                index_read,
                method_name,
                f"reads `{expression}[0]` without a preceding length guard; observable arrays "
                "warn on an out-of-bounds index during _createData and chained consumers can "
                "crash the MobX render — normalize to a plain array and check length first",
            )

        if method_name == "render":
            continue
        children_attr_match = CHILDREN_IN_JSX_ATTRIBUTE.search(body)
        if children_attr_match:
            add_error(
                errors,
                text,
                opening,
                children_attr_match,
                method_name,
                "uses children/slot inside a JSX attribute expression; Taro 2 can "
                "compile `<slot />` into attributes such as class/style/wx:if, so "
                "render children only as a node and pass an explicit boolean prop "
                "for attribute or condition logic",
            )
        ref_match = UNSAFE_NESTED_REF.search(body)
        if not ref_match:
            continue
        add_error(
            errors,
            text,
            opening,
            ref_match,
            method_name,
            "declares a JSX ref inside a nested render helper; Taro 2 can "
            "hoist the callback and lose loop variables, so move the ref to "
            "the main render method, a child component, or use a selector query",
        )
    return errors


def source_files(target):
    if target.is_file():
        return [target]
    return sorted(path for path in target.rglob("*") if path.suffix in {".js", ".jsx"})


def main():
    parser = argparse.ArgumentParser(
        description="Validate Taro 2 render-method instance-field scoping and known footguns."
    )
    parser.add_argument("target", help="JS/JSX file or page directory")
    args = parser.parse_args()
    target = Path(args.target).resolve()
    if not target.exists():
        raise SystemExit(f"Target does not exist: {target}")

    failures = []
    for path in source_files(target):
        failures.extend((path, *error) for error in validate_file(path))

    if failures:
        for path, line, method_name, message in failures:
            print(f"{path}:{line}: {method_name} {message}.")
        raise SystemExit(1)

    print(f"Validated Taro 2 render scope: {target}")


if __name__ == "__main__":
    main()
