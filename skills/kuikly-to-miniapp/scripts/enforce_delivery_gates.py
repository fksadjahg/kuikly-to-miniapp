#!/usr/bin/env python3
"""Gate C: require implemented mapping, component, runtime and visual evidence."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from internal.validation_cache import run_validator


PASS = {"pass", "passed", "verified", "equivalent", True}
BUILD_HASH_IGNORED_NAMES = {"conversion-report.md"}


def build_content_hash(values: list[str], cwd: Path) -> str:
    """Match run_conversion_pipeline build-evidence hashing, including legacy evidence."""
    files = []
    for value in values:
        path = Path(value)
        path = path.resolve() if path.is_absolute() else (cwd / path).resolve()
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(
                item
                for item in path.rglob("*")
                if item.is_file() and item.name not in BUILD_HASH_IGNORED_NAMES
            )
    digest = hashlib.sha256()
    for path in sorted(set(files)):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def evidence_manifest_entry(evidence: dict) -> dict:
    return {
        "status": "pass" if evidence.get("passed") else "fail",
        "execution": "reused" if evidence.get("last_action") == "reused" else "executed",
        "input_hash": evidence.get("input_hash"),
        "output_hash": evidence.get("output_hash"),
        "command_hash": evidence.get("command_hash"),
        "elapsed_seconds": evidence.get("elapsed_seconds"),
    }


def not_applicable(reason: str) -> dict:
    return {"status": "not-applicable", "reason": reason, "execution": "skipped"}


def failure_diagnostic(result, limit: int = 1200) -> str:
    if result is None or result.returncode == 0:
        return ""
    return (result.stdout or result.stderr).strip()[:limit]


def validate_devtools_runtime_document(document: dict, build_evidence: dict) -> list[str]:
    """Independently reject forged, stale, errored, or empty DevTools evidence."""
    failures = []
    if document.get("status") != "passed":
        failures.append("DevTools runtime status must be passed")
    if document.get("source") != "wechat-devtools-runtime-receipt":
        failures.append("runtime results were not produced by devtools_runtime_gate.py")
    if document.get("target_source_hash") != build_evidence.get("source_hash"):
        failures.append("DevTools target_source_hash does not match current build evidence")
    if document.get("compiled_target_hash") != build_evidence.get("artifact_hash"):
        failures.append("DevTools compiled_target_hash does not match current build evidence")
    devtools = document.get("devtools") or {}
    if devtools.get("compile_status") != "passed":
        failures.append("DevTools compile_status must be passed")
    for key in ("compile_errors", "wxml_errors", "wxss_errors", "console_errors"):
        if devtools.get(key) != []:
            failures.append(f"DevTools {key} must be []")
    first_screen = document.get("first_screen") or {}
    if first_screen.get("visible") is not True:
        failures.append("DevTools first screen must be visible")
    if not isinstance(first_screen.get("root_nodes"), int) or first_screen.get("root_nodes", 0) <= 0:
        failures.append("DevTools first screen must contain rendered root nodes")
    for name in ("ui_comparison", "interaction_comparison"):
        comparison = document.get(name) or {}
        if comparison.get("status") not in {"passed", "accepted-difference"}:
            failures.append(f"{name}.status must be passed or accepted-difference")
        if comparison.get("unresolved_differences") != []:
            failures.append(f"{name}.unresolved_differences must be []")
    by_id = {
        str(item.get("interaction_id")): item
        for item in document.get("results") or []
        if isinstance(item, dict) and item.get("interaction_id")
    }
    first_result = by_id.get("__first_screen__")
    if not first_result or first_result.get("status") != "passed":
        failures.append("DevTools runtime results require passed __first_screen__")
    else:
        cases = first_result.get("cases") or []
        if not cases:
            failures.append("DevTools __first_screen__ cases are empty")
        for index, case in enumerate(cases):
            if case.get("status") != "passed" or not case.get("evidence"):
                failures.append(f"DevTools __first_screen__.cases[{index}] lacks passed evidence")
            if case.get("console_errors") != []:
                failures.append(f"DevTools __first_screen__.cases[{index}] console_errors must be []")
    return failures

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
    parser.add_argument("--manifest-out")
    parser.add_argument(
        "--validation-evidence-dir",
        help="Hash-bound validator evidence directory; defaults beside --report-out",
    )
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
    evidence_dir = (
        Path(args.validation_evidence_dir).resolve()
        if args.validation_evidence_dir
        else report_parent / "validation-evidence"
    )
    evidence_dir.mkdir(parents=True, exist_ok=True)
    validator_evidence = {}
    interaction_document = json.loads(
        Path(args.interaction_contracts).read_text(encoding="utf-8")
    )
    required_interactions = [
        item for item in interaction_document.get("interactions") or []
        if isinstance(item, dict)
        and item.get("delivery_tier", item.get("tier", "required"))
        in {None, "required", "supporting"}
    ]
    runtime_required = bool(required_interactions)

    try:
        build_evidence = json.loads(Path(args.build_evidence).read_text(encoding="utf-8"))
        build_cwd = Path(build_evidence["cwd"]).resolve()
        build_command = build_evidence.get("command") or []
        legacy_full_build = (
            len(build_command) >= 3
            and Path(build_command[0]).name in {"npm", "npm.cmd"}
            and build_command[1:3] == ["run", "build:weapp"]
        )
        target_build = any(
            Path(str(item)).name == "targeted_taro_build.py" for item in build_command
        )
        if not (target_build or legacy_full_build):
            failures.append(
                "build evidence command is neither target-only build nor legacy full build"
            )
        if target_build:
            if "--target" not in build_command or "--output-root" not in build_command:
                failures.append("target-only build evidence lacks --target/--output-root")
            else:
                recorded_target = Path(
                    build_command[build_command.index("--target") + 1]
                ).resolve()
                if recorded_target != Path(args.target).resolve():
                    failures.append("target-only build evidence points to another target")
        if not build_evidence.get("source_paths"):
            failures.append("build evidence source_paths is empty")
        if not build_evidence.get("artifact_paths"):
            failures.append("build evidence artifact_paths is empty")
        if not build_evidence.get("passed") or build_evidence.get("exit_code") != 0:
            failures.append("recorded target build did not pass")
        if build_content_hash(build_evidence.get("source_paths") or [], build_cwd) != build_evidence.get("source_hash"):
            failures.append("build evidence is stale: target source changed after build")
        if build_content_hash(build_evidence.get("artifact_paths") or [], build_cwd) != build_evidence.get("artifact_hash"):
            failures.append("build evidence is stale: compiled artifacts changed after build")
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        build_evidence = {}
        failures.append(f"build evidence is unreadable: {exc}")
    build_check_passed = not failures

    pre_delivery_cmd = [
        sys.executable,
        str(script_dir / "validate_pre_delivery.py"),
        "--miniapp-root",
        str(Path(args.miniapp_root).resolve()),
        "--target",
        str(Path(args.target).resolve()),
        "--no-eslint-fix",
    ]
    pre_delivery_result = run_validator(
        "pre-delivery-source",
        pre_delivery_cmd,
        inputs=[
            Path(args.target).resolve(),
            Path(args.miniapp_root).resolve() / "package.json",
            Path(args.miniapp_root).resolve() / ".eslintrc",
            Path(args.miniapp_root).resolve() / ".eslintrc.js",
            Path(args.miniapp_root).resolve() / "src" / "app.jsx",
        ],
        outputs=[],
        evidence_path=evidence_dir / "pre-delivery-source.json",
    )
    validator_evidence["pre_delivery_source"] = pre_delivery_result.evidence
    if pre_delivery_result.returncode:
        failures.append("independent pre-delivery source validation failed")

    source_target_output = report_parent / "source-target-contract-validation.json"
    source_target_cmd = [
        sys.executable, str(script_dir / "validate_source_target_contracts.py"),
        "--source-analysis", str(Path(args.source_analysis).resolve()),
        "--mapping", str(Path(args.mapping).resolve()),
        "--miniapp-root", str(Path(args.miniapp_root).resolve()),
        "--target", str(Path(args.target).resolve()),
        "--output", str(source_target_output), "--json",
    ]
    source_target_result = run_validator(
        "source-target-contracts",
        source_target_cmd,
        inputs=[args.source_analysis, args.mapping, args.target],
        outputs=[source_target_output],
        evidence_path=evidence_dir / "source-target-contracts.json",
    )
    validator_evidence["source_target_contracts"] = source_target_result.evidence
    if source_target_result.returncode:
        failures.append("source-target semantic/asset contract validation failed")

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
    adversarial_result = run_validator(
        "adversarial-gap",
        adversarial_cmd,
        inputs=[args.source_analysis, args.mapping],
        outputs=[adversarial_output],
        evidence_path=evidence_dir / "adversarial-gap.json",
    )
    validator_evidence["adversarial_gap"] = adversarial_result.evidence
    if adversarial_result.returncode:
        failures.append("independent required/supporting adversarial gap check failed")

    fresh_component_output = Path(args.component_coverage).resolve()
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
    component_result = run_validator(
        "component-coverage",
        component_cmd,
        inputs=[args.component_inventory, args.mapping, args.target, args.compiled_target],
        outputs=[fresh_component_output],
        evidence_path=evidence_dir / "component-coverage.json",
    )
    validator_evidence["component_coverage"] = component_result.evidence
    coverage_path = fresh_component_output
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
        wxml_command = [
            sys.executable,
            str(script_dir / "validate_taro2_wxml_bindings.py"),
            str(wxml),
        ]
        wxml_result = run_validator(
            "compiled-wxml-bindings",
            wxml_command,
            inputs=[wxml],
            outputs=[],
            evidence_path=evidence_dir / "wxml" / (
                hashlib.sha256(str(wxml).encode("utf-8")).hexdigest()[:16] + ".json"
            ),
        )
        wxml_results.append(wxml_result)
        validator_evidence.setdefault("compiled_wxml", []).append(wxml_result.evidence)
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
    static_ui_result = run_validator(
        "ui-source-target",
        static_ui_cmd,
        inputs=[
            args.source_analysis,
            args.ui_matrix,
            args.target,
            Path(args.miniapp_root).resolve() / "config" / "index.js",
        ],
        outputs=[static_ui_output],
        evidence_path=evidence_dir / "ui-source-target.json",
    )
    validator_evidence["ui_source_target"] = static_ui_result.evidence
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
    result = run_validator(
        "interaction-contracts",
        cmd,
        inputs=[args.source_analysis, args.interaction_contracts],
        outputs=[],
        evidence_path=evidence_dir / "interaction-contracts.json",
    )
    validator_evidence["interaction_contracts"] = result.evidence
    if result.returncode:
        failures.append(
            "required interaction contracts are incomplete"
            if args.runtime_unavailable
            else "required interaction runtime contracts are incomplete"
        )
    runtime_result = None
    devtools_runtime_failures = []
    if args.runtime_results and args.runtime_unavailable:
        try:
            pending_runtime = json.loads(Path(args.runtime_results).read_text(encoding="utf-8"))
            expected_statuses = (
                {"pending-runtime"} if runtime_required
                else {"not-applicable", "pending-runtime"}
            )
            if pending_runtime.get("status") not in expected_statuses:
                failures.append("runtime-unavailable requires explicit pending-runtime results")
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"pending runtime evidence is unreadable: {exc}")
    elif args.runtime_results:
        try:
            runtime_document = json.loads(
                Path(args.runtime_results).read_text(encoding="utf-8")
            )
            devtools_runtime_failures = validate_devtools_runtime_document(
                runtime_document, build_evidence
            )
            failures.extend(devtools_runtime_failures)
        except (OSError, json.JSONDecodeError) as exc:
            devtools_runtime_failures = [f"DevTools runtime evidence is unreadable: {exc}"]
            failures.extend(devtools_runtime_failures)
        if runtime_required:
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
            runtime_output = report_parent / "interaction-runtime-validation.json"
            runtime_result = run_validator(
                "interaction-runtime",
                runtime_cmd,
                inputs=[args.interaction_contracts, args.runtime_results],
                outputs=[runtime_output],
                evidence_path=evidence_dir / "interaction-runtime.json",
            )
            validator_evidence["interaction_runtime"] = runtime_result.evidence
            if runtime_result.returncode:
                failures.append("runtime scenario evidence failed interaction contracts")
    elif not args.runtime_unavailable:
        failures.append("DevTools runtime results are required for every complete conversion")
    parity_cmd = [
        sys.executable, str(script_dir / "parity_three_step_check.py"),
        "--report", str(Path(args.mapping).resolve()),
        "--interaction-contracts", str(Path(args.interaction_contracts).resolve()),
        "--strict",
        "--ui-static-validation", str(static_ui_output),
    ]
    if args.runtime_unavailable:
        parity_cmd.append("--allow-pending-runtime")
    parity_result = run_validator(
        "parity-three-step",
        parity_cmd,
        inputs=[args.mapping, args.interaction_contracts, static_ui_output],
        outputs=[],
        evidence_path=evidence_dir / "parity-three-step.json",
        # parity may normalize its report in place; always re-evaluate it after
        # the other Gate C evidence has been resolved.
        allow_reuse=False,
    )
    validator_evidence["parity_three_step"] = parity_result.evidence
    if parity_result.returncode:
        failures.append(
            "strict parity evidence failed (UI requires screenshot or passed source-target matrix)"
        )
    manifest_checks = {
        "build": {
            "status": "pass" if build_check_passed else "fail",
            "execution": "evidence-verified",
            "source_hash": build_evidence.get("source_hash"),
            "artifact_hash": build_evidence.get("artifact_hash"),
        },
        "devtools_runtime": {
            "status": "pending-runtime" if args.runtime_unavailable else (
                "pass" if not devtools_runtime_failures and args.runtime_results else "fail"
            ),
            "execution": "deferred" if args.runtime_unavailable else "evidence-verified",
            "failures": devtools_runtime_failures,
        },
    }
    for name, evidence in validator_evidence.items():
        if isinstance(evidence, list):
            manifest_checks[name] = [evidence_manifest_entry(item) for item in evidence]
        elif isinstance(evidence, dict):
            manifest_checks[name] = evidence_manifest_entry(evidence)
    if runtime_required:
        if runtime_result:
            manifest_checks["interaction_runtime"] = evidence_manifest_entry(
                runtime_result.evidence
            )
        elif args.runtime_unavailable:
            manifest_checks["interaction_runtime"] = {
                "status": "pending-runtime",
                "execution": "deferred",
                "reason": "runtime environment unavailable",
            }
    else:
        manifest_checks["interaction_runtime"] = not_applicable(
            "resolved interaction contract set is empty"
        )
    manifest_path = (
        Path(args.manifest_out).resolve()
        if args.manifest_out
        else Path(args.report_out).resolve().with_name("validation-manifest.json")
    )
    manifest = {
        "schema_version": 1,
        "policy": "Gate C evidence index; detailed evidence stays in validation-evidence/",
        "passed": not failures,
        "devtools_runtime_required": not args.runtime_unavailable,
        "runtime_required": runtime_required,
        "required_interaction_contracts": len(required_interactions),
        "checks": manifest_checks,
        "hard_failures": failures,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    output = {
        "schema_version": "1.0",
        "stage": "deliver",
        "validation_scope": "static-only" if args.runtime_unavailable else "runtime-and-static",
        "runtime_pending": bool(args.runtime_unavailable and runtime_required),
        "devtools_runtime_required": not args.runtime_unavailable,
        "runtime_required": runtime_required,
        "passed": not failures,
        "hard_failures": failures,
        "validation_manifest": str(manifest_path),
        "validator_evidence_dir": str(evidence_dir),
        "validator_reuse": {
            "pre_delivery_source": pre_delivery_result.reused,
            "source_target_contracts": source_target_result.reused,
            "adversarial_gap": adversarial_result.reused,
            "component_coverage": component_result.reused,
            "compiled_wxml": [item.reused for item in wxml_results],
            "ui_source_target": static_ui_result.reused,
            "interaction_contracts": result.reused,
            "interaction_runtime": runtime_result.reused if runtime_result else False,
            "parity_three_step": parity_result.reused,
        },
        "component_coverage": coverage.get("summary"),
        "build_evidence": build_evidence,
        "pre_delivery_validation": (
            failure_diagnostic(pre_delivery_result)
        ),
        "source_target_contract_validation": failure_diagnostic(source_target_result),
        "adversarial_gap_validation": failure_diagnostic(adversarial_result),
        "component_coverage_validation": failure_diagnostic(component_result),
        "compiled_wxml_validation": [
            failure_diagnostic(item) for item in wxml_results if item.returncode
        ],
        "ui_static_matrix": ui_matrix.get("summary"),
        "ui_source_target_validation": failure_diagnostic(static_ui_result),
        "interaction_validation": failure_diagnostic(result),
        "runtime_scenario_validation": (
            failure_diagnostic(runtime_result)
            if runtime_result
            else "pending-runtime" if runtime_required else "not-applicable"
        ),
        "devtools_runtime_validation": (
            "pending-runtime" if args.runtime_unavailable
            else devtools_runtime_failures if devtools_runtime_failures else "passed"
        ),
        "parity_validation": failure_diagnostic(parity_result),
    }
    path = Path(args.report_out).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "stage": output["stage"],
        "passed": output["passed"],
        "validation_scope": output["validation_scope"],
        "runtime_required": runtime_required,
        "hard_failures": failures,
        "validation_manifest": str(manifest_path),
        "validator_reuse": output["validator_reuse"],
    }, ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
