#!/usr/bin/env python3
"""Run bounded check -> known fixer -> re-check cycles for a conversion.

The config deliberately uses argv arrays instead of shell strings. This keeps the
loop deterministic and limits automatic edits to explicitly registered fixers.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


TRACKED_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".scss", ".css", ".json"}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def tracked_hash(work_dir: Path, configured_paths: list[str]) -> str:
    paths = []
    roots = [Path(value).resolve() for value in configured_paths] if configured_paths else [work_dir]
    for root in roots:
        if root.is_file():
            paths.append(root)
        elif root.is_dir():
            paths.extend(
                path for path in root.rglob("*")
                if path.is_file()
                and path.suffix in TRACKED_SUFFIXES
                and path.name not in {"self-heal-report.json", "repair-ledger.json"}
            )
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        digest.update(str(path).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def failure_signature(failure: dict) -> str:
    text = failure["stdout"] + "\n" + failure["stderr"]
    normalized = re.sub(r":\d+:\d+", ":LINE:COLUMN", text)
    normalized = re.sub(r"\b[0-9a-f]{8,64}\b", "<HASH>", normalized, flags=re.I)
    return hashlib.sha256(f"{failure['id']}\n{normalized}".encode()).hexdigest()


def record_codex_repair(
    ledger_path: Path,
    failure: dict,
    source_hash: str,
    max_attempts: int,
) -> dict:
    ledger = load_json(ledger_path) if ledger_path.exists() else {"schema_version": 1, "issues": {}}
    signature = failure_signature(failure)
    issue = ledger.setdefault("issues", {}).get(signature)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if issue is None:
        issue = {
            "check_id": failure["id"],
            "attempts": 1,
            "first_seen": now,
            "last_seen": now,
            "last_source_hash": source_hash,
            "status": "needs-codex-repair",
        }
    else:
        issue["last_seen"] = now
        if issue.get("last_source_hash") != source_hash:
            issue["attempts"] = int(issue.get("attempts", 1)) + 1
            issue["last_source_hash"] = source_hash
        issue["status"] = (
            "blocked-codex-attempts"
            if int(issue.get("attempts", 1)) > max_attempts
            else "needs-codex-repair"
        )
    ledger["issues"][signature] = issue
    save_json(ledger_path, ledger)
    return {"signature": signature, **issue}


def validate_command(owner: str, command) -> list[str]:
    if not isinstance(command, list) or not command:
        raise SystemExit(f"{owner}.command must be a non-empty argv array")
    if not all(isinstance(value, str) and value for value in command):
        raise SystemExit(f"{owner}.command must contain non-empty strings")
    return command


def run_command(command: list[str], cwd: Path, env: dict[str, str]) -> dict:
    started = dt.datetime.now(dt.timezone.utc)
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    ended = dt.datetime.now(dt.timezone.utc)
    return {
        "command": command,
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
    }


def matching_fixer(fixers: list[dict], failure_text: str) -> dict | None:
    for fixer in fixers:
        patterns = fixer.get("match")
        if not isinstance(patterns, list) or not patterns:
            raise SystemExit(f"fixer {fixer.get('id')!r}.match must be a non-empty regex list")
        if any(re.search(pattern, failure_text, re.IGNORECASE) for pattern in patterns):
            return fixer
    return None


def append_report_log(report_path: Path | None, summary: dict):
    if not report_path:
        return
    report = load_json(report_path) if report_path.exists() else {}
    parity = report.setdefault("parity_validation", {})
    log = parity.setdefault("self_heal_log", [])
    log.append(
        {
            "status": summary["status"],
            "iterations": summary["iterations"],
            "applied_fixers": summary["applied_fixers"],
            "report": summary["report_path"],
        }
    )
    save_json(report_path, report)


def append_candidate(candidate_path: Path, summary: dict, failure: dict):
    candidate_path.parent.mkdir(parents=True, exist_ok=True)
    candidate = {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "status": "codex-repair-required",
        "reason": "No registered deterministic fixer matched; Codex must repair and re-run checks.",
        "failed_check": failure["id"],
        "exit_code": failure["exit_code"],
        "stderr_excerpt": failure["stderr"][-2000:],
        "stdout_excerpt": failure["stdout"][-2000:],
        "self_heal_report": summary["report_path"],
        "promotion_rule": (
            "Reproduce this failure, add a narrowly matched deterministic fixer or validator "
            "test, then review before updating shared pitfalls."
        ),
    }
    with candidate_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(candidate, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Run a bounded Kuikly conversion self-heal loop")
    parser.add_argument("--config", required=True, help="JSON checks/fixers configuration")
    parser.add_argument("--work-dir", required=True, help="directory for commands and evidence")
    parser.add_argument("--max-iterations", type=int, default=3)
    parser.add_argument("--report", help="optional work-directory mapping JSON to append self_heal_log")
    parser.add_argument("--output", help="self-heal report path")
    parser.add_argument("--knowledge-out", help="JSONL path for unmatched reusable issue candidates")
    parser.add_argument("--repair-ledger", help="persistent cross-run Codex repair ledger")
    parser.add_argument("--max-codex-attempts", type=int, default=3)
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    config = load_json(config_path)
    checks = config.get("checks")
    fixers = config.get("fixers", [])
    if not isinstance(checks, list) or not checks:
        raise SystemExit("config.checks must be a non-empty list")
    if not isinstance(fixers, list):
        raise SystemExit("config.fixers must be a list")
    if args.max_iterations < 1:
        raise SystemExit("--max-iterations must be >= 1")
    if args.max_codex_attempts < 1:
        raise SystemExit("--max-codex-attempts must be >= 1")

    output_path = Path(args.output).resolve() if args.output else work_dir / "self-heal-report.json"
    knowledge_path = (
        Path(args.knowledge_out).resolve()
        if args.knowledge_out
        else work_dir / "self-heal-candidates.jsonl"
    )
    report_path = Path(args.report).resolve() if args.report else None
    ledger_path = (
        Path(args.repair_ledger).resolve()
        if args.repair_ledger
        else work_dir / "repair-ledger.json"
    )
    summary = {
        "schema_version": 1,
        "status": "running",
        "config": str(config_path),
        "work_dir": str(work_dir),
        "iterations": [],
        "applied_fixers": [],
        "report_path": str(output_path),
        "knowledge_candidates": str(knowledge_path),
        "repair_ledger": str(ledger_path),
    }

    used_fixers: set[str] = set()
    for iteration_number in range(1, args.max_iterations + 1):
        iteration = {"iteration": iteration_number, "checks": [], "fixer": None}
        failure = None
        for check in checks:
            check_id = check.get("id")
            if not isinstance(check_id, str) or not check_id:
                raise SystemExit("every check requires a non-empty id")
            command = validate_command(f"check {check_id!r}", check.get("command"))
            env = {
                **os.environ,
                "SELF_HEAL_ITERATION": str(iteration_number),
                "SELF_HEAL_WORK_DIR": str(work_dir),
                "SELF_HEAL_CHECK_ID": check_id,
            }
            result = {"id": check_id, **run_command(command, work_dir, env)}
            iteration["checks"].append(result)
            if result["exit_code"] != 0:
                failure = result
                break
        summary["iterations"].append(iteration)
        if failure is None:
            summary["status"] = "passed"
            save_json(output_path, summary)
            append_report_log(report_path, summary)
            print(f"Self-heal loop passed after {iteration_number} iteration(s): {output_path}")
            return

        failure_text = failure["stdout"] + "\n" + failure["stderr"]
        fixer = matching_fixer(fixers, failure_text)
        if fixer is None:
            repair_issue = record_codex_repair(
                ledger_path,
                failure,
                tracked_hash(work_dir, config.get("tracked_paths") or []),
                args.max_codex_attempts,
            )
            summary["codex_repair"] = repair_issue
            summary["status"] = repair_issue["status"]
            save_json(output_path, summary)
            append_candidate(knowledge_path, summary, failure)
            append_report_log(report_path, summary)
            if summary["status"] == "blocked-codex-attempts":
                raise SystemExit(
                    f"Codex repair limit reached for check {failure['id']!r}; "
                    f"see {ledger_path}"
                )
            raise SystemExit(
                f"No registered fixer matched check {failure['id']!r}; Codex repair "
                f"attempt {repair_issue['attempts']}/{args.max_codex_attempts}. "
                f"Repair the target and re-run; candidate written to {knowledge_path}"
            )

        fixer_id = fixer.get("id")
        if not isinstance(fixer_id, str) or not fixer_id:
            raise SystemExit("every fixer requires a non-empty id")
        if fixer_id in used_fixers and not fixer.get("repeatable", False):
            summary["status"] = "blocked-repeated-fixer"
            save_json(output_path, summary)
            append_candidate(knowledge_path, summary, failure)
            append_report_log(report_path, summary)
            raise SystemExit(f"Fixer {fixer_id!r} already ran but the failure remains")

        command = validate_command(f"fixer {fixer_id!r}", fixer.get("command"))
        env = {
            **os.environ,
            "SELF_HEAL_ITERATION": str(iteration_number),
            "SELF_HEAL_WORK_DIR": str(work_dir),
            "SELF_HEAL_CHECK_ID": failure["id"],
            "SELF_HEAL_FIXER_ID": fixer_id,
        }
        fixer_result = {"id": fixer_id, **run_command(command, work_dir, env)}
        iteration["fixer"] = fixer_result
        used_fixers.add(fixer_id)
        summary["applied_fixers"].append(fixer_id)
        if fixer_result["exit_code"] != 0:
            summary["status"] = "blocked-fixer-failed"
            save_json(output_path, summary)
            append_candidate(knowledge_path, summary, failure)
            append_report_log(report_path, summary)
            raise SystemExit(f"Fixer {fixer_id!r} failed; see {output_path}")

    summary["status"] = "blocked-max-iterations"
    save_json(output_path, summary)
    last_failure = summary["iterations"][-1]["checks"][-1]
    append_candidate(knowledge_path, summary, last_failure)
    append_report_log(report_path, summary)
    raise SystemExit(f"Self-heal loop reached --max-iterations; see {output_path}")


if __name__ == "__main__":
    main()
