#!/usr/bin/env python3
"""Enforce Kuikly↔miniapp parity evidence in a work-directory mapping JSON.

Steps (see references/validation/delivery-validation.md):
  1. UI fidelity
  2. Interaction parity
  3. Component usage

Without --init, fails if parity_validation is missing or any step is fail
under --strict. With --init, writes a skeleton block for agents to fill.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


STEPS = ("ui", "interaction", "component")
OK = {"pass", "accepted-difference"}
ALLOWED = OK | {"fail", "pending-runtime"}

# Runtime screenshots are preferred, but a strict source→target matrix is the
# deterministic fallback when DevTools/real-device execution is unavailable.
SCREENSHOT_MARKERS = (
    "screenshot",
    "截图",
    "visual-compare",
    "visual_compare",
    "devtools",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    "同视口",
    "源端对比",
)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def skeleton():
    def step():
        return {"status": "pending-runtime", "gaps": [], "evidence": []}

    return {
        "ui": step(),
        "interaction": step(),
        "component": {**step(), "missing": []},
        "self_heal_log": [],
    }


def has_screenshot_evidence(evidence) -> bool:
    if not isinstance(evidence, list) or not evidence:
        return False
    blob = " ".join(str(item) for item in evidence).lower()
    return any(marker in blob for marker in SCREENSHOT_MARKERS)


def has_static_ui_evidence(path: Path | None) -> bool:
    if not path or not path.is_file():
        return False
    data = load_json(path)
    return bool(
        data.get("passed")
        and data.get("evidence_mode") == "source-target-static"
        and (data.get("summary") or {}).get("ui_nodes", 0) > 0
        and (data.get("summary") or {}).get("visual_constraints", 0) > 0
    )


def ensure_shape(block: dict) -> list:
    errors = []
    if not isinstance(block, dict):
        return ["parity_validation must be an object"]
    for name in STEPS:
        step = block.get(name)
        if not isinstance(step, dict):
            errors.append(f"parity_validation.{name} missing or not an object")
            continue
        status = step.get("status")
        if status not in ALLOWED:
            errors.append(
                f"parity_validation.{name}.status must be one of {sorted(ALLOWED)}, got {status!r}"
            )
        if "gaps" not in step or not isinstance(step.get("gaps"), list):
            errors.append(f"parity_validation.{name}.gaps must be a list")
        if "evidence" not in step or not isinstance(step.get("evidence"), list):
            errors.append(f"parity_validation.{name}.evidence must be a list")
        if name == "component" and "missing" in step and not isinstance(step["missing"], list):
            errors.append("parity_validation.component.missing must be a list")
    if "self_heal_log" in block and not isinstance(block["self_heal_log"], list):
        errors.append("parity_validation.self_heal_log must be a list")
    return errors


def evaluate(
    block: dict,
    strict: bool,
    allow_pending: bool,
    static_ui_evidence: bool = False,
) -> list:
    errors = ensure_shape(block)
    if errors:
        return errors
    for name in STEPS:
        status = block[name]["status"]
        evidence = block[name].get("evidence") or []
        if status == "fail":
            errors.append(f"parity_validation.{name}.status=fail; fix gaps then re-check")
        elif status == "pending-runtime" and strict and not allow_pending:
            errors.append(
                f"parity_validation.{name}.status=pending-runtime blocked by --strict "
                "(pass --allow-pending-runtime only when DevTools truly unavailable)"
            )
        elif status in OK and not evidence and strict:
            errors.append(
                f"parity_validation.{name}.status={status} but evidence[] is empty under --strict"
            )
        elif name == "ui" and status in OK:
            if not has_screenshot_evidence(evidence) and not static_ui_evidence:
                errors.append(
                    "parity_validation.ui status=pass|accepted-difference requires "
                    "screenshot/visual-compare evidence or a passed source-target static "
                    "UI matrix; prose-only review is not enough"
                )
    return errors


def summarize_contracts(path: Path | None) -> dict:
    if not path or not path.exists():
        return {"present": False, "required_count": 0}
    data = load_json(path)
    contracts = data.get("interactions") or data.get("contracts") or data.get("items") or []
    if isinstance(data, list):
        contracts = data
    required = [
        c
        for c in contracts
        if isinstance(c, dict)
        and c.get("delivery_tier", c.get("tier", "required")) in (None, "required", "supporting")
    ]
    return {"present": True, "required_count": len(required), "path": str(path)}


def main():
    parser = argparse.ArgumentParser(description="Check / init three-step parity_validation block")
    parser.add_argument("--report", required=True, help="Work-directory mapping evidence JSON path")
    parser.add_argument(
        "--interaction-contracts",
        help="optional interaction-contracts.json for summary hints",
    )
    parser.add_argument(
        "--component-coverage",
        help="component-coverage.json; when present component status is computed, not hand-authored",
    )
    parser.add_argument(
        "--ui-static-validation",
        help="validated source-target UI matrix; deterministic fallback for unavailable runtime",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="write skeleton parity_validation if missing (does not overwrite filled steps)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="fail on fail/pending-runtime/empty evidence",
    )
    parser.add_argument(
        "--allow-pending-runtime",
        action="store_true",
        help="with --strict, allow pending-runtime when runtime cannot run",
    )
    args = parser.parse_args()
    report_path = Path(args.report).resolve()
    if not report_path.exists():
        raise SystemExit(f"Report not found: {report_path}")

    report = load_json(report_path)
    if args.component_coverage:
        component_coverage_path = Path(args.component_coverage).resolve()
        component_coverage = load_json(component_coverage_path)
        block = report.setdefault("parity_validation", skeleton())
        block["component"] = {
            "status": "pass" if component_coverage.get("passed") else "fail",
            "missing": [
                item for item in component_coverage.get("violations") or []
                if "missing" in str(item)
            ],
            "gaps": component_coverage.get("violations") or [],
            "evidence": [str(component_coverage_path)],
            "summary": component_coverage.get("summary") or {},
        }
        report["parity_validation"] = block
        save_json(report_path, report)
    block = report.get("parity_validation")
    if args.init:
        if not isinstance(block, dict):
            report["parity_validation"] = skeleton()
            save_json(report_path, report)
            print(f"Initialized parity_validation skeleton in {report_path}")
            block = report["parity_validation"]
        else:
            # fill only missing keys
            sk = skeleton()
            changed = False
            for key, value in sk.items():
                if key not in block:
                    block[key] = value
                    changed = True
                elif key in STEPS and isinstance(block[key], dict):
                    for field, default in value.items():
                        if field not in block[key]:
                            block[key][field] = default
                            changed = True
            if changed:
                report["parity_validation"] = block
                save_json(report_path, report)
                print(f"Filled missing parity_validation fields in {report_path}")

    if not isinstance(report.get("parity_validation"), dict):
        raise SystemExit(
            "parity_validation missing; run with --init or complete "
            "references/validation/delivery-validation.md before Gate C"
        )

    errors = evaluate(
        report["parity_validation"],
        strict=args.strict,
        allow_pending=args.allow_pending_runtime,
        static_ui_evidence=has_static_ui_evidence(
            Path(args.ui_static_validation).resolve()
            if args.ui_static_validation
            else None
        ),
    )
    hint = summarize_contracts(
        Path(args.interaction_contracts).resolve() if args.interaction_contracts else None
    )
    print(
        json.dumps(
            {
                "report": str(report_path),
                "parity_validation": {
                    name: report["parity_validation"][name].get("status") for name in STEPS
                },
                "interaction_contracts": hint,
                "errors": errors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if errors:
        raise SystemExit(1)
    print("Parity three-step check passed")


if __name__ == "__main__":
    main()
