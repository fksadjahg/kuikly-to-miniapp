#!/usr/bin/env python3
"""Run deterministic validators with hash-bound reusable evidence."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


SCHEMA_VERSION = 2
IGNORED_DIRECTORY_INPUT_NAMES = {"conversion-report.md"}


def _resolved(path: str | Path, cwd: Path) -> Path:
    value = Path(path)
    return value.resolve() if value.is_absolute() else (cwd / value).resolve()


def files_for(paths: Iterable[str | Path], cwd: Path) -> list[Path]:
    files: set[Path] = set()
    for raw in paths:
        path = _resolved(raw, cwd)
        if path.is_file():
            files.add(path)
        elif path.is_dir():
            files.update(item for item in path.rglob("*") if item.is_file())
    return sorted(files)


def path_hash(raw: str | Path, cwd: Path) -> str:
    """Hash one declared input, including its path and missing/file/dir state."""
    path = _resolved(raw, cwd)
    digest = hashlib.sha256()
    digest.update(str(path).encode("utf-8"))
    if path.is_file():
        digest.update(b"\0file\0")
        digest.update(path.read_bytes())
    elif path.is_dir():
        digest.update(b"\0dir\0")
        for item in sorted(
            candidate
            for candidate in path.rglob("*")
            if candidate.is_file() and candidate.name not in IGNORED_DIRECTORY_INPUT_NAMES
        ):
            digest.update(str(item.relative_to(path)).encode("utf-8"))
            digest.update(b"\0")
            digest.update(item.read_bytes())
    else:
        digest.update(b"\0missing\0")
    return digest.hexdigest()


def input_hashes(paths: Iterable[str | Path], cwd: Path) -> dict[str, str]:
    return {
        str(_resolved(raw, cwd)): path_hash(raw, cwd)
        for raw in paths
    }


def content_hash(paths: Iterable[str | Path], cwd: Path) -> str:
    digest = hashlib.sha256()
    for path, value in sorted(input_hashes(paths, cwd).items()):
        digest.update(path.encode("utf-8"))
        digest.update(value.encode("ascii"))
    return digest.hexdigest()


def command_hash(command: list[str], cwd: Path) -> str:
    digest = hashlib.sha256(json.dumps(command, ensure_ascii=False).encode("utf-8"))
    # A cache implementation change must invalidate evidence even when the
    # validator command itself is unchanged.
    digest.update(Path(__file__).read_bytes())
    # Bind evidence to validator implementation changes without hashing the
    # Python interpreter or external binaries.
    if len(command) > 1:
        script = _resolved(command[1], cwd)
        if script.is_file():
            digest.update(script.read_bytes())
    return digest.hexdigest()


def outputs_ready(paths: Iterable[str | Path], cwd: Path) -> bool:
    for raw in paths:
        path = _resolved(raw, cwd)
        if not path.exists() or (path.is_file() and path.stat().st_size == 0):
            return False
    return True


@dataclass
class ValidationResult:
    returncode: int
    stdout: str
    stderr: str
    reused: bool
    evidence: dict


def evidence_current(
    evidence: dict,
    *,
    command: list[str],
    inputs: list[str | Path],
    outputs: list[str | Path],
    cwd: Path,
) -> bool:
    return (
        evidence.get("schema_version") == SCHEMA_VERSION
        and evidence.get("passed") is True
        and evidence.get("exit_code") == 0
        and evidence.get("command_hash") == command_hash(command, cwd)
        and evidence.get("input_hash") == content_hash(inputs, cwd)
        and outputs_ready(outputs, cwd)
        and evidence.get("output_hash") == content_hash(outputs, cwd)
    )


def run_validator(
    validator_id: str,
    command: list[str],
    *,
    inputs: list[str | Path],
    outputs: list[str | Path],
    evidence_path: str | Path,
    cwd: str | Path | None = None,
    allow_reuse: bool = True,
) -> ValidationResult:
    run_cwd = Path(cwd).resolve() if cwd else Path.cwd().resolve()
    evidence_file = _resolved(evidence_path, run_cwd)
    if allow_reuse and evidence_file.is_file():
        try:
            previous = json.loads(evidence_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}
        if evidence_current(
            previous, command=command, inputs=inputs, outputs=outputs, cwd=run_cwd
        ):
            reused = dict(previous)
            reused["reuse_count"] = int(previous.get("reuse_count") or 0) + 1
            reused["last_reused_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
            reused["last_action"] = "reused"
            evidence_file.write_text(
                json.dumps(reused, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return ValidationResult(
                returncode=0,
                stdout=str(previous.get("stdout") or ""),
                stderr=str(previous.get("stderr") or ""),
                reused=True,
                evidence=reused,
            )

    started_at = dt.datetime.now(dt.timezone.utc)
    started = time.monotonic()
    input_hash = content_hash(inputs, run_cwd)
    declared_input_hashes = input_hashes(inputs, run_cwd)
    validator_command_hash = command_hash(command, run_cwd)
    result = subprocess.run(
        command,
        cwd=run_cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    ended_at = dt.datetime.now(dt.timezone.utc)
    evidence = {
        "schema_version": SCHEMA_VERSION,
        "validator_id": validator_id,
        "cwd": str(run_cwd),
        "command": command,
        "command_hash": validator_command_hash,
        "input_paths": [str(_resolved(item, run_cwd)) for item in inputs],
        "input_hash": input_hash,
        "input_hashes": declared_input_hashes,
        "output_paths": [str(_resolved(item, run_cwd)) for item in outputs],
        "output_hash": content_hash(outputs, run_cwd),
        "exit_code": result.returncode,
        "passed": result.returncode == 0 and outputs_ready(outputs, run_cwd),
        "started_at": started_at.isoformat(),
        "ended_at": ended_at.isoformat(),
        "elapsed_seconds": round(time.monotonic() - started, 6),
        "stdout": result.stdout[-8000:],
        "stderr": result.stderr[-8000:],
        "reuse_count": 0,
        "last_action": "executed",
    }
    evidence_file.parent.mkdir(parents=True, exist_ok=True)
    evidence_file.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ValidationResult(
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        reused=False,
        evidence=evidence,
    )
