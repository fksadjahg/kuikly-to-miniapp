#!/usr/bin/env python3
"""Always produce conversion-report.md for a Kuikly→Taro conversion session.

Competitive advantage vs free-form LLM conversion: every run leaves an auditable
Chinese acceptance report, even when strict delivery fails or source-analysis is blocked.

This wrapper:
1. Runs the internal conversion audit (prefer --strict when requested)
2. Guarantees conversion-report.md exists beside conversion-report.json
3. If audit cannot run, writes a minimal blocked Markdown with reasons
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def write_blocked_md(path: Path, source: str, reasons: list, stage: str):
    lines = [
        "# Kuikly → Taro 转换验收报告",
        "",
        f"源对象：`{source}`",
        "",
        "## 结论",
        "",
        "**不满足交付门禁**。本次强制落盘验收文档，但尚未通过语义等价审计。",
        "",
        f"## 阻塞层：`{stage}`",
        "",
    ]
    for reason in reasons:
        lines.append(f"- {reason}")
    lines.extend(
        [
            "",
            "## 下一步",
            "",
            "1. 修复上述阻塞后重新运行 `enforce_generation_gates.py --stage generate`。",
            "2. 补齐 `mapping_inventory` 对每个 `source_id` 的覆盖。",
            "3. 修复后重新执行 `finalize_conversion_report.py --strict`。",
            "",
            f"生成时间：{datetime.now(timezone.utc).isoformat()}",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description="Always write conversion-report.md (pass or blocked)."
    )
    parser.add_argument("--source-analysis", required=True)
    parser.add_argument("--mapping", required=True, help="Target conversion-report.json")
    parser.add_argument("--source", help="Kuikly source path")
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--target", action="append", default=[])
    parser.add_argument("--compiled-target", action="append", default=[])
    parser.add_argument("--strict", action="store_true")
    parser.add_argument(
        "--output-md",
        help="Defaults to conversion-report.md beside --mapping",
    )
    args = parser.parse_args()

    script_dir = Path(__file__).resolve().parent
    mapping_path = Path(args.mapping).expanduser().resolve()
    analysis_path = Path(args.source_analysis).expanduser().resolve()
    output_md = (
        Path(args.output_md).expanduser().resolve()
        if args.output_md
        else mapping_path.with_name("conversion-report.md")
    )
    source = args.source or "unknown"
    previous_md_hash = (
        hashlib.sha256(output_md.read_bytes()).hexdigest()
        if output_md.exists()
        else None
    )

    cmd = [
        sys.executable,
        str(script_dir / "internal" / "conversion_audit.py"),
        "--source-analysis",
        str(analysis_path),
        "--mapping",
        str(mapping_path),
        "--miniapp-root",
        str(Path(args.miniapp_root).expanduser().resolve()),
        "--output-md",
        str(output_md),
    ]
    if args.source:
        cmd.extend(["--source", args.source])
    for item in args.target:
        cmd.extend(["--target", item])
    for item in args.compiled_target:
        cmd.extend(["--compiled-target", item])
    if args.strict:
        cmd.append("--strict")

    result = subprocess.run(cmd, capture_output=True, text=True)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    if stdout:
        print(stdout)
    if stderr:
        print(stderr, file=sys.stderr)

    current_md_hash = (
        hashlib.sha256(output_md.read_bytes()).hexdigest()
        if output_md.exists()
        else None
    )
    # A failing audit must replace a stale report from an earlier session.
    audit_did_not_write = (
        not output_md.exists()
        or (result.returncode != 0 and current_md_hash == previous_md_hash)
    )
    if audit_did_not_write:
        reasons = []
        if result.returncode != 0:
            reasons.append(f"internal conversion audit exited {result.returncode}")
        if stderr:
            reasons.append(stderr.splitlines()[-1][:400])
        if not reasons:
            reasons.append("audit did not emit Markdown; wrote forced blocked report")
        # Also stamp JSON audit stub if possible
        try:
            mapping_document = json.loads(mapping_path.read_text(encoding="utf-8"))
        except Exception:
            mapping_document = {}
        mapping_document["audit"] = {
            "schema_version": "2.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "delivery_passed": False,
            "delivery_verdict": "不满足交付门禁",
            "blocked_stage": "finalize-wrapper",
            "blockers": reasons,
        }
        mapping_path.write_text(
            json.dumps(mapping_document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        write_blocked_md(output_md, source, reasons, "finalize-wrapper")

    summary = {
        "json_report": str(mapping_path),
        "markdown_report": str(output_md),
        "markdown_exists": output_md.exists(),
        "audit_exit_code": result.returncode,
        "delivery_note": "conversion-report.md is mandatory deliverable even when delivery_passed=false",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # Preserve audit exit code so --strict still fails CI/agent loops.
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
