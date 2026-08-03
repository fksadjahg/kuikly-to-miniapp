#!/usr/bin/env python3
"""Gate C: require implemented mapping, component, runtime and visual evidence."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


PASS = {"pass", "passed", "verified", "equivalent", True}


def content_hash(values: list[str], cwd: Path) -> str:
    files = []
    for value in values:
        path = Path(value)
        path = path.resolve() if path.is_absolute() else (cwd / path).resolve()
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(item for item in path.rglob("*") if item.is_file())
    digest = hashlib.sha256()
    for path in sorted(set(files)):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--component-inventory", required=True)
    parser.add_argument("--component-coverage", required=True)
    parser.add_argument("--ui-matrix", required=True)
    parser.add_argument("--interaction-contracts", required=True)
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--build-evidence", required=True)
    parser.add_argument("--runtime-results")
    parser.add_argument("--target", required=True)
    parser.add_argument("--compiled-target", required=True)
    parser.add_argument("--report-out", required=True)
    parser.add_argument(
        "--runtime-unavailable",
        action="store_true",
        help="allow explicit static-only delivery; never marks runtime as verified",
    )
    args = parser.parse_args()
    script_dir = Path(__file__).resolve().parent
    failures = []
    report_parent = Path(args.report_out).resolve().parent
    report_parent.mkdir(parents=True, exist_ok=True)

    try:
        build_evidence = json.loads(Path(args.build_evidence).read_text(encoding="utf-8"))
        build_cwd = Path(build_evidence["cwd"]).resolve()
        build_command = build_evidence.get("command") or []
        if (
            len(build_command) < 3
            or Path(build_command[0]).name not in {"npm", "npm.cmd"}
            or build_command[1:3] != ["run", "build:weapp"]
        ):
            failures.append("build evidence command is not `npm run build:weapp`")
        if not build_evidence.get("source_paths"):
            failures.append("build evidence source_paths is empty")
        if not build_evidence.get("artifact_paths"):
            failures.append("build evidence artifact_paths is empty")
        if not build_evidence.get("passed") or build_evidence.get("exit_code") != 0:
            failures.append("recorded full weapp build did not pass")
        if content_hash(build_evidence.get("source_paths") or [], build_cwd) != build_evidence.get("source_hash"):
            failures.append("build evidence is stale: target source changed after build")
        if content_hash(build_evidence.get("artifact_paths") or [], build_cwd) != build_evidence.get("artifact_hash"):
            failures.append("build evidence is stale: compiled artifacts changed after build")
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        build_evidence = {}
        failures.append(f"build evidence is unreadable: {exc}")

    pre_delivery_cmd = [
        sys.executable,
        str(script_dir / "validate_pre_delivery.py"),
        "--miniapp-root",
        str(Path(args.miniapp_root).resolve()),
        "--target",
        str(Path(args.target).resolve()),
        "--no-eslint-fix",
    ]
    pre_delivery_result = subprocess.run(pre_delivery_cmd, capture_output=True, text=True)
    if pre_delivery_result.returncode:
        failures.append("independent pre-delivery source validation failed")

    adversarial_output = report_parent / "adversarial-gap-report.json"
    adversarial_cmd = [
        sys.executable,
        str(script_dir / "adversarial_gap_check.py"),
        "--source-analysis",
        str(Path(args.source_analysis).resolve()),
        "--mapping",
        str(Path(args.mapping).resolve()),
        "--tiers",
        "required,supporting",
        "--require-evidence",
        "--report-out",
        str(adversarial_output),
    ]
    adversarial_result = subprocess.run(adversarial_cmd, capture_output=True, text=True)
    if adversarial_result.returncode:
        failures.append("independent required/supporting adversarial gap check failed")

    fresh_component_output = report_parent / "component-coverage.gate-c.json"
    component_cmd = [
        sys.executable,
        str(script_dir / "compare_component_coverage.py"),
        "--inventory",
        str(Path(args.component_inventory).resolve()),
        "--mapping",
        str(Path(args.mapping).resolve()),
        "--target",
        str(Path(args.target).resolve()),
        "--compiled-target",
        str(Path(args.compiled_target).resolve()),
        "--output",
        str(fresh_component_output),
        "--strict",
    ]
    component_result = subprocess.run(component_cmd, capture_output=True, text=True)
    coverage_path = (
        fresh_component_output
        if fresh_component_output.exists()
        else Path(args.component_coverage)
    )
    try:
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        coverage = {}
        failures.append(f"component coverage evidence is unreadable: {exc}")
    if component_result.returncode:
        failures.append("independent component coverage generation failed")
    if not coverage.get("passed"):
        failures.append("component coverage is not 100%")

    compiled_target = Path(args.compiled_target).resolve()
    wxml_results = []
    compiled_wxml_files = sorted(compiled_target.rglob("*.wxml"))
    if not compiled_wxml_files:
        failures.append("compiled target contains no WXML to validate")
    for wxml in compiled_wxml_files:
        wxml_result = subprocess.run(
            [
                sys.executable,
                str(script_dir / "validate_taro2_wxml_bindings.py"),
                str(wxml),
            ],
            capture_output=True,
            text=True,
        )
        wxml_results.append(wxml_result)
        if wxml_result.returncode:
            failures.append(f"compiled WXML validation failed: {wxml}")
    ui_matrix = json.loads(Path(args.ui_matrix).read_text(encoding="utf-8"))
    static_ui_output = Path(args.report_out).resolve().with_name(
        "ui-source-target-validation.json"
    )
    static_ui_cmd = [
        sys.executable,
        str(script_dir / "validate_ui_source_target_matrix.py"),
        "--source-analysis",
        str(Path(args.source_analysis).resolve()),
        "--matrix",
        str(Path(args.ui_matrix).resolve()),
        "--target",
        str(Path(args.target).resolve()),
        "--miniapp-root",
        str(Path(args.miniapp_root).resolve()),
        "--output",
        str(static_ui_output),
        "--strict",
    ]
    static_ui_result = subprocess.run(static_ui_cmd, capture_output=True, text=True)
    if static_ui_result.returncode:
        failures.append("source-target UI node/pixel matrix is incomplete or mismatched")
    mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    parity = mapping.get("parity_validation") or {}
    for name in ("ui", "interaction", "component"):
        status = (parity.get(name) or {}).get("status")
        if args.runtime_unavailable and name == "interaction" and status == "pending-runtime":
            continue
        if status not in {"pass", "accepted-difference"}:
            failures.append(f"parity_validation.{name}={status or 'missing'}")
    verification = mapping.get("verification") or {}
    for key in (
        "build_weapp", "compiled_page_js_non_empty", "compiled_page_wxml_non_empty",
        "taro2_render_scope", "compiled_wxml_bindings", "compiled_component_graph",
        "loading_settles_all_branches",
    ):
        if verification.get(key) not in PASS:
            failures.append(f"verification.{key} is not passed")
    if not args.runtime_unavailable and verification.get("runtime_no_white_screen") not in PASS:
        failures.append("verification.runtime_no_white_screen is not passed")
    cmd = [
        sys.executable, str(script_dir / "interaction_contracts.py"), "validate",
        "--source-analysis", str(Path(args.source_analysis).resolve()),
        "--contracts", str(Path(args.interaction_contracts).resolve()),
        "--stage", "map" if args.runtime_unavailable else "deliver",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode:
        failures.append(
            "required interaction contracts are incomplete"
            if args.runtime_unavailable
            else "required interaction runtime contracts are incomplete"
        )
    runtime_result = None
    if args.runtime_results and args.runtime_unavailable:
        try:
            pending_runtime = json.loads(Path(args.runtime_results).read_text(encoding="utf-8"))
            if pending_runtime.get("status") != "pending-runtime":
                failures.append("runtime-unavailable requires explicit pending-runtime results")
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"pending runtime evidence is unreadable: {exc}")
    elif args.runtime_results:
        runtime_cmd = [
            sys.executable,
            str(script_dir / "interaction_contracts.py"),
            "runtime",
            "--contracts",
            str(Path(args.interaction_contracts).resolve()),
            "--results",
            str(Path(args.runtime_results).resolve()),
            "--output",
            str(report_parent / "interaction-runtime-validation.json"),
        ]
        runtime_result = subprocess.run(runtime_cmd, capture_output=True, text=True)
        if runtime_result.returncode:
            failures.append("runtime scenario evidence failed interaction contracts")
    elif not args.runtime_unavailable:
        failures.append("runtime scenario results are required when runtime is available")
    parity_cmd = [
        sys.executable, str(script_dir / "parity_three_step_check.py"),
        "--report", str(Path(args.mapping).resolve()),
        "--interaction-contracts", str(Path(args.interaction_contracts).resolve()),
        "--strict",
        "--ui-static-validation", str(static_ui_output),
    ]
    if args.runtime_unavailable:
        parity_cmd.append("--allow-pending-runtime")
    parity_result = subprocess.run(parity_cmd, capture_output=True, text=True)
    if parity_result.returncode:
        failures.append(
            "strict parity evidence failed (UI requires screenshot or passed source-target matrix)"
        )
    output = {
        "schema_version": "1.0",
        "stage": "deliver",
        "validation_scope": "static-only" if args.runtime_unavailable else "runtime-and-static",
        "runtime_pending": bool(args.runtime_unavailable),
        "passed": not failures,
        "hard_failures": failures,
        "component_coverage": coverage.get("summary"),
        "build_evidence": build_evidence,
        "pre_delivery_validation": (
            pre_delivery_result.stdout or pre_delivery_result.stderr
        ).strip()[:4000],
        "adversarial_gap_validation": (
            adversarial_result.stdout or adversarial_result.stderr
        ).strip()[:4000],
        "component_coverage_validation": (
            component_result.stdout or component_result.stderr
        ).strip()[:4000],
        "compiled_wxml_validation": [
            (item.stdout or item.stderr).strip()[:1000] for item in wxml_results
        ],
        "ui_static_matrix": ui_matrix.get("summary"),
        "ui_source_target_validation": (
            static_ui_result.stdout or static_ui_result.stderr
        ).strip()[:4000],
        "interaction_validation": (result.stdout or result.stderr).strip()[:4000],
        "runtime_scenario_validation": (
            (runtime_result.stdout or runtime_result.stderr).strip()[:4000]
            if runtime_result
            else "pending-runtime"
        ),
        "parity_validation": (
            parity_result.stdout or parity_result.stderr
        ).strip()[:4000],
    }
    path = Path(args.report_out).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
