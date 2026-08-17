#!/usr/bin/env python3
"""Reject a conversion handoff unless its pipeline state is genuinely terminal."""

import argparse
import json
from pathlib import Path

from run_conversion_pipeline import (
    build_evidence_current,
    outputs_exist,
    resolve_path,
    stage_fingerprint,
    stage_input_hashes,
)


def freshness_failures(state: dict, state_path: Path) -> list[str]:
    config_value = state.get("config")
    if not config_value:
        return ["pipeline state is missing config path"]
    config_path = resolve_path(str(config_value), state_path.parent)
    if not config_path.is_file():
        return [f"pipeline config is missing: {config_path}"]
    config = json.loads(config_path.read_text(encoding="utf-8"))
    cwd = Path(config.get("work_dir") or config_path.parent).resolve()
    stages = config.get("stages") or []
    failures = []
    if config.get("scope", "complete") == "complete":
        runtime = next((item for item in stages if item.get("id") == "runtime"), None)
        if not runtime:
            failures.append("complete pipeline is missing runtime stage")
        else:
            runtime_inputs = [
                str(value)
                for values in (runtime.get("input_groups") or {}).values()
                for value in (values or [])
            ]
            if not any(Path(value).name == "devtools-runtime-receipt.json" for value in runtime_inputs):
                failures.append("runtime stage is not bound to devtools-runtime-receipt.json")
            if not any(
                Path(str(value)).name == "runtime-results.json"
                for value in runtime.get("outputs") or []
            ):
                failures.append("runtime stage does not require runtime-results.json")
    state_stages = state.get("stages") or {}
    target_lock = state.get("target_lock")
    for stage in stages:
        stage_id = stage.get("id")
        previous = state_stages.get(stage_id) or {}
        stage_cwd = Path(stage.get("cwd") or cwd)
        stage_cwd = (
            stage_cwd.resolve()
            if stage_cwd.is_absolute()
            else (cwd / stage_cwd).resolve()
        )
        current_hashes = stage_input_hashes(stage, stage_cwd)
        current_fingerprint = stage_fingerprint(stage, stage_cwd, current_hashes)
        if previous.get("status") != "passed":
            failures.append(f"stage {stage_id} is not passed")
        if previous.get("fingerprint") != current_fingerprint:
            failures.append(f"stage {stage_id} evidence is stale")
        if not outputs_exist(stage.get("outputs") or [], stage_cwd):
            failures.append(f"stage {stage_id} outputs are missing or empty")
        if stage_id == "build" and not build_evidence_current(stage, stage_cwd, target_lock):
            failures.append("build evidence is stale")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    state_path = Path(args.state).resolve()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    status = state.get("status")
    blocked_attempts = ((state.get("blocked_audit") or {}).get("consecutive_attempts") or 0)
    failures = freshness_failures(state, state_path) if status == "complete" else []
    terminal = (
        (status == "complete" and not failures)
        or (status == "blocked" and blocked_attempts >= 3)
    )
    result = {
        "state": str(state_path),
        "status": status,
        "terminal": terminal,
        "resume_from": state.get("resume_from"),
        "next_command": state.get("next_command"),
        "freshness_failures": failures,
    }
    print(json.dumps(result, ensure_ascii=False))
    if not terminal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
