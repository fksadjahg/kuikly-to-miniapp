#!/usr/bin/env python3
"""Reject a conversion handoff unless its pipeline state is genuinely terminal."""

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    state_path = Path(args.state).resolve()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    status = state.get("status")
    blocked_attempts = ((state.get("blocked_audit") or {}).get("consecutive_attempts") or 0)
    terminal = status == "complete" or (status == "blocked" and blocked_attempts >= 3)
    result = {
        "state": str(state_path),
        "status": status,
        "terminal": terminal,
        "resume_from": state.get("resume_from"),
        "next_command": state.get("next_command"),
    }
    print(json.dumps(result, ensure_ascii=False))
    if not terminal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
