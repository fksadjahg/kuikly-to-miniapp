#!/usr/bin/env python3
"""Materialize and enforce phase-specific Skill knowledge read receipts.

The pipeline cannot prove that a model understood a document, but it can prevent
silent execution without an explicit, hash-bound acknowledgement of every
required Skill instruction, reference section, and task artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
REFERENCES_ROOT = SKILL_ROOT / "references"
CONFIRMATION = "I-read-every-required-entry"


PHASE_REQUIREMENTS = {
    "gate-ab": [
        ("SKILL.md", "full", "Skill authority and supervised execution protocol"),
        ("references/workflow/staged-reading.md", "full", "canonical section router"),
        ("references/workflow/risk-adaptive-pipeline.md", "full", "fixed pipeline and promotion policy"),
        ("references/workflow/toolchain-workflow.md", "§1–4", "source-to-evidence data flow"),
        ("references/workflow/generation-gates.md", "Gate A and Gate B", "pre-generation hard gates"),
        ("references/workflow/pipeline-config.md", "state, resume, and cache invalidation", "supervised resume contract"),
        ("references/kuikly/source-collection-rules.md", "§1–4", "source collection boundary"),
        ("references/kuikly/kuikly-framework.md", "§1–3 and §14–15", "source framework baseline"),
        ("references/kuikly/source-analysis-rules.md", "§1–2 and §15–17", "always-required analysis rules"),
        ("references/mapping/mapping-rules.md", "§1 and §15", "always-required mapping rules"),
        ("references/mapping/interaction-parity.md", "full", "interaction contract baseline"),
    ],
    "implementation": [
        ("SKILL.md", "§3 Implementation and hard stop conditions", "implementation authority"),
        ("references/workflow/staged-reading.md", "Implementation route", "implementation reference router"),
        ("references/mapping/mapping-rules.md", "sections selected by the capability reading plan", "target mapping decisions"),
        ("references/mapping/conversion-pitfalls.md", "base route plus matched capability/error sections", "Taro 2 implementation constraints"),
    ],
    "validation": [
        ("SKILL.md", "§4 Pre-delivery/Build/Runtime/Gate C and hard stop conditions", "delivery authority"),
        ("references/workflow/staged-reading.md", "Validation/Gate C route", "validation reference router"),
        ("references/validation/delivery-validation.md", "validation order, build/runtime evidence, and parity", "canonical validation workflow"),
        ("references/workflow/generation-gates.md", "Gate C", "delivery hard gate"),
        ("references/mapping/interaction-parity.md", "runtime acceptance", "runtime interaction evidence"),
        ("references/validation/conversion-audit.md", "strict audit and report", "terminal audit contract"),
    ],
}


PHASE_ARTIFACTS = {
    "gate-ab": (
        "capability-reading-plan.json",
        "analysis.json",
        "source-analysis.json",
        "component-inventory.json",
        "mapping-inventory.draft.json",
        "interaction-contracts.draft.json",
        "target-decisions.draft.json",
    ),
    "implementation": (
        "capability-reading-plan.json",
        "source-analysis.refined.json",
        "conversion-plan.json",
        "mapping-inventory.resolved.json",
        "interaction-contracts.resolved.json",
        "ui-outline.json",
        "unresolved-decisions.json",
    ),
    "validation": (
        "source-analysis.refined.json",
        "mapping-inventory.resolved.json",
        "interaction-contracts.resolved.json",
        "conversion-plan.json",
    ),
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_if_changed(path: Path, value: dict) -> None:
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_text(encoding="utf-8") != payload:
        path.write_text(payload, encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def request_hash(document: dict) -> str:
    payload = dict(document)
    payload.pop("request_sha256", None)
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()


def normalize_plan_reference(value: object) -> tuple[str, str] | None:
    text = str(value or "").strip()
    match = re.match(r"([^\s]+\.(?:md|json))(?:\s+(.*))?$", text)
    if not match:
        return None
    return match.group(1), (match.group(2) or "full")


def capability_requirements(work_dir: Path) -> list[tuple[str, str, str]]:
    plan_path = work_dir / "capability-reading-plan.json"
    if not plan_path.is_file():
        return []
    plan = read_json(plan_path).get("reading_plan") or {}
    values = list(plan.get("always") or [])
    for refs in (plan.get("capability_sections") or {}).values():
        values.extend(refs or [])
    result = []
    for value in values:
        normalized = normalize_plan_reference(value)
        if normalized:
            result.append((*normalized, "probe-selected capability reference"))
    return result


def merge_requirements(
    phase: str, work_dir: Path,
) -> list[tuple[str, str, str]]:
    requirements = list(PHASE_REQUIREMENTS[phase])
    if phase in {"gate-ab", "implementation"}:
        requirements.extend(capability_requirements(work_dir))
    merged: dict[str, dict[str, set[str]]] = {}
    for relative, scope, reason in requirements:
        relative = relative.removeprefix("references/")
        relative = f"references/{relative}" if relative != "SKILL.md" else relative
        entry = merged.setdefault(relative, {"scopes": set(), "reasons": set()})
        entry["scopes"].add(scope)
        entry["reasons"].add(reason)
    return [
        (path, "; ".join(sorted(value["scopes"])), "; ".join(sorted(value["reasons"])))
        for path, value in sorted(merged.items())
    ]


def build_request(work_dir: Path, phase: str) -> dict:
    reads = []
    missing = []
    for relative, scope, reason in merge_requirements(phase, work_dir):
        path = (SKILL_ROOT / relative).resolve()
        if not path.is_file():
            missing.append(str(path))
            continue
        reads.append({
            "kind": "skill-reference",
            "path": str(path),
            "scope": scope,
            "reason": reason,
            "sha256": sha256(path),
        })
    for name in PHASE_ARTIFACTS[phase]:
        path = work_dir / name
        if path.is_file():
            reads.append({
                "kind": "task-artifact",
                "path": str(path.resolve()),
                "scope": "full",
                "reason": f"canonical {phase} task fact",
                "sha256": sha256(path),
            })
    document = {
        "schema_version": 1,
        "phase": phase,
        "policy": "read every listed entry at the requested scope before acknowledgement; never auto-acknowledge",
        "skill_root": str(SKILL_ROOT),
        "work_dir": str(work_dir),
        "missing_required_references": missing,
        "required_reads": reads,
    }
    document["request_sha256"] = request_hash(document)
    context_dir = work_dir / "skill-context"
    document["receipt_path"] = str((context_dir / f"{phase}-receipt.json").resolve())
    document["ack_command"] = [
        sys.executable,
        str(Path(__file__).resolve()),
        "acknowledge",
        "--work-dir",
        str(work_dir),
        "--phase",
        phase,
        "--confirm-read",
        CONFIRMATION,
    ]
    # receipt_path/ack_command are operational metadata and must be covered too.
    document["request_sha256"] = request_hash(document)
    return document


def materialize_request(work_dir: Path, phase: str) -> tuple[Path, dict]:
    request = build_request(work_dir, phase)
    path = work_dir / "skill-context" / f"{phase}-request.json"
    write_json_if_changed(path, request)
    return path, request


def receipt_valid(request: dict, receipt_path: Path) -> bool:
    if request.get("missing_required_references") or not receipt_path.is_file():
        return False
    try:
        receipt = read_json(receipt_path)
    except (OSError, json.JSONDecodeError):
        return False
    return (
        receipt.get("request_sha256") == request.get("request_sha256")
        and receipt.get("confirmation") == CONFIRMATION
        and receipt.get("required_reads") == request.get("required_reads")
    )


def command_check(work_dir: Path, phase: str) -> int:
    request_path, request = materialize_request(work_dir, phase)
    receipt_path = Path(request["receipt_path"])
    if receipt_valid(request, receipt_path):
        print(json.dumps({
            "status": "skill-context-ready",
            "phase": phase,
            "request": str(request_path),
            "receipt": str(receipt_path),
            "request_sha256": request["request_sha256"],
        }, ensure_ascii=False))
        return 0
    print(json.dumps({
        "status": "waiting-skill-context",
        "phase": phase,
        "reason": "required Skill knowledge/task artifacts have not been read and acknowledged at their current hashes",
        "request": str(request_path),
        "receipt": str(receipt_path),
        "missing_required_references": request["missing_required_references"],
        "ack_command": request["ack_command"],
    }, ensure_ascii=False))
    return 2


def command_acknowledge(work_dir: Path, phase: str, confirmation: str) -> int:
    if confirmation != CONFIRMATION:
        raise SystemExit(
            "refusing acknowledgement: read every request entry first, then pass "
            f"--confirm-read {CONFIRMATION}"
        )
    request_path, request = materialize_request(work_dir, phase)
    if request["missing_required_references"]:
        raise SystemExit(
            "cannot acknowledge missing Skill references: "
            + ", ".join(request["missing_required_references"])
        )
    # Re-read every file immediately before writing the receipt so a concurrent
    # edit cannot be acknowledged under a stale request hash.
    current = build_request(work_dir, phase)
    if current["request_sha256"] != request["request_sha256"]:
        write_json_if_changed(request_path, current)
        raise SystemExit("Skill context changed while acknowledging; read the refreshed request")
    receipt_path = Path(current["receipt_path"])
    receipt = {
        "schema_version": 1,
        "phase": phase,
        "request_path": str(request_path),
        "request_sha256": current["request_sha256"],
        "confirmation": CONFIRMATION,
        "required_reads": current["required_reads"],
    }
    write_json_if_changed(receipt_path, receipt)
    print(json.dumps({
        "status": "skill-context-acknowledged",
        "phase": phase,
        "request": str(request_path),
        "receipt": str(receipt_path),
        "request_sha256": current["request_sha256"],
    }, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "acknowledge"):
        sub = subparsers.add_parser(name)
        sub.add_argument("--work-dir", type=Path, required=True)
        sub.add_argument("--phase", choices=tuple(PHASE_REQUIREMENTS), required=True)
        if name == "acknowledge":
            sub.add_argument("--confirm-read", required=True)
    args = parser.parse_args()
    work_dir = args.work_dir.expanduser().resolve()
    if not work_dir.is_dir():
        raise SystemExit(f"work directory does not exist: {work_dir}")
    if args.command == "check":
        return command_check(work_dir, args.phase)
    return command_acknowledge(work_dir, args.phase, args.confirm_read)


if __name__ == "__main__":
    raise SystemExit(main())
