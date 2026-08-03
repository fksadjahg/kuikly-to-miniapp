#!/usr/bin/env python3
"""Supervise task planning, diagnosis, deterministic repair, and pipeline resume.

The supervisor never invents business code. It runs registered argv-only fixers for
known diagnostics and emits a precise Codex repair task for unknown problems.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from ui_outline import build_draft as build_ui_outline_draft
from ui_outline import outline_required


SCRIPT_DIR = Path(__file__).resolve().parent
PARALLEL_TASKS = (
    ("target-reuse", "只读核验目标页面、组件、Store、API、路由候选及副作用"),
    ("mapping", "按 source_id 补全映射决策、目标合同和阻塞项"),
    ("interactions", "补全 required 交互的触发、守卫、动作、分支、可见结果和收口"),
    ("ui-components", "核对 UI 树、视觉约束、资产、文案分支和组件边界"),
)


def load_json(path: Path, default=None):
    if not path.is_file():
        return {} if default is None else default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def source_features(analysis: dict) -> list[dict]:
    delivery = analysis.get("delivery") or {}
    features = as_list(delivery.get("features"))
    if features:
        return [item for item in features if isinstance(item, dict)]
    result = []
    for key, values in analysis.items():
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, dict) and item.get("source_id"):
                result.append(item)
    return result


def build_task_graph(work_dir: Path, target: Path | None) -> dict:
    previous_graph = load_json(work_dir / "task-graph.json", {})
    previous_tasks = {
        item.get("id"): item
        for item in as_list(previous_graph.get("tasks"))
        if isinstance(item, dict) and item.get("id")
    }
    analysis = load_json(
        work_dir / "source-analysis.refined.json",
        load_json(work_dir / "source-analysis.json", {}),
    )
    collector = load_json(work_dir / "analysis.json", {})
    static_demo = (collector.get("page_profile") or {}).get("fast_path") is True
    inventory = load_json(work_dir / "component-inventory.json", {})
    features = source_features(analysis)
    tiers = [
        item for item in features
        if str(item.get("delivery_tier") or item.get("tier") or "required")
        in {"required", "supporting"}
    ]
    source_files = set()
    coverage = collector.get("coverage") or {}
    for key in ("entry_reachable_source_files", "candidate_source_files", "collected_files"):
        for value in as_list(coverage.get(key) or collector.get(key)):
            if isinstance(value, str):
                source_files.add(value)
            elif isinstance(value, dict) and value.get("path"):
                source_files.add(str(value["path"]))
    interactions = [
        item for item in tiers
        if str(item.get("category") or item.get("kind") or "")
        in {"event", "route", "interaction", "request", "lifecycle"}
    ]
    components = as_list(inventory.get("components"))
    visual = [
        item for item in tiers
        if str(item.get("category") or item.get("kind") or "")
        in {"ui", "visual", "layout", "style", "asset", "copy", "component"}
    ]
    score = (
        len(tiers)
        + len(source_files) * 2
        + len(interactions) * 3
        + len(components) * 2
        + len(visual)
    )
    if static_demo:
        complexity, workers = "L1-static-demo", 1
    elif score >= 80:
        complexity, workers = "L4", 4
    elif score >= 35:
        complexity, workers = "L3", 4
    elif score >= 15:
        complexity, workers = "L2", 2
    else:
        complexity, workers = "L1", 1
    should_split = not static_demo and (
        len(tiers) >= 12
        or len(source_files) >= 8
        or len(interactions) >= 2
        or len(components) + len(visual) >= 2
    )
    selected = list(PARALLEL_TASKS[:workers]) if should_split else []
    lightweight_ui_required = outline_required(inventory) and not static_demo
    if should_split and lightweight_ui_required and not any(
        task_id == "ui-components" for task_id, _ in selected
    ):
        selected[-1] = next(item for item in PARALLEL_TASKS if item[0] == "ui-components")
    ui_outline_draft = work_dir / "ui-outline.draft.json"
    if lightweight_ui_required and not ui_outline_draft.exists():
        save_json(ui_outline_draft, build_ui_outline_draft(analysis, inventory))
    tasks = []
    for task_id, description in selected:
        output_dir = work_dir / "parallel" / task_id
        previous = previous_tasks.get(task_id) or {}
        output_file = output_dir / (
            "ui-outline.json" if task_id == "ui-components" else "result.json"
        )
        prompt = (
            f"执行 Kuikly 转小程序规划子任务 {task_id}：{description}。"
            f"只读共享产物，输出写入 {output_dir}；逐项给出 source_id、源码/目标证据、"
            "阻塞项和建议，不修改目标业务代码或共享 JSON，不宣布门禁通过。"
        )
        if task_id == "ui-components":
            prompt += (
                f"以 {ui_outline_draft} 为草稿，只整理一级可见区域的顺序、显示条件、"
                "行列/列表/Swiper/弹层布局摘要、主要数据源、资产、文案和目标组件策略；"
                f"合并重复广告位或技术 wrapper 时写 disposition，完成后把 reviewed 产物写到 {output_file}。"
            )
        inputs = [
            str(work_dir / "source-analysis.refined.json"),
            str(work_dir / "component-inventory.json"),
            str(work_dir / "conversion-plan.json"),
        ]
        if task_id == "ui-components":
            inputs.extend([str(work_dir / "kotlin-ast.json"), str(ui_outline_draft)])
        tasks.append({
            "id": task_id,
            "status": previous.get("status", "pending"),
            "mode": "agent-readonly",
            "description": description,
            "inputs": inputs,
            "output_dir": str(output_dir),
            "output_file": str(output_file),
            "forbidden_writes": [
                str(work_dir / "mapping-inventory.resolved.json"),
                str(work_dir / "interaction-contracts.resolved.json"),
                str(target) if target else "<target>",
            ],
            "prompt": prompt,
            **({"result": previous["result"]} if previous.get("result") else {}),
        })
    graph = {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "complexity": complexity,
        "score": score,
        "should_split": should_split,
        "recommended_workers": workers if should_split else 1,
        "metrics": {
            "required_supporting": len(tiers),
            "source_files": len(source_files),
            "interactions": len(interactions),
            "components": len(components),
            "visual_items": len(visual),
            "static_demo_fast_path": static_demo,
        },
        "lightweight_ui": {
            "required": lightweight_ui_required,
            "draft": str(ui_outline_draft) if lightweight_ui_required else None,
            "merged": str(work_dir / "ui-outline.json"),
            "policy": "primary-regions-only",
        },
        "serial_barriers": ["gate-a", "merge-plan", "gate-b", "implementation", "build", "gate-c"],
        "tasks": tasks,
    }
    save_json(work_dir / "task-graph.json", graph)
    return graph


def failure_text(stage: dict) -> str:
    return "\n".join(
        str(stage.get(key) or "") for key in ("diagnostic_signature", "stdout", "stderr", "message")
    )


def issue_signature(stage_id: str, text: str) -> str:
    normalized = re.sub(r":\d+:\d+", ":LINE:COLUMN", text)
    normalized = re.sub(r"\b[0-9a-f]{8,64}\b", "<HASH>", normalized, flags=re.I)
    return hashlib.sha256(f"{stage_id}\n{normalized}".encode()).hexdigest()


def classify_issue(stage_id: str, stage: dict, config: dict) -> dict:
    text = failure_text(stage)
    rules = as_list((config.get("supervisor") or {}).get("diagnostics"))
    matched = None
    for rule in rules:
        patterns = as_list(rule.get("match"))
        if patterns and any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            matched = rule
            break
    default_owner = {
        "prepare": "source-collection",
        "gate-ab": "analysis-or-plan",
        "implementation": "implementation",
        "pre-delivery": "target-source",
        "build": "build",
        "runtime": "runtime",
        "gate-c": "parity-evidence",
        "finalize": "report",
    }.get(stage_id, stage_id)
    issue = {
        "signature": issue_signature(stage_id, text),
        "stage": stage_id,
        "status": "repairable" if matched and matched.get("fixer") else "codex-repair-required",
        "code": (matched or {}).get("code") or stage.get("diagnostic_signature") or "UNCLASSIFIED_FAILURE",
        "owner": (matched or {}).get("owner") or default_owner,
        "summary": (matched or {}).get("summary") or f"{stage_id} 阶段失败，需要检查日志和产物",
        "stdout_excerpt": str(stage.get("stdout") or "")[-2000:],
        "stderr_excerpt": str(stage.get("stderr") or "")[-2000:],
        "resume_from": (matched or {}).get("resume_from") or stage_id,
        "fixer": (matched or {}).get("fixer"),
    }
    return issue


def run_command(command: list[str], cwd: Path) -> dict:
    if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
        raise SystemExit("supervisor fixer must be a non-empty argv array")
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    return {
        "command": command,
        "exit_code": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
    }


def supervise(config_path: Path, max_cycles: int) -> int:
    config = load_json(config_path)
    work_dir = Path(config.get("work_dir") or config_path.parent).resolve()
    target_value = ((config.get("target_lock") or {}).get("source_dir"))
    target = Path(target_value).resolve() if target_value else None
    state_path = work_dir / "pipeline-state.json"
    ledger_path = work_dir / "supervisor-state.json"
    ledger = load_json(ledger_path, {
        "schema_version": 1,
        "status": "running",
        "cycles": [],
        "issues": {},
    })
    pipeline_command = [
        sys.executable,
        str(SCRIPT_DIR / "run_conversion_pipeline.py"),
        "--config",
        str(config_path),
        "--state",
        str(state_path),
    ]
    for cycle in range(1, max_cycles + 1):
        result = subprocess.run(
            pipeline_command,
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        state = load_json(state_path, {})
        if (work_dir / "source-analysis.json").exists():
            build_task_graph(work_dir, target)
        cycle_record = {
            "cycle": cycle,
            "pipeline_exit_code": result.returncode,
            "pipeline_status": state.get("status"),
            "resume_from": state.get("resume_from"),
        }
        ledger["cycles"].append(cycle_record)
        if result.returncode == 0 and state.get("status") == "complete":
            ledger["status"] = "complete"
            ledger["next_action"] = None
            save_json(ledger_path, ledger)
            print(json.dumps({"status": "complete", "state": str(ledger_path)}, ensure_ascii=False))
            return 0
        stage_id = state.get("resume_from")
        stage = (state.get("stages") or {}).get(stage_id or "", {})
        if state.get("status") == "waiting-codex" and stage_id == "gate-ab":
            graph = load_json(work_dir / "task-graph.json", {})
            pending = [
                item for item in as_list(graph.get("tasks"))
                if item.get("status") != "merged"
            ]
            ledger["status"] = "waiting-task-merge"
            ledger["next_action"] = {
                "kind": "execute-task-graph",
                "task_graph": str(work_dir / "task-graph.json"),
                "tasks": pending,
                "instruction": (
                    "并行执行可用的只读规划任务；校验证据并合并共享事实源后，"
                    "把对应 task.status 更新为 merged，再使用同一 config 继续监督。"
                ),
            }
            save_json(ledger_path, ledger)
            print(json.dumps({
                "status": ledger["status"],
                "pending_tasks": [item.get("id") for item in pending],
                "state": str(ledger_path),
            }, ensure_ascii=False))
            return 2
        issue = classify_issue(stage_id or "unknown", stage, config)
        previous = (ledger.get("issues") or {}).get(issue["signature"], {})
        issue["attempts"] = int(previous.get("attempts", 0)) + 1
        ledger.setdefault("issues", {})[issue["signature"]] = issue
        cycle_record["issue"] = issue["signature"]
        if issue.get("fixer") and issue["attempts"] <= 3:
            repair = run_command(issue["fixer"], work_dir)
            cycle_record["repair"] = repair
            if repair["exit_code"] == 0:
                ledger["status"] = "repairing"
                save_json(ledger_path, ledger)
                continue
            issue["status"] = "fixer-failed"
        ledger["status"] = issue["status"]
        ledger["next_action"] = {
            "kind": "codex-repair",
            "issue": issue,
            "instruction": (
                "读取失败阶段 stdout/stderr、相关源码与验证产物，修复根因；"
                "修复后重新运行 conversion_supervisor.py supervise 使用同一 config。"
            ),
            "resume_command": [
                sys.executable,
                str(Path(__file__).resolve()),
                "supervise",
                "--config",
                str(config_path),
            ],
        }
        save_json(ledger_path, ledger)
        print(json.dumps({
            "status": ledger["status"],
            "issue": issue,
            "state": str(ledger_path),
        }, ensure_ascii=False))
        return 2
    ledger["status"] = "max-cycles-reached"
    ledger["next_action"] = {"kind": "inspect-supervisor-ledger", "path": str(ledger_path)}
    save_json(ledger_path, ledger)
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="build deterministic task graph from analysis artifacts")
    plan.add_argument("--work-dir", required=True)
    plan.add_argument("--target")
    run = sub.add_parser("supervise", help="run, diagnose, repair known issues, and resume")
    run.add_argument("--config", required=True)
    run.add_argument("--max-cycles", type=int, default=6)
    args = parser.parse_args()
    if args.command == "plan":
        graph = build_task_graph(
            Path(args.work_dir).resolve(),
            Path(args.target).resolve() if args.target else None,
        )
        print(json.dumps(graph, ensure_ascii=False))
        return
    if args.max_cycles < 1:
        raise SystemExit("--max-cycles must be >= 1")
    raise SystemExit(supervise(Path(args.config).resolve(), args.max_cycles))


if __name__ == "__main__":
    main()
