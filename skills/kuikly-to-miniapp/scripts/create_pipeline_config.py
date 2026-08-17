#!/usr/bin/env python3
"""Create and optionally run the complete eight-stage Kuikly conversion pipeline."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from internal.validation_cache import run_validator
from project_roots import (
    absolute_path,
    package_root_from_target,
    resolve_kuikly_root,
    resolve_miniapp_root,
)


SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def slug_for(source: Path) -> str:
    value = re.sub(r"(Page|View)$", "", source.stem)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def detect_source_kind(source: Path) -> str:
    text = source.read_text(encoding="utf-8", errors="replace")
    if re.search(r"@Page\s*\(", text):
        return "page"
    if re.search(r"\b(?:ComposeView|DeclarativeBaseView)\s*<", text):
        return "component"
    raise SystemExit(
        "cannot determine whether source is a Kuikly page or component from its declaration"
    )


def run(*argv: str, cwd: Path | None = None, allow_blocked: bool = False) -> int:
    result = subprocess.run(list(argv), cwd=cwd, check=False)
    if result.returncode and not (allow_blocked and result.returncode == 2):
        raise SystemExit(result.returncode)
    return result.returncode


def run_checkpoint(
    checkpoint_id: str,
    command: list[str],
    *,
    inputs: list[Path],
    outputs: list[Path],
    evidence_path: Path,
    allowed_exit_codes: tuple[int, ...] = (),
):
    """Run or reuse one internal gate checkpoint without changing eight stages."""
    result = run_validator(
        checkpoint_id,
        command,
        inputs=inputs,
        outputs=outputs,
        evidence_path=evidence_path,
    )
    if result.reused:
        print(json.dumps({
            "checkpoint": checkpoint_id,
            "status": "reused",
            "evidence": str(evidence_path),
        }, ensure_ascii=False))
    else:
        if result.stdout:
            print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
        if result.stderr:
            print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    if result.returncode and result.returncode not in allowed_exit_codes:
        raise SystemExit(result.returncode)
    return result


def write_gate_delta(
    work: Path,
    *,
    plan: Path | None = None,
    mapping: Path | None = None,
    interactions: Path | None = None,
    gate_report: Path | None = None,
    task_graph: Path | None = None,
) -> Path:
    output = work / "unresolved-decisions.json"
    command = [
        sys.executable, str(SCRIPT_DIR / "build_gate_delta.py"), "--output", str(output),
    ]
    for flag, path in (
        ("--plan", plan), ("--mapping", mapping), ("--interactions", interactions),
        ("--gate-report", gate_report), ("--task-graph", task_graph),
    ):
        if path and path.is_file():
            command.extend([flag, str(path)])
    run(*command)
    return output


def require_skill_context(work: Path, phase: str) -> None:
    """Stop the stage until current Skill knowledge has a hash-bound read receipt."""
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "skill_execution_context.py"),
            "check",
            "--work-dir",
            str(work),
            "--phase",
            phase,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    if result.returncode:
        raise SystemExit(2 if result.returncode == 2 else result.returncode)


def execute_stage(stage: str, meta_path: Path) -> None:
    meta = read_json(meta_path)
    source = meta["source"]
    miniapp = Path(meta["miniapp_root"])
    work = Path(meta["work_dir"])
    target = Path(meta["target"])
    analysis = work / "source-analysis.refined.json"
    mapping = work / "mapping-inventory.resolved.json"
    interactions = work / "interaction-contracts.resolved.json"
    inventory = work / "component-inventory.json"
    ui_outline = work / "ui-outline.json"
    plan = work / "conversion-plan.json"
    compiled = Path(meta["compiled_target"])
    validation_evidence = work / "validation-evidence"

    if stage == "prepare":
        prepare_args = [
            sys.executable, str(SCRIPT_DIR / "prepare_conversion.py"), source,
            "--kuikly-root", meta["kuikly_root"], "--miniapp-root", str(miniapp),
            "--package-root", meta["package_root"], "--slug", meta["slug"],
            "--target", str(target), "--work-dir", str(work),
        ]
        if meta.get("accept_contract_boundaries"):
            prepare_args.append("--accept-contract-boundaries")
        run(*prepare_args)
    elif stage == "gate-ab":
        require_skill_context(work, "gate-ab")
        checkpoint_dir = validation_evidence / "gate-ab"
        checkpoint_state = {}
        refine_command = [
            sys.executable, str(SCRIPT_DIR / "refine_source_analysis.py"),
            "--source-analysis", str(work / "source-analysis.json"),
            "--collector-analysis", str(work / "analysis.json"), "--output", str(analysis),
        ]
        refine_result = run_checkpoint(
            "gate-ab-refine", refine_command,
            inputs=[work / "source-analysis.json", work / "analysis.json"],
            outputs=[analysis], evidence_path=checkpoint_dir / "refine.json",
        )
        checkpoint_state["refine"] = "reused" if refine_result.reused else "executed"
        gate_a_command = [
            sys.executable, str(SCRIPT_DIR / "enforce_generation_gates.py"),
            "--stage", "analyze", "--source-analysis", str(analysis),
            "--collector-analysis", str(work / "analysis.json"),
            "--component-inventory", str(inventory), "--use-refined",
            "--report-out", str(work / "gate-a.json"),
        ]
        gate_a_result = run_checkpoint(
            "gate-a", gate_a_command,
            inputs=[analysis, work / "analysis.json", inventory],
            outputs=[work / "gate-a.json"], evidence_path=checkpoint_dir / "gate-a.json",
        )
        checkpoint_state["gate_a"] = "reused" if gate_a_result.reused else "executed"
        run(
            sys.executable, str(SCRIPT_DIR / "conversion_supervisor.py"),
            "plan", "--work-dir", str(work), "--target", str(target),
        )
        task_graph = read_json(work / "task-graph.json")
        pending_tasks = [
            item for item in task_graph.get("tasks") or []
            if item.get("status") != "merged"
        ]
        if task_graph.get("should_split") and pending_tasks:
            delta = write_gate_delta(work, task_graph=work / "task-graph.json")
            checkpoint_state.update({"planning": "waiting-codex", "gate_b": "not-started"})
            write_json(work / "gate-ab-checkpoints.json", checkpoint_state)
            print(json.dumps({
                "status": "waiting-codex",
                "reason": "Gate A passed; planning tasks must be executed and merged before Gate B",
                "task_graph": str(work / "task-graph.json"),
                "unresolved_decisions": str(delta),
                "pending_tasks": [item.get("id") for item in pending_tasks],
            }, ensure_ascii=False))
            raise SystemExit(2)
        resolve_args = [
            sys.executable, str(SCRIPT_DIR / "resolve_conversion_plan.py"),
            "--source-analysis", str(analysis), "--component-inventory", str(inventory),
            "--miniapp-root", str(miniapp), "--package-root", meta["package_root"],
            "--slug", meta["slug"], "--output", str(plan),
            "--target-dir", str(target),
            "--target-kind", meta["target_kind"],
            "--mapping-output", str(mapping), "--interactions-output", str(interactions),
        ]
        if meta.get("page_path"):
            resolve_args.extend(["--page-path", meta["page_path"]])
        if meta.get("source_kind") == "page" and ui_outline.exists():
            resolve_args.extend(["--ui-outline", str(ui_outline)])
        resolve_inputs = [
            analysis, inventory, work / "mapping-inventory.draft.json",
            work / "interaction-contracts.draft.json", work / "task-graph.json",
            work / "target-decisions.draft.json",
        ]
        if ui_outline.exists():
            resolve_inputs.append(ui_outline)
        resolve_result = run_checkpoint(
            "gate-ab-resolve", resolve_args,
            inputs=resolve_inputs, outputs=[plan, mapping, interactions],
            evidence_path=checkpoint_dir / "resolve.json", allowed_exit_codes=(2,),
        )
        checkpoint_state["resolve"] = "reused" if resolve_result.reused else "executed"
        if resolve_result.returncode:
            delta = write_gate_delta(
                work, plan=plan, mapping=mapping, interactions=interactions,
                task_graph=work / "task-graph.json",
            )
            checkpoint_state["gate_b"] = "not-started"
            write_json(work / "gate-ab-checkpoints.json", checkpoint_state)
            print(json.dumps({
                "status": "waiting-codex",
                "reason": "Gate B planning has unresolved decisions",
                "unresolved_decisions": str(delta),
            }, ensure_ascii=False))
            raise SystemExit(2)
        gate_args = [
            sys.executable, str(SCRIPT_DIR / "enforce_generation_gates.py"),
            "--stage", "generate", "--source-analysis", str(analysis),
            "--collector-analysis", str(work / "analysis.json"), "--mapping", str(mapping),
            "--interaction-contracts", str(interactions),
            "--component-inventory", str(inventory), "--use-refined",
            "--report-out", str(work / "gate-b.json"),
        ]
        if meta.get("source_kind") == "page" and ui_outline.exists():
            gate_args.extend(["--ui-outline", str(ui_outline)])
        gate_b_inputs = [analysis, work / "analysis.json", mapping, interactions, inventory]
        if ui_outline.exists():
            gate_b_inputs.append(ui_outline)
        gate_b_result = run_checkpoint(
            "gate-b", gate_args, inputs=gate_b_inputs,
            outputs=[work / "gate-b.json"], evidence_path=checkpoint_dir / "gate-b.json",
            allowed_exit_codes=(1,),
        )
        checkpoint_state["gate_b"] = "reused" if gate_b_result.reused else "executed"
        delta = write_gate_delta(
            work, plan=plan, mapping=mapping, interactions=interactions,
            gate_report=work / "gate-b.json", task_graph=work / "task-graph.json",
        )
        write_json(work / "gate-ab-checkpoints.json", checkpoint_state)
        if gate_b_result.returncode:
            print(json.dumps({
                "status": "waiting-codex",
                "reason": "Gate B failed; repair only unresolved decision delta",
                "unresolved_decisions": str(delta),
            }, ensure_ascii=False))
            raise SystemExit(2)
    elif stage == "implementation":
        require_skill_context(work, "implementation")
        if meta.get("mode") == "sync":
            if not (target / "index.jsx").exists() and not (target / "index.js").exists():
                raise SystemExit("sync target disappeared before implementation stage")
            print(f"sync mode preserves existing target for evidence-based validation: {target}")
        else:
            plan_document = read_json(plan)
            if plan_document.get("automation_status") != "ready":
                print(json.dumps({
                    "status": "waiting-codex",
                    "reason": "approved plan contains contracts outside deterministic generator coverage",
                    "implementation_queue": plan_document.get("implementation_queue") or [],
                }, ensure_ascii=False))
                raise SystemExit(2)
            generator_args = [
                sys.executable, str(SCRIPT_DIR / "generate_taro_from_ir.py"),
                "--plan", str(plan), "--source-analysis", str(analysis),
            ]
            if meta.get("target_kind") == "page":
                generator_args.append("--register-route")
            run(*generator_args)
    elif stage == "pre-delivery":
        require_skill_context(work, "validation")
        run(
            sys.executable, str(SCRIPT_DIR / "sync_mapping_evidence.py"),
            "--mapping", str(mapping), "--target", str(target),
        )
        ui_output = work / "ui-source-target-validation.json"
        ui_command = [
            sys.executable, str(SCRIPT_DIR / "validate_ui_source_target_matrix.py"),
            "--source-analysis", str(analysis),
            "--matrix", str(target / "ui-source-target-matrix.json"),
            "--target", str(target), "--miniapp-root", str(miniapp),
            "--output", str(ui_output), "--strict",
        ]
        ui_result = run_validator(
            "ui-source-target",
            ui_command,
            inputs=[
                analysis,
                target / "ui-source-target-matrix.json",
                target,
                miniapp / "config" / "index.js",
            ],
            outputs=[ui_output],
            evidence_path=validation_evidence / "ui-source-target.json",
        )
        if ui_result.returncode:
            raise SystemExit(ui_result.returncode)
        pre_delivery_command = [
            sys.executable, str(SCRIPT_DIR / "validate_pre_delivery.py"),
            "--miniapp-root", str(miniapp), "--target", str(target), "--no-eslint-fix",
        ]
        pre_delivery_result = run_validator(
            "pre-delivery-source",
            pre_delivery_command,
            inputs=[
                target,
                miniapp / "package.json",
                miniapp / ".eslintrc",
                miniapp / ".eslintrc.js",
                miniapp / "src" / "app.jsx",
            ],
            outputs=[],
            evidence_path=validation_evidence / "pre-delivery-source.json",
        )
        if pre_delivery_result.returncode:
            raise SystemExit(pre_delivery_result.returncode)
        contract_output = work / "source-target-contract-validation.json"
        contract_command = [
            sys.executable, str(SCRIPT_DIR / "validate_source_target_contracts.py"),
            "--source-analysis", str(analysis), "--mapping", str(mapping),
            "--miniapp-root", str(miniapp), "--target", str(target),
            "--output", str(contract_output), "--json",
        ]
        contract_result = run_validator(
            "source-target-contracts",
            contract_command,
            inputs=[analysis, mapping, target],
            outputs=[contract_output],
            evidence_path=validation_evidence / "source-target-contracts.json",
        )
        if contract_result.returncode:
            raise SystemExit(contract_result.returncode)
    elif stage == "runtime":
        route = str(meta.get("runtime_route") or "").strip("/")
        if not route:
            raise SystemExit("pipeline meta is missing runtime_route")
        runtime_code = run(
            sys.executable, str(SCRIPT_DIR / "devtools_runtime_gate.py"),
            "--source", source, "--target", str(target),
            "--project", str(meta["compiled_root"]),
            "--compiled-target", str(meta["compiled_target"]),
            "--route", route,
            "--interaction-contracts", str(interactions),
            "--mapping", str(mapping),
            "--receipt", str(work / "devtools-runtime-receipt.json"),
            "--request-out", str(work / "devtools-inspection-request.json"),
            "--launch-evidence", str(work / "devtools-launch-evidence.json"),
            "--output", str(work / "runtime-results.json"),
            "--devtools-cli", str(meta["devtools_cli"]),
            allow_blocked=True,
        )
        if runtime_code:
            raise SystemExit(runtime_code)
    elif stage == "gate-c":
        run(
            sys.executable, str(SCRIPT_DIR / "enforce_delivery_gates.py"),
            "--source-analysis", str(analysis), "--mapping", str(mapping),
            "--component-inventory", str(inventory),
            "--component-coverage", str(work / "component-coverage.json"),
            "--ui-matrix", str(target / "ui-source-target-matrix.json"),
            "--interaction-contracts", str(interactions), "--miniapp-root", str(miniapp),
            "--build-evidence", str(work / "build-evidence.json"),
            "--runtime-results", str(work / "runtime-results.json"),
            "--target", str(target), "--compiled-target", str(compiled),
            "--validation-evidence-dir", str(validation_evidence),
            "--report-out", str(work / "gate-c.json"),
            "--manifest-out", str(work / "validation-manifest.json"),
        )
    elif stage == "finalize":
        selected_analysis = analysis if analysis.exists() else work / "source-analysis.json"
        selected_mapping = mapping if mapping.exists() else work / "mapping-inventory.draft.json"
        if not selected_analysis.exists():
            write_json(selected_analysis, {
                "analysis_status": "blocked",
                "analysis_blockers": ["pipeline stopped before source analysis was produced"],
                "source_coverage": {"complete_enough_to_claim_full_context": False},
                "delivery": {"features": [], "summary": {"delivery_ready": False}},
            })
        if not selected_mapping.exists():
            write_json(selected_mapping, {
                "status": "blocked",
                "mapping_inventory": [],
                "blockers": ["pipeline stopped before Gate B mapping was produced"],
            })
        run(
            sys.executable, str(SCRIPT_DIR / "finalize_conversion_report.py"),
            "--source-analysis", str(selected_analysis), "--mapping", str(selected_mapping),
            "--source", source, "--miniapp-root", str(miniapp),
            "--target", str(target), "--compiled-target", str(compiled),
            "--output-md", str(target / "conversion-report.md"),
            "--strict",
            allow_blocked=True,
        )
    else:
        raise SystemExit(f"unsupported internal stage: {stage}")


def execute_repair(repair: str, meta_path: Path) -> None:
    meta = read_json(meta_path)
    miniapp = Path(meta["miniapp_root"])
    target = Path(meta["target"])
    if repair == "eslint-safe-fix":
        run(
            sys.executable, str(SCRIPT_DIR / "validate_pre_delivery.py"),
            "--miniapp-root", str(miniapp), "--target", str(target),
        )
        return
    if repair == "taro2-render-scope":
        run(
            sys.executable, str(SCRIPT_DIR / "fix_taro2_render_scope.py"),
            str(target),
        )
        return
    raise SystemExit(f"unsupported deterministic repair: {repair}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?")
    parser.add_argument("--target", help="Required absolute target page/component directory")
    parser.add_argument("--package-root")
    parser.add_argument("--slug")
    parser.add_argument("--target-kind", choices=("page", "component"))
    parser.add_argument(
        "--miniapp-root",
        help="Optional absolute override; otherwise inferred from the target ancestors",
    )
    parser.add_argument(
        "--kuikly-root",
        help="Optional absolute override; otherwise inferred from the source ancestors",
    )
    parser.add_argument("--work-dir")
    parser.add_argument("--output")
    parser.add_argument(
        "--devtools-cli",
        default="/Applications/wechatwebdevtools.app/Contents/MacOS/cli",
        help="Absolute WeChat DevTools CLI path used by the mandatory runtime gate",
    )
    parser.add_argument("--run", action="store_true")
    parser.add_argument(
        "--accept-contract-boundaries",
        action="store_true",
        help="Accept reviewed component contract leaves during prepare",
    )
    parser.add_argument("--mode", choices=("auto", "create", "sync"), default="auto")
    parser.add_argument("--execute-stage", choices=(
        "prepare", "gate-ab", "implementation", "pre-delivery",
        "runtime", "gate-c", "finalize",
    ))
    parser.add_argument(
        "--execute-repair",
        choices=("eslint-safe-fix", "taro2-render-scope"),
    )
    parser.add_argument("--meta")
    args = parser.parse_args()

    if args.execute_repair:
        if not args.meta:
            raise SystemExit("--execute-repair requires --meta")
        execute_repair(args.execute_repair, Path(args.meta).resolve())
        return
    if args.execute_stage:
        if not args.meta:
            raise SystemExit("--execute-stage requires --meta")
        execute_stage(args.execute_stage, Path(args.meta).resolve())
        return
    if not args.source:
        raise SystemExit("source Kotlin path is required")
    if not args.target:
        raise SystemExit("absolute Taro target path is required via --target")
    try:
        source = absolute_path(args.source, "Kuikly source")
        target = absolute_path(args.target, "Taro target")
        kuikly = resolve_kuikly_root(source, args.kuikly_root)
        miniapp = resolve_miniapp_root(target, args.miniapp_root)
        inferred_package_root = package_root_from_target(target, miniapp)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    if not source.is_file() or source.suffix != ".kt":
        raise SystemExit(f"source must be an existing Kotlin file: {source}")
    source_kind = detect_source_kind(source)
    page_slug = args.slug or slug_for(source)
    if args.package_root and args.package_root != inferred_package_root:
        raise SystemExit(
            f"--package-root={args.package_root} conflicts with target package "
            f"{inferred_package_root}"
        )
    package_root = args.package_root or inferred_package_root
    app_text = (miniapp / "src" / "app.jsx").read_text(encoding="utf-8")
    if not (miniapp / "src" / package_root).is_dir() or f"root: '{package_root}'" not in app_text:
        raise SystemExit(f"subpackage is not registered in src/app.jsx: {package_root}")
    target_kind = args.target_kind
    package_base = (miniapp / "src" / package_root).resolve()
    explicit_target = target
    if target_kind is None:
        if explicit_target == package_base / "pages" or (package_base / "pages") in explicit_target.parents:
            target_kind = "page"
        elif explicit_target == package_base / "components" or (package_base / "components") in explicit_target.parents:
            target_kind = "component"
        elif package_base in explicit_target.parents:
            target_kind = "page"
        else:
            raise SystemExit(
                "cannot infer --target-kind; target must be inside the locked package root"
            )
    target_kind = target_kind or source_kind
    page_path = None
    if target_kind == "page":
        try:
            target_relative_to_package = target.relative_to(package_base)
        except ValueError as error:
            raise SystemExit(
                f"page target must stay under locked package root: {package_base}"
            ) from error
        if not target_relative_to_package.parts or target_relative_to_package.parts[0] == "components":
            raise SystemExit(f"page target must not use the component root: {target}")
        page_path = (target_relative_to_package / "index").as_posix()
    if target_kind == "component":
        component_root = miniapp / "src" / package_root / "components"
        try:
            target.relative_to(component_root)
        except ValueError as error:
            raise SystemExit(
                f"component target must stay under locked component root: {component_root}"
            ) from error
    existing_target = any((target / name).exists() for name in ("index.jsx", "index.js", "index.tsx"))
    mode = "sync" if args.mode == "auto" and existing_target else "create" if args.mode == "auto" else args.mode
    if existing_target and mode == "create":
        raise SystemExit(
            f"resolved target already exists: {target}. Automatic create mode will not overwrite it; "
            "invoke the skill in sync/audit mode so the existing implementation is compared and repaired."
        )
    if not existing_target and mode == "sync":
        raise SystemExit(f"sync mode requires an existing target: {target}")
    work = Path(args.work_dir).resolve() if args.work_dir else Path("/tmp/kuikly-to-miniapp") / page_slug
    compiled_root = work / "target-build" / "weapp"
    target_relative = target.relative_to(miniapp / "src")
    compiled = compiled_root / target_relative
    analysis = work / "source-analysis.refined.json"
    mapping = work / "mapping-inventory.resolved.json"
    inventory = work / "component-inventory.json"
    interactions = work / "interaction-contracts.resolved.json"
    runtime_route = (
        f"{package_root}/{page_path}"
        if target_kind == "page" else "__kuikly_target__/index"
    )
    meta = {
        "source": str(source), "miniapp_root": str(miniapp), "kuikly_root": str(kuikly),
        "package_root": package_root, "slug": page_slug, "target": str(target),
        "source_kind": source_kind, "target_kind": target_kind,
        "page_path": page_path,
        "compiled_root": str(compiled_root), "compiled_target": str(compiled),
        "runtime_route": runtime_route, "devtools_cli": str(Path(args.devtools_cli).resolve()),
        "work_dir": str(work), "mode": mode,
        "accept_contract_boundaries": bool(args.accept_contract_boundaries),
    }
    meta_path = work / "pipeline-meta.json"
    write_json(meta_path, meta)
    helper = str(Path(__file__).resolve())
    stage = lambda name: [sys.executable, helper, "--execute-stage", name, "--meta", str(meta_path)]
    repair = lambda name: [sys.executable, helper, "--execute-repair", name, "--meta", str(meta_path)]
    skill_policy_inputs = [
        str(SKILL_ROOT / "SKILL.md"),
        str(SKILL_ROOT / "agents" / "openai.yaml"),
        str(SKILL_ROOT / "references"),
        str(SKILL_ROOT / "scripts"),
    ]
    context_receipt = lambda phase: str(work / "skill-context" / f"{phase}-receipt.json")
    config = {
        "schema_version": 1,
        "scope": "complete",
        "work_dir": str(work),
        "supervisor": {
            "diagnostics": [
                {
                    "code": "TARO2_RENDER_SCOPE",
                    "owner": "target-source",
                    "summary": "renderXxx 中直接读取实例 props/state/Store，需提升为局部解构",
                    "resume_from": "pre-delivery",
                    "match": [
                        "directly reads this\\.(?:props|state|pageStore)",
                        "请先把 this\\.props 解构出来",
                        "render.*this\\.props",
                    ],
                    "fixer": repair("taro2-render-scope"),
                },
                {
                    "code": "ESLINT_SAFE_FIX_AVAILABLE",
                    "owner": "target-source",
                    "summary": "预交付检查命中项目锁定 ESLint 可安全修复的问题",
                    "resume_from": "pre-delivery",
                    "match": ["eslint", "react/no-", "quotes", "semi"],
                    "fixer": repair("eslint-safe-fix"),
                },
                {
                    "code": "BUILD_TARGET_ARTIFACT_MISSING",
                    "owner": "build",
                    "summary": "构建返回成功但锁定页面产物或路由缺失",
                    "resume_from": "build",
                    "match": ["build-zero-without-target-artifacts", "compiled-artifact-missing"],
                },
                {
                    "code": "DEVTOOLS_RUNTIME_OR_PARITY_FAILED",
                    "owner": "runtime-and-parity",
                    "summary": "开发者工具、首屏、WXML/控制台或 UI/交互对比仍有失败项",
                    "resume_from": "pre-delivery",
                    "match": [
                        "DevTools", "devtools\\.", "first_screen", "runtime result",
                        "ui_comparison", "interaction_comparison", "wxml_errors",
                        "wxss_errors", "console_errors",
                    ],
                },
            ]
        },
        "target_lock": {
            "miniapp_root": str(miniapp), "package_root": package_root, "page_slug": page_slug,
            "source_kind": source_kind,
            "target_kind": target_kind,
            "page_path": page_path,
            "source_dir": str(target),
            "route": (
                f"{package_root}/{page_path}"
                if target_kind == "page" else None
            ),
            "compiled_root": str(compiled_root), "compiled_dir": str(compiled),
        },
        "stages": [
            {"id": "prepare", "command": stage("prepare"),
             "input_groups": {"analysis": [str(source)], "skill-policy": skill_policy_inputs},
             "outputs": [str(work / "source-analysis.json"), str(work / "component-inventory.json")]},
            {"id": "gate-ab", "command": stage("gate-ab"),
             "input_groups": {
                 "analysis": [
                     str(work / "analysis.json"), str(work / "source-analysis.json"),
                     str(work / "component-inventory.json"), str(work / "parallel"),
                     str(work / "mapping-inventory.draft.json"),
                     str(work / "interaction-contracts.draft.json"),
                     str(work / "target-decisions.draft.json"), str(work / "ui-outline.json"),
                 ],
                 "skill-policy": skill_policy_inputs + [context_receipt("gate-ab")],
             },
             "outputs": [
                 str(work / "gate-a.json"), str(work / "conversion-plan.json"),
                 str(work / "gate-b.json"), str(work / "gate-ab-checkpoints.json"),
                 str(work / "unresolved-decisions.json"),
             ]},
            {"id": "implementation", "command": stage("implementation"),
             "input_groups": {
                 "analysis": [str(work / "conversion-plan.json")],
                 "skill-policy": skill_policy_inputs + [context_receipt("implementation")],
             },
             "outputs": [str(target / "index.jsx"), str(target / "index.scss")]},
            {"id": "pre-delivery", "command": stage("pre-delivery"),
             "input_groups": {
                 "analysis": [str(analysis), str(mapping), str(inventory)],
                 "target": [str(target)],
                 "skill-policy": skill_policy_inputs + [context_receipt("validation")],
             },
             "outputs": [
                 str(work / "ui-source-target-validation.json"),
                 str(work / "source-target-contract-validation.json"),
                 str(work / "validation-evidence" / "ui-source-target.json"),
                 str(work / "validation-evidence" / "pre-delivery-source.json"),
                 str(work / "validation-evidence" / "source-target-contracts.json"),
             ]},
            {"id": "build", "cwd": str(work), "command": [
                sys.executable, str(SCRIPT_DIR / "targeted_taro_build.py"),
                "--miniapp-root", str(miniapp), "--target", str(target),
                "--kind", target_kind, "--output-root", str(compiled_root),
                "--manifest", str(work / "target-build-manifest.json"),
             ],
             "input_groups": {
                 "target": [str(target)],
                 "skill-policy": skill_policy_inputs + [context_receipt("validation")],
             },
             "outputs": [str(compiled), str(work / "target-build-manifest.json")],
             "hash_paths": [str(target)], "artifact_paths": [str(compiled)],
             "evidence_out": str(work / "build-evidence.json")},
            {"id": "runtime", "command": stage("runtime"),
             "input_groups": {
                 "analysis": [str(work / "interaction-contracts.resolved.json"), str(mapping)],
                 "target": [str(target)],
                 "artifacts": [
                     str(compiled), str(compiled_root / "app.json"),
                     str(compiled_root / "project.config.json"),
                     str(work / "devtools-runtime-receipt.json"),
                     str(SCRIPT_DIR / "devtools_runtime_gate.py"),
                 ],
                 "skill-policy": skill_policy_inputs + [context_receipt("validation")],
             },
             "outputs": [
                 str(work / "runtime-results.json"),
                 str(work / "devtools-launch-evidence.json"),
             ]},
            {"id": "gate-c", "command": stage("gate-c"),
             "input_groups": {
                 "analysis": [str(analysis), str(mapping), str(inventory), str(interactions),
                              str(work / "runtime-results.json")],
                 "target": [str(target)],
                 "artifacts": [
                     str(compiled), str(work / "build-evidence.json"),
                     str(work / "devtools-launch-evidence.json"),
                     str(work / "devtools-runtime-receipt.json"),
                 ],
                 "skill-policy": skill_policy_inputs + [context_receipt("validation")],
             },
             "outputs": [str(work / "gate-c.json"), str(work / "validation-manifest.json")]},
            {"id": "finalize", "command": stage("finalize"),
             "input_groups": {
                 "analysis": [str(analysis), str(mapping), str(work / "gate-c.json")],
                 "artifacts": [str(work / "build-evidence.json"), str(work / "runtime-results.json")],
                 "skill-policy": skill_policy_inputs + [context_receipt("validation")],
             },
             "outputs": [str(target / "conversion-report.md")]},
        ],
    }
    config_path = Path(args.output).resolve() if args.output else work / "pipeline-config.json"
    write_json(config_path, config)
    print(json.dumps({
        "config": str(config_path), "target": str(target),
        "kuikly_root": str(kuikly), "miniapp_root": str(miniapp),
        "package_root": package_root, "mode": mode,
        "source_kind": source_kind, "target_kind": target_kind,
    }, ensure_ascii=False))
    if args.run:
        run(
            sys.executable, str(SCRIPT_DIR / "conversion_supervisor.py"),
            "supervise", "--config", str(config_path),
            allow_blocked=True,
        )
        run(
            sys.executable, str(SCRIPT_DIR / "assert_terminal_delivery.py"),
            "--state", str(work / "pipeline-state.json"),
        )


if __name__ == "__main__":
    main()
