#!/usr/bin/env python3
"""Execute interaction scenarios through an argv-only driver and emit runtime evidence."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import tempfile
from pathlib import Path


SCENARIO_KINDS = {
    "first-screen",
    "initial-loading",
    "content",
    "empty",
    "error-retry",
    "search",
    "sort",
    "modal",
    "pagination",
    "navigation",
    "custom",
}
FIRST_SCREEN_ID = "__first_screen__"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def expand_command(command: list[str], scenario: Path, output: Path) -> list[str]:
    return [
        item.replace("{scenario}", str(scenario)).replace("{output}", str(output))
        for item in command
    ]


def pending_results(contracts: dict, reason: str) -> dict:
    interaction_rows = [
        {
            "interaction_id": item.get("interaction_id"),
            "status": "pending-runtime",
            "cases": [],
        }
        for item in contracts.get("interactions") or []
        if item.get("delivery_tier", item.get("tier", "required"))
        in {None, "required", "supporting"}
    ]
    return {
        "schema_version": 1,
        "status": "pending-runtime",
        "reason": reason,
        "results": [{
            "interaction_id": FIRST_SCREEN_ID,
            "status": "pending-runtime",
            "cases": [],
        }, *interaction_rows],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contracts", required=True)
    parser.add_argument("--scenarios")
    parser.add_argument("--driver-config")
    parser.add_argument("--output", required=True)
    parser.add_argument("--runtime-unavailable", action="store_true")
    args = parser.parse_args()

    contracts = read_json(Path(args.contracts).resolve())
    output_path = Path(args.output).resolve()
    if args.runtime_unavailable or not args.driver_config:
        write_json(output_path, pending_results(contracts, "driver unavailable"))
        print(f"Runtime pending evidence written: {output_path}")
        return
    if not args.scenarios:
        raise SystemExit("--scenarios is required when a driver is available")
    scenario_document = read_json(Path(args.scenarios).resolve())
    driver = read_json(Path(args.driver_config).resolve())
    command = driver.get("command")
    if not isinstance(command, list) or not command:
        raise SystemExit("driver-config.command must be a non-empty argv array")
    required_ids = {
        item.get("interaction_id")
        for item in contracts.get("interactions") or []
        if item.get("delivery_tier", item.get("tier", "required"))
        in {None, "required", "supporting"}
    }
    required_ids.add(FIRST_SCREEN_ID)
    configured = {item.get("interaction_id") for item in scenario_document.get("scenarios") or []}
    missing = sorted(str(item) for item in required_ids - configured)
    if missing:
        raise SystemExit(f"Required interactions without runtime scenario: {', '.join(missing)}")
    for index, scenario in enumerate(scenario_document.get("scenarios") or []):
        if scenario.get("kind") not in SCENARIO_KINDS:
            raise SystemExit(f"scenario[{index}].kind must be one of: {', '.join(sorted(SCENARIO_KINDS))}")
        if not scenario.get("steps"):
            raise SystemExit(f"scenario[{index}].steps must be non-empty")
        if not scenario.get("assertions"):
            raise SystemExit(f"scenario[{index}].assertions must be non-empty")
        if scenario.get("interaction_id") == FIRST_SCREEN_ID:
            assertion_types = {
                item.get("type")
                for item in scenario.get("assertions") or []
                if isinstance(item, dict)
            }
            missing_assertions = {"visible-root", "no-console-error"} - assertion_types
            if missing_assertions:
                raise SystemExit(
                    "first-screen scenario requires assertions: "
                    + ", ".join(sorted(missing_assertions))
                )

    results = []
    with tempfile.TemporaryDirectory(prefix="kuikly-runtime-") as temp_value:
        temp = Path(temp_value)
        for index, scenario in enumerate(scenario_document.get("scenarios") or []):
            scenario_path = temp / f"scenario-{index}.json"
            result_path = temp / f"result-{index}.json"
            write_json(scenario_path, scenario)
            result = subprocess.run(
                expand_command(command, scenario_path, result_path),
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode or not result_path.is_file():
                row = {
                    "interaction_id": scenario.get("interaction_id"),
                    "status": "failed",
                    "cases": [{
                        "name": scenario.get("name") or f"scenario-{index}",
                        "status": "failed",
                        "evidence": [result.stderr or result.stdout or "driver produced no result"],
                    }],
                }
            else:
                row = read_json(result_path)
                for case in row.get("cases") or []:
                    if (
                        case.get("status") == "passed"
                        and (
                            not case.get("evidence")
                            or case.get("console_errors") != []
                        )
                    ):
                        case["status"] = "failed"
                        case.setdefault("evidence", []).append(
                            "passed runtime case requires evidence and console_errors=[]"
                        )
                        row["status"] = "failed"
            results.append(row)
    document = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "status": "passed" if all(item.get("status") == "passed" for item in results) else "failed",
        "results": results,
    }
    write_json(output_path, document)
    print(json.dumps({"output": str(output_path), "status": document["status"], "results": len(results)}, ensure_ascii=False))
    if document["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
