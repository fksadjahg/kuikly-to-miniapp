#!/usr/bin/env python3
"""Reject a conversion handoff unless its pipeline state is genuinely terminal."""

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    parser.add_argument("--gate-c")
    parser.add_argument("--runtime-results")
    parser.add_argument("--mapping")
    args = parser.parse_args()
    state_path = Path(args.state).resolve()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    status = state.get("status")
    blocked_attempts = ((state.get("blocked_audit") or {}).get("consecutive_attempts") or 0)
    terminal = status == "complete" or (status == "blocked" and blocked_attempts >= 3)
    blockers = []
    gate_path = Path(args.gate_c).resolve() if args.gate_c else state_path.with_name("gate-c.json")
    runtime_path = (
        Path(args.runtime_results).resolve()
        if args.runtime_results
        else state_path.with_name("runtime-results.json")
    )
    mapping_path = (
        Path(args.mapping).resolve()
        if args.mapping
        else state_path.with_name("mapping-inventory.resolved.json")
    )
    if status == "complete":
        try:
            gate = json.loads(gate_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            gate = {}
            blockers.append(f"Gate C evidence is missing or unreadable: {exc}")
        if not gate.get("passed"):
            blockers.append("Gate C did not pass")
        if gate.get("runtime_pending") or gate.get("validation_scope") == "static-only":
            blockers.append("runtime no-white-screen validation is still pending")
        try:
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            runtime = {}
            blockers.append(f"runtime evidence is missing or unreadable: {exc}")
        if runtime.get("status") == "pending-runtime":
            blockers.append("runtime results are pending-runtime")
        try:
            mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            mapping = {}
            blockers.append(f"strict audit mapping evidence is missing or unreadable: {exc}")
        if ((mapping.get("audit") or {}).get("delivery_passed")) is not True:
            blockers.append("strict conversion audit did not pass")
        terminal = terminal and not blockers
    result = {
        "state": str(state_path),
        "status": status,
        "terminal": terminal,
        "resume_from": state.get("resume_from"),
        "next_command": state.get("next_command"),
        "blockers": blockers,
    }
    print(json.dumps(result, ensure_ascii=False))
    if not terminal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
