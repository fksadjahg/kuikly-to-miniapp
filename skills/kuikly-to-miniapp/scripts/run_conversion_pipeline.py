#!/usr/bin/env python3
"""Run and resume an auditable Kuikly conversion pipeline from an argv-only config."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Optional


STAGE_ORDER = (
    "prepare",
    "gate-ab",
    "implementation",
    "pre-delivery",
    "build",
    "runtime",
    "gate-c",
    "finalize",
)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_command(stage_id: str, command: object) -> list[str]:
    if not isinstance(command, list) or not command:
        raise SystemExit(f"stage {stage_id!r}.command must be a non-empty argv array")
    if not all(isinstance(item, str) and item for item in command):
        raise SystemExit(f"stage {stage_id!r}.command must contain non-empty strings")
    return command


def files_for(values: list[str], cwd: Path) -> list[Path]:
    files = []
    for value in values:
        path = Path(value)
        path = path.resolve() if path.is_absolute() else (cwd / path).resolve()
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(item for item in path.rglob("*") if item.is_file())
    return sorted(set(files))


def content_hash(values: list[str], cwd: Path) -> str:
    digest = hashlib.sha256()
    for path in files_for(values, cwd):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def outputs_exist(values: list[str], cwd: Path) -> bool:
    if not values:
        return True
    for value in values:
        path = Path(value)
        path = path.resolve() if path.is_absolute() else (cwd / path).resolve()
        if not path.exists():
            return False
        if path.is_file() and path.stat().st_size == 0:
            return False
    return True


def resolve_path(value: str, cwd: Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (cwd / path).resolve()


def normalize_target_lock(value: object, cwd: Path) -> dict:
    if not isinstance(value, dict):
        raise SystemExit("complete pipeline config requires target_lock")
    required = ("miniapp_root", "package_root", "page_slug", "source_dir", "route", "compiled_dir")
    missing = [key for key in required if not str(value.get(key) or "").strip()]
    if missing:
        raise SystemExit("target_lock is missing: " + ", ".join(missing))
    miniapp_root = resolve_path(value["miniapp_root"], cwd)
    package_root = str(value["package_root"]).strip("/")
    page_slug = str(value["page_slug"]).strip("/")
    expected_source = (miniapp_root / "src" / package_root / "pages" / page_slug).resolve()
    expected_route = f"{package_root}/pages/{page_slug}/index"
    expected_compiled = (miniapp_root / "dist" / "weapp" / package_root / "pages" / page_slug).resolve()
    normalized = {
        "miniapp_root": str(miniapp_root),
        "package_root": package_root,
        "page_slug": page_slug,
        "source_dir": str(resolve_path(value["source_dir"], cwd)),
        "route": str(value["route"]).strip("/"),
        "compiled_dir": str(resolve_path(value["compiled_dir"], cwd)),
    }
    expected = {
        "source_dir": str(expected_source),
        "route": expected_route,
        "compiled_dir": str(expected_compiled),
    }
    drift = [
        f"{key}={normalized[key]!r}, expected {expected_value!r}"
        for key, expected_value in expected.items()
        if normalized[key] != expected_value
    ]
    if drift:
        raise SystemExit("target_lock path drift detected: " + "; ".join(drift))
    return normalized


def validate_compiled_target(target_lock: Optional[dict]) -> dict:
    if not target_lock:
        return {"passed": True, "checks": [], "diagnostics": []}
    compiled_dir = Path(target_lock["compiled_dir"])
    checks = []
    diagnostics = []
    for name in ("index.js", "index.json", "index.wxml"):
        path = compiled_dir / name
        passed = path.is_file() and path.stat().st_size > 0
        checks.append({"path": str(path), "passed": passed})
        if not passed:
            diagnostics.append(f"compiled-artifact-missing:{path}")

    app_json = Path(target_lock["miniapp_root"]) / "dist" / "weapp" / "app.json"
    route_passed = False
    if app_json.is_file() and app_json.stat().st_size > 0:
        try:
            app_config = read_json(app_json)
            package_root = target_lock["package_root"]
            page_path = f"pages/{target_lock['page_slug']}/index"
            for package in app_config.get("subPackages") or app_config.get("subpackages") or []:
                if str(package.get("root") or "").strip("/") == package_root:
                    route_passed = page_path in (package.get("pages") or [])
                    break
        except (OSError, json.JSONDecodeError):
            diagnostics.append(f"compiled-app-json-invalid:{app_json}")
    checks.append({"path": str(app_json), "route": target_lock["route"], "passed": route_passed})
    if not route_passed:
        diagnostics.append(f"compiled-route-missing:{target_lock['route']}")
    return {"passed": not diagnostics, "checks": checks, "diagnostics": diagnostics}


def stage_fingerprint(stage: dict, cwd: Path) -> str:
    payload = {
        "command": stage.get("command"),
        "manual": stage.get("manual", False),
        "input_hash": content_hash(stage.get("inputs") or [], cwd),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def run_stage(stage: dict, cwd: Path, target_lock: Optional[dict] = None) -> dict:
    stage_id = stage["id"]
    started = dt.datetime.now(dt.timezone.utc)
    if stage.get("manual"):
        ready = outputs_exist(stage.get("outputs") or [], cwd)
        return {
            "status": "passed" if ready else "waiting-codex",
            "exit_code": 0 if ready else None,
            "started_at": started.isoformat(),
            "ended_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "message": (
                "manual implementation outputs are present"
                if ready
                else "Codex must complete implementation outputs before resume"
            ),
        }
    command = validate_command(stage_id, stage.get("command"))
    result = subprocess.run(
        command,
        cwd=cwd,
        env={**os.environ, "CONVERSION_PIPELINE_STAGE": stage_id},
        capture_output=True,
        text=True,
        check=False,
    )
    outputs_ready = outputs_exist(stage.get("outputs") or [], cwd)
    artifact_validation = (
        validate_compiled_target(target_lock) if stage_id == "build" else None
    )
    if result.returncode == 2:
        status = "waiting-codex"
    else:
        status = (
            "passed"
            if result.returncode == 0
            and outputs_ready
            and (artifact_validation is None or artifact_validation["passed"])
            else "needs-codex-repair"
        )
    stage_result = {
        "status": status,
        "exit_code": result.returncode,
        "command": command,
        "stdout": result.stdout[-8000:],
        "stderr": result.stderr[-8000:],
        "started_at": started.isoformat(),
        "ended_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    if artifact_validation is not None:
        stage_result["artifact_validation"] = artifact_validation
        if result.returncode == 0 and not artifact_validation["passed"]:
            stage_result["diagnostic_signature"] = "build-zero-without-target-artifacts"
    return stage_result


def write_build_evidence(stage: dict, cwd: Path, result: dict, path: Path) -> None:
    evidence = {
        "schema_version": 1,
        "stage": stage["id"],
        "cwd": str(cwd),
        "command": result.get("command"),
        "exit_code": result.get("exit_code"),
        "started_at": result.get("started_at"),
        "ended_at": result.get("ended_at"),
        "source_paths": stage.get("hash_paths") or stage.get("inputs") or [],
        "source_hash": content_hash(stage.get("hash_paths") or stage.get("inputs") or [], cwd),
        "artifact_paths": stage.get("artifact_paths") or stage.get("outputs") or [],
        "artifact_hash": content_hash(stage.get("artifact_paths") or stage.get("outputs") or [], cwd),
        "artifact_validation": result.get("artifact_validation"),
        "passed": result.get("status") == "passed",
    }
    write_json(path, evidence)


def build_evidence_current(stage: dict, cwd: Path, target_lock: Optional[dict] = None) -> bool:
    path = Path(stage.get("evidence_out") or cwd / "build-evidence.json").resolve()
    if not path.is_file():
        return False
    try:
        evidence = read_json(path)
    except (OSError, json.JSONDecodeError):
        return False
    return (
        evidence.get("passed") is True
        and evidence.get("exit_code") == 0
        and evidence.get("source_hash")
        == content_hash(stage.get("hash_paths") or stage.get("inputs") or [], cwd)
        and evidence.get("artifact_hash")
        == content_hash(stage.get("artifact_paths") or stage.get("outputs") or [], cwd)
        and validate_compiled_target(target_lock)["passed"]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--state")
    parser.add_argument("--from-stage", choices=STAGE_ORDER)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    config = read_json(config_path)
    cwd = Path(config.get("work_dir") or config_path.parent).resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    state_path = Path(args.state).resolve() if args.state else cwd / "pipeline-state.json"
    state = read_json(state_path) if state_path.exists() else {
        "schema_version": 1,
        "config": str(config_path),
        "stages": {},
        "status": "running",
    }
    stages = config.get("stages")
    if not isinstance(stages, list) or not stages:
        raise SystemExit("config.stages must be a non-empty list")
    ids = [stage.get("id") for stage in stages]
    if len(ids) != len(set(ids)) or any(item not in STAGE_ORDER for item in ids):
        raise SystemExit(f"stage ids must be unique members of: {', '.join(STAGE_ORDER)}")
    scope = config.get("scope", "complete")
    target_lock = None
    if scope == "complete":
        missing = [item for item in STAGE_ORDER if item not in ids]
        if missing:
            raise SystemExit(
                "complete pipeline config is missing stages: " + ", ".join(missing)
            )
        target_lock = normalize_target_lock(config.get("target_lock"), cwd)
        build_stage = next(item for item in stages if item.get("id") == "build")
        for key in ("hash_paths", "artifact_paths", "evidence_out"):
            if not build_stage.get(key):
                raise SystemExit(f"complete pipeline build stage requires {key}")
        build_cwd = Path(build_stage.get("cwd") or cwd)
        build_cwd = build_cwd.resolve() if build_cwd.is_absolute() else (cwd / build_cwd).resolve()
        source_paths = {str(resolve_path(item, build_cwd)) for item in build_stage["hash_paths"]}
        artifact_paths = {str(resolve_path(item, build_cwd)) for item in build_stage["artifact_paths"]}
        if target_lock["source_dir"] not in source_paths:
            raise SystemExit("build.hash_paths must include target_lock.source_dir")
        if target_lock["compiled_dir"] not in artifact_paths:
            raise SystemExit("build.artifact_paths must include target_lock.compiled_dir")
    elif scope == "partial":
        if not str(config.get("partial_reason") or "").strip():
            raise SystemExit("partial pipeline config requires partial_reason")
    else:
        raise SystemExit("config.scope must be complete or partial")
    stages.sort(key=lambda item: STAGE_ORDER.index(item["id"]))
    previous_lock = state.get("target_lock")
    if previous_lock and previous_lock != target_lock:
        raise SystemExit(
            "pipeline target_lock changed; use a new state file/work directory for the new target"
        )
    state["target_lock"] = target_lock
    start_index = STAGE_ORDER.index(args.from_stage) if args.from_stage else 0
    blocked = None
    upstream_executed = False

    for stage in stages:
        stage_id = stage["id"]
        if STAGE_ORDER.index(stage_id) < start_index:
            continue
        stage_cwd = Path(stage.get("cwd") or cwd)
        stage_cwd = stage_cwd.resolve() if stage_cwd.is_absolute() else (cwd / stage_cwd).resolve()
        fingerprint = stage_fingerprint(stage, stage_cwd)
        previous = state["stages"].get(stage_id) or {}
        reusable = (
            not args.force
            and not upstream_executed
            and previous.get("status") == "passed"
            and previous.get("fingerprint") == fingerprint
            and outputs_exist(stage.get("outputs") or [], stage_cwd)
            and (stage_id != "build" or build_evidence_current(stage, stage_cwd, target_lock))
        )
        if reusable:
            previous["resume"] = "reused"
            state["stages"][stage_id] = previous
            continue
        result = run_stage(stage, stage_cwd, target_lock)
        upstream_executed = True
        result["fingerprint"] = fingerprint
        result["resume"] = "executed"
        state["stages"][stage_id] = result
        state["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        if stage_id == "build":
            evidence_path = Path(
                stage.get("evidence_out") or cwd / "build-evidence.json"
            ).resolve()
            write_build_evidence(stage, stage_cwd, result, evidence_path)
            result["build_evidence"] = str(evidence_path)
        write_json(state_path, state)
        if result["status"] != "passed":
            blocked = stage_id
            break

    if blocked and blocked != "finalize":
        finalize_stage = next((item for item in stages if item["id"] == "finalize"), None)
        if finalize_stage:
            finalize_cwd = Path(finalize_stage.get("cwd") or cwd)
            finalize_cwd = (
                finalize_cwd.resolve()
                if finalize_cwd.is_absolute()
                else (cwd / finalize_cwd).resolve()
            )
            finalize_result = run_stage(finalize_stage, finalize_cwd, target_lock)
            finalize_result["fingerprint"] = stage_fingerprint(finalize_stage, finalize_cwd)
            finalize_result["resume"] = "forced-after-block"
            state["stages"]["finalize"] = finalize_result

    state["status"] = "complete" if blocked is None else state["stages"][blocked]["status"]
    state["resume_from"] = blocked
    state["terminal"] = blocked is None
    state["next_command"] = None if blocked is None else [
        "python3",
        str(Path(__file__).resolve()),
        "--config",
        str(config_path),
        "--state",
        str(state_path),
    ]
    state["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    write_json(state_path, state)
    print(json.dumps({"state": str(state_path), "status": state["status"], "resume_from": blocked}, ensure_ascii=False))
    if blocked:
        raise SystemExit(2 if state["status"] == "waiting-codex" else 1)


if __name__ == "__main__":
    main()
