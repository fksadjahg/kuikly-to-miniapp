#!/usr/bin/env python3
"""Prepare auditable inputs for a Kuikly -> Taro conversion.

This command deliberately stops before code generation. It produces the source
facts, a draft target-independent IR, target candidates, and a mapping inventory
that must be reviewed before Generator/Migrator are allowed to write business code.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from conversion_supervisor import write_stage_resume
from probe_conversion import build_probe


DEFAULT_KUIKLY_ROOT = Path("/Users/tangli/Desktop/wgcode/kuikly")
DEFAULT_MINIAPP_ROOT = Path("/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro")
MAPPING_LEVELS = {
    "direct", "reuse", "composed", "project-adapter", "degraded", "manual",
    "unsupported", "reuse-component", "new-component", "composed-inline",
    "platform-adapter",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def to_slug(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def detect_source_kind(text):
    if re.search(r"@Page\s*\(", text):
        return "page"
    if re.search(r"\b(?:ComposeView|DeclarativeBaseView)\s*<", text):
        return "component"
    return None


def ensure_under(path, root, label):
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise SystemExit(f"{label} must be under {root}: {path}") from exc


def build_ir(analysis, source_analysis=None):
    source_analysis = source_analysis or {}
    kind = analysis["source_kind"]
    states = source_analysis.get("state") or [
        {"id": name, "type": "unknown", "initial_value": "unresolved", "owner": "unresolved"}
        for name in analysis.get("observables", [])
    ]
    return {
        "schema_version": "0.1-draft",
        "ir_status": "draft-needs-semantic-review",
        "kind": kind,
        "identity": {
            "source_path": analysis["source_path"],
            "source_class": analysis["class_name"],
            "public_id": analysis["page_id"],
        },
        "params": source_analysis.get("params") or [{"name": name, "type": "unknown", "default": "unresolved"} for name in analysis.get("params", [])],
        "state": states,
        "computed": source_analysis.get("computed", []),
        "lifecycle": source_analysis.get("lifecycle") or [{"source": name, "actions": []} for name in analysis.get("methods", [])],
        "effects": source_analysis.get("effects", []),
        "actions": source_analysis.get("actions", []),
        "requests": source_analysis.get("requests") or [{"source_call": name, "url": "unresolved", "method": "unresolved", "state_writes": []} for name in analysis.get("network_calls", [])],
        "view_tree": source_analysis.get("view_tree") or {
            "status": "flat-component-inventory-only",
            "components": analysis.get("components", []),
            "directives": analysis.get("directives", []),
        },
        "lists": source_analysis.get("lists", []),
        "events": source_analysis.get("events") or analysis.get("events", []),
        "routes": source_analysis.get("routes") or analysis.get("navigation", {}),
        "interaction_contracts": "interaction-contracts.draft.json",
        "platform_capabilities": source_analysis.get("platform_capabilities") or analysis.get("modules", []),
        "assets": analysis.get("assets", []),
        "cleanup": source_analysis.get("cleanup", []),
        "execution_edges": source_analysis.get("execution_edges", []),
        "source_dependency_graph": {
            "status": "collector-output-needs-review",
            "node_count": len(analysis.get("dependency_graph", {}).get("nodes", [])),
            "edge_count": len(analysis.get("dependency_graph", {}).get("edges", [])),
            "call_site_review_status": analysis.get("coverage", {}).get("call_site_review_status"),
        },
        "unresolved": source_analysis.get("unresolved") or [
            "State types, initial values, owners, and write sites",
            "Lifecycle/action call graph",
            "Request URL, method, params, response, and settle branches",
            "Parent-child UI tree, conditions, list data sources, and stable keys",
            "Computed dependencies, routes, platform behavior, and cleanup ownership",
        ],
        "source_coverage": analysis.get("coverage", {}),
    }


def iter_target_files(miniapp_root):
    src = miniapp_root / "src"
    allowed = {".js", ".jsx", ".ts", ".tsx", ".scss", ".json"}
    for path in src.rglob("*"):
        if path.is_file() and path.suffix in allowed:
            yield path


def find_target_candidates(miniapp_root, tokens, requested_target=None):
    candidates = []
    lowered_tokens = {token.lower() for token in tokens if len(token) >= 3}
    for path in iter_target_files(miniapp_root):
        relative = str(path.relative_to(miniapp_root))
        lower_path = relative.lower()
        matched = sorted(token for token in lowered_tokens if token in lower_path)
        if not matched:
            continue
        if "/pages/" in lower_path:
            kind = "page"
        elif "/components/" in lower_path:
            kind = "component"
        elif "/service/" in lower_path or "/api" in lower_path or "/utils/url/" in lower_path:
            kind = "api-or-helper"
        else:
            kind = "source"
        candidates.append({"path": relative, "kind": kind, "matched_tokens": matched})
    candidates.sort(key=lambda item: (-len(item["matched_tokens"]), item["path"]))
    return {
        "status": "draft-needs-contract-review",
        "requested_target": str(requested_target) if requested_target else None,
        "requested_target_exists": requested_target.exists() if requested_target else None,
        "search_tokens": sorted(lowered_tokens),
        "candidates": candidates[:100],
        "selection": None,
        "required_review": [
            "Open candidate implementations and compare business behavior, props, side effects, and ownership",
            "Search app.jsx, route helpers, API wrappers, stores, and call sites before selecting a target",
            "Do not treat a path-name match as proof of semantic equivalence",
        ],
    }


def mapping_entry(source, category, target=None, mapping_level="manual"):
    if mapping_level not in MAPPING_LEVELS:
        raise ValueError(mapping_level)
    return {
        "source_id": f"{to_slug(category)}.{to_slug(str(source).split('.')[-1])}",
        "source": source,
        "category": category,
        "mapping_level": mapping_level,
        "target": target,
        "decision": "pending semantic and target-contract review",
        "status": "pending",
        "verification": [],
        "source_evidence": [],
        "target_evidence": [],
        "target_contract": "unresolved",
        "execution_links": [],
        "differences": [],
    }


def build_mapping_inventory(analysis, component_inventory=None):
    component_inventory = component_inventory or {}
    ast_components = []
    for item in component_inventory.get("components") or []:
        ast_components.append({
            "source_id": item["source_id"],
            "source": item["name"],
            "category": "component",
            "mapping_level": (
                "new-component"
                if item.get("boundary_policy") == "preserve"
                else "composed-inline"
            ),
            "boundary_policy": item.get("boundary_policy"),
            "target": None,
            "decision": "待 Target Resolver 确认目标组件；preserve 边界禁止静默内联",
            "status": "pending",
            "verification": [],
            "source_evidence": item.get("source_evidence") or [],
            "target_evidence": [],
            "target_contract": {
                "planned_target": "unresolved",
                "props": item.get("attrs") or [],
                "events": item.get("events") or [],
                "refs": item.get("refs") or [],
                "state_owner": "unresolved",
            },
            "execution_links": [],
            "differences": [],
        })
    categories = {
        "lifecycles": [mapping_entry(name, "lifecycle", mapping_level="direct") for name in analysis.get("methods", [])],
        "states": [mapping_entry(name, "state") for name in analysis.get("observables", [])],
        "components": ast_components or [
            mapping_entry(name, "component") for name in analysis.get("components", [])
        ],
        "requests": [mapping_entry(name, "request") for name in analysis.get("network_calls", [])],
        "routes": [mapping_entry(name, "route") for name in analysis.get("navigation", {}).get("wg_calls", [])],
        "events": [mapping_entry(name, "event") for name in analysis.get("events", [])],
        "modules": [mapping_entry(name, "module") for name in analysis.get("modules", [])],
        "assets": [mapping_entry(item.get("reference", "unknown"), "asset") for item in analysis.get("assets", [])],
    }
    return {
        "schema_version": "0.1-draft",
        "status": "draft-unapproved",
        "categories": categories,
        "completion_gate": {
            "all_source_items_classified": False,
            "all_targets_verified": False,
            "manual_degraded_unsupported_dispositioned": False,
            "ready_for_generation": False,
        },
    }


def write_summary(path, request, analysis, ir_path, source_analysis_path=None, source_analysis=None):
    coverage = analysis.get("coverage", {})
    source_analysis = source_analysis or {}
    lines = [
        "# Kuikly to Miniapp Conversion Workspace",
        "",
        "This workspace contains preparation artifacts, not completed Taro code.",
        "",
        "## Request",
        "",
        f"- Source: `{request['source']['path']}`",
        f"- Kind: `{request['source']['kind']}`",
        f"- Mode: `{request['mode']}`",
        f"- Miniapp: `{request['target']['miniapp_root']}`",
        f"- Requested target: `{request['target'].get('path') or 'auto-resolve'}`",
        "",
        "## Generated artifacts",
        "",
        "- `conversion-request.json`: normalized user intent and safety boundaries.",
        "- `analysis.json`: source-oriented facts extracted from Kotlin.",
        "- `source-context.md`: compact navigation index; do not treat it as a raw-source bundle.",
        "- `source-slices/manifest.json`: bounded capability packets; read only the assigned packet/source IDs.",
        "- `context-budget.json`: packet size, candidate-materialization and truncation gate evidence.",
        "- `source-read-ledger.json`: hash-bound raw-source materialization/read ledger.",
        "- `source-analysis.json`: semantic source model with params, state, lifecycle, requests, UI, lists, capabilities, execution edges, and unresolved.",
        "- `source-analysis.md`: human-readable source analysis summary.",
        f"- `{ir_path.name}`: target-independent IR draft; enrich every unresolved relation.",
        "- `target-decisions.draft.json`: path-based candidates; verify contracts before selection.",
        "- `mapping-inventory.draft.json`: classify every source item and record target/decision/verification.",
        "- `interaction-contracts.draft.json`: review every required user gesture/route as an ordered behavior chain.",
        "",
        "## Gates before generation",
        "",
        f"- Source collection truncated: `{coverage.get('truncated')}`",
        f"- Unresolved project symbols: `{coverage.get('unresolved_project_symbols', [])}`",
        f"- Ambiguous project symbols: `{coverage.get('ambiguous_project_symbols', [])}`",
        f"- Unexpanded dependencies: `{coverage.get('unexpanded_dependencies', [])}`",
        f"- Unresolved assets: `{coverage.get('unresolved_assets', [])}`",
        f"- Component call-site review required: `{coverage.get('requires_call_site_review')}`",
        f"- Call-site review status: `{coverage.get('call_site_review_status')}`",
        f"- Contract boundary review status: `{coverage.get('contract_boundary_review_status')}`",
        f"- Contract boundary leaves: `{coverage.get('contract_boundary_leaves', [])}`",
        f"- Dependency graph nodes/edges: `{len(analysis.get('dependency_graph', {}).get('nodes', []))}` / `{len(analysis.get('dependency_graph', {}).get('edges', []))}`",
        f"- Dependency closure: `{coverage.get('dependency_closure', {}).get('status', 'unknown')}`",
        f"- Candidate-only files: `{coverage.get('candidate_only_count', 0)}`",
        f"- Capability context: `{coverage.get('capability_context', {}).get('status', 'missing')}`",
        f"- Peak capability packet bytes: `{coverage.get('capability_context', {}).get('peak_packet_bytes', 'unknown')}`",
        f"- Source analysis: `{source_analysis_path or 'not generated'}`",
        f"- Source analysis status: `{source_analysis.get('analysis_status', 'unknown')}`",
        f"- Source analysis unresolved count: `{len(source_analysis.get('unresolved', []))}`",
        "- IR relationships reviewed: `pending`",
        "- Target selection reviewed: `pending`",
        "- Mapping inventory complete: `pending`",
        "- Interaction contracts source-complete: `pending`",
        "",
        "Do not run Generator/Migrator until all gates above are resolved or explicitly dispositioned.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Prepare a Kuikly -> Taro conversion workspace.")
    parser.add_argument("source", help="Kuikly @Page or ComposeView Kotlin source path")
    parser.add_argument("--source-kind", choices=("auto", "page", "component"), default="auto")
    parser.add_argument("--mode", choices=("create", "compare", "sync", "audit"), default="create")
    parser.add_argument("--kuikly-root", default=str(DEFAULT_KUIKLY_ROOT))
    parser.add_argument("--miniapp-root", default=str(DEFAULT_MINIAPP_ROOT))
    parser.add_argument("--target", help="Existing or desired target page/component path")
    parser.add_argument("--package-root", help="Desired miniapp subpackage, such as package-list")
    parser.add_argument("--slug", help="Desired target page/component slug")
    parser.add_argument("--work-dir", help="Artifact directory; defaults to /tmp/kuikly-to-miniapp/<slug>")
    parser.add_argument("--max-depth", type=int, default=None)
    parser.add_argument("--max-external-depth", type=int, default=None)
    parser.add_argument("--max-files", type=int, default=None)
    parser.add_argument("--index-cache", help="Optional shared Kotlin symbol index cache")
    parser.add_argument(
        "--auto-escalate",
        dest="auto_escalate",
        action="store_true",
        default=None,
        help="Raise limits when truncated (page default; component opt-in)",
    )
    parser.add_argument(
        "--no-auto-escalate",
        dest="auto_escalate",
        action="store_false",
        help="Disable automatic collection limit escalation",
    )
    parser.add_argument(
        "--accept-contract-boundaries",
        action="store_true",
        help="Accept component contract leaves after manually reviewing every listed leaf",
    )
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    kuikly_root = Path(args.kuikly_root).expanduser().resolve()
    miniapp_root = Path(args.miniapp_root).expanduser().resolve()
    if not source.is_file():
        raise SystemExit(f"Source file does not exist: {source}")
    if source.suffix != ".kt":
        raise SystemExit(f"Source must be a Kotlin .kt file: {source}")
    if not miniapp_root.joinpath("src", "app.jsx").is_file():
        raise SystemExit(f"Not the expected miniapp project (missing src/app.jsx): {miniapp_root}")
    ensure_under(source, kuikly_root, "Source")

    text = source.read_text(encoding="utf-8", errors="replace")
    detected_kind = detect_source_kind(text)
    source_kind = detected_kind if args.source_kind == "auto" else args.source_kind
    if not source_kind:
        raise SystemExit("Cannot auto-detect @Page/ComposeView identity; review the declaration and pass --source-kind.")
    if args.source_kind != "auto" and detected_kind and args.source_kind != detected_kind:
        raise SystemExit(f"--source-kind={args.source_kind} conflicts with detected kind {detected_kind}")

    slug = args.slug or to_slug(source.stem.removesuffix("Page").removesuffix("View"))
    work_dir = Path(args.work_dir).expanduser().resolve() if args.work_dir else Path("/tmp/kuikly-to-miniapp") / slug
    work_dir.mkdir(parents=True, exist_ok=True)
    target = Path(args.target).expanduser().resolve() if args.target else None
    if target:
        ensure_under(target, miniapp_root, "Target")

    # Every Page and ComposeView enters the same pipeline.  This cheap probe only
    # selects the initial breadth; collector evidence and Gate A promote it when
    # the source turns out to be more complex than the entry file suggests.
    probe = build_probe(source, source_kind)
    probe_path = work_dir / "conversion-probe.json"
    write_json(probe_path, probe)
    reading_plan_path = work_dir / "capability-reading-plan.json"
    write_json(reading_plan_path, {
        "schema_version": 1,
        "policy": probe["policy"],
        "source": str(source),
        "capabilities": probe["capabilities"],
        "risk": probe["risk"],
        "reading_plan": probe["reading_plan"],
        "promotion_triggers": probe["promotion_triggers"],
    })
    suggested = probe["initial_collection"]
    max_depth = args.max_depth if args.max_depth is not None else suggested["max_depth"]
    max_external_depth = (
        args.max_external_depth
        if args.max_external_depth is not None
        else suggested["max_external_depth"]
    )
    max_files = args.max_files if args.max_files is not None else suggested["max_files"]
    auto_escalate = (
        args.auto_escalate
        if args.auto_escalate is not None
        else suggested["auto_escalate"]
    )

    request = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "source": {"path": str(source), "kind": source_kind, "kuikly_root": str(kuikly_root)},
        "target": {
            "miniapp_root": str(miniapp_root),
            "path": str(target) if target else None,
            "package_root": args.package_root,
            "slug": slug,
        },
        "safety": {
            "allow_overwrite": False,
            "allow_shared_component_changes": False,
            "register_route_after_target_approval": True,
        },
        "collector": {
            "max_depth": max_depth,
            "max_external_depth": max_external_depth,
            "max_files": max_files,
            "auto_escalate": auto_escalate,
            "contract_boundaries_accepted": bool(args.accept_contract_boundaries),
            "index_cache": args.index_cache,
            "context_policy": "wide-index-narrow-materialization",
            "max_capability_packet_bytes": 64 * 1024,
        },
        "adaptive_pipeline": {
            "policy": probe["policy"],
            "probe": str(probe_path),
            "reading_plan": str(reading_plan_path),
            "risk": probe["risk"],
            "promotion_triggers": probe["promotion_triggers"],
        },
    }
    write_json(work_dir / "conversion-request.json", request)

    skill_root = Path(__file__).resolve().parents[1]
    analysis_path = work_dir / "analysis.json"
    context_path = work_dir / "source-context.md"
    command = [
        sys.executable,
        str(skill_root / "scripts" / "analyze_kuikly_page.py"),
        str(source),
        "--source-kind",
        source_kind,
        "--project-root",
        str(kuikly_root),
        "--output",
        str(analysis_path),
        "--context-output",
        str(context_path),
        "--max-depth",
        str(max_depth),
        "--max-external-depth",
        str(max_external_depth),
        "--max-files",
        str(max_files),
    ]
    if auto_escalate:
        command.append("--auto-escalate")
    else:
        command.append("--no-auto-escalate")
    if args.accept_contract_boundaries:
        command.append("--accept-contract-boundaries")
    if args.index_cache:
        command.extend(["--index-cache", str(Path(args.index_cache).expanduser().resolve())])
    subprocess.run(command, check=True)
    analysis = read_json(analysis_path)

    # Raw source is never handed to an Agent as one giant bundle. Materialize
    # entry-responsibility files into bounded, capability-scoped packets and
    # persist budget/read-ledger evidence before structural/semantic analysis.
    source_slices_dir = work_dir / "source-slices"
    source_slice_manifest = source_slices_dir / "manifest.json"
    context_budget_path = work_dir / "context-budget.json"
    source_read_ledger_path = work_dir / "source-read-ledger.json"
    subprocess.run(
        [
            sys.executable,
            str(skill_root / "scripts" / "build_capability_slices.py"),
            "--analysis",
            str(analysis_path),
            "--output-dir",
            str(source_slices_dir),
            "--manifest",
            str(source_slice_manifest),
            "--context-budget",
            str(context_budget_path),
            "--read-ledger",
            str(source_read_ledger_path),
            "--max-packet-bytes",
            str(64 * 1024),
            "--update-analysis",
        ],
        check=True,
    )
    analysis = read_json(analysis_path)

    ast_path = work_dir / "kotlin-ast.json"
    component_inventory_path = work_dir / "component-inventory.json"
    subprocess.run(
        [
            sys.executable,
            str(skill_root / "scripts" / "kotlin_ast_analyzer.py"),
            "--source",
            str(source),
            "--collector-analysis",
            str(analysis_path),
            "--output",
            str(ast_path),
            "--component-inventory-output",
            str(component_inventory_path),
        ],
        check=True,
    )
    ast_analysis = read_json(ast_path)
    component_inventory = read_json(component_inventory_path)

    source_analysis_path = work_dir / "source-analysis.json"
    source_analysis_md_path = work_dir / "source-analysis.md"
    source_analysis_command = [
        sys.executable,
        str(skill_root / "scripts" / "analyze_source_semantics.py"),
        "--analysis",
        str(analysis_path),
        "--context",
        str(context_path),
        "--output",
        str(source_analysis_path),
        "--markdown-output",
        str(source_analysis_md_path),
    ]
    subprocess.run(source_analysis_command, check=True)
    source_analysis = read_json(source_analysis_path)
    # Structural AST is the hierarchy/source-component fact layer. Preserve the
    # legacy semantic analyzer's state/request graph while replacing its weaker
    # line-regex UI tree and exposing measurable coverage to Gate A.
    source_analysis["structural_ast"] = {
        "path": str(ast_path),
        "parser_kind": ast_analysis.get("parser_kind"),
        "coverage": ast_analysis.get("coverage"),
        "analysis_blockers": ast_analysis.get("analysis_blockers") or [],
    }
    source_analysis["view_tree"] = ast_analysis.get("view_tree")
    source_analysis["component_inventory"] = component_inventory.get("components") or []
    source_analysis.setdefault("analysis_blockers", []).extend(
        ast_analysis.get("analysis_blockers") or []
    )
    write_json(source_analysis_path, source_analysis)
    interaction_contract_path = work_dir / "interaction-contracts.draft.json"
    subprocess.run(
        [
            sys.executable,
            str(skill_root / "scripts" / "interaction_contracts.py"),
            "draft",
            "--source-analysis",
            str(source_analysis_path),
            "--output",
            str(interaction_contract_path),
        ],
        check=True,
    )

    ir_path = work_dir / f"{source_kind}-ir.draft.json"
    write_json(ir_path, build_ir(analysis, source_analysis))
    tokens = {slug, source.stem, analysis.get("class_name", ""), analysis.get("page_id", "")}
    write_json(work_dir / "target-decisions.draft.json", find_target_candidates(miniapp_root, tokens, target))
    write_json(
        work_dir / "mapping-inventory.draft.json",
        build_mapping_inventory(analysis, component_inventory),
    )
    stage_resume_path = write_stage_resume(
        work_dir,
        status="prepared",
        current_stage="prepare",
        next_action={
            "kind": "run-gate-ab",
            "policy": "read unresolved source IDs and matching capability packets only",
        },
    )
    write_summary(work_dir / "README.md", request, analysis, ir_path, source_analysis_path, source_analysis)

    print(json.dumps({
        "work_dir": str(work_dir),
        "source_kind": source_kind,
        "probe": str(probe_path),
        "reading_plan": str(reading_plan_path),
        "analysis": str(analysis_path),
        "source_analysis": str(source_analysis_path),
        "source_slice_manifest": str(source_slice_manifest),
        "context_budget": str(context_budget_path),
        "source_read_ledger": str(source_read_ledger_path),
        "stage_resume": str(stage_resume_path),
        "kotlin_ast": str(ast_path),
        "component_inventory": str(component_inventory_path),
        "interaction_contracts": str(interaction_contract_path),
        "ir": str(ir_path),
        "ready_for_generation": False,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
