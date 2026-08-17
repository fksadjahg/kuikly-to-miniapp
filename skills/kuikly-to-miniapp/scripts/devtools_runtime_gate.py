#!/usr/bin/env python3
"""Open WeChat DevTools and reject delivery without fresh runtime/parity evidence."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path


DEFAULT_CLI = Path("/Applications/wechatwebdevtools.app/Contents/MacOS/cli")
IGNORED_NAMES = {"conversion-report.md"}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def files_for(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_file() and path.name not in IGNORED_NAMES:
            files.append(path)
        elif path.is_dir():
            files.extend(
                item for item in path.rglob("*")
                if item.is_file() and item.name not in IGNORED_NAMES
            )
    return sorted(set(item.resolve() for item in files))


def content_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in files_for(paths):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def evidence_path(value: object, receipt_path: Path) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    return path.resolve() if path.is_absolute() else (receipt_path.parent / path).resolve()


def require_file(
    failures: list[str], value: object, label: str, receipt_path: Path
) -> Path | None:
    path = evidence_path(value, receipt_path)
    if path is None or not path.is_file() or path.stat().st_size == 0:
        failures.append(f"{label} must reference a non-empty evidence file")
        return None
    return path


def require_image(
    failures: list[str], value: object, label: str, receipt_path: Path
) -> Path | None:
    path = require_file(failures, value, label, receipt_path)
    if path is None:
        return None
    header = path.read_bytes()[:12]
    if not (
        header.startswith(b"\x89PNG\r\n\x1a\n")
        or header.startswith(b"\xff\xd8\xff")
        or header.startswith((b"GIF87a", b"GIF89a"))
        or (header.startswith(b"RIFF") and header[8:12] == b"WEBP")
    ):
        failures.append(f"{label} must be a PNG/JPEG/GIF/WebP image")
    return path


def validate_accepted_differences(failures: list[str], section: dict, label: str) -> None:
    if section.get("status") != "accepted-difference":
        return
    differences = section.get("accepted_differences") or []
    if not differences:
        failures.append(f"{label}.accepted_differences must be non-empty")
        return
    for index, item in enumerate(differences):
        if not isinstance(item, dict):
            failures.append(f"{label}.accepted_differences[{index}] must be an object")
            continue
        accepted_by = str(item.get("accepted_by") or "").strip()
        if not accepted_by or accepted_by.lower() in {"codex", "agent", "auto", "automation"}:
            failures.append(
                f"{label}.accepted_differences[{index}].accepted_by must name a non-agent approver"
            )
        for key in ("acceptance_evidence", "impact", "target_expression"):
            if not item.get(key):
                failures.append(f"{label}.accepted_differences[{index}].{key} is required")


def required_interaction_ids(contracts: dict) -> list[str]:
    return sorted({
        str(item.get("interaction_id"))
        for item in contracts.get("interactions") or []
        if isinstance(item, dict)
        and item.get("delivery_tier", "required") == "required"
        and item.get("interaction_id")
    })


def write_inspection_request(
    path: Path,
    *,
    receipt_path: Path,
    source: Path,
    target: Path,
    project: Path,
    route: str,
    kuikly_source_hash: str,
    target_source_hash: str,
    compiled_target_hash: str,
    devtools_project_hash: str,
    interaction_ids: list[str],
    reason: str,
) -> None:
    write_json(path, {
        "schema_version": 1,
        "status": "inspection-required",
        "reason": reason,
        "instruction": (
            "使用 GUI 控制打开已启动的微信开发者工具：清缓存并重新编译，进入 locked_route，"
            "检查 IDE/WXML/WXSS/控制台，确认首屏非空；按 required_interaction_ids 执行交互。"
            "同时打开 Kuikly 原页面或其同数据基准截图，在同视口比较 UI 和交互。修复所有未接受差异后，"
            "把真实截图、错误列表、runtime cases 和差异结论写入 receipt_path；禁止手工写 passed 冒充运行。"
        ),
        "receipt_path": str(receipt_path),
        "source": str(source),
        "target": str(target),
        "devtools_project": str(project),
        "locked_route": route,
        "kuikly_source_hash": kuikly_source_hash,
        "target_source_hash": target_source_hash,
        "compiled_target_hash": compiled_target_hash,
        "devtools_project_hash": devtools_project_hash,
        "required_interaction_ids": interaction_ids,
        "required_evidence": {
            "devtools": [
                "compile_status=passed", "compile_errors=[]", "wxml_errors=[]",
                "wxss_errors=[]", "console_errors=[]", "compile_screenshot",
                "console_screenshot",
            ],
            "first_screen": ["visible=true", "root_nodes>0", "screenshot"],
            "ui_comparison": [
                "source_screenshot", "target_screenshot", "status=passed|accepted-difference",
                "unresolved_differences=[]", "evidence",
            ],
            "interaction_comparison": [
                "status=passed|accepted-difference", "unresolved_differences=[]",
                "source_evidence", "target_evidence",
            ],
            "runtime_results": ["__first_screen__", *interaction_ids],
        },
        "receipt_template": {
            "schema_version": 1,
            "status": "inspection-required",
            "kuikly_source_hash": kuikly_source_hash,
            "target_source_hash": target_source_hash,
            "compiled_target_hash": compiled_target_hash,
            "devtools_project_hash": devtools_project_hash,
            "devtools": {
                "project_root": str(project), "route": route,
                "compile_status": "pending", "compile_errors": [], "wxml_errors": [],
                "wxss_errors": [], "console_errors": [],
                "compile_screenshot": "", "console_screenshot": "",
            },
            "first_screen": {"visible": False, "root_nodes": 0, "screenshot": ""},
            "ui_comparison": {
                "status": "pending", "source_screenshot": "", "target_screenshot": "",
                "unresolved_differences": [], "accepted_differences": [], "evidence": [],
            },
            "interaction_comparison": {
                "status": "pending", "unresolved_differences": [],
                "accepted_differences": [], "source_evidence": [], "target_evidence": [],
            },
            "results": [],
        },
    })


def validate_receipt(
    receipt: dict,
    receipt_path: Path,
    *,
    project: Path,
    route: str,
    kuikly_source_hash: str,
    target_source_hash: str,
    compiled_target_hash: str,
    devtools_project_hash: str,
    interaction_ids: list[str],
) -> list[str]:
    failures: list[str] = []
    if receipt.get("status") != "passed":
        failures.append(f"receipt.status={receipt.get('status') or 'missing'}")
    for key, current in (
        ("kuikly_source_hash", kuikly_source_hash),
        ("target_source_hash", target_source_hash),
        ("compiled_target_hash", compiled_target_hash),
        ("devtools_project_hash", devtools_project_hash),
    ):
        if receipt.get(key) != current:
            failures.append(f"receipt {key} is stale")

    devtools = receipt.get("devtools") or {}
    if str(Path(str(devtools.get("project_root") or ".")).resolve()) != str(project):
        failures.append("devtools.project_root does not match the isolated build")
    if str(devtools.get("route") or "").strip("/") != route.strip("/"):
        failures.append("devtools.route does not match the locked target route")
    if devtools.get("compile_status") != "passed":
        failures.append("DevTools compile_status must be passed")
    for key in ("compile_errors", "wxml_errors", "wxss_errors", "console_errors"):
        value = devtools.get(key)
        if value != []:
            failures.append(f"devtools.{key} must be an explicit empty list")
    require_image(
        failures, devtools.get("compile_screenshot"),
        "devtools.compile_screenshot", receipt_path,
    )
    require_image(
        failures, devtools.get("console_screenshot"),
        "devtools.console_screenshot", receipt_path,
    )

    first_screen = receipt.get("first_screen") or {}
    if first_screen.get("visible") is not True:
        failures.append("first_screen.visible must be true")
    if not isinstance(first_screen.get("root_nodes"), int) or first_screen.get("root_nodes", 0) <= 0:
        failures.append("first_screen.root_nodes must be greater than zero")
    require_image(failures, first_screen.get("screenshot"), "first_screen.screenshot", receipt_path)

    ui = receipt.get("ui_comparison") or {}
    if ui.get("status") not in {"passed", "accepted-difference"}:
        failures.append("ui_comparison.status must be passed or accepted-difference")
    if ui.get("unresolved_differences") != []:
        failures.append("ui_comparison.unresolved_differences must be empty")
    if not ui.get("evidence"):
        failures.append("ui_comparison.evidence must be non-empty")
    validate_accepted_differences(failures, ui, "ui_comparison")
    require_image(
        failures, ui.get("source_screenshot"), "ui_comparison.source_screenshot", receipt_path
    )
    require_image(
        failures, ui.get("target_screenshot"), "ui_comparison.target_screenshot", receipt_path
    )

    interaction = receipt.get("interaction_comparison") or {}
    if interaction.get("status") not in {"passed", "accepted-difference"}:
        failures.append("interaction_comparison.status must be passed or accepted-difference")
    if interaction.get("unresolved_differences") != []:
        failures.append("interaction_comparison.unresolved_differences must be empty")
    if not interaction.get("source_evidence"):
        failures.append("interaction_comparison.source_evidence must be non-empty")
    if not interaction.get("target_evidence"):
        failures.append("interaction_comparison.target_evidence must be non-empty")
    validate_accepted_differences(failures, interaction, "interaction_comparison")

    results = receipt.get("results") or []
    by_id = {
        str(item.get("interaction_id")): item
        for item in results if isinstance(item, dict) and item.get("interaction_id")
    }
    for identifier in ["__first_screen__", *interaction_ids]:
        row = by_id.get(identifier)
        if not row:
            failures.append(f"runtime result missing: {identifier}")
            continue
        if row.get("status") != "passed":
            failures.append(f"runtime result is not passed: {identifier}")
        cases = row.get("cases") or []
        if not cases:
            failures.append(f"runtime cases are empty: {identifier}")
        for index, case in enumerate(cases):
            if case.get("status") != "passed":
                failures.append(f"{identifier}.cases[{index}] is not passed")
            if not case.get("evidence"):
                failures.append(f"{identifier}.cases[{index}] evidence is empty")
            if case.get("console_errors") != []:
                failures.append(f"{identifier}.cases[{index}] console_errors must be []")
    return failures


def update_runtime_contracts(path: Path, receipt: dict) -> None:
    document = read_json(path)
    by_id = {
        item.get("interaction_id"): item
        for item in receipt.get("results") or [] if isinstance(item, dict)
    }
    changed = False
    for contract in document.get("interactions") or []:
        identifier = contract.get("interaction_id")
        if identifier not in by_id or contract.get("delivery_tier", "required") != "required":
            continue
        verification = contract.setdefault("verification", {})
        cases = by_id[identifier].get("cases") or []
        normalized = {
            "runtime": "passed",
            "cases": [
                {
                    "name": case.get("name"),
                    "status": case.get("status"),
                    "evidence": case.get("evidence") or [],
                }
                for case in cases
            ],
        }
        for key, value in normalized.items():
            if verification.get(key) != value:
                verification[key] = value
                changed = True
    if changed:
        write_json(path, document)


def update_runtime_mapping(path: Path, receipt: dict) -> None:
    document = read_json(path)
    verification = document.setdefault("verification", {})
    parity = document.setdefault("parity_validation", {})
    ui = receipt.get("ui_comparison") or {}
    interaction = receipt.get("interaction_comparison") or {}
    verification["runtime_no_white_screen"] = "passed"
    parity["ui"] = {
        "status": "accepted-difference" if ui.get("status") == "accepted-difference" else "pass",
        "evidence": ui.get("evidence") or [],
        "gaps": [],
    }
    parity["interaction"] = {
        "status": (
            "accepted-difference"
            if interaction.get("status") == "accepted-difference" else "pass"
        ),
        "evidence": interaction.get("target_evidence") or [],
        "gaps": [],
    }
    write_json(path, document)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--compiled-target", required=True)
    parser.add_argument("--route", required=True)
    parser.add_argument("--interaction-contracts", required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--request-out", required=True)
    parser.add_argument("--launch-evidence", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--devtools-cli", default=str(DEFAULT_CLI))
    args = parser.parse_args()

    source = Path(args.source).resolve()
    target = Path(args.target).resolve()
    project = Path(args.project).resolve()
    compiled_target = Path(args.compiled_target).resolve()
    contracts_path = Path(args.interaction_contracts).resolve()
    mapping_path = Path(args.mapping).resolve()
    receipt_path = Path(args.receipt).resolve()
    request_path = Path(args.request_out).resolve()
    output_path = Path(args.output).resolve()
    cli = Path(args.devtools_cli).resolve()
    route = args.route.strip("/")

    if not project.is_dir() or not (project / "project.config.json").is_file():
        raise SystemExit(f"DevTools project is missing project.config.json: {project}")
    if not compiled_target.exists():
        raise SystemExit(f"compiled target does not exist: {compiled_target}")
    if not cli.is_file():
        raise SystemExit(f"WeChat DevTools CLI not found: {cli}")

    kuikly_source_hash = content_hash([source])
    target_source_hash = content_hash([target])
    compiled_target_hash = content_hash([compiled_target])
    devtools_project_hash = content_hash([
        compiled_target, project / "app.json", project / "project.config.json",
    ])
    contracts = read_json(contracts_path)
    interaction_ids = required_interaction_ids(contracts)
    command = [str(cli), "open", "--project", str(project), "--lang", "zh"]
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    try:
        launch = subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)
        launch_status = "passed" if launch.returncode == 0 else "failed"
        launch_code = launch.returncode
        stdout = launch.stdout[-4000:]
        stderr = launch.stderr[-4000:]
    except subprocess.TimeoutExpired as exc:
        launch_status = "failed"
        launch_code = None
        stdout = str(exc.stdout or "")[-4000:]
        stderr = "WeChat DevTools CLI timed out after 60 seconds"
    write_json(Path(args.launch_evidence).resolve(), {
        "schema_version": 1,
        "status": launch_status,
        "started_at": started,
        "ended_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "command": command,
        "exit_code": launch_code,
        "stdout": stdout,
        "stderr": stderr,
        "project": str(project),
        "route": route,
        "kuikly_source_hash": kuikly_source_hash,
        "target_source_hash": target_source_hash,
        "compiled_target_hash": compiled_target_hash,
        "devtools_project_hash": devtools_project_hash,
    })
    if launch_status != "passed":
        print(json.dumps({"status": "failed", "reason": stderr or stdout}, ensure_ascii=False))
        raise SystemExit(1)

    if not receipt_path.is_file():
        write_inspection_request(
            request_path, receipt_path=receipt_path, source=source, target=target,
            project=project, route=route, kuikly_source_hash=kuikly_source_hash,
            target_source_hash=target_source_hash,
            compiled_target_hash=compiled_target_hash,
            devtools_project_hash=devtools_project_hash,
            interaction_ids=interaction_ids,
            reason="DevTools has opened; runtime/UI/interaction receipt is missing",
        )
        print(json.dumps({"status": "waiting-codex", "request": str(request_path)}, ensure_ascii=False))
        raise SystemExit(2)

    receipt = read_json(receipt_path)
    failures = validate_receipt(
        receipt, receipt_path, project=project, route=route,
        kuikly_source_hash=kuikly_source_hash,
        target_source_hash=target_source_hash,
        compiled_target_hash=compiled_target_hash,
        devtools_project_hash=devtools_project_hash,
        interaction_ids=interaction_ids,
    )
    stale = any("stale" in item for item in failures)
    if stale:
        write_inspection_request(
            request_path, receipt_path=receipt_path, source=source, target=target,
            project=project, route=route, kuikly_source_hash=kuikly_source_hash,
            target_source_hash=target_source_hash,
            compiled_target_hash=compiled_target_hash,
            devtools_project_hash=devtools_project_hash,
            interaction_ids=interaction_ids,
            reason="target source or compiled artifact changed; the old DevTools receipt is stale",
        )
        print(json.dumps({"status": "waiting-codex", "failures": failures}, ensure_ascii=False))
        raise SystemExit(2)
    if failures:
        write_json(output_path, {
            "schema_version": 1,
            "status": "failed",
            "source": "wechat-devtools-runtime-receipt",
            "failures": failures,
            "results": receipt.get("results") or [],
        })
        print(json.dumps({"status": "failed", "failures": failures}, ensure_ascii=False, indent=2))
        raise SystemExit(1)

    update_runtime_contracts(contracts_path, receipt)
    update_runtime_mapping(mapping_path, receipt)
    write_json(output_path, {
        "schema_version": 1,
        "status": "passed",
        "source": "wechat-devtools-runtime-receipt",
        "kuikly_source_hash": kuikly_source_hash,
        "target_source_hash": target_source_hash,
        "compiled_target_hash": compiled_target_hash,
        "devtools_project_hash": devtools_project_hash,
        "devtools": receipt.get("devtools"),
        "first_screen": receipt.get("first_screen"),
        "ui_comparison": receipt.get("ui_comparison"),
        "interaction_comparison": receipt.get("interaction_comparison"),
        "results": receipt.get("results") or [],
    })
    print(json.dumps({
        "status": "passed", "output": str(output_path),
        "interactions": len(interaction_ids), "route": route,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
