#!/usr/bin/env python3
"""Cheap source probe for the unified risk-adaptive conversion pipeline.

The probe is deliberately conservative: it never proves Gate A completeness and
never authorizes generation.  It only chooses the first collection/read budget;
the collector and Gate A remain responsible for promoting incomplete work.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


CAPABILITY_PATTERNS = {
    "state": (r"\bobservable\b", r"\bstate\b", r"\bComposeAttr\b"),
    "events": (r"\bonClick\b", r"\bonTouch", r"\bevent\s*\{", r"\bComposeEvent\b"),
    "lifecycle": (r"\bviewDidLoad\b", r"\bviewDidAppear\b", r"\bviewDidDisappear\b", r"\bviewWillUnload\b"),
    "request": (r"\brequest\s*\(", r"\bhttp", r"\bApi\.", r"\bService\.", r"\bRepository\."),
    "route": (r"\bopenPage\b", r"\bclosePage\b", r"\bnavigate", r"\bpageId\b", r"\bRouter\b"),
    "storage": (r"\b(?:cache|storage|preferences)\b", r"\bMMKV\b"),
    "module_bridge": (r"\bacquireModule\b", r"\bModule\b", r"\bbridge\b", r"\binvokeNative\b"),
    "event_bus": (r"\beventBus\b", r"\bsubscribe\s*\(", r"\bpostEvent\b", r"\bemit\s*\("),
    "timer_async": (r"\bsetTimeout\b", r"\bsetInterval\b", r"\bdelay\s*\(", r"\blaunch\s*\{", r"\basync\s*\{"),
    "ref_controller": (r"\bref\s*\{", r"\bController\b", r"\bscrollTo", r"\bshow\s*\(", r"\bhide\s*\("),
    "list": (r"\bList\s*\{", r"\bLazyColumn\s*\{", r"\bSwiper\s*\{", r"\.forEach\s*\{", r"\.map\s*\{"),
    "assets": (r"\bImage\s*\{", r"\bLottie\b", r"\bR\.(?:drawable|string|color)", r"\bresource"),
    "platform": (r"\bexpect\s+", r"\bactual\s+", r"\bPlatform\b", r"\bandroid\b", r"\bios\b", r"\bohos\b"),
    "data_shape": (
        r"\bobservable(?:List|Set|Map)\b", r"\b(?:isEmpty|isNotEmpty)\s*\(",
        r"\b(?:JSONObject|JSONArray|decodeFromString|parseObject|parseArray)\b",
    ),
    "overlay_presentation": (
        r"\b(?:PopViewSelect|PopOver|ActionSheet|ModalFrame|AlertDialog)\b",
        r"\b(?:createPopover|showActionSheet|showModalFrame)\s*\(",
    ),
    "authenticated_h5": (
        r"\b(?:toH5|toH5CommonPage|WebView)\b", r"\bROUTE_H5_[A-Z0-9_]+\b",
        r"static/index\.html",
    ),
    # Kotlin callback?.invoke(...) is ordinary static callback dispatch and must
    # not promote a presentation component into a dynamic/reflection workflow.
    "dynamic_dispatch": (r"\bClass\.forName\b", r"\breflection\b", r"\bgetMethod\b"),
}

CAPABILITY_REFERENCES = {
    "state": ["kuikly/source-analysis-rules.md §3–8", "mapping/mapping-rules.md §2–4"],
    "events": ["kuikly/kuikly-framework.md §7", "mapping/mapping-rules.md §8", "mapping/interaction-parity.md"],
    "lifecycle": ["kuikly/kuikly-framework.md §11–12", "kuikly/source-analysis-rules.md §3–8"],
    "request": ["kuikly/kuikly-framework.md §9–12", "kuikly/source-analysis-rules.md §9", "mapping/mapping-rules.md §9"],
    "route": ["kuikly/kuikly-framework.md §9–12", "mapping/mapping-rules.md §10", "miniapp/page-route-map.json"],
    "storage": ["kuikly/kuikly-framework.md §9–12", "mapping/mapping-rules.md §11–12"],
    "module_bridge": ["kuikly/kuikly-framework.md §9–12", "mapping/mapping-rules.md §11–12"],
    "event_bus": ["kuikly/source-analysis-rules.md §12–14", "mapping/mapping-rules.md §10"],
    "timer_async": ["kuikly/kuikly-framework.md §7", "mapping/mapping-rules.md §8"],
    "ref_controller": ["kuikly/kuikly-framework.md §7", "mapping/mapping-rules.md §8"],
    "list": ["kuikly/kuikly-framework.md §8、§13", "kuikly/source-analysis-rules.md §10–11"],
    "assets": ["kuikly/source-analysis-rules.md §10–11", "mapping/mapping-rules.md §5–7"],
    "platform": ["kuikly/source-analysis-rules.md §12–14", "mapping/mapping-rules.md §11–12"],
    "data_shape": ["mapping/mapping-rules.md §4、§7.4", "mapping/conversion-pitfalls.md §31、§40"],
    "overlay_presentation": ["mapping/mapping-rules.md §6.1", "mapping/conversion-pitfalls.md §33、§38"],
    "authenticated_h5": ["mapping/mapping-rules.md §10", "mapping/conversion-pitfalls.md §40.2"],
    "dynamic_dispatch": ["kuikly/source-collection-rules.md §4", "kuikly/source-analysis-rules.md §15–17"],
}


def mask_comments_and_strings(text: str) -> str:
    """Keep newlines/shape while removing comments and string false positives."""
    result = list(text)
    index = 0
    state = "code"
    quote = ""
    while index < len(text):
        char = text[index]
        nxt = text[index + 1] if index + 1 < len(text) else ""
        if state == "line":
            if char == "\n":
                state = "code"
            else:
                result[index] = " "
        elif state == "block":
            if char == "*" and nxt == "/":
                result[index] = result[index + 1] = " "
                index += 1
                state = "code"
            elif char != "\n":
                result[index] = " "
        elif state == "string":
            if char == "\\":
                result[index] = " "
                if index + 1 < len(text):
                    if text[index + 1] != "\n":
                        result[index + 1] = " "
                    index += 1
            elif char == quote:
                result[index] = " "
                state = "code"
            elif char != "\n":
                result[index] = " "
        elif char == "/" and nxt == "/":
            result[index] = result[index + 1] = " "
            index += 1
            state = "line"
        elif char == "/" and nxt == "*":
            result[index] = result[index + 1] = " "
            index += 1
            state = "block"
        elif char in {'"', "'"}:
            result[index] = " "
            quote = char
            state = "string"
        index += 1
    return "".join(result)


def detect_kind(text: str) -> str | None:
    if re.search(r"@Page\s*\(", text):
        return "page"
    if re.search(r"\b(?:ComposeView|DeclarativeBaseView)\s*<", text):
        return "component"
    return None


def matched_capabilities(code: str) -> tuple[list[str], dict[str, list[str]]]:
    evidence = {}
    for capability, patterns in CAPABILITY_PATTERNS.items():
        hits = sorted({pattern for pattern in patterns if re.search(pattern, code, re.I)})
        if hits:
            evidence[capability] = hits
    return sorted(evidence), evidence


def build_probe(source: Path, source_kind: str = "auto") -> dict:
    raw = source.read_text(encoding="utf-8", errors="replace")
    code = mask_comments_and_strings(raw)
    detected = detect_kind(code)
    kind = detected if source_kind == "auto" else source_kind
    if not kind:
        raise SystemExit("Cannot detect @Page/ComposeView source kind")
    if detected and source_kind != "auto" and detected != source_kind:
        raise SystemExit(f"--source-kind={source_kind} conflicts with detected kind {detected}")

    capabilities, evidence = matched_capabilities(code)
    lines = code.count("\n") + 1
    imports = len(re.findall(r"(?m)^\s*import\s+", code))
    declarations = len(re.findall(r"\b(?:class|object|interface|fun)\s+[A-Za-z_]", code))
    ui_nodes = len(re.findall(r"(?m)^\s*(?:View|Text|Image|Row|Column|List|Swiper|ScrollView|Canvas|Input|Button)\s*\{", code))

    dependency = min(3, (imports >= 12) + (imports >= 24) + (imports >= 40))
    async_risk = min(3, int("timer_async" in capabilities) + int("request" in capabilities) * 2)
    interaction = min(
        3,
        int("events" in capabilities)
        + int("route" in capabilities)
        + int("ref_controller" in capabilities)
        + int("overlay_presentation" in capabilities),
    )
    platform = min(
        3,
        int("module_bridge" in capabilities)
        + int("platform" in capabilities) * 2
        + int("authenticated_h5" in capabilities),
    )
    ambiguity = min(3, int("dynamic_dispatch" in capabilities) * 2 + int("event_bus" in capabilities))
    visual = min(
        3,
        int("assets" in capabilities)
        + int("list" in capabilities)
        + int(ui_nodes >= 30)
        + int("data_shape" in capabilities),
    )
    size = min(3, int(lines >= 250) + int(lines >= 600) + int(lines >= 1200))
    vector = {
        "dependency": dependency,
        "async": async_risk,
        "interaction": interaction,
        "platform": platform,
        "ambiguity": ambiguity,
        "visual": visual,
        "size": size,
    }
    total = sum(vector.values())
    level = "low" if total <= 7 else "medium" if total <= 12 else "high"

    if kind == "component" and level == "low":
        collector = {"max_depth": 3, "max_external_depth": 1, "max_files": 40, "auto_escalate": False}
    elif kind == "page" and level == "low":
        collector = {"max_depth": 4, "max_external_depth": 2, "max_files": 160, "auto_escalate": True}
    else:
        collector = {"max_depth": 6, "max_external_depth": 3, "max_files": 400, "auto_escalate": True}

    references = {
        "always": [
            "workflow/risk-adaptive-pipeline.md",
            "workflow/generation-gates.md Gate A/B/C",
            "kuikly/source-analysis-rules.md §1–2、§15–17",
            "mapping/mapping-rules.md §1、§15",
        ],
        "capability_sections": {
            capability: CAPABILITY_REFERENCES[capability]
            for capability in capabilities
            if capability in CAPABILITY_REFERENCES
        },
    }
    expansions = ["entry", "public-contract", "ui-tree"]
    for capability in capabilities:
        if capability in {
            "request", "route", "storage", "module_bridge", "event_bus", "platform",
            "dynamic_dispatch", "data_shape", "overlay_presentation", "authenticated_h5",
        }:
            expansions.append(capability)

    return {
        "schema_version": 1,
        "policy": "unified-risk-adaptive-v1",
        "source": str(source.resolve()),
        "source_kind": kind,
        "facts": {"lines": lines, "imports": imports, "declarations": declarations, "ui_nodes": ui_nodes},
        "capabilities": capabilities,
        "capability_evidence_patterns": evidence,
        "risk": {"vector": vector, "total": total, "level": level},
        "initial_collection": collector,
        "required_expansions": sorted(set(expansions)),
        "reading_plan": references,
        "promotion_triggers": [
            "collector truncation or collection limit blocker",
            "unresolved/ambiguous/dynamic project symbol or dependency",
            "capability discovered after probe but absent from reading_plan",
            "Gate A blocker or source-context size/candidate fan-out blocker",
            "target contract ambiguity, failed preflight, build, runtime, or parity evidence",
        ],
        "gate_authority": "none; probe cannot pass or weaken Gate A/B/C",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--source-kind", choices=("auto", "page", "component"), default="auto")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = args.source.expanduser().resolve()
    if not source.is_file():
        raise SystemExit(f"Source file does not exist: {source}")
    document = build_probe(source, args.source_kind)
    payload = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
