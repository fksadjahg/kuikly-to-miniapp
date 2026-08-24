#!/usr/bin/env python3
"""Golden regression tests for AST, boundaries and component coverage."""

import json
import importlib.util
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
MINIAPP_ROOT = ROOT.parents[2] / "miniapp" / "wsxc_miniapp_taro"
FIXTURE = ROOT / "tests" / "fixtures" / "component-boundary"
GOLDEN = json.loads(
    (ROOT / "tests" / "golden" / "component-boundary-summary.json").read_text()
)


class ConversionPipelineTest(unittest.TestCase):
    def load_script_module(self, name):
        sys.path.insert(0, str(SCRIPTS))
        try:
            module_name = "test_" + Path(name).stem
            spec = importlib.util.spec_from_file_location(module_name, SCRIPTS / name)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        finally:
            sys.path.remove(str(SCRIPTS))

    def run_script(self, name, *args):
        subprocess.run(
            [sys.executable, str(SCRIPTS / name), *map(str, args)],
            check=True,
            capture_output=True,
            text=True,
        )

    def run_script_raw(self, name, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / name), *map(str, args)],
            capture_output=True,
            text=True,
        )

    def write_build_evidence(self, path, cwd, source_paths, artifact_paths):
        def digest(values):
            result = hashlib.sha256()
            files = []
            for value in values:
                item = Path(value)
                item = item if item.is_absolute() else cwd / item
                if item.is_file():
                    files.append(item)
                elif item.is_dir():
                    files.extend(child for child in item.rglob("*") if child.is_file())
            for item in sorted(set(files)):
                result.update(str(item.resolve()).encode())
                result.update(item.read_bytes())
            return result.hexdigest()

        path.write_text(
            json.dumps({
                "schema_version": 1,
                "cwd": str(cwd),
                "command": ["npm", "run", "build:weapp"],
                "exit_code": 0,
                "source_paths": [str(item) for item in source_paths],
                "source_hash": digest(source_paths),
                "artifact_paths": [str(item) for item in artifact_paths],
                "artifact_hash": digest(artifact_paths),
                "passed": True,
            }),
            encoding="utf-8",
        )

    def test_structural_ast_and_component_coverage(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-golden-") as temp_value:
            temp = Path(temp_value)
            ast_path = temp / "kotlin-ast.json"
            inventory_path = temp / "component-inventory.json"
            mapping_path = temp / "mapping.json"
            coverage_path = temp / "component-coverage.json"
            self.run_script(
                "kotlin_ast_analyzer.py",
                "--source", FIXTURE / "SamplePage.kt",
                "--output", ast_path,
                "--component-inventory-output", inventory_path,
            )
            ast = json.loads(ast_path.read_text())
            inventory = json.loads(inventory_path.read_text())
            self.assertEqual(ast["coverage"]["ui_tree_node_coverage"], 100.0)
            self.assertGreaterEqual(ast["view_tree"]["node_count"], GOLDEN["minimum_nodes"])
            preserve = {
                item["name"] for item in inventory["components"]
                if item["boundary_policy"] == "preserve"
            }
            self.assertTrue(set(GOLDEN["required_preserve_names"]) <= preserve)
            entries = []
            for item in inventory["components"]:
                preserve_item = item["boundary_policy"] == "preserve"
                entries.append({
                    "source_id": item["source_id"],
                    "source": item["name"],
                    "category": "component",
                    "mapping_level": "new-component" if preserve_item else "direct",
                    "target": item["name"],
                    "decision": "golden fixture",
                    "status": "implemented",
                    "source_evidence": item["source_evidence"],
                    "target_evidence": ["fixture target"],
                    "target_contract": {"target_evidence": ["fixture target"]},
                    "verification": ["static passed"],
                    "differences": [],
                })
            mapping_path.write_text(json.dumps({"mapping_inventory": entries}))
            self.run_script(
                "compare_component_coverage.py",
                "--inventory", inventory_path,
                "--mapping", mapping_path,
                "--target", FIXTURE / "target",
                "--compiled-target", FIXTURE / "compiled",
                "--output", coverage_path,
                "--strict",
            )
            coverage = json.loads(coverage_path.read_text())
            self.assertTrue(coverage["passed"])
            for key, value in coverage["summary"].items():
                if key.endswith("_coverage"):
                    self.assertEqual(value, GOLDEN["expected_coverage"], key)

    def test_component_coverage_follows_compiled_using_components_recursively(self):
        spec = importlib.util.spec_from_file_location(
            "recursive_component_coverage", SCRIPTS / "compare_component_coverage.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="compiled-component-graph-") as temp_value:
            root = Path(temp_value)
            page = root / "package-demo/pages/demo"
            component = root / "package-demo/components/action-sheet"
            page.mkdir(parents=True)
            component.mkdir(parents=True)
            (root / "app.json").write_text("{}", encoding="utf-8")
            (page / "index.json").write_text(json.dumps({
                "usingComponents": {"action-sheet": "../../components/action-sheet/index"},
            }), encoding="utf-8")
            (component / "index.json").write_text(json.dumps({
                "component": True,
                "usingComponents": {"action-sheet-badge": "./badge"},
            }), encoding="utf-8")
            (component / "badge.json").write_text(
                json.dumps({"component": True}), encoding="utf-8"
            )
            self.assertEqual(
                module.compiled_components(page),
                {"action-sheet", "action-sheet-badge"},
            )

    def test_component_coverage_accepts_implicit_inline_builtin_with_compiled_wxml(self):
        with tempfile.TemporaryDirectory(prefix="inline-component-coverage-") as temp_value:
            root = Path(temp_value)
            target = root / "target"
            compiled = root / "compiled"
            target.mkdir()
            compiled.mkdir()
            inventory = root / "inventory.json"
            mapping = root / "mapping.json"
            output = root / "coverage.json"
            inventory.write_text(json.dumps({"components": [{
                "source_id": "component.Search.Row.1",
                "name": "Row",
                "boundary_policy": "inline-allowed",
            }]}), encoding="utf-8")
            mapping.write_text(json.dumps({"mapping_inventory": []}), encoding="utf-8")
            (target / "index.jsx").write_text(
                "import { View } from '@tarojs/components'; export default () => <View />;",
                encoding="utf-8",
            )
            (compiled / "index.wxml").write_text("<view></view>", encoding="utf-8")
            self.run_script(
                "compare_component_coverage.py",
                "--inventory", inventory,
                "--mapping", mapping,
                "--target", target,
                "--compiled-target", compiled,
                "--output", output,
                "--strict",
            )
            self.assertTrue(json.loads(output.read_text(encoding="utf-8"))["passed"])

    def test_gate_b_accepts_planned_targets_without_implementation_evidence(self):
        spec = importlib.util.spec_from_file_location(
            "component_conversion_audit",
            SCRIPTS / "internal" / "conversion_audit.py",
        )
        audit_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit_module)
        failures = audit_module.validate_source_analysis_quality({
            "analysis_status": "complete",
            "identity": {"kind": "component"},
            "source_coverage": {
                "truncated": False,
                "unexpanded_dependencies": [],
                "ambiguous_project_symbols": [],
                "unresolved_assets": [],
            },
            "params": [],
            "state": [{"id": "state.SampleAttr.title", "owner": "SampleAttr"}],
            "events": [{"id": "event.Sample.click"}],
            "view_tree": {"roots": [{"source_id": "component.Sample.View.1"}]},
            "execution_edges": [{"from": "event.Sample.click", "to": "state.SampleAttr.title"}],
            "analysis_blockers": [],
            "unresolved": [],
        })
        self.assertNotIn(
            "component source analysis has no per-field params/Attr inventory",
            failures,
        )

        with tempfile.TemporaryDirectory(prefix="kuikly-gate-plan-") as temp_value:
            temp = Path(temp_value)
            source_id = "component.sample.friend_card.8"
            analysis = {
                "analysis_status": "complete",
                "analysis_blockers": [],
                "unresolved": [],
                "source_coverage": {
                    "truncated": False,
                    "unexpanded_dependencies": [],
                    "ambiguous_project_symbols": [],
                    "unresolved_project_symbols": [],
                    "unresolved_assets": [],
                    "complete_enough_to_claim_full_context": True,
                },
                "view_tree": {
                    "status": "complete-tree",
                    "roots": [{"id": "ui.root"}],
                    "nested_child_count": 1,
                },
                "visual_constraints": [{"id": "visual.root.height"}],
                "structural_ast": {
                    "coverage": {"ui_tree_node_coverage": 100.0},
                    "analysis_blockers": [],
                },
                "delivery": {
                    "policy_version": "2.0-complete-coverage",
                    "summary": {"delivery_ready": True, "feature_counts": {"required": 1}},
                    "features": [{
                        "source_id": source_id,
                        "category": "component",
                        "delivery_tier": "required",
                    }],
                },
            }
            inventory = {
                "components": [{
                    "source_id": source_id,
                    "boundary_policy": "preserve",
                }]
            }
            mapping = {
                "mapping_inventory": [{
                    "source_id": source_id,
                    "source": "FriendCard",
                    "category": "component",
                    "mapping_level": "new-component",
                    "target": "components/friend-card/index.jsx",
                    "decision": "planned",
                    "status": "planned",
                    "source_evidence": [{"path": "Sample.kt", "line": 8}],
                    "target_evidence": [],
                    "target_contract": {
                        "planned_target": "components/friend-card/index.jsx",
                        "props": [],
                        "events": [],
                        "state_owner": "component",
                        "lifecycle": {},
                        "visual_scope": ["visual.root.height"],
                        "interaction_scope": [],
                        "child_components": [],
                        "covered_source_ids": [],
                    },
                }]
            }
            for name, value in (
                ("analysis.json", analysis),
                ("inventory.json", inventory),
                ("mapping.json", mapping),
            ):
                (temp / name).write_text(json.dumps(value))
            self.run_script(
                "enforce_generation_gates.py",
                "--stage", "plan",
                "--use-refined",
                "--source-analysis", temp / "analysis.json",
                "--mapping", temp / "mapping.json",
                "--component-inventory", temp / "inventory.json",
                "--report-out", temp / "gate.json",
            )
            gate = json.loads((temp / "gate.json").read_text())
            self.assertTrue(gate["passed"])

    def test_gate_a_requires_asset_and_copy_inventories_for_visible_nodes(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-gate-a-inventory-") as temp_value:
            temp = Path(temp_value)
            analysis = {
                "analysis_status": "complete",
                "analysis_blockers": [],
                "unresolved": [],
                "source_coverage": {
                    "truncated": False,
                    "unexpanded_dependencies": [],
                    "ambiguous_project_symbols": [],
                    "unresolved_project_symbols": [],
                    "unresolved_assets": [],
                    "complete_enough_to_claim_full_context": True,
                },
                "view_tree": {
                    "status": "complete-tree",
                    "nested_child_count": 2,
                    "roots": [{
                        "id": "ui.root",
                        "component": "View",
                        "children": [
                            {"id": "ui.image", "component": "Image", "children": []},
                            {"id": "ui.text", "component": "Text", "children": []},
                        ],
                    }],
                },
                "visual_constraints": [{"id": "visual.root"}],
                "structural_ast": {
                    "coverage": {"ui_tree_node_coverage": 100.0},
                    "analysis_blockers": [],
                },
            }
            path = temp / "analysis.json"
            path.write_text(json.dumps(analysis), encoding="utf-8")
            result = self.run_script_raw(
                "enforce_generation_gates.py",
                "--stage", "analyze",
                "--source-analysis", path,
                "--report-out", temp / "gate.json",
            )
            self.assertNotEqual(result.returncode, 0)
            failures = json.loads((temp / "gate.json").read_text())["hard_failures"]
            self.assertTrue(any("asset_inventory is empty" in item for item in failures))
            self.assertTrue(any("copy_matrix is empty" in item for item in failures))

    def test_gate_a_v2_requires_closed_dependency_and_clean_bounded_context(self):
        gate = self.load_script_module("enforce_generation_gates.py")
        analysis = {
            "coverage": {
                "truncated": False,
                "unexpanded_dependencies": [],
                "ambiguous_project_symbols": [],
                "unresolved_project_symbols": [],
                "unresolved_assets": [],
                "collection_blockers": [],
                "complete_enough_to_claim_full_context": True,
                "dependency_closure": {
                    "status": "closed",
                    "fixed_point_reached": True,
                    "unresolved_business_edge_count": 0,
                },
                "capability_context": {
                    "status": "ready",
                    "blockers": [],
                    "candidate_only_materialized_count": 0,
                    "peak_packet_bytes": 48 * 1024,
                    "max_packet_bytes": 64 * 1024,
                },
            },
        }
        collector = {"collection_model": "2.0-wide-index-narrow-materialization"}
        self.assertEqual(gate.coverage_blockers(analysis, collector), [])

        analysis["coverage"]["dependency_closure"]["fixed_point_reached"] = False
        analysis["coverage"]["capability_context"].update({
            "status": "blocked",
            "candidate_only_materialized_count": 1,
            "peak_packet_bytes": 70 * 1024,
            "blockers": [{"kind": "candidate-only-materialization-attempt"}],
        })
        failures = gate.coverage_blockers(analysis, collector)
        self.assertTrue(any("closed fixed point" in item for item in failures))
        self.assertTrue(any("candidate-only raw source" in item for item in failures))
        self.assertTrue(any("packet budget exceeded" in item for item in failures))

    def test_interaction_draft_groups_same_node_gesture_family_and_keeps_review_gate(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-interaction-family-") as temp_value:
            temp = Path(temp_value)
            source = temp / "Sample.kt"
            source.write_text(
                "fun body() {\n  event {\n    touchDown { pressed = true }\n"
                "    touchUp { pressed = false }\n    click { openDetail() }\n  }\n}\n",
                encoding="utf-8",
            )
            analysis = {
                "events": [
                    {
                        "id": "event.Card.3.touchDown",
                        "source_node": "ui.Card.1",
                        "event_name": "touchDown",
                        "evidence": [{"path": str(source), "line": 3}],
                        "delivery_tier": "required",
                    },
                    {
                        "id": "event.Card.4.touchUp",
                        "source_node": "ui.Card.1",
                        "event_name": "touchUp",
                        "evidence": [{"path": str(source), "line": 4}],
                        "delivery_tier": "required",
                    },
                    {
                        "id": "event.Card.5.click",
                        "source_node": "ui.Card.1",
                        "event_name": "click",
                        "evidence": [{"path": str(source), "line": 5}],
                        "delivery_tier": "required",
                    },
                ],
                "routes": [],
            }
            analysis_path = temp / "analysis.json"
            contracts_path = temp / "contracts.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            self.run_script(
                "interaction_contracts.py", "draft",
                "--source-analysis", analysis_path,
                "--output", contracts_path,
            )
            contracts = json.loads(contracts_path.read_text())["interactions"]
            self.assertEqual(len(contracts), 1)
            self.assertEqual(len(contracts[0]["source_ids"]), 3)
            self.assertEqual(contracts[0]["source_review"]["status"], "required")
            validation = self.run_script_raw(
                "interaction_contracts.py", "validate",
                "--source-analysis", analysis_path,
                "--contracts", contracts_path,
                "--stage", "map",
            )
            self.assertNotEqual(validation.returncode, 0)
            self.assertIn("source_review.status must be reviewed", validation.stdout)

    def test_interaction_contract_classifies_overlay_and_webview_before_mapping(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-interaction-adapter-") as temp_value:
            temp = Path(temp_value)
            source = temp / "Workbench.kt"
            source.write_text(
                "fun chooseDate() { PopViewSelect(anchorRef, location = LEFT) }\n"
                "fun openOrders() { RouterUtil.toH5(ROUTE_H5_ORDERS) }\n",
                encoding="utf-8",
            )
            analysis = {
                "events": [{
                    "id": "event.Workbench.chooseDate",
                    "source_node": "ui.Workbench.date",
                    "event_name": "click",
                    "handler": "chooseDate",
                    "evidence": [{"path": str(source), "line": 1}],
                    "delivery_tier": "required",
                }],
                "routes": [{
                    "id": "route.Workbench.orders",
                    "owner": "Workbench",
                    "trigger": "openOrders",
                    "helper": "RouterUtil.toH5",
                    "destination": "ROUTE_H5_ORDERS",
                    "navigation_mode": "webview",
                    "evidence": [{"path": str(source), "line": 2}],
                    "delivery_tier": "required",
                }],
            }
            analysis_path = temp / "analysis.json"
            contracts_path = temp / "contracts.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            self.run_script(
                "interaction_contracts.py", "draft",
                "--source-analysis", analysis_path,
                "--output", contracts_path,
            )
            contracts = json.loads(contracts_path.read_text())["interactions"]
            overlay = next(item for item in contracts if item.get("presentation"))
            self.assertEqual(overlay["presentation"]["kind"], "anchored-popover")
            webview = next(item for item in contracts if item.get("navigation"))
            self.assertEqual(webview["navigation"]["mode"], "webview")
            self.assertEqual(webview["navigation"]["identity_strategy"], "unresolved")

            result = self.run_script_raw(
                "interaction_contracts.py", "validate",
                "--source-analysis", analysis_path,
                "--contracts", contracts_path,
                "--stage", "map",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("presentation.anchor unresolved", result.stdout)
            self.assertIn("navigation.identity_strategy unresolved for WebView", result.stdout)

    def test_refine_never_marks_delivery_ready_with_analysis_blockers(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-refine-blocker-") as temp_value:
            temp = Path(temp_value)
            analysis = {
                "analysis_status": "unresolved",
                "identity": {"source_path": "SamplePage.kt", "kind": "page"},
                "params": [{"id": "param.Sample.id", "name": "id"}],
                "analysis_blockers": [{
                    "id": "asset.ui.Sample.1.source_ref",
                    "question": "resolve asset",
                }],
                "unresolved": [],
                "view_tree": {
                    "status": "complete-tree",
                    "nested_child_count": 1,
                    "roots": [{"id": "ui.root"}],
                },
                "source_coverage": {
                    "truncated": False,
                    "unexpanded_dependencies": [],
                    "ambiguous_project_symbols": [],
                    "unresolved_project_symbols": [],
                    "unresolved_assets": [],
                    "complete_enough_to_claim_full_context": True,
                },
            }
            source_path = temp / "analysis.json"
            output_path = temp / "refined.json"
            source_path.write_text(json.dumps(analysis), encoding="utf-8")
            self.run_script(
                "refine_source_analysis.py",
                "--source-analysis", source_path,
                "--output", output_path,
            )
            refined = json.loads(output_path.read_text())
            self.assertFalse(refined["delivery"]["summary"]["delivery_ready"])
            self.assertEqual(refined["delivery"]["summary"]["analysis_blockers"], 1)
            self.assertEqual(refined["delivery_status"], "blocked")

    def test_mapping_draft_compacts_large_non_ui_owner_into_reviewable_contract(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-owner-contract-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"action.SampleViewModel.action{index}",
                    "category": "method",
                    "name": f"action{index}",
                    "delivery_tier": "supporting",
                    "evidence": [{"path": "/tmp/SampleViewModel.kt", "line": index + 1}],
                }
                for index in range(6)
            ]
            analysis = {
                "identity": {"class": "SamplePage"},
                "delivery": {"features": features},
            }
            analysis_path = temp / "analysis.json"
            output_path = temp / "mapping.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            self.run_script(
                "draft_mapping_from_analysis.py",
                "--source-analysis", analysis_path,
                "--no-reuse-search",
                "--output", output_path,
            )
            entries = json.loads(output_path.read_text())["mapping_inventory"]
            boundary = next(
                item for item in entries if item["planning_scope"] == "owner-boundary"
            )
            inherited = [
                item for item in entries if item.get("covered_by_boundary") == boundary["source_id"]
            ]
            self.assertEqual(len(inherited), 6)
            self.assertEqual(len(boundary["target_contract"]["covered_source_ids"]), 6)
            self.assertEqual(boundary["mapping_level"], "pending-classification")

    def test_resolver_gives_boundary_children_auditable_target_contracts(self):
        sys.path.insert(0, str(SCRIPTS))
        try:
            spec = importlib.util.spec_from_file_location(
                "resolve_conversion_plan_test", SCRIPTS / "resolve_conversion_plan.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(str(SCRIPTS))
        entry = {
            "source_id": "visual.SamplePage.title.fontSize",
            "category": "visual",
            "covered_by_boundary": "visual-boundary.sample_page",
            "mapping_level": "pending-classification",
            "target": None,
            "target_contract": "unresolved",
            "verification": [],
        }
        boundary_id = entry["covered_by_boundary"]
        target = "src/package-demo/pages/sample/index.jsx"
        inherited = module.inherited_boundary_contract(
            entry, "src/package-demo/pages/sample"
        )
        self.assertTrue(module.resolved(inherited["target"]))
        self.assertEqual(inherited["mapping_level"], "composed")
        self.assertEqual(inherited["target_contract"]["covered_by_boundary"], boundary_id)

    def test_interaction_draft_respects_reviewed_null_presentation(self):
        module = self.load_script_module("interaction_contracts.py")
        event = {"presentation": None}
        excerpt = {"text": "fun nextHelper() { createPopViewSelect() }"}
        inferred = (
            event.get("presentation")
            if "presentation" in event
            else module.presentation_from_excerpt(excerpt)
        )
        self.assertIsNone(inferred)

    def test_resolver_merges_only_reviewed_interaction_facts(self):
        module = self.load_script_module("resolve_conversion_plan.py")
        generated = {
            "interactions": [{
                "interaction_id": "interaction.demo_click",
                "observable_results": [],
                "presentation": {"kind": "anchored-popover"},
                "source_review": {"status": "structured-confirmed"},
            }]
        }
        reviewed = {
            "interactions": [{
                "interaction_id": "interaction.demo_click",
                "observable_results": ["opens the caller-selected demo overlay"],
                "presentation": None,
                "source_review": {
                    "status": "reviewed",
                    "method": "manual caller review",
                },
            }]
        }
        merged = module.merge_reviewed_interaction_contracts(generated, reviewed)
        contract = merged["interactions"][0]
        self.assertEqual(
            contract["observable_results"],
            reviewed["interactions"][0]["observable_results"],
        )
        self.assertIsNone(contract["presentation"])
        self.assertEqual(contract["source_review"]["status"], "reviewed")

    def test_evidence_sync_adds_static_verification_marker(self):
        module = self.load_script_module("sync_mapping_evidence.py")
        entry = {"status": "planned", "target_evidence": [], "verification": []}
        module.maybe_mark_implemented(entry, ["index.jsx:12: handleClick"])
        self.assertIn("static-source-evidence", entry["verification"])
        self.assertEqual(entry["status"], "implemented")

    def test_component_coverage_maps_kuikly_scroller_to_taro_scroll_view(self):
        module = self.load_script_module("compare_component_coverage.py")
        self.assertEqual(module.INLINE_COMPONENT_ALIASES["Scroller"], {"ScrollView"})

    def test_maintainability_comment_gate_requires_header_and_method_comments(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-comments-") as temp_value:
            temp = Path(temp_value)
            good = temp / "good.jsx"
            bad = temp / "bad.jsx"
            good.write_text(
                """/*
 * Kuikly 来源：SamplePage.kt
 * 迁移职责：承接好友页在 Taro 2 下的首屏状态和交互。
 */
export default class SamplePage {
  // 生命周期说明：首屏进入时拉取列表，并负责收口 loading 状态。
  componentDidMount() {
    return null
  }

  // 交互说明：处理重试点击，沿用 Kuikly 的错误态重试合同。
  handleRetry() {
    return null
  }
}
""",
                encoding="utf-8",
            )
            bad.write_text(
                """export default class SamplePage {
  componentDidMount() {
    return null
  }

  handleRetry() {
    return null
  }
}
""",
                encoding="utf-8",
            )
            good_result = self.run_script_raw("validate_maintainability_comments.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stderr)
            bad_result = self.run_script_raw("validate_maintainability_comments.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("missing Chinese maintainability comments", bad_result.stderr)

    def test_self_heal_loop_applies_known_fixer_and_rechecks(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-self-heal-") as temp_value:
            temp = Path(temp_value)
            marker = temp / "fixed.marker"
            config = {
                "checks": [{
                    "id": "known-problem",
                    "command": [
                        sys.executable,
                        "-c",
                        (
                            "from pathlib import Path; import sys; "
                            f"p=Path({str(marker)!r}); "
                            "sys.exit(0) if p.exists() else "
                            "sys.exit('KNOWN_PROBLEM')"
                        ),
                    ],
                }],
                "fixers": [{
                    "id": "create-marker",
                    "match": ["KNOWN_PROBLEM"],
                    "command": [
                        sys.executable,
                        "-c",
                        f"from pathlib import Path; Path({str(marker)!r}).write_text('fixed')",
                    ],
                }],
            }
            config_path = temp / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw(
                "self_heal_loop.py",
                "--config", config_path,
                "--work-dir", temp,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads((temp / "self-heal-report.json").read_text())
            self.assertEqual(report["status"], "passed")
            self.assertEqual(len(report["iterations"]), 2)
            self.assertEqual(report["applied_fixers"], ["create-marker"])

    def test_self_heal_loop_accumulates_unmatched_issue_candidate(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-self-heal-gap-") as temp_value:
            temp = Path(temp_value)
            target = temp / "index.jsx"
            target.write_text("const value = 1\n", encoding="utf-8")
            config = {
                "tracked_paths": [str(target)],
                "checks": [{
                    "id": "new-problem",
                    "command": [
                        sys.executable,
                        "-c",
                        "import sys; sys.stderr.write('NEW_UNKNOWN_PROBLEM\\n'); sys.exit(1)",
                    ],
                }],
                "fixers": [],
            }
            config_path = temp / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw(
                "self_heal_loop.py",
                "--config", config_path,
                "--work-dir", temp,
            )
            self.assertNotEqual(result.returncode, 0)
            report = json.loads((temp / "self-heal-report.json").read_text())
            self.assertEqual(report["status"], "needs-codex-repair")
            candidates = (temp / "self-heal-candidates.jsonl").read_text()
            self.assertIn("NEW_UNKNOWN_PROBLEM", candidates)
            ledger = json.loads((temp / "repair-ledger.json").read_text())
            issue = next(iter(ledger["issues"].values()))
            self.assertEqual(issue["attempts"], 1)
            target.write_text("const value = 2\n", encoding="utf-8")
            self.run_script_raw(
                "self_heal_loop.py",
                "--config", config_path,
                "--work-dir", temp,
            )
            ledger = json.loads((temp / "repair-ledger.json").read_text())
            issue = next(iter(ledger["issues"].values()))
            self.assertEqual(issue["attempts"], 2)

    def test_sync_pages_prepares_and_generates_explicit_scaffold(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-sync-pages-") as temp_value:
            temp = Path(temp_value)
            kuikly_root = temp / "kuikly"
            miniapp_root = temp / "miniapp"
            kuikly_root.mkdir()
            (miniapp_root / "src").mkdir(parents=True)
            source = kuikly_root / "SamplePage.kt"
            source.write_text(FIXTURE.joinpath("SamplePage.kt").read_text(), encoding="utf-8")
            app_file = miniapp_root / "src" / "app.jsx"
            app_file.write_text(
                """export default {
  subPackages: [{
    root: 'package-list',
    pages: [
    ],
  }],
}
""",
                encoding="utf-8",
            )

            result = self.run_script_raw(
                "batch_pages.py",
                "sync",
                "--kuikly-root", kuikly_root,
                "--miniapp-root", miniapp_root,
                "--package-root", "package-list",
                "--limit", "1",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            target = miniapp_root / "src" / "package-list" / "pages" / "sample"
            index_jsx = target.joinpath("index.jsx").read_text(encoding="utf-8")
            self.assertTrue(target.joinpath("index.scss").is_file())
            self.assertTrue(target.joinpath("conversion-report.md").is_file())
            self.assertFalse(target.joinpath("conversion-report.json").exists())
            self.assertIn("尚未解析的 Kuikly 组件", index_jsx)
            self.assertNotIn("Unresolved Kuikly components", index_jsx)
            self.assertIn("'pages/sample/index'", app_file.read_text(encoding="utf-8"))

    def test_documented_gate_b_command_includes_component_inventory(self):
        generation_gates = (
            ROOT / "references" / "workflow" / "generation-gates.md"
        ).read_text(encoding="utf-8")
        stage_plan = generation_gates.index("--stage plan")
        gate_command = generation_gates[stage_plan:stage_plan + 600]
        self.assertIn("--component-inventory", gate_command)

    def test_gate_c_rejects_ui_pass_without_screenshot_or_static_matrix(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-gate-c-visual-") as temp_value:
            temp = Path(temp_value)
            analysis = {"delivery": {"features": []}}
            mapping = {
                "parity_validation": {
                    "ui": {
                        "status": "pass",
                        "gaps": [],
                        "evidence": ["static SCSS review passed"],
                    },
                    "interaction": {
                        "status": "pass",
                        "gaps": [],
                        "evidence": ["runtime contract passed"],
                    },
                    "component": {
                        "status": "pass",
                        "gaps": [],
                        "missing": [],
                        "evidence": ["component coverage passed"],
                    },
                    "self_heal_log": [],
                },
                "verification": {
                    "build_weapp": "passed",
                    "compiled_page_js_non_empty": "passed",
                    "compiled_page_wxml_non_empty": "passed",
                    "taro2_render_scope": "passed",
                    "compiled_wxml_bindings": "passed",
                    "compiled_component_graph": "passed",
                    "runtime_no_white_screen": "passed",
                    "loading_settles_all_branches": "passed",
                },
            }
            documents = {
                "analysis.json": analysis,
                "mapping.json": mapping,
                "inventory.json": {"components": []},
                "coverage.json": {"passed": True, "summary": {}},
                "ui-matrix.json": {"passed": True, "summary": {}},
                "interactions.json": {"interactions": []},
            }
            for name, value in documents.items():
                (temp / name).write_text(json.dumps(value), encoding="utf-8")
            self.write_build_evidence(temp / "build-evidence.json", temp, [], [])
            result = self.run_script_raw(
                "enforce_delivery_gates.py",
                "--source-analysis", temp / "analysis.json",
                "--mapping", temp / "mapping.json",
                "--component-inventory", temp / "inventory.json",
                "--component-coverage", temp / "coverage.json",
                "--ui-matrix", temp / "ui-matrix.json",
                "--interaction-contracts", temp / "interactions.json",
                "--miniapp-root", MINIAPP_ROOT,
                "--build-evidence", temp / "build-evidence.json",
                "--target", temp,
                "--compiled-target", temp,
                "--report-out", temp / "gate-c.json",
            )
            self.assertNotEqual(result.returncode, 0)
            gate = json.loads((temp / "gate-c.json").read_text(encoding="utf-8"))
            self.assertIn(
                "source-target UI node/pixel matrix is incomplete or mismatched",
                gate["hard_failures"],
            )

    def test_ui_matrix_draft_and_validation_share_one_entry(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-ui-draft-") as temp_value:
            temp = Path(temp_value)
            analysis = {
                "view_tree": {"roots": [{
                    "id": "ui.Sample.1",
                    "component": "Text",
                    "children": [],
                    "conditions": [],
                    "content_inputs": [{"kind": "text", "expression": "好友"}],
                }]},
                "visual_constraints": [{
                    "id": "visual.ui.Sample.1.height",
                    "ui_node": "ui.Sample.1",
                    "constraint": "height",
                    "expression": "height(56f)",
                }],
            }
            mapping = {"mapping_inventory": [{
                "source_id": "visual.ui.Sample.1.height",
                "status": "implemented",
                "target_evidence": [{
                    "target_file": "index.scss",
                    "target_locator": ".row",
                    "target_property": "height",
                    "target_value": "56PX",
                    "conversion": "identity",
                }],
            }]}
            analysis_path = temp / "analysis.json"
            mapping_path = temp / "mapping.json"
            matrix_path = temp / "matrix.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            mapping_path.write_text(json.dumps(mapping), encoding="utf-8")
            matrix_path.write_text(json.dumps({"rows": [{
                "source_id": "ui.Sample.1",
                "target_file": "index.jsx",
                "target_locator": "className='row'",
                "content": [{"target_expression": "好友"}],
            }]}), encoding="utf-8")

            result = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--draft",
                "--source-analysis", analysis_path,
                "--mapping", mapping_path,
                "--output", matrix_path,
                "--strict",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
            self.assertTrue(matrix["passed"])
            self.assertEqual(matrix["summary"]["rows"], 2)
            self.assertEqual(matrix["rows"][0]["target_file"], "index.jsx")
            self.assertEqual(matrix["rows"][1]["target_value"], "56PX")

    def test_static_ui_matrix_checks_nodes_content_and_pixel_scale(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-ui-matrix-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            target.mkdir()
            miniapp_root = temp / "miniapp"
            (miniapp_root / "config").mkdir(parents=True)
            (miniapp_root / "config" / "index.js").write_text(
                "module.exports = { designWidth: 750 };\n", encoding="utf-8"
            )
            (target / "index.jsx").write_text(
                "// Kuikly 来源：测试页面\n<View className='row'>好友</View>\n",
                encoding="utf-8",
            )
            (target / "index.scss").write_text(
                ".row { height: 56PX; padding: 8PX 12PX; }\n",
                encoding="utf-8",
            )
            analysis = {
                "view_tree": {
                    "roots": [{
                        "id": "ui.Sample.1",
                        "children": [],
                        "conditions": [],
                        "content_inputs": [{"kind": "text", "expression": '"好友"'}],
                    }]
                },
                "visual_constraints": [{
                    "id": "visual.ui.Sample.1.height.2",
                    "constraint": "height",
                    "expression": "height(56f)",
                }, {
                    "id": "visual.ui.Sample.1.padding.3",
                    "constraint": "padding",
                    "expression": "padding(8f, 12f)",
                }],
            }
            matrix = {
                "rows": [
                    {
                        "source_id": "ui.Sample.1",
                        "target_file": "index.jsx",
                        "target_locator": "className='row'",
                        "content": [{"target_expression": "好友"}],
                    },
                    {
                        "source_id": "visual.ui.Sample.1.height.2",
                        "target_file": "index.scss",
                        "target_locator": ".row",
                        "target_property": "height",
                        "target_value": "56PX",
                        "conversion": "identity",
                        "render_channel": "scss-uppercase-px",
                    },
                    {
                        "source_id": "visual.ui.Sample.1.padding.3",
                        "target_file": "index.scss",
                        "target_locator": ".row",
                        "target_property": "padding",
                        "target_value": "8PX 12PX",
                        "conversion": "identity",
                        "render_channel": "scss-uppercase-px",
                    },
                ]
            }
            analysis_path = temp / "analysis.json"
            matrix_path = temp / "matrix.json"
            validation_path = temp / "validation.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            result = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path,
                "--matrix", matrix_path,
                "--target", target,
                "--miniapp-root", miniapp_root,
                "--output", validation_path,
                "--strict",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            self.assertTrue(validation["passed"])

            (target / "index.jsx").write_text(
                "<View className='row'>好友<Text className='invented'>已删除</Text></View>\n",
                encoding="utf-8",
            )
            result = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path,
                "--matrix", matrix_path,
                "--target", target,
                "--miniapp-root", miniapp_root,
                "--output", validation_path,
                "--strict",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("class=invented", result.stdout)

            (target / "index.jsx").write_text(
                "<View className='row'>好友</View>\n", encoding="utf-8"
            )
            matrix["rows"][1]["target_value"] = "112PX"
            (target / "index.scss").write_text(
                ".row { height: 112PX; padding: 8PX 12PX; }\n", encoding="utf-8"
            )
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            result = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path,
                "--matrix", matrix_path,
                "--target", target,
                "--miniapp-root", miniapp_root,
                "--output", validation_path,
                "--strict",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("expected=56", result.stdout)

    def test_pixel_values_require_uppercase_px_and_reject_rpx(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-inline-unit-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            target.mkdir()
            miniapp = temp / "miniapp"
            (miniapp / "config").mkdir(parents=True)
            (miniapp / "config/index.js").write_text(
                "module.exports = { designWidth: 750 };\n", encoding="utf-8"
            )
            (target / "index.jsx").write_text(
                "const toPX = value => `${value}PX`;\n"
                "<Text style={{ width: toPX(width), fontSize: toPX(size) }}>按钮</Text>\n",
                encoding="utf-8",
            )
            analysis = {
                "view_tree": {"roots": [{
                    "id": "ui.Button.Text", "children": [], "conditions": [],
                    "content_inputs": [{"kind": "text", "expression": "按钮"}],
                }]},
                "visual_constraints": [{
                    "id": "visual.ui.Button.Text.fontSize",
                    "constraint": "fontSize",
                    "source_value": "20",
                }, {
                    "id": "visual.ui.Button.Text.width",
                    "constraint": "width",
                    "source_value": "40",
                }],
            }
            matrix = {"rows": [{
                "source_id": "ui.Button.Text",
                "target_file": "index.jsx",
                "target_locator": "fontSize: toPX",
                "content": [{"target_expression": "按钮"}],
            }, {
                "source_id": "visual.ui.Button.Text.fontSize",
                "target_file": "index.jsx",
                "target_locator": "fontSize: toPX",
                "target_expression": "fontSize: toPX",
                "target_property": "fontSize",
                "target_value": "20PX",
                "render_channel": "jsx-inline",
                "source_semantic": "font-metric",
                "conversion": "scaled",
            }, {
                "source_id": "visual.ui.Button.Text.width",
                "target_file": "index.jsx",
                "target_locator": "width: toPX",
                "target_expression": "width: toPX",
                "target_property": "width",
                "target_value": "40PX",
                "render_channel": "jsx-inline",
                "source_semantic": "geometry",
                "conversion": "scaled",
            }]}
            analysis_path = temp / "analysis.json"
            matrix_path = temp / "matrix.json"
            output = temp / "validation.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            passed = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

            matrix["rows"][2]["target_value"] = "80rpx"
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            failed = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("requires uppercase PX", failed.stdout)

            matrix["rows"][2]["target_value"] = "40PX"
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            (target / "index.jsx").write_text(
                "const toPX = value => `${value}PX`;\n"
                "<Text style={{ width: toPX(width), fontSize: toPX(size) }}>按钮</Text>\n"
                "const legacyUnit = '20rpx';\n",
                encoding="utf-8",
            )
            forbidden = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertNotEqual(forbidden.returncode, 0)
            self.assertIn("forbidden rpx literal", forbidden.stdout)

            (target / "index.jsx").write_text(
                "const toPX = value => `${value}px`;\n"
                "<Text style={{ width: toPX(width), fontSize: toPX(size) }}>按钮</Text>\n",
                encoding="utf-8",
            )
            lowercase = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertNotEqual(lowercase.returncode, 0)
            self.assertIn("forbidden lowercase px or mixed-case pixel token", lowercase.stdout)

    def test_ui_matrix_can_verify_imported_component_inside_miniapp_root(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-component-matrix-") as temp_value:
            temp = Path(temp_value)
            miniapp = temp / "miniapp"
            target = miniapp / "src/package-demo/pages/demo"
            component = miniapp / "src/package-demo/components/card"
            (miniapp / "config").mkdir(parents=True)
            target.mkdir(parents=True)
            component.mkdir(parents=True)
            (miniapp / "config/index.js").write_text(
                "module.exports = { designWidth: 750 };\n", encoding="utf-8"
            )
            (target / "index.jsx").write_text(
                "<View className='demo'><Card /></View>\n", encoding="utf-8"
            )
            (component / "index.jsx").write_text(
                "<View className='card'>卡片</View>\n", encoding="utf-8"
            )
            (component / "index.scss").write_text(
                ".card { height: 56PX; }\n", encoding="utf-8"
            )
            analysis = {
                "view_tree": {"roots": [{
                    "id": "ui.Card", "children": [], "conditions": [],
                    "content_inputs": [{"kind": "text", "expression": "卡片"}],
                }]},
                "visual_constraints": [{
                    "id": "visual.ui.Card.height", "constraint": "height",
                    "expression": "height(56f)",
                }],
            }
            matrix = {"rows": [{
                "source_id": "ui.Card", "kind": "node",
                "target_file": "src/package-demo/components/card/index.jsx",
                "target_locator": "className='card'",
                "content": [{"target_expression": "卡片"}],
            }, {
                "source_id": "visual.ui.Card.height",
                "target_file": "src/package-demo/components/card/index.scss",
                "target_locator": ".card", "target_property": "height",
                "target_value": "56PX", "conversion": "identity",
                "render_channel": "scss-uppercase-px",
            }, {
                "source_id": "demo.host", "kind": "node",
                "target_file": "index.jsx", "target_locator": "className='demo'",
            }]}
            analysis_path = temp / "analysis.json"
            matrix_path = temp / "matrix.json"
            output = temp / "validation.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
            passed = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

    def test_target_build_app_graph_contains_only_requested_page(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        config = json.loads(module.app_config(
            Path("package-demo/pages/button/index.jsx"), "page"
        ))
        self.assertEqual(config["pages"], ["__kuikly_target__/index"])
        self.assertEqual(config["subPackages"], [{
            "root": "package-demo", "pages": ["pages/button/index"],
        }])

    def test_target_build_copies_target_root_instead_of_symlinking_source(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-copy-") as temp_value:
            temp = Path(temp_value)
            miniapp = temp / "miniapp"
            project = temp / "project"
            entry = miniapp / "src/package-demo/pages/button/index.jsx"
            entry.parent.mkdir(parents=True)
            project.mkdir()
            entry.write_text("export default class ButtonPage {}\n", encoding="utf-8")

            module.prepare_project(project, miniapp, entry, "page")

            staged_root = project / "src/package-demo"
            staged_entry = staged_root / "pages/button/index.jsx"
            self.assertTrue(staged_root.is_dir())
            self.assertFalse(staged_root.is_symlink())
            self.assertEqual(staged_entry.read_text(encoding="utf-8"), entry.read_text(encoding="utf-8"))

    def test_target_build_rejects_missing_reachable_component_wxml(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build_graph", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-graph-") as temp_value:
            root = Path(temp_value)
            page = root / "package-demo/pages/popover/index"
            host = root / "package-demo/components/popover/host"
            page.parent.mkdir(parents=True)
            host.parent.mkdir(parents=True)
            for base in (page, host):
                Path(f"{base}.js").write_text("Component({})\n", encoding="utf-8")
                Path(f"{base}.json").write_text("{}\n", encoding="utf-8")
            Path(f"{page}.json").write_text(json.dumps({
                "usingComponents": {"pop-over-host": "../../components/popover/host"},
            }), encoding="utf-8")
            Path(f"{page}.wxml").write_text("<pop-over-host />\n", encoding="utf-8")

            checks, failures = module.verify_component_graph(root, page)
            self.assertTrue(checks)
            self.assertTrue(any(str(host) + ".wxml" in item for item in failures))

    def test_target_build_rejects_registered_component_without_rendered_tag(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build_tag", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-tag-") as temp_value:
            root = Path(temp_value)
            page = root / "pages/demo/index"
            child = root / "components/card/index"
            page.parent.mkdir(parents=True)
            child.parent.mkdir(parents=True)
            for base in (page, child):
                Path(f"{base}.js").write_text("Component({})\n", encoding="utf-8")
                Path(f"{base}.json").write_text("{}\n", encoding="utf-8")
                Path(f"{base}.wxml").write_text("<view />\n", encoding="utf-8")
            Path(f"{page}.json").write_text(json.dumps({
                "usingComponents": {"business-card": "../../components/card/index"},
            }), encoding="utf-8")

            _, failures = module.verify_component_graph(root, page)
            self.assertTrue(any("<business-card>" in item for item in failures))

    def test_target_build_rejects_child_styles_trapped_in_parent_component_wxss(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build_style_scope", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-style-scope-") as temp_value:
            root = Path(temp_value)
            parent = root / "components/popover/index"
            child = root / "components/popover/content/index"
            parent.parent.mkdir(parents=True)
            child.parent.mkdir(parents=True)
            for base in (parent, child):
                Path(f"{base}.js").write_text("Component({})\n", encoding="utf-8")
                Path(f"{base}.json").write_text(
                    json.dumps({"component": True}), encoding="utf-8"
                )
            Path(f"{parent}.json").write_text(json.dumps({
                "component": True,
                "usingComponents": {"popover-content": "./content/index"},
            }), encoding="utf-8")
            Path(f"{parent}.wxml").write_text("<popover-content />\n", encoding="utf-8")
            Path(f"{parent}.wxss").write_text(
                ".popover-content__text{color:#fff}\n", encoding="utf-8"
            )
            Path(f"{child}.wxml").write_text(
                '<view class="popover-content__text" />\n', encoding="utf-8"
            )

            _, failures = module.verify_component_graph(root, parent)
            self.assertTrue(any("defined only in parent" in item for item in failures))

            Path(f"{child}.wxss").write_text(
                ".popover-content__text{color:#fff}\n", encoding="utf-8"
            )
            _, repaired_failures = module.verify_component_graph(root, parent)
            self.assertFalse(repaired_failures)

    def test_target_build_promotes_taro_render_scope_warning_to_failure(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build_warning", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        warning = (
            "在形如以 render 开头的 renderBuildHeader() 类函数中，"
            "请先把 this.props 解构出来才进行使用。"
        )
        self.assertEqual(module.taro_compile_warnings(warning), [warning])
        self.assertEqual(module.taro_compile_warnings("编译成功"), [])

    def test_target_build_rejects_non_ascii_wxss_selector(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_build_wxss", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-wxss-") as temp_value:
            base = Path(temp_value) / "components/todo/index"
            base.parent.mkdir(parents=True)
            Path(f"{base}.wxss").write_text(
                ".todo-tag.tag-任务{color:#722ed1}\n", encoding="utf-8"
            )
            failures = module.wxss_syntax_safety(base)
            self.assertTrue(any("non-ASCII selector" in item for item in failures))

            Path(f"{base}.wxss").write_text(
                ".todo-tag.is-task{color:#722ed1}\n", encoding="utf-8"
            )
            self.assertEqual(module.wxss_syntax_safety(base), [])

    def test_target_build_runs_wxml_directive_validator_for_reachable_graph(self):
        module = self.load_script_module("targeted_taro_build.py")
        with tempfile.TemporaryDirectory(prefix="target-build-wxml-safety-") as temp_value:
            base = Path(temp_value) / "components/workbench-main/index"
            base.parent.mkdir(parents=True)
            Path(f"{base}.wxml").write_text(
                '<block wx:if="{{typeof pageStore.hasModule !== \'function\'}}"></block>\n',
                encoding="utf-8",
            )
            failures = module.compiled_wxml_safety([{"component": str(base)}])
            self.assertTrue(any("JavaScript-only keyword `typeof`" in item for item in failures))

            Path(f"{base}.wxml").write_text(
                '<block wx:if="{{showLoginError}}"></block>\n', encoding="utf-8"
            )
            self.assertEqual(
                module.compiled_wxml_safety([{"component": str(base)}]), []
            )

    def test_ui_matrix_requires_product_evidence_for_accepted_difference(self):
        with tempfile.TemporaryDirectory(prefix="accepted-difference-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            miniapp = temp / "miniapp"
            target.mkdir()
            (miniapp / "config").mkdir(parents=True)
            (miniapp / "config/index.js").write_text(
                "module.exports = { designWidth: 750 };\n", encoding="utf-8"
            )
            (target / "index.jsx").write_text(
                "const card = <View className='card' />;\n", encoding="utf-8"
            )
            analysis = {
                "view_tree": {"roots": [{
                    "id": "ui.Card", "children": [], "conditions": [],
                    "content_inputs": [], "attr_inputs": [],
                }]},
                "visual_constraints": [{
                    "id": "visual.ui.Card.borderRadius",
                    "constraint": "borderRadius", "expression": "borderRadius(8f)",
                }],
            }
            rows = [{
                "source_id": "ui.Card", "kind": "node",
                "target_file": "index.jsx", "target_locator": "className='card'",
            }, {
                "source_id": "visual.ui.Card.borderRadius",
                "target_file": "index.jsx", "target_locator": "className='card'",
                "target_expression": "className='card'",
                "conversion": "accepted-difference", "rationale": "platform adaptation",
            }]
            analysis_path = temp / "analysis.json"
            matrix_path = temp / "matrix.json"
            output = temp / "output.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            matrix_path.write_text(json.dumps({"rows": rows}), encoding="utf-8")
            rejected = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertNotEqual(rejected.returncode, 0)

            rows[1].update({
                "accepted_by": "product-owner",
                "acceptance_evidence": "UX-123 approved comparison",
                "impact": "rounded corner intentionally omitted on this platform",
            })
            matrix_path.write_text(json.dumps({"rows": rows}), encoding="utf-8")
            accepted = self.run_script_raw(
                "validate_ui_source_target_matrix.py",
                "--source-analysis", analysis_path, "--matrix", matrix_path,
                "--target", target, "--miniapp-root", miniapp,
                "--output", output, "--strict",
            )
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)

    def test_parity_accepts_passed_static_ui_matrix_without_screenshot(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-static-parity-") as temp_value:
            temp = Path(temp_value)
            report = {
                "parity_validation": {
                    "ui": {"status": "pass", "gaps": [], "evidence": ["source matrix"]},
                    "interaction": {
                        "status": "pending-runtime",
                        "gaps": [],
                        "evidence": ["static source contract passed; runtime unavailable"],
                    },
                    "component": {
                        "status": "pass",
                        "gaps": [],
                        "missing": [],
                        "evidence": ["component graph"],
                    },
                    "self_heal_log": [],
                }
            }
            validation = {
                "passed": True,
                "evidence_mode": "source-target-static",
                "summary": {"ui_nodes": 1, "visual_constraints": 1},
            }
            report_path = temp / "report.json"
            validation_path = temp / "ui-validation.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            validation_path.write_text(json.dumps(validation), encoding="utf-8")
            result = self.run_script_raw(
                "parity_three_step_check.py",
                "--report", report_path,
                "--ui-static-validation", validation_path,
                "--strict",
                "--allow-pending-runtime",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_gate_c_runtime_unavailable_reports_static_only(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-static-gate-c-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            compiled = temp / "compiled"
            target.mkdir()
            compiled.mkdir()
            (target / "index.jsx").write_text(
                """// Kuikly 来源：测试页面
import Taro from '@tarojs/taro'
import { View } from '@tarojs/components'

export default function SamplePage() {
  return <View className='row'>好友</View>
}
""",
                encoding="utf-8",
            )
            (target / "index.scss").write_text(
                ".row { height: 56PX; }\n", encoding="utf-8"
            )
            analysis = {
                "delivery": {"features": []},
                "view_tree": {
                    "roots": [{
                        "id": "ui.Sample.1",
                        "children": [],
                        "conditions": [],
                        "content_inputs": [{"kind": "text", "expression": '"好友"'}],
                    }]
                },
                "visual_constraints": [{
                    "id": "visual.ui.Sample.1.height.2",
                    "constraint": "height",
                    "expression": "height(56f)",
                }],
            }
            mapping = {
                "mapping_inventory": [{
                    "source_id": "visual.height",
                    "category": "visual",
                    "status": "implemented",
                    "target": "index.scss:.row height",
                    "target_evidence": ["index.scss:.row height=56PX"],
                }],
                "parity_validation": {
                    "ui": {"status": "pass", "gaps": [], "evidence": ["source matrix"]},
                    "interaction": {
                        "status": "pending-runtime",
                        "gaps": [],
                        "evidence": ["runtime unavailable"],
                    },
                    "component": {
                        "status": "pass",
                        "gaps": [],
                        "missing": [],
                        "evidence": ["component graph"],
                    },
                    "self_heal_log": [],
                },
                "verification": {
                    "build_weapp": "passed",
                    "compiled_page_js_non_empty": "passed",
                    "compiled_page_wxml_non_empty": "passed",
                    "taro2_render_scope": "passed",
                    "compiled_wxml_bindings": "passed",
                    "compiled_component_graph": "passed",
                    "loading_settles_all_branches": "passed",
                },
            }
            matrix = {
                "rows": [
                    {
                        "source_id": "ui.Sample.1",
                        "target_file": "index.jsx",
                        "target_locator": "className='row'",
                        "content": [{"target_expression": "好友"}],
                    },
                    {
                        "source_id": "visual.ui.Sample.1.height.2",
                        "target_file": "index.scss",
                        "target_locator": ".row",
                        "target_property": "height",
                        "target_value": "56PX",
                        "conversion": "identity",
                        "render_channel": "scss-uppercase-px",
                    },
                ]
            }
            documents = {
                "analysis.json": analysis,
                "mapping.json": mapping,
                "inventory.json": {"components": []},
                "coverage.json": {"passed": True, "summary": {}},
                "matrix.json": matrix,
                "interactions.json": {"interactions": []},
            }
            for name, value in documents.items():
                (temp / name).write_text(json.dumps(value), encoding="utf-8")
            (compiled / "index.wxml").write_text("<view>好友</view>\n", encoding="utf-8")
            self.write_build_evidence(
                temp / "build-evidence.json",
                temp,
                [target / "index.jsx", target / "index.scss"],
                [compiled / "index.wxml"],
            )
            gate_args = (
                "enforce_delivery_gates.py",
                "--source-analysis", temp / "analysis.json",
                "--mapping", temp / "mapping.json",
                "--component-inventory", temp / "inventory.json",
                "--component-coverage", temp / "coverage.json",
                "--ui-matrix", temp / "matrix.json",
                "--interaction-contracts", temp / "interactions.json",
                "--miniapp-root", MINIAPP_ROOT,
                "--build-evidence", temp / "build-evidence.json",
                "--target", target,
                "--compiled-target", compiled,
                "--report-out", temp / "gate-c.json",
                "--runtime-unavailable",
            )
            result = self.run_script_raw(*gate_args)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertLess(len(result.stdout), 4096)
            gate = json.loads((temp / "gate-c.json").read_text(encoding="utf-8"))
            self.assertTrue(gate["passed"])
            self.assertEqual(gate["validation_scope"], "static-only")
            self.assertTrue(gate["runtime_pending"])
            self.assertTrue(gate["runtime_required"])
            self.assertNotIn("validator_evidence", gate)
            self.assertIn("validator_evidence_dir", gate)
            manifest = json.loads(
                (temp / "validation-manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                manifest["checks"]["interaction_runtime"]["status"],
                "pending-runtime",
            )
            second = self.run_script_raw(*gate_args)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            reused = json.loads((temp / "gate-c.json").read_text())["validator_reuse"]
            self.assertTrue(reused["pre_delivery_source"])
            self.assertTrue(reused["ui_source_target"])
            self.assertFalse(reused["parity_three_step"])

    def test_render_scope_requires_default_for_object_props(self):
        with tempfile.TemporaryDirectory(prefix="taro-object-prop-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                """export default class Row {
  render() {
    const { item } = this.props
    return <View>{item.title}</View>
  }
}
""",
                encoding="utf-8",
            )
            good.write_text(
                """export default class Row {
  render() {
    const { item = {} } = this.props
    return <View>{item.title}</View>
  }
}
""",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_render_scope.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("without a destructuring default", bad_result.stdout)
            good_result = self.run_script_raw("validate_taro2_render_scope.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout)

    def test_render_scope_rejects_whole_state_alias_that_compiles_circular_data(self):
        with tempfile.TemporaryDirectory(prefix="taro-circular-state-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                """export default class Page {
  render() {
    const state = this.state
    return <View>{state.loading ? 'loading' : state.title}</View>
  }
}
""",
                encoding="utf-8",
            )
            good.write_text(
                """export default class Page {
  render() {
    const { loading, title } = this.state
    return <View>{loading ? 'loading' : title}</View>
  }
}
""",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_render_scope.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("circular page-data object", bad_result.stdout)
            good_result = self.run_script_raw("validate_taro2_render_scope.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout)

    def test_compiled_wxml_validator_rejects_empty_generated_event_handler(self):
        with tempfile.TemporaryDirectory(prefix="taro-empty-handler-") as temp_value:
            temp = Path(temp_value)
            wxml = temp / "index.wxml"
            compiled_js = temp / "index.js"
            wxml.write_text(
                '<view bindtap="anonymousFunc0">打开</view>\n',
                encoding="utf-8",
            )
            compiled_js.write_text(
                '"key":"anonymousFunc0","value":function anonymousFunc0(t){}',
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_wxml_bindings.py", wxml)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("compile to an empty function", result.stdout + result.stderr)

            compiled_js.write_text(
                '"key":"anonymousFunc0","value":function anonymousFunc0(t){this.open(t)}',
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_wxml_bindings.py", wxml)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_compiled_wxml_validator_rejects_temporary_self_reference(self):
        with tempfile.TemporaryDirectory(prefix="taro-temp-self-reference-") as temp_value:
            temp = Path(temp_value)
            wxml = temp / "index.wxml"
            compiled_js = temp / "index.js"
            wxml.write_text('<view>{{anonymousState__temp11}}</view>\n', encoding="utf-8")
            compiled_js.write_text(
                'Object.assign(this.__state,{"anonymousState__temp11":anonymousState__temp11})',
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_wxml_bindings.py", wxml)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("undefined temporary value", result.stdout + result.stderr)

    def test_compiled_wxml_validator_rejects_tag_inside_attribute(self):
        with tempfile.TemporaryDirectory(prefix="taro-tag-in-attribute-") as temp_value:
            wxml = Path(temp_value) / "index.wxml"
            wxml.write_text(
                '<block wx:if="{{<block><view></view></block>}}"></block>\n',
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_wxml_bindings.py", wxml)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("tag inside an attribute", result.stdout + result.stderr)

    def test_compiled_wxml_validator_rejects_fallback_member_directive(self):
        with tempfile.TemporaryDirectory(prefix="taro-wxml-condition-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.wxml"
            bad_call = temp / "bad-call.wxml"
            bad_keyword = temp / "bad-keyword.wxml"
            good = temp / "good.wxml"
            bad.write_text(
                '<block wx:if="{{(sources || []).length}}"></block>\n'
                '<block wx:elif="{{(tips || {}).notice}}"></block>\n',
                encoding="utf-8",
            )
            bad_call.write_text(
                '<block wx:if="{{hasSources(sources)}}"></block>\n',
                encoding="utf-8",
            )
            bad_keyword.write_text(
                '<block wx:if="{{typeof pageStore.hasModule !== \'function\' '
                '|| pageStore.loginExpired}}"></block>\n',
                encoding="utf-8",
            )
            good.write_text(
                '<block wx:if="{{hasSources}}"></block>\n'
                '<block wx:elif="{{isMiniSide || isSide}}"></block>\n'
                '<block wx:if="{{label === \'hasSources(\'}}"></block>\n',
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_wxml_bindings.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("fallback/member evaluation", bad_result.stdout + bad_result.stderr)
            bad_call_result = self.run_script_raw(
                "validate_taro2_wxml_bindings.py", bad_call
            )
            self.assertNotEqual(bad_call_result.returncode, 0)
            self.assertIn("WXML directives must consume", bad_call_result.stdout + bad_call_result.stderr)
            bad_keyword_result = self.run_script_raw(
                "validate_taro2_wxml_bindings.py", bad_keyword
            )
            self.assertNotEqual(bad_keyword_result.returncode, 0)
            self.assertIn(
                "JavaScript-only keyword `typeof`",
                bad_keyword_result.stdout + bad_keyword_result.stderr,
            )
            good_result = self.run_script_raw("validate_taro2_wxml_bindings.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout + good_result.stderr)

    def test_render_scope_rejects_fallback_member_condition(self):
        with tempfile.TemporaryDirectory(prefix="taro-render-condition-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                "export default class Page { render() { const { sources } = this.props; "
                "return <View>{(sources || []).length ? <Text>有数据</Text> : null}</View> } }\n",
                encoding="utf-8",
            )
            good.write_text(
                "export default class Page { render() { const { sources: rawSources = [] } = this.props; "
                "const sources = rawSources.slice ? rawSources.slice() : []; "
                "const hasSources = sources.length > 0; "
                "return <View>{hasSources ? <Text>有数据</Text> : null}</View> } }\n",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_render_scope.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("fallback literal followed by member access", bad_result.stdout)
            good_result = self.run_script_raw("validate_taro2_render_scope.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout)

    def test_render_scope_rejects_javascript_only_jsx_control_and_store_helper(self):
        with tempfile.TemporaryDirectory(prefix="taro-render-typeof-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                "export default class WorkbenchMain { "
                "renderWorkbench(pageStore) { return <View>{pageStore.refreshing && <Text />}</View> } "
                "render() { const { pageStore = {} } = this.props; "
                "if (typeof pageStore.hasModule !== 'function' || pageStore.loginExpired) "
                "return <LoginErrorPage />; return this.renderWorkbench(pageStore) } }\n",
                encoding="utf-8",
            )
            good.write_text(
                "export default class WorkbenchMain { "
                "renderWorkbench(refreshing) { return <View>{refreshing && <Text />}</View> } "
                "render() { const { pageStore = {} } = this.props; "
                "const canCheckModule = typeof pageStore.hasModule === 'function'; "
                "const loginExpired = !!pageStore.loginExpired; "
                "const showLoginError = !canCheckModule || loginExpired; "
                "const refreshing = !!pageStore.refreshing; "
                "if (showLoginError) return <LoginErrorPage />; "
                "return this.renderWorkbench(refreshing) } }\n",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_render_scope.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("JavaScript-only operator", bad_result.stdout)
            self.assertIn("whole Store object", bad_result.stdout)
            good_result = self.run_script_raw("validate_taro2_render_scope.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout)

    def test_babel_scan_rejects_javascript_runtime_logic_that_controls_jsx(self):
        module = self.load_script_module("validate_pre_delivery.py")
        with tempfile.TemporaryDirectory(prefix="taro-template-ast-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                "export default function render(pageStore) { "
                "if (typeof pageStore.hasModule !== 'function' || pageStore.loginExpired) "
                "return <LoginErrorPage />; return <View /> }\n",
                encoding="utf-8",
            )
            good.write_text(
                "export default function render(pageStore) { "
                "const canCheckModule = typeof pageStore.hasModule === 'function'; "
                "const loginExpired = !!pageStore.loginExpired; "
                "const showLoginError = !canCheckModule || loginExpired; "
                "if (showLoginError) return <LoginErrorPage />; return <View /> }\n",
                encoding="utf-8",
            )
            bad_errors = []
            module.babel_scan(MINIAPP_ROOT, [bad], bad_errors)
            self.assertTrue(any("JavaScript-only unary operator typeof" in item for item in bad_errors))
            self.assertTrue(any("whole Store member read" in item for item in bad_errors))
            good_errors = []
            module.babel_scan(MINIAPP_ROOT, [good], good_errors)
            self.assertEqual(good_errors, [])

    def test_render_scope_rejects_early_jsx_return_before_map(self):
        with tempfile.TemporaryDirectory(prefix="taro-null-wfor-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                """export default class Page {
  renderHeader = () => {
    const { searching, cells } = this.state
    if (searching) return <View />
    return <View>{cells.map((cell) => <Text>{cell.title}</Text>)}</View>
  }
}
""",
                encoding="utf-8",
            )
            good.write_text(
                """export default class Page {
  renderHeader = () => {
    const { cells } = this.state
    return <View>{cells.map((cell) => <Text>{cell.title}</Text>)}</View>
  }
}
""",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_render_scope.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("hasOwnProperty of null", bad_result.stdout)
            good_result = self.run_script_raw("validate_taro2_render_scope.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stdout)

    def test_pre_delivery_eslint_rejects_errors_and_warnings(self):
        spec = importlib.util.spec_from_file_location(
            "validate_pre_delivery", SCRIPTS / "validate_pre_delivery.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="taro-eslint-") as temp_value:
            root = Path(temp_value)
            source = root / "src/page/index.jsx"
            eslint = root / "node_modules/.bin/eslint"
            source.parent.mkdir(parents=True)
            eslint.parent.mkdir(parents=True)
            (root / ".eslintrc").write_text("{}", encoding="utf-8")
            source.write_text("export default () => <View />", encoding="utf-8")
            eslint.write_text(
                """#!/usr/bin/env python3
import json
import sys
print(json.dumps([{
    "filePath": sys.argv[-1],
    "errorCount": 1,
    "warningCount": 1,
    "messages": [
        {"severity": 2, "line": 1, "column": 1, "ruleId": "react/no-multi-comp", "message": "one component"},
        {"severity": 1, "line": 1, "column": 2, "ruleId": "react/no-array-index-key", "message": "unstable key"}
    ]
}]))
sys.exit(1)
""",
                encoding="utf-8",
            )
            eslint.chmod(0o755)
            errors = []
            result = module.validate_eslint(root, [source], errors)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["errors"], 1)
            self.assertEqual(result["warnings"], 1)
            self.assertTrue(any("react/no-multi-comp" in item for item in errors))
            self.assertTrue(any("react/no-array-index-key" in item for item in errors))

    def test_pre_delivery_eslint_applies_safe_fixes_before_recheck(self):
        spec = importlib.util.spec_from_file_location(
            "validate_pre_delivery_autofix", SCRIPTS / "validate_pre_delivery.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="taro-eslint-fix-") as temp_value:
            root = Path(temp_value)
            source = root / "src/page/index.jsx"
            eslint = root / "node_modules/.bin/eslint"
            source.parent.mkdir(parents=True)
            eslint.parent.mkdir(parents=True)
            (root / ".eslintrc").write_text("{}", encoding="utf-8")
            source.write_text('export default () => <View title="x" />', encoding="utf-8")
            eslint.write_text(
                """#!/usr/bin/env python3
import json
import pathlib
import sys
source = pathlib.Path(sys.argv[-1])
if "--fix" in sys.argv:
    source.write_text(source.read_text().replace('title="x"', "title='x'"))
print(json.dumps([{
    "filePath": str(source),
    "errorCount": 0,
    "warningCount": 0,
    "messages": []
}]))
""",
                encoding="utf-8",
            )
            eslint.chmod(0o755)
            errors = []
            result = module.validate_eslint(root, [source], errors)
            self.assertEqual(result["status"], "passed")
            self.assertTrue(result["autofix_attempted"])
            self.assertIn("title='x'", source.read_text(encoding="utf-8"))
            self.assertEqual(errors, [])

    def test_pre_delivery_scans_final_source_after_eslint_fix(self):
        source = (SCRIPTS / "validate_pre_delivery.py").read_text(encoding="utf-8")
        eslint_call = source.index("eslint_result = validate_eslint")
        babel_call = source.index("metadata = babel_scan", eslint_call)
        self.assertLess(eslint_call, babel_call)

    def test_pre_delivery_rejects_non_ascii_style_identifier(self):
        spec = importlib.util.spec_from_file_location(
            "validate_pre_delivery_style", SCRIPTS / "validate_pre_delivery.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="pre-delivery-style-") as temp_value:
            root = Path(temp_value)
            target = root / "src/pages/todo"
            target.mkdir(parents=True)
            style = target / "index.scss"
            style.write_text(".todo-tag.tag-任务 { color: #722ed1; }\n", encoding="utf-8")
            errors = []
            module.validate_style_encoding_and_selectors(root, [target], errors)
            self.assertTrue(any("Non-ASCII CSS class/id" in item for item in errors))

            style.write_text(".todo-tag.is-task { color: #722ed1; }\n", encoding="utf-8")
            repaired_errors = []
            module.validate_style_encoding_and_selectors(root, [target], repaired_errors)
            self.assertEqual(repaired_errors, [])

    def test_generator_has_no_generation_gate_bypass(self):
        result = self.run_script_raw(
            "generate_miniapp_page.py",
            "--source", "source.kt",
            "--analysis", "analysis.json",
            "--miniapp-root", MINIAPP_ROOT,
            "--skip-generation-gates",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unrecognized arguments: --skip-generation-gates", result.stderr)

    def test_pipeline_pauses_for_codex_and_resumes_without_repeating_prepare(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-pipeline-") as temp_value:
            temp = Path(temp_value)
            counter = temp / "prepare-count.txt"
            implementation = temp / "index.jsx"
            config = {
                "scope": "partial",
                "partial_reason": "unit test for resume behavior",
                "work_dir": str(temp),
                "stages": [
                    {
                        "id": "prepare",
                        "command": [
                            sys.executable,
                            "-c",
                            (
                                "from pathlib import Path; "
                                f"p=Path({str(counter)!r}); "
                                "p.write_text(str(int(p.read_text()) + 1) if p.exists() else '1')"
                            ),
                        ],
                        "outputs": [str(counter)],
                    },
                    {
                        "id": "implementation",
                        "manual": True,
                        "outputs": [str(implementation)],
                    },
                ],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            first = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(first.returncode, 2)
            state = json.loads((temp / "pipeline-state.json").read_text())
            self.assertEqual(state["resume_from"], "implementation")
            implementation.write_text("export default null\n", encoding="utf-8")
            second = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(counter.read_text(), "1")
            state = json.loads((temp / "pipeline-state.json").read_text())
            self.assertEqual(state["stages"]["prepare"]["resume"], "reused")

    def test_supervisor_builds_parallel_task_graph_from_analysis(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-task-graph-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"event.item_{index}",
                    "delivery_tier": "required",
                    "category": "event",
                }
                for index in range(12)
            ]
            (temp / "source-analysis.refined.json").write_text(
                json.dumps({"delivery": {"features": features}}),
                encoding="utf-8",
            )
            (temp / "analysis.json").write_text(
                json.dumps({
                    "coverage": {
                        "entry_reachable_source_files": [
                            f"/source/File{index}.kt" for index in range(8)
                        ]
                    }
                }),
                encoding="utf-8",
            )
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": [{"source_id": "component.card"}]}),
                encoding="utf-8",
            )
            target = temp / "target"
            result = self.run_script_raw(
                "conversion_supervisor.py",
                "plan", "--work-dir", temp, "--target", target,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads((temp / "task-graph.json").read_text())
            self.assertTrue(graph["should_split"])
            self.assertGreaterEqual(graph["recommended_workers"], 2)
            self.assertEqual(
                {item["id"] for item in graph["tasks"]},
                {"target-reuse", "mapping", "interactions", "ui-components"},
            )
            self.assertTrue(all(item["mode"] == "agent-readonly" for item in graph["tasks"]))
            self.assertTrue(all(str(target.resolve()) in item["forbidden_writes"] for item in graph["tasks"]))
            resume = json.loads((temp / "stage-resume.json").read_text())
            self.assertEqual(resume["current_stage"], "gate-ab")
            self.assertLessEqual((temp / "stage-resume.json").stat().st_size, 16 * 1024)

    def test_supervisor_reserves_ui_worker_for_l2_multi_region_page(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-ui-task-graph-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"event.item_{index}",
                    "delivery_tier": "required",
                    "category": "event",
                }
                for index in range(4)
            ]
            (temp / "source-analysis.refined.json").write_text(
                json.dumps({
                    "identity": {"source_path": "/source/WorkbenchPage.kt"},
                    "delivery": {"features": features},
                }),
                encoding="utf-8",
            )
            (temp / "analysis.json").write_text(
                json.dumps({
                    "coverage": {"entry_reachable_source_files": ["/source/WorkbenchPage.kt"]}
                }),
                encoding="utf-8",
            )
            components = [
                {
                    "source_id": f"component.workbench.region_{index}",
                    "owner": "WorkbenchMainView",
                    "name": f"Region{index}",
                    "boundary_policy": "preserve",
                    "source_evidence": [{"path": "/source/WorkbenchPage.kt", "line": index * 10}],
                }
                for index in range(1, 4)
            ]
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": components}),
                encoding="utf-8",
            )
            result = self.run_script_raw(
                "conversion_supervisor.py",
                "plan", "--work-dir", temp, "--target", temp / "target",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads((temp / "task-graph.json").read_text())
            self.assertEqual(graph["complexity"], "L2")
            self.assertEqual(
                {item["id"] for item in graph["tasks"]},
                {"target-reuse", "ui-components"},
            )
            self.assertTrue(graph["lightweight_ui"]["required"])
            draft = json.loads((temp / "ui-outline.draft.json").read_text())
            self.assertEqual(len(draft["regions"]), 3)
            ui_task = next(item for item in graph["tasks"] if item["id"] == "ui-components")
            self.assertTrue(ui_task["output_file"].endswith("parallel/ui-components/ui-outline.json"))
            self.assertTrue(any(item.endswith("planning-brief.json") for item in ui_task["inputs"]))
            self.assertFalse(any(item.endswith("kotlin-ast.json") for item in ui_task["inputs"]))
            self.assertLessEqual(ui_task["input_bytes"], 256 * 1024)

    def test_ui_outline_requires_source_review_then_accepts_primary_regions(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-ui-outline-") as temp_value:
            temp = Path(temp_value)
            analysis_path = temp / "analysis.json"
            inventory_path = temp / "inventory.json"
            outline_path = temp / "ui-outline.json"
            analysis_path.write_text(
                json.dumps({"identity": {"source_path": "/source/WorkbenchPage.kt"}}),
                encoding="utf-8",
            )
            inventory_path.write_text(
                json.dumps({
                    "components": [
                        {
                            "source_id": f"component.workbench.region_{index}",
                            "owner": "WorkbenchMainView",
                            "name": name,
                            "boundary_policy": "preserve",
                            "source_evidence": [{
                                "path": "/source/WorkbenchPage.kt",
                                "line": index * 10,
                            }],
                        }
                        for index, name in enumerate(
                            ("Header", "SalesOrder", "CommonApplications"), start=1
                        )
                    ]
                }),
                encoding="utf-8",
            )
            self.run_script(
                "ui_outline.py", "draft",
                "--source-analysis", analysis_path,
                "--component-inventory", inventory_path,
                "--output", outline_path,
            )
            draft_result = self.run_script_raw(
                "ui_outline.py", "validate",
                "--outline", outline_path,
                "--component-inventory", inventory_path,
            )
            self.assertNotEqual(draft_result.returncode, 0)

            outline = json.loads(outline_path.read_text())
            outline["status"] = "reviewed"
            outline["unresolved"] = []
            for region in outline["regions"]:
                region.update({
                    "visibility_condition": "always",
                    "layout_summary": "vertical primary region",
                    "target_strategy": "new-component",
                    "review_status": "reviewed",
                })
            outline_path.write_text(json.dumps(outline), encoding="utf-8")
            reviewed_result = self.run_script_raw(
                "ui_outline.py", "validate",
                "--outline", outline_path,
                "--component-inventory", inventory_path,
                "--report-out", temp / "ui-outline-validation.json",
            )
            self.assertEqual(reviewed_result.returncode, 0, reviewed_result.stderr)
            report = json.loads((temp / "ui-outline-validation.json").read_text())
            self.assertTrue(report["passed"])
            self.assertEqual(report["counts"]["covered_candidates"], 3)

    def test_ui_outline_requires_only_risk_triggered_data_scenarios(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-ui-data-scenarios-") as temp_value:
            temp = Path(temp_value)
            inventory = {
                "components": [
                    {
                        "source_id": f"component.workbench.region_{index}",
                        "owner": "WorkbenchMainView",
                        "name": name,
                        "boundary_policy": "preserve",
                        "source_evidence": [{"path": "/source/Workbench.kt", "line": index}],
                    }
                    for index, name in enumerate(("Header", "CommonApps"), start=1)
                ]
            }
            outline = {
                "schema_version": "1.0-light",
                "status": "reviewed",
                "unresolved": [],
                "regions": [],
                "candidate_dispositions": [],
            }
            for index, component in enumerate(inventory["components"], start=1):
                outline["regions"].append({
                    "region_id": component["name"].lower(),
                    "order": index,
                    "source_ids": [component["source_id"]],
                    "visibility_condition": "always",
                    "layout_summary": "primary region",
                    "target_strategy": "new-component",
                    "data_sources": [],
                    "data_scenarios": [],
                    "assets": [],
                    "visible_copy": [],
                    "source_evidence": component["source_evidence"],
                    "review_status": "reviewed",
                })
            inventory_path = temp / "inventory.json"
            outline_path = temp / "outline.json"
            inventory_path.write_text(json.dumps(inventory), encoding="utf-8")
            outline_path.write_text(json.dumps(outline), encoding="utf-8")
            static_result = self.run_script_raw(
                "ui_outline.py", "validate", "--outline", outline_path,
                "--component-inventory", inventory_path,
            )
            self.assertEqual(static_result.returncode, 0, static_result.stdout)

            common = outline["regions"][1]
            common["data_sources"] = [{
                "name": "commonApps",
                "source_shape": "observable-list",
                "target_shapes": ["array", "observable-array-like", "serialized-json"],
                "normalization": "normalize once at Store boundary",
            }]
            outline_path.write_text(json.dumps(outline), encoding="utf-8")
            missing = self.run_script_raw(
                "ui_outline.py", "validate", "--outline", outline_path,
                "--component-inventory", inventory_path,
            )
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("observable-array-like", missing.stdout)
            self.assertIn("malformed", missing.stdout)

            common["data_scenarios"] = [
                {
                    "name": name,
                    "expected_visibility": "region remains visible",
                    "expected_content": "source-equivalent fallback or items",
                }
                for name in (
                    "empty", "populated", "observable-array-like",
                    "serialized-json", "malformed",
                )
            ]
            outline_path.write_text(json.dumps(outline), encoding="utf-8")
            passed = self.run_script_raw(
                "ui_outline.py", "validate", "--outline", outline_path,
                "--component-inventory", inventory_path,
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)

    def test_static_demo_uses_shallow_contract_collection(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-static-demo-") as temp_value:
            temp = Path(temp_value)
            demo_dir = temp / "src" / "demos"
            core_dir = temp / "src" / "core"
            deep_dir = temp / "src" / "deep"
            demo_dir.mkdir(parents=True)
            core_dir.mkdir(parents=True)
            deep_dir.mkdir(parents=True)
            source = demo_dir / "CellPage.kt"
            source.write_text(
                "package demos\n"
                "import core.BasePager\n"
                "import core.Cell\n"
                "@Page(\"CellDemo\")\n"
                "class CellPage : BasePager() {\n"
                "  fun body(): ViewBuilder = {\n"
                "    Cell { acquireModule<RouterModule>(RouterModule.MODULE_NAME).closePage() }\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            (core_dir / "BasePager.kt").write_text(
                "package core\nimport deep.Module\nclass BasePager\n",
                encoding="utf-8",
            )
            (core_dir / "Cell.kt").write_text(
                "package core\nclass Cell\n",
                encoding="utf-8",
            )
            (deep_dir / "Module.kt").write_text(
                "package deep\nclass Module\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
                "--no-auto-escalate",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text())
            self.assertEqual(analysis["page_profile"]["kind"], "static-component-demo")
            self.assertEqual(
                analysis["page_profile"]["evidence"]["navigation_calls"],
                ["closePage"],
            )
            reachable = {
                Path(item["path"]).name
                for item in analysis["entry_reachable_source_files"]
            }
            self.assertEqual(reachable, {"CellPage.kt", "BasePager.kt", "Cell.kt"})
            self.assertNotIn("Module.kt", reachable)
            self.assertFalse(analysis["coverage"]["included_feature_files"])

            semantic_path = temp / "source-analysis.json"
            semantic_result = self.run_script_raw(
                "analyze_source_semantics.py",
                "--analysis", output,
                "--output", semantic_path,
            )
            self.assertEqual(semantic_result.returncode, 0, semantic_result.stderr)
            semantic = json.loads(semantic_path.read_text(encoding="utf-8"))
            close_route = next(item for item in semantic["routes"] if item["helper"] == "closePage")
            self.assertEqual(close_route["destination"], "current-page-stack")
            self.assertEqual(close_route["navigation_mode"], "navigateBack")
            router_module = next(
                item for item in semantic["platform_capabilities"]
                if item["name"] == "RouterModule"
            )
            self.assertEqual(router_module["method"], "closePage")
            self.assertEqual(router_module["platform_difference"], "map to Taro.navigateBack")
            unresolved_ids = {item["id"] for item in semantic["unresolved"]}
            self.assertNotIn(close_route["id"], unresolved_ids)
            self.assertNotIn(router_module["id"], unresolved_ids)

    def test_component_collector_defaults_are_bounded_and_import_aware(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-component-collector-") as temp_value:
            temp = Path(temp_value)
            component = temp / "component"
            business = temp / "business"
            component.mkdir()
            business.mkdir()
            source = component / "EntryView.kt"
            source.write_text(
                "package component\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "import com.tencent.kuikly.core.module.Module\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>() {\n"
                "  val frameworkModule: Module? = null\n"
                "  fun body() { localHelper() }\n"
                "}\n"
                "class EntryAttr\n"
                "class EntryEvent\n",
                encoding="utf-8",
            )
            (component / "LocalHelper.kt").write_text(
                "package component\nfun localHelper() = Unit\n", encoding="utf-8"
            )
            (business / "Workbench.kt").write_text(
                "package business\nclass Workbench { class Module }\n",
                encoding="utf-8",
            )
            (business / "ForeignCallable.kt").write_text(
                "package business\nfun unrelatedCall() = Unit\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            coverage = analysis["coverage"]
            self.assertEqual(coverage["requested_max_depth"], 3)
            self.assertEqual(coverage["requested_max_external_depth"], 1)
            self.assertEqual(coverage["requested_max_files"], 40)
            self.assertFalse(coverage["auto_escalate"])
            reachable = {
                Path(item["path"]).name
                for item in analysis["entry_reachable_source_files"]
            }
            self.assertEqual(reachable, {"EntryView.kt", "LocalHelper.kt"})
            self.assertNotIn("Workbench.kt", reachable)
            self.assertFalse(any(
                edge.get("symbol") == "Module" and edge.get("to")
                for edge in analysis["dependency_graph"]["edges"]
            ))

    def test_collector_does_not_resolve_unique_cross_package_callable_without_import(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-callable-edge-") as temp_value:
            temp = Path(temp_value)
            entry_dir = temp / "entry"
            other_dir = temp / "other"
            entry_dir.mkdir()
            other_dir.mkdir()
            source = entry_dir / "EntryView.kt"
            source.write_text(
                "package entry\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>() {\n"
                "  fun body() { uniqueForeignHelper() }\n"
                "}\nclass EntryAttr\nclass EntryEvent\n",
                encoding="utf-8",
            )
            (other_dir / "Foreign.kt").write_text(
                "package other\nfun uniqueForeignHelper() = Unit\n", encoding="utf-8"
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            reachable = {
                Path(item["path"]).name
                for item in analysis["entry_reachable_source_files"]
            }
            self.assertEqual(reachable, {"EntryView.kt"})

    def test_component_contract_boundaries_require_explicit_review(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-contract-boundary-") as temp_value:
            temp = Path(temp_value)
            component = temp / "component"
            shared = temp / "shared"
            consumer = temp / "consumer"
            component.mkdir()
            shared.mkdir()
            consumer.mkdir()
            source = component / "EntryView.kt"
            source.write_text(
                "package component\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "import shared.ForeignConfig\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>() {\n"
                "  val config: ForeignConfig? = null\n"
                "}\nclass EntryAttr\nclass EntryEvent\n",
                encoding="utf-8",
            )
            (shared / "ForeignConfig.kt").write_text(
                "package shared\nclass ForeignConfig\n", encoding="utf-8"
            )
            (consumer / "Caller.kt").write_text(
                "package consumer\nimport component.EntryView\nfun useEntry() = EntryView()\n",
                encoding="utf-8",
            )

            results = {}
            for label, extra in (("default", ()), ("reviewed", ("--accept-contract-boundaries",))):
                output = temp / f"{label}.json"
                result = self.run_script_raw(
                    "analyze_kuikly_page.py", source,
                    "--project-root", temp,
                    "--output", output,
                    *extra,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                results[label] = json.loads(output.read_text(encoding="utf-8"))["coverage"]

            self.assertEqual(
                [Path(item["path"]).name for item in results["default"]["contract_boundary_leaves"]],
                ["ForeignConfig.kt"],
            )
            self.assertEqual(results["default"]["contract_boundary_review_status"], "required-missing")
            self.assertFalse(results["default"]["complete_enough_to_claim_full_context"])
            self.assertEqual(results["reviewed"]["contract_boundary_review_status"], "reviewed")
            self.assertTrue(results["reviewed"]["contract_boundaries_accepted"])

    def test_collector_preserves_kotlin_legal_cross_package_resolution_paths(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-legal-resolution-") as temp_value:
            temp = Path(temp_value)
            other = temp / "other"
            entries = temp / "entries"
            other.mkdir()
            entries.mkdir()
            (other / "Foreign.kt").write_text(
                "package other\n"
                "class ForeignType\n"
                "object ForeignObject { fun member() = Unit }\n"
                "fun foreignHelper() = Unit\n",
                encoding="utf-8",
            )
            cases = {
                "ExplicitImportView": (
                    "import other.ForeignType\n",
                    "ForeignType()",
                ),
                "AliasImportView": (
                    "import other.ForeignType as AliasedType\n",
                    "AliasedType()",
                ),
                "WildcardImportView": (
                    "import other.*\n",
                    "ForeignType()",
                ),
                "FullyQualifiedView": (
                    "",
                    "other.ForeignType(); other.foreignHelper()",
                ),
                "TopLevelImportView": (
                    "import other.foreignHelper\n",
                    "foreignHelper()",
                ),
                "ObjectMemberImportView": (
                    "import other.ForeignObject.member\n",
                    "member()",
                ),
            }
            for class_name, (extra_import, expression) in cases.items():
                source = entries / f"{class_name}.kt"
                source.write_text(
                    "package entries\n"
                    "import com.tencent.kuikly.core.base.ComposeView\n"
                    f"{extra_import}"
                    f"class {class_name} : ComposeView<EntryAttr, EntryEvent>() {{\n"
                    f"  fun body() {{ {expression} }}\n"
                    "}\nclass EntryAttr\nclass EntryEvent\n",
                    encoding="utf-8",
                )
                output = temp / f"{class_name}.json"
                result = self.run_script_raw(
                    "analyze_kuikly_page.py", source,
                    "--project-root", temp,
                    "--output", output,
                )
                self.assertEqual(result.returncode, 0, f"{class_name}: {result.stderr}")
                analysis = json.loads(output.read_text(encoding="utf-8"))
                reachable = {
                    Path(item["path"]).name
                    for item in analysis["entry_reachable_source_files"]
                }
                self.assertIn("Foreign.kt", reachable, class_name)

    def test_page_and_component_collector_defaults_are_isolated(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-collector-defaults-") as temp_value:
            temp = Path(temp_value)
            page = temp / "SamplePage.kt"
            component = temp / "SampleView.kt"
            page.write_text(
                "package sample\n"
                "import com.tencent.kuikly.core.annotations.Page\n"
                "@Page(\"Sample\")\n"
                "class SamplePage : BasePager()\n",
                encoding="utf-8",
            )
            component.write_text(
                "package sample\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "class SampleView : ComposeView<SampleAttr, SampleEvent>()\n"
                "class SampleAttr\nclass SampleEvent\n",
                encoding="utf-8",
            )
            outputs = {}
            for kind, source in (("page", page), ("component", component)):
                output = temp / f"{kind}.json"
                result = self.run_script_raw(
                    "analyze_kuikly_page.py", source,
                    "--source-kind", kind,
                    "--project-root", temp,
                    "--output", output,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                outputs[kind] = json.loads(output.read_text(encoding="utf-8"))["coverage"]
            self.assertEqual(
                [outputs["page"]["requested_max_depth"], outputs["page"]["requested_max_external_depth"], outputs["page"]["requested_max_files"]],
                [6, 3, 400],
            )
            self.assertTrue(outputs["page"]["auto_escalate"])
            self.assertEqual(
                [outputs["component"]["requested_max_depth"], outputs["component"]["requested_max_external_depth"], outputs["component"]["requested_max_files"]],
                [3, 1, 40],
            )
            self.assertFalse(outputs["component"]["auto_escalate"])

    def test_static_demo_supervisor_skips_parallel_task_split(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-static-task-graph-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"visual.demo_{index}",
                    "delivery_tier": "required",
                    "category": "visual",
                }
                for index in range(80)
            ]
            (temp / "source-analysis.refined.json").write_text(
                json.dumps({"delivery": {"features": features}}),
                encoding="utf-8",
            )
            (temp / "analysis.json").write_text(
                json.dumps({
                    "page_profile": {
                        "kind": "static-component-demo",
                        "fast_path": True,
                    },
                    "entry_reachable_source_files": [
                        {"path": "/source/CellPage.kt"}
                    ],
                }),
                encoding="utf-8",
            )
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": [{"source_id": "component.cell"}]}),
                encoding="utf-8",
            )
            result = self.run_script_raw(
                "conversion_supervisor.py",
                "plan", "--work-dir", temp, "--target", temp / "target",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads((temp / "task-graph.json").read_text())
            self.assertEqual(graph["complexity"], "L1-static-demo")
            self.assertFalse(graph["should_split"])
            self.assertEqual(graph["tasks"], [])
            self.assertTrue(graph["metrics"]["static_demo_fast_path"])

    def test_supervisor_applies_known_fixer_and_resumes_pipeline(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-supervisor-") as temp_value:
            temp = Path(temp_value)
            flag = temp / "fixed.flag"
            output = temp / "passed.out"
            stage_code = (
                "from pathlib import Path; import sys; "
                f"flag=Path({str(flag)!r}); out=Path({str(output)!r}); "
                "print('KNOWN_DIAGNOSTIC'); "
                "out.write_text('ok') if flag.exists() else sys.exit(1)"
            )
            fixer_code = (
                "from pathlib import Path; "
                f"Path({str(flag)!r}).write_text('fixed')"
            )
            config = {
                "scope": "partial",
                "partial_reason": "supervisor known-fixer regression",
                "work_dir": str(temp),
                "supervisor": {
                    "diagnostics": [{
                        "code": "KNOWN_TEST_FAILURE",
                        "match": ["KNOWN_DIAGNOSTIC"],
                        "fixer": [sys.executable, "-c", fixer_code],
                    }]
                },
                "stages": [{
                    "id": "prepare",
                    "command": [sys.executable, "-c", stage_code],
                    "outputs": [str(output)],
                }],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw(
                "conversion_supervisor.py",
                "supervise", "--config", config_path, "--max-cycles", "3",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            state = json.loads((temp / "supervisor-state.json").read_text())
            self.assertEqual(state["status"], "complete")
            self.assertTrue(flag.exists())
            self.assertEqual(len(state["cycles"]), 2)

    def test_pipeline_build_evidence_invalidates_when_source_changes(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-pipeline-build-") as temp_value:
            temp = Path(temp_value)
            source = temp / "index.jsx"
            artifact = temp / "dist/index.wxml"
            source.write_text("export default 1\n", encoding="utf-8")
            build_code = (
                "from pathlib import Path; "
                f"p=Path({str(artifact)!r}); p.parent.mkdir(parents=True,exist_ok=True); "
                "p.write_text('compiled')"
            )
            config = {
                "scope": "partial",
                "partial_reason": "unit test for build evidence",
                "work_dir": str(temp),
                "stages": [{
                    "id": "build",
                    "command": [sys.executable, "-c", build_code],
                    "inputs": [str(source)],
                    "hash_paths": [str(source)],
                    "outputs": [str(artifact)],
                    "artifact_paths": [str(artifact)],
                    "evidence_out": str(temp / "build-evidence.json"),
                }],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            first = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(first.returncode, 0, first.stderr)
            evidence_before = json.loads((temp / "build-evidence.json").read_text())
            source.write_text("export default 2\n", encoding="utf-8")
            second = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(second.returncode, 0, second.stderr)
            evidence_after = json.loads((temp / "build-evidence.json").read_text())
            self.assertNotEqual(evidence_before["source_hash"], evidence_after["source_hash"])
            state = json.loads((temp / "pipeline-state.json").read_text())
            self.assertEqual(state["stages"]["build"]["resume"], "executed")

    def test_taro2_render_scope_rejects_jsx_switch_case(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-switch-") as temp_value:
            source = Path(temp_value) / "index.jsx"
            source.write_text(
                """
class Page {
  renderItem = (item) => {
    switch (item.code) {
      case 'a':
        return <View>A</View>
      default:
        return <View>B</View>
    }
  }
}
""",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_render_scope.py", source)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("JSX-returning switch/case", result.stdout)

    def test_taro2_render_scope_fixer_hoists_props_state_and_nested_callback_reads(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-render-fix-") as temp_value:
            source = Path(temp_value) / "index.jsx"
            source.write_text(
                """
class Page {
  renderPages() {
    const { pages = [] } = this.props
    return pages.map(item => (
      <View
        className={this.state.activeId === item.id ? 'active' : ''}
        onClick={() => this.props.onChange('fixed')}
      >
        {this.pageStore.title}
      </View>
    ))
  }
}
""",
                encoding="utf-8",
            )
            before = self.run_script_raw("validate_taro2_render_scope.py", source)
            self.assertNotEqual(before.returncode, 0)
            fixed = self.run_script_raw("fix_taro2_render_scope.py", source)
            self.assertEqual(fixed.returncode, 0, fixed.stdout + fixed.stderr)
            text = source.read_text(encoding="utf-8")
            self.assertIn("const { pages = [], onChange } = this.props", text)
            self.assertIn("const { activeId } = this.state;", text)
            self.assertIn("const { title } = this.pageStore;", text)
            self.assertNotIn("this.props.onChange", text)
            self.assertNotIn("this.state.activeId", text)
            self.assertNotIn("this.pageStore.title", text)
            after = self.run_script_raw("validate_taro2_render_scope.py", source)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)

    def test_taro2_render_scope_rejects_props_in_jsx_build_helper(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-build-helper-") as temp_value:
            source = Path(temp_value) / "index.jsx"
            source.write_text(
                """
class Sheet {
  buildHeader() {
    const { title } = this.props
    return <View>{title}</View>
  }
  render() {
    return <View>{this.buildHeader()}</View>
  }
}
""",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_render_scope.py", source)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("promotes it to renderBuild*", result.stdout)

    def test_taro2_render_scope_rejects_nullable_jsx_icon_helper(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-nullable-icon-helper-") as temp_value:
            source = Path(temp_value) / "index.jsx"
            source.write_text(
                """
class Tag {
  buildIcon(visible) {
    if (!visible) return null
    return <View className='icon' />
  }
  render() {
    const leftVisible = true
    const rightVisible = false
    return <View>{this.buildIcon(leftVisible)}{this.buildIcon(rightVisible)}</View>
  }
}
""",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_render_scope.py", source)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("mixes `return null` with a JSX return", result.stdout)

    def test_complete_pipeline_rejects_zero_exit_without_locked_target_artifacts(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-atomic-build-") as temp_value:
            temp = Path(temp_value)
            miniapp = temp / "miniapp"
            source_dir = miniapp / "src/package-a/pages/demo"
            compiled_dir = miniapp / "dist/weapp/package-a/pages/demo"
            source_dir.mkdir(parents=True)
            (source_dir / "index.jsx").write_text("export default 1\n", encoding="utf-8")
            stages = []
            for stage_id in (
                "prepare", "gate-ab", "implementation", "pre-delivery",
                "runtime", "gate-c", "finalize",
            ):
                marker = temp / f"{stage_id}.ok"
                stages.append({
                    "id": stage_id,
                    "command": [
                        sys.executable, "-c",
                        f"from pathlib import Path; Path({str(marker)!r}).write_text('ok')",
                    ],
                    "outputs": [str(marker)],
                })
            stages.append({
                "id": "build",
                "command": [sys.executable, "-c", "pass"],
                "inputs": [str(source_dir)],
                "hash_paths": [str(source_dir)],
                "outputs": [str(compiled_dir)],
                "artifact_paths": [str(compiled_dir)],
                "evidence_out": str(temp / "build-evidence.json"),
            })
            config = {
                "scope": "complete",
                "work_dir": str(temp),
                "target_lock": {
                    "miniapp_root": str(miniapp),
                    "package_root": "package-a",
                    "page_slug": "demo",
                    "source_dir": str(source_dir),
                    "route": "package-a/pages/demo/index",
                    "compiled_dir": str(compiled_dir),
                },
                "stages": stages,
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(result.returncode, 1)
            state_path = temp / "pipeline-state.json"
            state = json.loads(state_path.read_text())
            self.assertEqual(state["status"], "needs-codex-repair")
            self.assertEqual(
                state["stages"]["build"]["diagnostic_signature"],
                "build-zero-without-target-artifacts",
            )
            guard = self.run_script_raw(
                "assert_terminal_delivery.py", "--state", state_path
            )
            self.assertNotEqual(guard.returncode, 0)

    def test_runtime_scenario_runner_executes_driver(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-runtime-runner-") as temp_value:
            temp = Path(temp_value)
            contracts = {
                "interactions": [{
                    "interaction_id": "interaction.search",
                    "delivery_tier": "required",
                }]
            }
            scenarios = {
                "scenarios": [{
                    "interaction_id": "__first_screen__",
                    "name": "first screen smoke",
                    "kind": "first-screen",
                    "steps": [{"action": "open"}],
                    "assertions": [
                        {"type": "visible-root"},
                        {"type": "no-console-error"},
                    ],
                }, {
                    "interaction_id": "interaction.search",
                    "name": "search enter",
                    "kind": "search",
                    "steps": [{"action": "input"}, {"action": "pressEnter"}],
                    "assertions": [{"type": "no-console-error"}, {"type": "visible"}],
                }]
            }
            driver_code = (
                "import json,sys; s=json.load(open(sys.argv[1])); "
                "json.dump({'interaction_id':s['interaction_id'],'status':'passed',"
                "'cases':[{'name':s['name'],'status':'passed','evidence':['no console error'],"
                "'console_errors':[]}]},"
                "open(sys.argv[2],'w'))"
            )
            driver = {"command": [sys.executable, "-c", driver_code, "{scenario}", "{output}"]}
            for name, value in (
                ("contracts.json", contracts),
                ("scenarios.json", scenarios),
                ("driver.json", driver),
            ):
                (temp / name).write_text(json.dumps(value), encoding="utf-8")
            result = self.run_script_raw(
                "runtime_scenario_runner.py",
                "--contracts", temp / "contracts.json",
                "--scenarios", temp / "scenarios.json",
                "--driver-config", temp / "driver.json",
                "--output", temp / "runtime-results.json",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            evidence = json.loads((temp / "runtime-results.json").read_text())
            self.assertEqual(evidence["status"], "passed")
            self.assertEqual(evidence["results"][0]["cases"][0]["status"], "passed")

    def test_component_inventory_only_consumes_entry_reachable_files(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-reachable-") as temp_value:
            temp = Path(temp_value)
            entry = temp / "EntryPage.kt"
            sibling = temp / "UnreachableSibling.kt"
            entry.write_text(
                "class EntryPage { fun body() { ReachableCard {} } }\n",
                encoding="utf-8",
            )
            sibling.write_text(
                "class UnreachableSibling { fun body() { UnreachableCard {} } }\n",
                encoding="utf-8",
            )
            collector = {
                "source_files": [{"path": str(entry)}, {"path": str(sibling)}],
                "candidate_source_files": [{"path": str(entry)}, {"path": str(sibling)}],
                "entry_reachable_source_files": [{
                    "path": str(entry),
                    "reachability": "entry-reachable",
                }],
            }
            collector_path = temp / "analysis.json"
            collector_path.write_text(json.dumps(collector), encoding="utf-8")
            ast_path = temp / "ast.json"
            inventory_path = temp / "inventory.json"
            self.run_script(
                "kotlin_ast_analyzer.py",
                "--source", entry,
                "--collector-analysis", collector_path,
                "--output", ast_path,
                "--component-inventory-output", inventory_path,
            )
            inventory = json.loads(inventory_path.read_text())
            names = {item["name"] for item in inventory["components"]}
            self.assertIn("ReachableCard", names)
            self.assertNotIn("UnreachableCard", names)
            self.assertTrue(all(
                item["reachability"] == "entry-reachable"
                for item in inventory["components"]
            ))

    def test_component_semantics_excludes_representative_call_site_business(self):
        spec = importlib.util.spec_from_file_location(
            "component_source_semantics", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        collector = {
            "source_kind": "component",
            "entry_reachable_source_files": [
                {
                    "path": "/source/ActionSheet.kt",
                    "category": "component",
                    "depth": 0,
                    "reachability_path": [],
                },
                {
                    "path": "/source/Badge.kt",
                    "category": "component",
                    "depth": 1,
                    "reachability_path": [{"relation": "imports"}],
                },
                {
                    "path": "/callers/PublishGoodsActionSheet.kt",
                    "category": "call-site",
                    "depth": "reverse",
                    "reachability_path": [{"relation": "called-by"}],
                },
            ],
        }
        self.assertEqual(
            module.relevant_source_paths(collector),
            {"/source/ActionSheet.kt", "/source/Badge.kt"},
        )

    def test_component_ast_excludes_representative_call_site_business(self):
        with tempfile.TemporaryDirectory() as raw_temp:
            temp = Path(raw_temp)
            source_dir = temp / "source"
            callers_dir = temp / "callers"
            source_dir.mkdir()
            callers_dir.mkdir()
            entry = source_dir / "ActionSheet.kt"
            dependency = source_dir / "Badge.kt"
            caller = callers_dir / "PublishGoodsActionSheet.kt"
            entry.write_text(
                "class ActionSheet : ComposeView<Any, Any>() {\n"
                "  override fun body(): ViewBuilder = { View { Badge { } } }\n"
                "}\n"
            )
            dependency.write_text(
                "class Badge : ComposeView<Any, Any>() {\n"
                "  override fun body(): ViewBuilder = { Text { } }\n"
                "}\n"
            )
            caller.write_text(
                "class PublishGoodsActionSheet : ComposeView<Any, Any>() {\n"
                "  override fun body(): ViewBuilder = { ActionSheet { } }\n"
                "}\n"
            )
            collector_path = temp / "collector.json"
            collector_path.write_text(json.dumps({
                "source_kind": "component",
                "entry_reachable_source_files": [
                    {"path": str(entry), "category": "component", "depth": 0},
                    {"path": str(dependency), "category": "component", "depth": 1},
                    {
                        "path": str(caller),
                        "category": "call-site",
                        "depth": "reverse",
                        "reachability_path": [{"relation": "called-by"}],
                    },
                ],
            }))
            ast_path = temp / "ast.json"
            inventory_path = temp / "inventory.json"
            self.run_script(
                "kotlin_ast_analyzer.py",
                "--source", entry,
                "--collector-analysis", collector_path,
                "--output", ast_path,
                "--component-inventory-output", inventory_path,
            )
            inventory = json.loads(inventory_path.read_text())
            names = {item["name"] for item in inventory["components"]}
            self.assertIn("Badge", names)
            self.assertNotIn("ActionSheet", names)

    def test_kotlin_ast_handles_nested_kdoc_comments_and_rejects_swallowed_calls(self):
        spec = importlib.util.spec_from_file_location(
            "nested_kdoc_ast", SCRIPTS / "kotlin_ast_analyzer.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="nested-kdoc-") as temp_value:
            source = Path(temp_value) / "InputSimple.kt"
            source.write_text(
                "/** example: textDidChange { value -> /* nested note */ } */\n"
                "class InputSimpleView : ComposeView<Any, Any>() {\n"
                "  override fun body(): ViewBuilder = {\n"
                "    View { Input { attr { placeholderColor(Color(1)) } } }\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            parsed = module.parse_file(source)
            self.assertTrue(parsed["syntax"]["balanced_braces"])
            self.assertEqual(parsed["syntax"]["unmatched_delimiters"], [])
            names = [item["name"] for item in parsed["component_calls"]]
            self.assertEqual(names, ["View", "Input"])

    def test_receiver_prefixed_ui_nodes_keep_nested_touch_contracts(self):
        spec = importlib.util.spec_from_file_location(
            "layout_ast", SCRIPTS / "kotlin_ast_analyzer.py"
        )
        ast_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ast_module)
        with tempfile.TemporaryDirectory() as raw_temp:
            source = Path(raw_temp) / "Layout.kt"
            source.write_text(
                "class Layout : ComposeView<Any, Any>() {\n"
                "  override fun body(): ViewBuilder = { Row { Column { Text { } } } }\n"
                "}\n",
                encoding="utf-8",
            )
            by_name = {
                item["name"]: item for item in ast_module.parse_file(source)["component_calls"]
            }
            self.assertEqual(by_name["Row"]["component_kind"], "builtin")
            self.assertEqual(by_name["Column"]["component_kind"], "builtin")

        spec = importlib.util.spec_from_file_location(
            "receiver_ui_semantics", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source_path = Path("/source/ActionSheet.kt")
        source = {
            "path": source_path,
            "text": (
                "view.View {\n"
                "  event {\n"
                "    if (!item.disabled) {\n"
                "      click { ctx.event.onActionClick?.invoke(index, item) }\n"
                "      touchCancel { ctx.isPressed = false }\n"
                "    }\n"
                "  }\n"
                "}\n"
            ),
        }
        tree, _lists, events, _edges, _visual = module.extract_ui_and_lists(
            [source], [], [{"name": "isPressed"}]
        )
        self.assertEqual(tree["roots"][0]["component"], "View")
        self.assertEqual(
            {item["event_name"] for item in events},
            {"click", "touchCancel"},
        )

    def test_refine_marks_framework_private_state_as_noise(self):
        spec = importlib.util.spec_from_file_location(
            "refine_source_analysis", SCRIPTS / "refine_source_analysis.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        allowlist = json.loads(
            (ROOT / "references" / "kuikly" / "framework-symbol-allowlist.json").read_text()
        )
        tier = module.classify_tier(
            "state",
            "state.ColorManager.text_80",
            [{"path": "/repo/kuikly_core/src/commonMain/ColorManager.kt"}],
            allowlist,
            ["/repo/kuikly_core/src/commonMain/ActionSheet.kt"],
        )
        self.assertEqual(tier, "noise")


    def test_visual_constraints_keep_one_to_one_source_ids(self):
        spec = importlib.util.spec_from_file_location(
            "draft_mapping", SCRIPTS / "draft_mapping_from_analysis.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        analysis = {
            "visual_constraints": [
                {
                    "id": "visual.ui.Header.height.line10.offset4",
                    "feature_id": "visual.height",
                    "name": "height",
                },
                {
                    "id": "visual.ui.Footer.height.line80.offset2",
                    "feature_id": "visual.height",
                    "name": "height",
                },
            ]
        }
        features = module.discover_features(analysis, {"required"})
        self.assertEqual(
            {item["source_id"] for item in features},
            {
                "visual.ui.Header.height.line10.offset4",
                "visual.ui.Footer.height.line80.offset2",
            },
        )

    def test_semantics_separate_computed_route_storage_and_capability(self):
        spec = importlib.util.spec_from_file_location(
            "source_semantics", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = """
class DemoPage {
  var selected = observable(0)
  fun getSelected(): Int { return selected }
  fun getAndSave(): Int { selected = 2; wg.setStorage("selected", selected); return selected }
  fun act() {
    wg.setStorage("selected", selected)
    wg.showToast("saved")
    wg.closeKuiklyPage()
  }
}
"""
        source = {"path": Path("/tmp/DemoPage.kt"), "text": text}
        functions = module.collect_functions([source])
        state = [{
            "name": "selected",
            "owner": "DemoPage",
            "kind": "observable",
        }]
        computed = module.extract_computed([source], functions, state)
        names = {item["name"] for item in computed}
        self.assertIn("getSelected", names)
        self.assertNotIn("getAndSave", names)
        routes, capabilities, _, _, storage, _ = (
            module.extract_routes_modules_events([source], functions)
        )
        self.assertEqual([item["helper"] for item in routes], ["wg.closeKuiklyPage"])
        self.assertEqual({item["operation"] for item in storage}, {"setStorage"})
        self.assertIn("showToast", {item["name"] for item in capabilities})
        methods = module.collect_public_methods(functions)
        self.assertEqual(len(methods), len({item["id"] for item in methods}))
        self.assertTrue(all(".line_" in item["id"] for item in methods))

    def test_semantic_analyzer_keeps_expression_geometry_and_layout_helpers(self):
        spec = importlib.util.spec_from_file_location(
            "source_semantics_visual_geometry", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = """
class IconDemoPage {
  fun body() {
    View {
      attr {
        width(cellSize)
        height(ctx.pageData.pageViewHeight)
        size(ctx.flexNode.styleWidth, ctx.flexNode.styleHeight)
        flex(6f)
        flexDirectionColumn()
        flexWrap(FlexWrap.WRAP)
        alignItemsCenter()
        justifyContentSpaceBetween()
        allCenter()
      }
      Text {
        attr {
          fontSize(labelSize)
          lineHeight(labelLineHeight)
          textAlignCenter()
          lines(2)
        }
      }
    }
  }
}
"""
        source = {"path": Path("/tmp/IconDemoPage.kt"), "text": text}
        _, _, _, _, visual_constraints = module.extract_ui_and_lists(
            [source], [], []
        )
        constraints = {item["constraint"] for item in visual_constraints}
        self.assertTrue({
            "width",
            "height",
            "size",
            "flex",
            "flexDirection",
            "flexWrap",
            "alignItems",
            "justifyContent",
            "allCenter",
            "fontSize",
            "lineHeight",
            "textAlign",
            "lines",
        }.issubset(constraints))
        expressions = {item["expression"] for item in visual_constraints}
        self.assertIn("width(cellSize)", expressions)
        self.assertIn("height(ctx.pageData.pageViewHeight)", expressions)
        self.assertIn("fontSize(labelSize)", expressions)

    def test_gate_i2_rejects_placeholder_shell_contract(self):
        spec = importlib.util.spec_from_file_location(
            "interaction_contracts", SCRIPTS / "interaction_contracts.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        shell = {
            "interaction_id": "interaction.save",
            "source_ids": ["event.save"],
            "source_trigger": {
                "owner": "Page",
                "node": "Button",
                "event": "click",
                "payload": "none",
                "evidence": ["Page.kt:10"],
            },
            "guards": [],
            "ordered_actions": ["TODO: review source action"],
            "branches": {name: [] for name in module.BRANCHES},
            "observable_results": [],
            "navigation": None,
            "status": "reviewed",
        }
        failures = module.validate_contract(shell, "map")
        self.assertTrue(any("placeholder" in item for item in failures))
        self.assertTrue(any("observable_results empty" in item for item in failures))
        self.assertTrue(any("source_no_guards" in item for item in failures))
        self.assertTrue(any("branches_reviewed" in item for item in failures))

    def test_source_absence_is_not_treated_as_interaction_placeholder(self):
        spec = importlib.util.spec_from_file_location(
            "interaction_contracts_absence", SCRIPTS / "interaction_contracts.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertFalse(module.contains_placeholder("none"))
        self.assertFalse(
            module.contains_placeholder("not-handled-explicitly-in-source")
        )

    def test_semantic_analyzer_excludes_local_vals_and_matches_plain_router(self):
        spec = importlib.util.spec_from_file_location(
            "source_semantics_regression", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = """
class DemoPage {
    private var loading by observable(false)
    fun open() {
        val pageId = "detail"
        RouterUtil.openPage(pageId = pageId, userId = "42")
    }
}
"""
        source = {"path": Path("/tmp/DemoPage.kt"), "text": text}
        functions = module.collect_functions([source])
        state = module.extract_state([source], {}, functions)
        self.assertEqual([item["name"] for item in state], ["loading"])
        routes, _, _, _, _, _ = module.extract_routes_modules_events(
            [source], functions
        )
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["helper"], "RouterUtil.openPage")
        self.assertEqual(routes[0]["destination"], "pageId")
        self.assertIn(
            {"name": "userId", "expression": '"42"'},
            routes[0]["params"],
        )

    def test_generator_writes_only_from_ready_static_plan(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-generator-") as temp_value:
            temp = Path(temp_value)
            target = temp / "miniapp" / "src" / "package-common" / "pages" / "demo"
            analysis = {
                "state": [{"name": "loading", "initial_value": "false"}],
                "view_tree": {
                    "roots": [{
                        "id": "ui.Demo.1",
                        "component": "View",
                        "children": [{
                            "id": "ui.Demo.2",
                            "component": "Text",
                            "children": [],
                            "conditions": [],
                            "content_inputs": [{"kind": "text", "expression": '"好友"'}],
                        }],
                        "conditions": [],
                        "content_inputs": [],
                    }]
                },
                "visual_constraints": [{
                    "id": "visual.ui.Demo.1.height.2",
                    "ui_node": "ui.Demo.1",
                    "constraint": "height",
                    "expression": "height(56f)",
                }],
            }
            analysis_path = temp / "analysis.json"
            plan_path = temp / "plan.json"
            analysis_path.write_text(json.dumps(analysis), encoding="utf-8")
            plan_path.write_text(json.dumps({
                "status": "ready",
                "blockers": [],
                "source_analysis": str(analysis_path),
                "target": {
                    "source_dir": str(target),
                    "miniapp_root": str(temp / "miniapp"),
                    "package_root": "package-common",
                    "slug": "demo",
                },
            }), encoding="utf-8")
            self.run_script("generate_taro_from_ir.py", "--plan", plan_path)
            self.assertIn("好友", (target / "index.jsx").read_text(encoding="utf-8"))
            self.assertIn("56PX", (target / "index.scss").read_text(encoding="utf-8"))
            matrix = json.loads((target / "ui-source-target-matrix.json").read_text())
            self.assertEqual(len(matrix["rows"]), 3)

    def test_generator_refuses_blocked_plan_without_writing(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-generator-blocked-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            plan = temp / "plan.json"
            plan.write_text(json.dumps({
                "status": "blocked",
                "blockers": ["request unresolved"],
                "source_analysis": str(temp / "missing.json"),
                "target": {"source_dir": str(target)},
            }), encoding="utf-8")
            result = self.run_script_raw("generate_taro_from_ir.py", "--plan", plan)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(target.exists())

    def test_validator_evidence_reuses_only_matching_input_hash(self):
        spec = importlib.util.spec_from_file_location(
            "validation_cache", SCRIPTS / "internal" / "validation_cache.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-validator-cache-") as temp_value:
            temp = Path(temp_value)
            source = temp / "source.txt"
            output = temp / "output.txt"
            counter = temp / "counter.txt"
            evidence = temp / "evidence.json"
            source.write_text("first", encoding="utf-8")
            command = [
                sys.executable,
                "-c",
                (
                    "from pathlib import Path; "
                    f"s=Path({str(source)!r}); o=Path({str(output)!r}); "
                    f"c=Path({str(counter)!r}); "
                    "n=int(c.read_text())+1 if c.exists() else 1; "
                    "c.write_text(str(n)); o.write_text(s.read_text())"
                ),
            ]
            first = module.run_validator(
                "fixture", command, inputs=[source], outputs=[output],
                evidence_path=evidence, cwd=temp,
            )
            second = module.run_validator(
                "fixture", command, inputs=[source], outputs=[output],
                evidence_path=evidence, cwd=temp,
            )
            self.assertFalse(first.reused)
            self.assertTrue(second.reused)
            self.assertEqual(counter.read_text(), "1")
            self.assertTrue(second.evidence["input_hash"])
            self.assertEqual(
                set(second.evidence["input_hashes"]), {str(source.resolve())}
            )
            source.write_text("second", encoding="utf-8")
            third = module.run_validator(
                "fixture", command, inputs=[source], outputs=[output],
                evidence_path=evidence, cwd=temp,
            )
            self.assertFalse(third.reused)
            self.assertEqual(counter.read_text(), "2")
            self.assertEqual(output.read_text(), "second")

    def test_validator_directory_hash_ignores_generated_markdown_report(self):
        spec = importlib.util.spec_from_file_location(
            "validation_cache_report", SCRIPTS / "internal" / "validation_cache.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-validator-report-") as temp_value:
            temp = Path(temp_value)
            target = temp / "target"
            target.mkdir()
            (target / "index.jsx").write_text("export default 1", encoding="utf-8")
            counter = temp / "counter.txt"
            command = [
                sys.executable, "-c",
                (
                    "from pathlib import Path; "
                    f"p=Path({str(counter)!r}); "
                    "p.write_text(str(int(p.read_text())+1) if p.exists() else '1')"
                ),
            ]
            evidence = temp / "evidence.json"
            first = module.run_validator(
                "target-source", command, inputs=[target], outputs=[],
                evidence_path=evidence, cwd=temp,
            )
            (target / "conversion-report.md").write_text("generated", encoding="utf-8")
            second = module.run_validator(
                "target-source", command, inputs=[target], outputs=[],
                evidence_path=evidence, cwd=temp,
            )
            self.assertFalse(first.reused)
            self.assertTrue(second.reused)
            self.assertEqual(counter.read_text(), "1")

    def test_validator_never_reuses_failed_evidence(self):
        spec = importlib.util.spec_from_file_location(
            "validation_cache_failure", SCRIPTS / "internal" / "validation_cache.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-validator-failure-") as temp_value:
            temp = Path(temp_value)
            counter = temp / "counter.txt"
            command = [
                sys.executable, "-c",
                (
                    "from pathlib import Path; import sys; "
                    f"p=Path({str(counter)!r}); "
                    "p.write_text(str(int(p.read_text())+1) if p.exists() else '1'); "
                    "sys.exit(1)"
                ),
            ]
            evidence = temp / "evidence.json"
            first = module.run_validator(
                "failure", command, inputs=[], outputs=[], evidence_path=evidence, cwd=temp,
            )
            second = module.run_validator(
                "failure", command, inputs=[], outputs=[], evidence_path=evidence, cwd=temp,
            )
            self.assertFalse(first.reused)
            self.assertFalse(second.reused)
            self.assertEqual(counter.read_text(), "2")

    def test_pipeline_records_grouped_input_hashes_and_stage_timings(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-pipeline-timing-") as temp_value:
            temp = Path(temp_value)
            analysis = temp / "analysis.json"
            target = temp / "target.jsx"
            artifact = temp / "artifact.wxml"
            output = temp / "passed.txt"
            analysis.write_text("{}", encoding="utf-8")
            target.write_text("export default 1", encoding="utf-8")
            artifact.write_text("<view />", encoding="utf-8")
            command = [
                sys.executable, "-c",
                f"from pathlib import Path; Path({str(output)!r}).write_text('ok')",
            ]
            config = {
                "scope": "partial",
                "partial_reason": "input-group timing regression",
                "work_dir": str(temp),
                "stages": [{
                    "id": "gate-c",
                    "command": command,
                    "input_groups": {
                        "analysis": [str(analysis)],
                        "target": [str(target)],
                        "artifacts": [str(artifact)],
                    },
                    "outputs": [str(output)],
                }],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw(
                "run_conversion_pipeline.py", "--config", config_path
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            state = json.loads((temp / "pipeline-state.json").read_text())
            stage = state["stages"]["gate-c"]
            self.assertEqual(
                set(stage["input_hashes"]), {"analysis", "target", "artifacts"}
            )
            self.assertGreaterEqual(stage["elapsed_seconds"], 0)
            self.assertIn("last_invocation_seconds", state["timings"])
            previous = dict(stage["input_hashes"])
            target.write_text("export default 2", encoding="utf-8")
            rerun = self.run_script_raw(
                "run_conversion_pipeline.py", "--config", config_path
            )
            self.assertEqual(rerun.returncode, 0, rerun.stderr)
            current = json.loads((temp / "pipeline-state.json").read_text())[
                "stages"
            ]["gate-c"]
            self.assertEqual(current["invalidated_groups"], ["target"])
            current = current["input_hashes"]
            self.assertEqual(previous["analysis"], current["analysis"])
            self.assertEqual(previous["artifacts"], current["artifacts"])
            self.assertNotEqual(previous["target"], current["target"])
            artifact.write_text("<view>changed</view>", encoding="utf-8")
            artifact_rerun = self.run_script_raw(
                "run_conversion_pipeline.py", "--config", config_path
            )
            self.assertEqual(artifact_rerun.returncode, 0, artifact_rerun.stderr)
            artifact_stage = json.loads((temp / "pipeline-state.json").read_text())[
                "stages"
            ]["gate-c"]
            self.assertEqual(artifact_stage["invalidated_groups"], ["artifacts"])
            analysis.write_text('{"changed": true}', encoding="utf-8")
            analysis_rerun = self.run_script_raw(
                "run_conversion_pipeline.py", "--config", config_path
            )
            self.assertEqual(analysis_rerun.returncode, 0, analysis_rerun.stderr)
            analysis_stage = json.loads((temp / "pipeline-state.json").read_text())[
                "stages"
            ]["gate-c"]
            self.assertEqual(analysis_stage["invalidated_groups"], ["analysis"])

    def test_pipeline_reuses_downstream_when_reexecuted_upstream_output_is_unchanged(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-pipeline-stable-output-") as temp_value:
            temp = Path(temp_value)
            source = temp / "source.txt"
            prepared = temp / "prepared.txt"
            delivered = temp / "delivered.txt"
            prepare_count = temp / "prepare-count.txt"
            delivery_count = temp / "delivery-count.txt"
            source.write_text("same semantic value", encoding="utf-8")
            prepare = [
                sys.executable, "-c",
                (
                    "from pathlib import Path; "
                    f"s=Path({str(source)!r}); o=Path({str(prepared)!r}); "
                    f"c=Path({str(prepare_count)!r}); "
                    "c.write_text(str(int(c.read_text())+1) if c.exists() else '1'); "
                    "o.write_text(s.read_text())"
                ),
            ]
            deliver = [
                sys.executable, "-c",
                (
                    "from pathlib import Path; "
                    f"c=Path({str(delivery_count)!r}); o=Path({str(delivered)!r}); "
                    "c.write_text(str(int(c.read_text())+1) if c.exists() else '1'); "
                    "o.write_text('ok')"
                ),
            ]
            config = {
                "scope": "partial",
                "partial_reason": "stable upstream output reuse regression",
                "work_dir": str(temp),
                "stages": [
                    {
                        "id": "prepare", "command": prepare,
                        "input_groups": {"analysis": [str(source)]},
                        "outputs": [str(prepared)],
                    },
                    {
                        "id": "gate-c", "command": deliver,
                        "input_groups": {"analysis": [str(prepared)]},
                        "outputs": [str(delivered)],
                    },
                ],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            first = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(first.returncode, 0, first.stderr)
            source.touch()
            second = self.run_script_raw(
                "run_conversion_pipeline.py", "--config", config_path, "--force"
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            # --force intentionally reruns every stage.
            self.assertEqual(delivery_count.read_text(), "2")
            config["stages"][0]["command"] = prepare + ["ignored-version-marker"]
            config_path.write_text(json.dumps(config), encoding="utf-8")
            third = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertEqual(prepare_count.read_text(), "3")
            self.assertEqual(delivery_count.read_text(), "2")
            state = json.loads((temp / "pipeline-state.json").read_text())
            self.assertEqual(state["stages"]["gate-c"]["resume"], "reused")


    def test_component_call_sites_are_ranked_and_limited_to_two(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-call-site-ranking-") as temp_value:
            temp = Path(temp_value)
            component_dir = temp / "component"
            callers_dir = temp / "callers"
            demo_dir = temp / "demos"
            component_dir.mkdir()
            callers_dir.mkdir()
            demo_dir.mkdir()
            source = component_dir / "EntryView.kt"
            source.write_text(
                "package component\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>()\n"
                "class EntryAttr\nclass EntryEvent\n",
                encoding="utf-8",
            )
            (demo_dir / "EntryDemoPage.kt").write_text(
                "package demos\nimport component.EntryView\n"
                "fun demo() { EntryView { attr { }; event { onClick } } }\n",
                encoding="utf-8",
            )
            (callers_dir / "EventCaller.kt").write_text(
                "package callers\nimport component.EntryView\n"
                "fun eventCaller() { EntryView { event { onConfirm } } }\n",
                encoding="utf-8",
            )
            (callers_dir / "AttrCaller.kt").write_text(
                "package callers\nimport component.EntryView\n"
                "fun attrCaller() { EntryView { attr { } } }\n",
                encoding="utf-8",
            )
            (callers_dir / "PlainCaller.kt").write_text(
                "package callers\nimport component.EntryView\nfun plain() = EntryView()\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(analysis["call_site_candidates"]), 4)
            self.assertEqual(len(analysis["call_sites"]), 2)
            self.assertEqual(
                analysis["coverage"]["representative_call_site_limit"], 2
            )
            self.assertEqual(
                sum(1 for item in analysis["call_site_candidates"] if item["selected"]),
                2,
            )
            self.assertIn(
                "EntryDemoPage.kt",
                {Path(item["path"]).name for item in analysis["call_sites"]},
            )

    def test_component_collector_discovers_demo_through_public_wrapper(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-wrapper-call-site-") as temp_value:
            temp = Path(temp_value)
            component_dir = temp / "component"
            adapter_dir = temp / "adapter"
            demo_dir = temp / "demos"
            component_dir.mkdir()
            adapter_dir.mkdir()
            demo_dir.mkdir()
            source = component_dir / "EntryView.kt"
            source.write_text(
                "package component\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>()\n"
                "class EntryAttr\nclass EntryEvent\n",
                encoding="utf-8",
            )
            (adapter_dir / "BaseVisuals.kt").write_text(
                "package adapter\nimport component.EntryView\n"
                "object BaseVisuals {\n"
                "  fun showEntry() { EntryView { attr { }; event { onClick } } }\n"
                "}\n",
                encoding="utf-8",
            )
            (demo_dir / "EntryDemoPage.kt").write_text(
                "package demos\nimport adapter.BaseVisuals\n"
                "fun demo() { BaseVisuals.showEntry() }\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            demo_candidate = next(
                item for item in analysis["call_site_candidates"]
                if Path(item["path"]).name == "EntryDemoPage.kt"
            )
            self.assertEqual(demo_candidate["call_depth"], 2)
            self.assertEqual(
                demo_candidate["wrapper_chain"][0]["wrapper_symbol"],
                "BaseVisuals.showEntry",
            )
            self.assertTrue(demo_candidate["selected"])

    def test_component_collector_uses_compose_class_and_nonmatching_dsl_builder(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-component-builder-identity-") as temp_value:
            temp = Path(temp_value)
            component_dir = temp / "component"
            demo_dir = temp / "demos"
            component_dir.mkdir()
            demo_dir.mkdir()
            source = component_dir / "Push.kt"
            source.write_text(
                "package component\n"
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "import com.tencent.kuikly.core.base.ViewContainer\n"
                "class PushAttr\n"
                "class PushEvent\n"
                "class PushView : ComposeView<PushAttr, PushEvent>()\n"
                "fun ViewContainer<*, *>.KPush(init: PushView.() -> Unit) {\n"
                "  addChild(PushView(), init)\n"
                "}\n",
                encoding="utf-8",
            )
            (demo_dir / "PushDemoPage.kt").write_text(
                "package demos\nimport component.KPush\n"
                "fun demo() { KPush { attr { }; event { onClick } } }\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(analysis["class_name"], "PushView")
            self.assertEqual(analysis["page_id"], "PushView")
            self.assertIn(
                "PushDemoPage.kt",
                {Path(item["path"]).name for item in analysis["call_sites"]},
            )
            demo_candidate = next(
                item for item in analysis["call_site_candidates"]
                if Path(item["path"]).name == "PushDemoPage.kt"
            )
            self.assertIn("KPush", {hit["term"] for hit in demo_candidate["hits"]})

    def test_component_collector_prefers_dedicated_demo_over_incidental_demo(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-dedicated-demo-ranking-") as temp_value:
            temp = Path(temp_value)
            component_dir = temp / "component"
            demo_dir = temp / "demos"
            component_dir.mkdir()
            demo_dir.mkdir()
            source = component_dir / "Search.kt"
            source.write_text(
                "package component\nimport com.tencent.kuikly.core.base.ComposeView\n"
                "class SearchView : ComposeView<SearchAttr, SearchEvent>()\n"
                "class SearchAttr\nclass SearchEvent\n",
                encoding="utf-8",
            )
            (demo_dir / "SearchPage.kt").write_text(
                "package demos\nimport component.SearchView\n"
                "fun demo() { SearchView { attr { basic = true } } }\n",
                encoding="utf-8",
            )
            (demo_dir / "IconDemoPage.kt").write_text(
                "package demos\nimport component.SearchView\n"
                "fun demo() { SearchView { attr { }; event { onChange } } }\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--output", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            dedicated = next(
                item for item in analysis["call_site_candidates"]
                if Path(item["path"]).name == "SearchPage.kt"
            )
            self.assertIn("dedicated-demo", dedicated["coverage_signals"])
            self.assertTrue(dedicated["selected"])

    def test_collector_indexes_broadly_but_materializes_only_responsibility_sources(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-collector-hard-gates-") as temp_value:
            temp = Path(temp_value)
            page = temp / "DensePage.kt"
            page.write_text(
                'package dense\nimport com.tencent.kuikly.core.annotations.Page\n'
                '@Page("Dense")\nclass DensePage : BasePager()\n',
                encoding="utf-8",
            )
            for index in range(13):
                (temp / f"Unrelated{index}.kt").write_text(
                    f"package dense\nclass Unrelated{index}\n", encoding="utf-8"
                )
            ratio_output = temp / "ratio-analysis.json"
            ratio_context = temp / "ratio-context.md"
            ratio_result = self.run_script_raw(
                "analyze_kuikly_page.py", page,
                "--project-root", temp,
                "--output", ratio_output,
                "--context-output", ratio_context,
                "--no-auto-escalate",
            )
            self.assertEqual(ratio_result.returncode, 0, ratio_result.stderr)
            ratio_analysis = json.loads(ratio_output.read_text(encoding="utf-8"))
            self.assertEqual(ratio_analysis["coverage"]["candidate_only_count"], 13)
            self.assertEqual(
                ratio_analysis["coverage"]["materialized_without_entry_edge_count"], 0
            )
            self.assertEqual(
                ratio_analysis["coverage"]["source_context_bundle_mode"],
                "navigation-index",
            )
            self.assertLessEqual(ratio_context.stat().st_size, 16 * 1024)
            ratio_bundle = ratio_context.read_text(encoding="utf-8")
            self.assertNotIn("class Unrelated0", ratio_bundle)
            self.assertEqual(
                {
                    item["discovery_status"]
                    for item in ratio_analysis["candidate_source_files"]
                    if Path(item["path"]).name.startswith("Unrelated")
                },
                {"candidate-only"},
            )

            large_root = temp / "large"
            large_root.mkdir()
            large_component = large_root / "LargeView.kt"
            large_component.write_text(
                "package large\nimport com.tencent.kuikly.core.base.ComposeView\n"
                "class LargeView : ComposeView<LargeAttr, LargeEvent>()\n"
                "class LargeAttr\nclass LargeEvent\n/*"
                + ("x" * (2 * 1024 * 1024 + 1024))
                + "*/\n",
                encoding="utf-8",
            )
            (large_root / "LargeCaller.kt").write_text(
                "package large\nfun useLarge() = LargeView()\n", encoding="utf-8"
            )
            size_output = temp / "size-analysis.json"
            size_context = temp / "size-context.md"
            size_result = self.run_script_raw(
                "analyze_kuikly_page.py", large_component,
                "--project-root", large_root,
                "--output", size_output,
                "--context-output", size_context,
            )
            self.assertEqual(size_result.returncode, 0, size_result.stderr)
            size_analysis = json.loads(size_output.read_text(encoding="utf-8"))
            self.assertEqual(
                size_analysis["coverage"]["source_context_bundle_mode"],
                "navigation-index",
            )
            self.assertLessEqual(size_context.stat().st_size, 16 * 1024)
            slices = temp / "large-slices"
            sliced = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", size_output,
                "--output-dir", slices,
                "--update-analysis",
            )
            self.assertEqual(sliced.returncode, 0, sliced.stderr)
            size_analysis = json.loads(size_output.read_text(encoding="utf-8"))
            capability = size_analysis["coverage"]["capability_context"]
            self.assertEqual(capability["status"], "ready")
            self.assertEqual(capability["blockers"], [])
            manifest = json.loads((slices / "manifest.json").read_text())
            self.assertTrue(all(item["bytes"] <= 64 * 1024 for item in manifest["packets"]))
            source_ranges = sorted(
                (
                    item["char_start"],
                    item["char_end"],
                )
                for packet in manifest["packets"]
                for item in packet["source_ranges"]
                if Path(item["source_path"]).name == large_component.name
            )
            self.assertEqual(source_ranges[0][0], 0)
            self.assertEqual(source_ranges[-1][1], len(large_component.read_text()))
            self.assertTrue(all(left[1] == right[0] for left, right in zip(source_ranges, source_ranges[1:])))

    def test_page_context_is_navigation_only_and_large_contract_is_losslessly_sliced(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-page-context-contracts-") as temp_value:
            temp = Path(temp_value)
            feature = temp / "features" / "stock"
            core = temp / "core"
            feature.mkdir(parents=True)
            core.mkdir(parents=True)
            page = feature / "StockPage.kt"
            page.write_text(
                "package feature.stock\nimport core.BigContract\n"
                "@Page(\"stock\") class StockPage : BasePager() {\n"
                "  fun body() { BigContract().load() }\n}\n",
                encoding="utf-8",
            )
            owned_marker = "OWNED_SOURCE_MUST_REMAIN"
            (feature / "Owned.kt").write_text(
                f"package feature.stock\nclass Owned {{ val marker = \"{owned_marker}\" }}\n",
                encoding="utf-8",
            )
            external_marker = "EXTERNAL_PRIVATE_BODY_MUST_BE_EXCERPTED"
            (core / "BigContract.kt").write_text(
                "package core\nclass BigContract {\n  fun load() = Unit\n"
                + "/*" + ("x" * (2 * 1024 * 1024 + 1024)) + "*/\n"
                + f"  private val privateMarker = \"{external_marker}\"\n}}\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            context = temp / "source-context.md"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", page,
                "--project-root", temp,
                "--output", output,
                "--context-output", context,
                "--no-auto-escalate",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            bundle = context.read_text(encoding="utf-8")
            self.assertEqual(
                analysis["coverage"]["source_context_bundle_mode"],
                "navigation-index",
            )
            self.assertLessEqual(context.stat().st_size, 16 * 1024)
            self.assertNotIn(owned_marker, bundle)
            self.assertNotIn(external_marker, bundle)
            self.assertIn("core/BigContract.kt", bundle)
            self.assertIn(
                "Owned.kt",
                {Path(item["path"]).name for item in analysis["candidate_dispositions"]},
            )
            self.assertNotIn(
                "source-context-too-large",
                {item["kind"] for item in analysis["coverage"]["collection_blockers"]},
            )
            sliced = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", output,
                "--output-dir", temp / "source-slices",
                "--update-analysis",
            )
            self.assertEqual(sliced.returncode, 0, sliced.stderr)
            updated = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(updated["coverage"]["capability_context"]["status"], "ready")
            manifest = json.loads(
                (temp / "source-slices" / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertTrue(all(item["bytes"] <= 64 * 1024 for item in manifest["packets"]))
            contract_text = (core / "BigContract.kt").read_text(encoding="utf-8")
            ranges = sorted(
                (item["char_start"], item["char_end"])
                for packet in manifest["packets"]
                for item in packet["source_ranges"]
                if Path(item["source_path"]).name == "BigContract.kt"
            )
            self.assertEqual(ranges[0][0], 0)
            self.assertEqual(ranges[-1][1], len(contract_text))
            self.assertTrue(all(left[1] == right[0] for left, right in zip(ranges, ranges[1:])))

    def test_page_same_feature_symbol_is_promoted_but_unrelated_sibling_stays_index_only(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-responsibility-frontier-") as temp_value:
            temp = Path(temp_value)
            feature = temp / "features" / "orders"
            feature.mkdir(parents=True)
            page = feature / "OrdersPage.kt"
            used = feature / "OrdersState.kt"
            unrelated = feature / "OtherDialog.kt"
            page.write_text(
                "package feature.orders\n@Page(\"orders\") "
                "class OrdersPage : BasePager() { val state = OrdersState() }\n",
                encoding="utf-8",
            )
            used.write_text(
                "package feature.orders\nclass OrdersState { val items = listOf<String>() }\n",
                encoding="utf-8",
            )
            unrelated.write_text(
                "package feature.orders\nclass OtherDialog { val unrelated = true }\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", page,
                "--project-root", temp,
                "--output", output,
                "--no-auto-escalate",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            reachable_names = {
                Path(item["path"]).name
                for item in analysis["entry_reachable_source_files"]
            }
            self.assertIn("OrdersPage.kt", reachable_names)
            self.assertIn("OrdersState.kt", reachable_names)
            self.assertNotIn("OtherDialog.kt", reachable_names)
            self.assertIn(
                "OtherDialog.kt",
                {Path(item["path"]).name for item in analysis["candidate_dispositions"]},
            )
            sliced = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", output,
                "--output-dir", temp / "source-slices",
                "--update-analysis",
            )
            self.assertEqual(sliced.returncode, 0, sliced.stderr)
            manifest = json.loads(
                (temp / "source-slices" / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["status"], "ready")
            self.assertEqual(manifest["candidate_only_materialized_count"], 0)
            packet_source_names = {
                Path(path).name
                for packet in manifest["packets"]
                for path in packet["source_paths"]
            }
            self.assertEqual(packet_source_names, {"OrdersPage.kt", "OrdersState.kt"})
            packet_id = manifest["packets"][0]["packet_id"]
            marked = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", output,
                "--mark-read", packet_id,
            )
            self.assertEqual(marked.returncode, 0, marked.stderr)
            ledger_path = temp / "source-read-ledger.json"
            ledger = json.loads(ledger_path.read_text())
            self.assertTrue(any(item["agent_read_count"] == 1 for item in ledger["sources"].values()))
            rebuilt = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", output,
                "--output-dir", temp / "source-slices",
            )
            self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr)
            ledger = json.loads(ledger_path.read_text())
            self.assertTrue(any(item["agent_read_count"] == 1 for item in ledger["sources"].values()))

    def test_page_external_facade_is_materialized_but_private_transitive_import_is_index_only(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-page-contract-frontier-") as temp_value:
            temp = Path(temp_value)
            feature = temp / "features" / "orders"
            shared = temp / "shared"
            private = temp / "internal"
            feature.mkdir(parents=True)
            shared.mkdir()
            private.mkdir()
            page = feature / "OrdersPage.kt"
            facade = shared / "OrdersFacade.kt"
            private_impl = private / "PrivateEngine.kt"
            page.write_text(
                "package feature.orders\nimport shared.OrdersFacade\n"
                "@Page(\"orders\") class OrdersPage : BasePager() { val facade = OrdersFacade() }\n",
                encoding="utf-8",
            )
            facade.write_text(
                "package shared\nimport internal.PrivateEngine\n"
                "class OrdersFacade { private val engine = PrivateEngine() }\n",
                encoding="utf-8",
            )
            private_impl.write_text(
                "package internal\nclass PrivateEngine { val unrelatedPrivateDetail = 1 }\n",
                encoding="utf-8",
            )
            output = temp / "analysis.json"
            result = self.run_script_raw(
                "analyze_kuikly_page.py", page,
                "--project-root", temp,
                "--output", output,
                "--context-output", temp / "source-context.md",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            analysis = json.loads(output.read_text(encoding="utf-8"))
            responsibility_names = {
                Path(item["path"]).name
                for item in analysis["entry_reachable_source_files"]
            }
            self.assertIn("OrdersFacade.kt", responsibility_names)
            self.assertNotIn("PrivateEngine.kt", responsibility_names)
            private_candidate = next(
                item for item in analysis["candidate_source_files"]
                if Path(item["path"]).name == "PrivateEngine.kt"
            )
            self.assertEqual(private_candidate["materialization"], "index-only")
            self.assertEqual(
                analysis["coverage"]["contract_boundary_review_status"],
                "policy-bounded-first-external-contract",
            )
            sliced = self.run_script_raw(
                "build_capability_slices.py",
                "--analysis", output,
                "--output-dir", temp / "source-slices",
                "--update-analysis",
            )
            self.assertEqual(sliced.returncode, 0, sliced.stderr)
            manifest = json.loads((temp / "source-slices" / "manifest.json").read_text())
            packet_names = {
                Path(path).name
                for packet in manifest["packets"]
                for path in packet["source_paths"]
            }
            self.assertIn("OrdersFacade.kt", packet_names)
            self.assertNotIn("PrivateEngine.kt", packet_names)

    def test_kotlin_source_index_cache_hits_and_invalidates(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-index-cache-") as temp_value:
            temp = Path(temp_value)
            source = temp / "EntryView.kt"
            caller = temp / "Caller.kt"
            source.write_text(
                "package cache\nimport com.tencent.kuikly.core.base.ComposeView\n"
                "class EntryView : ComposeView<EntryAttr, EntryEvent>()\n"
                "class EntryAttr\nclass EntryEvent\n",
                encoding="utf-8",
            )
            caller.write_text("package cache\nfun useEntry() = EntryView()\n", encoding="utf-8")
            cache = temp / "symbol-index.json.gz"
            statuses = []
            for index in range(2):
                output = temp / f"analysis-{index}.json"
                result = self.run_script_raw(
                    "analyze_kuikly_page.py", source,
                    "--project-root", temp,
                    "--index-cache", cache,
                    "--output", output,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                statuses.append(
                    json.loads(output.read_text(encoding="utf-8"))["coverage"]
                    ["source_index_cache"]["status"]
                )
            self.assertEqual(statuses, ["miss", "hit"])
            caller.write_text(
                "package cache\nfun useEntry() = EntryView()\n// invalidates cache\n",
                encoding="utf-8",
            )
            invalidated_output = temp / "analysis-invalidated.json"
            invalidated = self.run_script_raw(
                "analyze_kuikly_page.py", source,
                "--project-root", temp,
                "--index-cache", cache,
                "--output", invalidated_output,
            )
            self.assertEqual(invalidated.returncode, 0, invalidated.stderr)
            self.assertEqual(
                json.loads(invalidated_output.read_text(encoding="utf-8"))["coverage"]
                ["source_index_cache"]["status"],
                "miss",
            )

    def test_pre_delivery_requires_uppercase_px_in_source_and_style(self):
        spec = importlib.util.spec_from_file_location(
            "validate_pre_delivery", SCRIPTS / "validate_pre_delivery.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-px-only-") as temp_value:
            root = Path(temp_value)
            target = root / "target"
            target.mkdir()
            (target / "index.jsx").write_text(
                "// legacy rpx note\nexport default null\n", encoding="utf-8"
            )
            (target / "index.scss").write_text(
                ".box { width: 20rpx; min-height: 100vh; margin: 1rem; "
                "padding: 8px; border-radius: 4Px; }\n",
                encoding="utf-8",
            )
            errors = []
            module.validate_px_only(root, [target], errors)
            self.assertEqual(len(errors), 6)
            self.assertTrue(any("100vh" in item for item in errors))
            self.assertTrue(any("1rem" in item for item in errors))
            self.assertTrue(any("lowercase px" in item for item in errors))
            self.assertTrue(any("mixed-case pixel token" in item for item in errors))
            (target / "index.jsx").write_text(
                "// Kuikly geometry uses uppercase PX\nexport default null\n", encoding="utf-8"
            )
            (target / "index.scss").write_text(
                ".box { width: 20PX; min-height: 100%; margin: 16PX; transition: left 300ms; }\n",
                encoding="utf-8",
            )
            errors = []
            module.validate_px_only(root, [target], errors)
            self.assertEqual(errors, [])

    def test_probe_selects_capabilities_without_comment_or_string_false_positives(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-probe-") as temp_value:
            temp = Path(temp_value)
            simple = temp / "CheckboxView.kt"
            simple.write_text(
                "import com.tencent.kuikly.core.base.ComposeView\n"
                "// request(openPage) must not affect the probe\n"
                "class CheckboxView : ComposeView<CheckboxAttr, CheckboxEvent>() {\n"
                "  val note = \"acquireModule and setTimeout\"\n"
                "  fun body() { View { onClick { event { onChange?.invoke() } } } }\n"
                "}\nclass CheckboxAttr\nclass CheckboxEvent\n",
                encoding="utf-8",
            )
            output = temp / "probe.json"
            self.run_script("probe_conversion.py", simple, "--output", output)
            probe = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(probe["source_kind"], "component")
            self.assertIn("events", probe["capabilities"])
            self.assertNotIn("request", probe["capabilities"])
            self.assertNotIn("module_bridge", probe["capabilities"])
            self.assertEqual(probe["initial_collection"]["max_files"], 40)
            self.assertFalse(probe["initial_collection"]["auto_escalate"])

            page = temp / "CheckoutPage.kt"
            page.write_text(
                "@Page(\"checkout\") class CheckoutPage {\n"
                " var rows by observableList<Row>()\n"
                " fun load() { request(); openPage(); acquireModule(); launch { delay(1) } }\n"
                " fun choose() { PopViewSelect(); toH5(ROUTE_H5_ORDER) }\n"
                " fun body() { List { Image { } } }\n"
                "}\n",
                encoding="utf-8",
            )
            self.run_script("probe_conversion.py", page, "--output", output)
            complex_probe = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(complex_probe["source_kind"], "page")
            self.assertTrue({
                "request", "route", "module_bridge", "data_shape",
                "overlay_presentation", "authenticated_h5",
            }.issubset(complex_probe["capabilities"]))
            self.assertTrue(complex_probe["initial_collection"]["auto_escalate"])
            self.assertGreater(complex_probe["risk"]["total"], probe["risk"]["total"])

    def test_risk_adaptive_supervisor_ignores_repeated_visual_atoms(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-risk-plan-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"visual.Simple.{index}",
                    "delivery_tier": "required",
                    "category": "visual",
                    "evidence": [{"path": "/source/SimplePage.kt"}],
                }
                for index in range(1000)
            ]
            (temp / "source-analysis.refined.json").write_text(json.dumps({
                "identity": {"kind": "page", "source_path": "/source/SimplePage.kt"},
                "delivery": {"features": features},
            }), encoding="utf-8")
            (temp / "analysis.json").write_text(json.dumps({
                "source_kind": "page",
                "coverage": {"entry_reachable_source_files": [{"path": "/source/SimplePage.kt"}]},
            }), encoding="utf-8")
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": [], "blockers": []}), encoding="utf-8"
            )
            (temp / "conversion-probe.json").write_text(json.dumps({
                "policy": "unified-risk-adaptive-v1",
                "capabilities": ["state"],
                "risk": {"level": "low", "total": 1, "vector": {"dependency": 0}},
            }), encoding="utf-8")
            self.run_script(
                "conversion_supervisor.py", "plan", "--work-dir", temp,
                "--target", temp / "target",
            )
            graph = json.loads((temp / "task-graph.json").read_text(encoding="utf-8"))
            self.assertEqual(graph["complexity"], "L1")
            self.assertFalse(graph["should_split"])
            self.assertEqual(graph["metrics"]["planning_basis"], "risk-adaptive-v1")
            self.assertGreater(graph["metrics"]["raw_atom_score"], 100)
            self.assertLess(graph["score"], 15)
            brief = json.loads((temp / "planning-brief.json").read_text(encoding="utf-8"))
            self.assertGreater(brief["omitted_feature_count"], 0)
            self.assertLessEqual((temp / "planning-brief.json").stat().st_size, 64 * 1024)
            self.assertEqual(
                len(json.loads((temp / "planning-feature-index.json").read_text())["features"]),
                1000,
            )
            generated_at = graph["generated_at"]
            repeated = self.run_script_raw(
                "conversion_supervisor.py", "plan", "--work-dir", temp,
                "--target", temp / "target",
            )
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            repeated_graph = json.loads((temp / "task-graph.json").read_text())
            self.assertEqual(repeated_graph["generated_at"], generated_at)
            self.assertLess(len(repeated.stdout), 2048)
            self.assertNotIn("prompt", repeated.stdout)

    def test_planning_brief_compacts_long_source_ids_below_64_kib(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-long-brief-") as temp_value:
            temp = Path(temp_value)
            features = [
                {
                    "source_id": f"visual.VeryLongComponentName{index}." + ("x" * 240),
                    "delivery_tier": "required",
                    "category": "visual",
                    "evidence": [{"path": "/source/" + ("deep/" * 30) + "Page.kt"}],
                }
                for index in range(500)
            ]
            (temp / "source-analysis.refined.json").write_text(json.dumps({
                "identity": {"kind": "page", "source_path": "/source/Page.kt"},
                "delivery": {"features": features},
            }), encoding="utf-8")
            (temp / "analysis.json").write_text(json.dumps({
                "source_kind": "page",
                "coverage": {"entry_reachable_source_files": [{"path": "/source/Page.kt"}]},
            }), encoding="utf-8")
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": [], "blockers": []}), encoding="utf-8"
            )
            (temp / "conversion-probe.json").write_text(json.dumps({
                "capabilities": ["state"],
                "risk": {"level": "high", "total": 20, "vector": {"dependency": 3}},
            }), encoding="utf-8")

            result = self.run_script_raw(
                "conversion_supervisor.py", "plan", "--work-dir", temp,
                "--target", temp / "target",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            brief = json.loads((temp / "planning-brief.json").read_text(encoding="utf-8"))
            self.assertLessEqual((temp / "planning-brief.json").stat().st_size, 64 * 1024)
            self.assertGreater(brief["omitted_feature_count"], 0)
            self.assertEqual(
                len(json.loads((temp / "planning-feature-index.json").read_text())["features"]),
                500,
            )

    def test_taro2_source_preflight_rejects_late_build_footguns(self):
        with tempfile.TemporaryDirectory(prefix="taro2-preflight-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            bad.write_text(
                "/* eslint-disable */\n"
                "import Radio from './radio'\n"
                "export { default as PopOverHost } from './popover-host'\n"
                "const Demo = () => { const { value, ...rest } = this.props; "
                "return <Radio renderContent={() => <View />} {...rest} /> }\n",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_source.py", bad)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("collides with a Taro built-in", result.stderr)
            self.assertIn("rest destructuring", result.stderr)
            self.assertIn("file/global eslint-disable", result.stderr)
            self.assertIn("JSX-returning render/slot prop", result.stderr)
            self.assertIn("named API barrel is unsafe", result.stderr)

            good = temp / "good.jsx"
            good.write_text(
                "// eslint-disable-next-line no-unused-vars -- generated adapter boundary\n"
                "import WgRadio from './radio'\n"
                "const Demo = ({ value }) => <WgRadio value={value}><View /></WgRadio>\n",
                encoding="utf-8",
            )
            good_result = self.run_script_raw("validate_taro2_source.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stderr)

    def test_taro2_source_preflight_rejects_component_function_calls(self):
        with tempfile.TemporaryDirectory(prefix="taro2-component-call-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "bad.jsx"
            good = temp / "good.jsx"
            bad.write_text(
                "import LoadingState from './loading-state'\n"
                "import FriendItem from './friend-item'\n"
                "import AliasedCard from '@/components/aliased-card'\n"
                "const InlineCard = () => <View />\n"
                "function FunctionCard() { return <View /> }\n"
                "export default class Page { render() { "
                "return <View>{LoadingState()}{FriendItem()}{AliasedCard()}"
                "{InlineCard()}{FunctionCard()}</View> } }\n",
                encoding="utf-8",
            )
            good.write_text(
                "import LoadingState from './loading-state'\n"
                "import FriendItem from './friend-item'\n"
                "import AliasedCard from '@/components/aliased-card'\n"
                "const InlineCard = () => <View />\n"
                "function FunctionCard() { return <View /> }\n"
                "export default class Page { render() { "
                "return <View><LoadingState /><FriendItem /><AliasedCard />"
                "<InlineCard /><FunctionCard /></View> } }\n",
                encoding="utf-8",
            )
            bad_result = self.run_script_raw("validate_taro2_source.py", bad)
            self.assertNotEqual(bad_result.returncode, 0)
            self.assertIn("'LoadingState' is called as a plain function", bad_result.stderr)
            self.assertIn("'FriendItem' is called as a plain function", bad_result.stderr)
            self.assertIn("'AliasedCard' is called as a plain function", bad_result.stderr)
            self.assertIn("'InlineCard' is called as a plain function", bad_result.stderr)
            self.assertIn("'FunctionCard' is called as a plain function", bad_result.stderr)
            good_result = self.run_script_raw("validate_taro2_source.py", good)
            self.assertEqual(good_result.returncode, 0, good_result.stderr)

    def test_taro2_source_preflight_rejects_workbench_auth_and_module_regressions(self):
        with tempfile.TemporaryDirectory(prefix="taro2-workbench-preflight-") as temp_value:
            temp = Path(temp_value) / "kuikly-page" / "pages" / "workbench"
            temp.mkdir(parents=True)
            bad = temp / "router.jsx"
            bad.write_text(
                "import helper from '@/package-increase-biz/utils/utils'\n"
                "const target = getNetBaseUrl() + '/static/index.html#/orders'\n"
                "Taro.navigateTo({ url: pagesRoute.webview + '?url=' + target })\n"
                "const visible = items.filter(item => item.code === MODULE_CODES.commonApps "
                "? commonApps.length > 0 : true)\n",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_source.py", bad)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("authenticated WebView contract", result.stderr)
            self.assertIn("cannot import JS from another", result.stderr)
            self.assertIn("COMMON_APPS must not disappear", result.stderr)

    def test_taro2_source_preflight_rejects_array_is_array_on_observable(self):
        with tempfile.TemporaryDirectory(prefix="taro2-observable-shape-") as temp_value:
            temp = Path(temp_value)
            bad = temp / "store.js"
            bad.write_text(
                "class Store {\n"
                "  @observable commonApps = []\n"
                "  read() { return Array.isArray(this.commonApps) ? this.commonApps : [] }\n"
                "}\n",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_source.py", bad)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ObservableArray", result.stderr)

            good = temp / "safe.js"
            good.write_text(
                "class Store {\n"
                "  @observable commonApps = []\n"
                "  read() { return typeof this.commonApps.slice === 'function' "
                "? this.commonApps.slice() : [] }\n"
                "}\n",
                encoding="utf-8",
            )
            result = self.run_script_raw("validate_taro2_source.py", good)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_presentation_component_uses_single_agent_fast_path(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-component-fast-") as temp_value:
            temp = Path(temp_value)
            entry = "/source/ActionSheet.kt"
            events = []
            features = []
            for index in range(9):
                source_id = f"event.ActionSheet.{index}.touch"
                events.append({
                    "id": source_id,
                    "source_node": f"ui.ActionSheet.{index // 3}",
                })
                features.append({
                    "source_id": source_id,
                    "delivery_tier": "required",
                    "category": "event",
                    "evidence": [{"path": entry}],
                })
            features.extend({
                "source_id": f"state.ActionSheet.value_{index}",
                "delivery_tier": "required",
                "category": "state",
                "evidence": [{"path": entry}],
            } for index in range(15))
            features.extend({
                "source_id": f"visual.ActionSheet.rule_{index}",
                "delivery_tier": "required",
                "category": "visual",
                "evidence": [{"path": entry}],
            } for index in range(56))
            (temp / "source-analysis.refined.json").write_text(json.dumps({
                "identity": {"kind": "component", "source_path": entry},
                "source_coverage": {
                    "truncated": False,
                    "complete_enough_to_claim_full_context": True,
                },
                "events": events,
                "delivery": {"features": features},
            }), encoding="utf-8")
            (temp / "analysis.json").write_text(json.dumps({
                "source_kind": "component",
                "coverage": {
                    "feature_file_count": 2,
                    "truncated": False,
                    "entry_reachable_source_files": [
                        {"path": f"/source/File{index}.kt"} for index in range(13)
                    ],
                },
            }), encoding="utf-8")
            components = []
            for index in range(35):
                components.append({
                    "source_id": f"component.ActionSheet.node_{index}",
                    "name": "Badge" if index == 0 else "Link" if index == 1 else "View",
                    "owner": "ActionSheetView",
                    "boundary_policy": "preserve" if index < 2 else "inline-allowed",
                    "call_site": {"path": entry, "line": index + 1},
                })
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": components, "blockers": []}), encoding="utf-8"
            )
            result = self.run_script_raw(
                "conversion_supervisor.py", "plan",
                "--work-dir", temp, "--target", temp / "target",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            graph = json.loads((temp / "task-graph.json").read_text())
            self.assertEqual(graph["complexity"], "L1-component-fast-path")
            self.assertFalse(graph["should_split"])
            self.assertEqual(graph["tasks"], [])
            self.assertEqual(graph["metrics"]["interaction_families"], 3)
            self.assertLess(graph["score"], 15)
            self.assertGreater(graph["metrics"]["raw_atom_score"], graph["score"])
            self.assertFalse(graph["lightweight_ui"]["required"])

    def test_component_external_effect_exits_fast_path(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-component-effect-") as temp_value:
            temp = Path(temp_value)
            entry = "/source/Uploader.kt"
            request = {
                "source_id": "request.Uploader.upload",
                "delivery_tier": "required",
                "category": "request",
                "evidence": [{"path": entry}],
            }
            (temp / "source-analysis.refined.json").write_text(json.dumps({
                "identity": {"kind": "component", "source_path": entry},
                "source_coverage": {
                    "truncated": False,
                    "complete_enough_to_claim_full_context": True,
                },
                "requests": [request],
                "delivery": {"features": [request]},
            }), encoding="utf-8")
            (temp / "analysis.json").write_text(json.dumps({
                "source_kind": "component",
                "coverage": {"feature_file_count": 1, "truncated": False},
            }), encoding="utf-8")
            (temp / "component-inventory.json").write_text(
                json.dumps({"components": [], "blockers": []}), encoding="utf-8"
            )
            self.run_script(
                "conversion_supervisor.py", "plan",
                "--work-dir", temp, "--target", temp / "target",
            )
            graph = json.loads((temp / "task-graph.json").read_text())
            self.assertFalse(graph["metrics"]["component_fast_path"]["eligible"])
            self.assertIn(
                "requests",
                graph["metrics"]["component_fast_path"]["direct_effect_collections"],
            )

    def test_component_source_preserves_explicit_demo_page_target_kind(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-target-kind-") as temp_value:
            temp = Path(temp_value)
            miniapp = temp / "miniapp"
            package = miniapp / "src" / "package-a"
            package.mkdir(parents=True)
            (miniapp / "src" / "app.jsx").write_text(
                "const subPackages = [{ root: 'package-a', pages: [] }]\n",
                encoding="utf-8",
            )
            source = temp / "ActionSheet.kt"
            source.write_text(
                "class ActionSheet : ComposeView<ActionSheetAttr, ActionSheetEvent>()\n",
                encoding="utf-8",
            )
            target = package / "pages" / "component-demo" / "action-sheet"
            work = temp / "work"
            self.run_script(
                "create_pipeline_config.py", source,
                "--miniapp-root", miniapp,
                "--kuikly-root", temp,
                "--package-root", "package-a",
                "--slug", "component-demo/action-sheet",
                "--target", target,
                "--work-dir", work,
            )
            meta = json.loads((work / "pipeline-meta.json").read_text())
            config = json.loads((work / "pipeline-config.json").read_text())
            build = next(item for item in config["stages"] if item["id"] == "build")
            prepare = next(item for item in config["stages"] if item["id"] == "prepare")
            gate_ab = next(item for item in config["stages"] if item["id"] == "gate-ab")
            gate_c = next(item for item in config["stages"] if item["id"] == "gate-c")
            self.assertEqual(meta["source_kind"], "component")
            self.assertEqual(meta["target_kind"], "page")
            self.assertEqual(config["target_lock"]["route"], "package-a/pages/component-demo/action-sheet/index")
            self.assertEqual(build["command"][build["command"].index("--kind") + 1], "page")
            self.assertTrue(any(item.endswith("source-slices/manifest.json") for item in prepare["outputs"]))
            self.assertTrue(any(item.endswith("stage-resume.json") for item in prepare["outputs"]))
            self.assertTrue(any(item.endswith("gate-ab-checkpoints.json") for item in gate_ab["outputs"]))
            self.assertTrue(any(item.endswith("unresolved-decisions.json") for item in gate_ab["outputs"]))
            self.assertTrue(any(item.endswith("validation-manifest.json") for item in gate_c["outputs"]))

            default_work = temp / "component-work"
            self.run_script(
                "create_pipeline_config.py", source,
                "--miniapp-root", miniapp,
                "--kuikly-root", temp,
                "--package-root", "package-a",
                "--slug", "action-sheet",
                "--work-dir", default_work,
            )
            default_meta = json.loads((default_work / "pipeline-meta.json").read_text())
            self.assertEqual(default_meta["target_kind"], "component")
            self.assertTrue(default_meta["target"].endswith("package-a/components/action-sheet"))

    def test_gate_checkpoint_reuses_only_fresh_success(self):
        sys.path.insert(0, str(SCRIPTS))
        try:
            spec = importlib.util.spec_from_file_location(
                "create_pipeline_config_checkpoint", SCRIPTS / "create_pipeline_config.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory(prefix="kuikly-gate-checkpoint-") as temp_value:
            temp = Path(temp_value)
            source = temp / "source.txt"
            output = temp / "output.txt"
            counter = temp / "counter.txt"
            evidence = temp / "checkpoint.json"
            source.write_text("v1", encoding="utf-8")
            code = (
                "from pathlib import Path; "
                f"p=Path({str(counter)!r}); n=int(p.read_text())+1 if p.exists() else 1; "
                f"p.write_text(str(n)); Path({str(output)!r}).write_text('ok')"
            )
            command = [sys.executable, "-c", code]
            first = module.run_checkpoint(
                "test-checkpoint", command, inputs=[source], outputs=[output],
                evidence_path=evidence,
            )
            second = module.run_checkpoint(
                "test-checkpoint", command, inputs=[source], outputs=[output],
                evidence_path=evidence,
            )
            self.assertFalse(first.reused)
            self.assertTrue(second.reused)
            self.assertEqual(counter.read_text(), "1")
            source.write_text("v2", encoding="utf-8")
            third = module.run_checkpoint(
                "test-checkpoint", command, inputs=[source], outputs=[output],
                evidence_path=evidence,
            )
            self.assertFalse(third.reused)
            self.assertEqual(counter.read_text(), "2")

    def test_gate_delta_contains_only_unresolved_decisions(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-gate-delta-") as temp_value:
            temp = Path(temp_value)
            plan = temp / "plan.json"
            mapping = temp / "mapping.json"
            interactions = temp / "interactions.json"
            output = temp / "delta.json"
            plan.write_text(json.dumps({
                "blockers": ["route.checkout: destination unresolved"],
            }), encoding="utf-8")
            mapping.write_text(json.dumps({
                "mapping_inventory": [
                    {
                        "source_id": "state.checked", "status": "planned",
                        "mapping_level": "direct", "target": "index.jsx",
                        "target_contract": {"kind": "state"},
                    },
                    {
                        "source_id": "route.checkout", "status": "blocked",
                        "mapping_level": "project-adapter", "target": None,
                        "target_contract": "unresolved",
                    },
                ],
            }), encoding="utf-8")
            interactions.write_text(json.dumps({
                "interactions": [{
                    "interaction_id": "checkout", "status": "blocked",
                    "source_ids": ["route.checkout"],
                }],
            }), encoding="utf-8")
            self.run_script(
                "build_gate_delta.py", "--plan", plan, "--mapping", mapping,
                "--interactions", interactions, "--output", output,
            )
            delta = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(delta["status"], "waiting-codex")
            self.assertEqual(delta["source_ids"], ["route.checkout"])
            self.assertNotIn("state.checked", json.dumps(delta))

    def test_runtime_stage_marks_empty_contract_set_not_applicable(self):
        sys.path.insert(0, str(SCRIPTS))
        try:
            spec = importlib.util.spec_from_file_location(
                "create_pipeline_config_runtime", SCRIPTS / "create_pipeline_config.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory(prefix="kuikly-runtime-na-") as temp_value:
            temp = Path(temp_value)
            (temp / "interaction-contracts.resolved.json").write_text(
                json.dumps({"interactions": []}), encoding="utf-8"
            )
            meta = temp / "meta.json"
            meta.write_text(json.dumps({
                "source": str(temp / "Source.kt"),
                "miniapp_root": str(temp / "miniapp"),
                "work_dir": str(temp),
                "target": str(temp / "target"),
                "compiled_target": str(temp / "compiled"),
            }), encoding="utf-8")
            module.execute_stage("runtime", meta)
            runtime = json.loads((temp / "runtime-results.json").read_text())
            self.assertEqual(runtime["status"], "pending-runtime")
            self.assertEqual(runtime["results"][0]["interaction_id"], "__first_screen__")
            self.assertEqual(runtime["results"][0]["status"], "pending-runtime")

    def test_finalize_detects_identical_report_rewrite_by_mtime(self):
        spec = importlib.util.spec_from_file_location(
            "finalize_conversion_report", SCRIPTS / "finalize_conversion_report.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-finalize-rewrite-") as temp_value:
            report = Path(temp_value) / "conversion-report.md"
            report.write_text("same report\n", encoding="utf-8")
            previous_mtime_ns = report.stat().st_mtime_ns
            report.write_text("same report\n", encoding="utf-8")
            self.assertTrue(module.report_was_written(report, previous_mtime_ns))

    def test_mapping_hash_ignores_finalize_audit_only(self):
        spec = importlib.util.spec_from_file_location(
            "run_conversion_pipeline_hash", SCRIPTS / "run_conversion_pipeline.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="kuikly-mapping-hash-") as temp_value:
            temp = Path(temp_value)
            mapping = temp / "mapping-inventory.resolved.json"
            document = {"mapping_inventory": [{"source_id": "state.value", "status": "implemented"}]}
            mapping.write_text(json.dumps(document), encoding="utf-8")
            original = module.content_hash([str(mapping)], temp)
            document["audit"] = {"generated_at": "2099-01-01T00:00:00Z"}
            mapping.write_text(json.dumps(document), encoding="utf-8")
            self.assertEqual(original, module.content_hash([str(mapping)], temp))
            document["mapping_inventory"][0]["status"] = "missing"
            mapping.write_text(json.dumps(document), encoding="utf-8")
            self.assertNotEqual(original, module.content_hash([str(mapping)], temp))

    def test_waiting_codex_does_not_force_finalize(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-wait-no-finalize-") as temp_value:
            temp = Path(temp_value)
            implementation = temp / "index.jsx"
            finalize_marker = temp / "finalized.txt"
            config = {
                "scope": "partial",
                "partial_reason": "test waiting-codex pause",
                "work_dir": str(temp),
                "stages": [
                    {"id": "implementation", "manual": True, "outputs": [str(implementation)]},
                    {
                        "id": "finalize",
                        "command": [
                            sys.executable, "-c",
                            f"from pathlib import Path; Path({str(finalize_marker)!r}).write_text('bad')",
                        ],
                        "outputs": [str(finalize_marker)],
                    },
                ],
            }
            config_path = temp / "pipeline.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            result = self.run_script_raw("run_conversion_pipeline.py", "--config", config_path)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(finalize_marker.exists())

    def test_semantic_analyzer_resolves_symbolic_local_asset_chain(self):
        spec = importlib.util.spec_from_file_location(
            "source_semantics_assets", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = {
            "path": Path("/tmp/Assets.kt"),
            "text": 'val ICON_PAY get() = ImageUri.pageAssets("pay.png").toUrl(PAGE)\n',
        }
        view_tree = {"roots": [{
            "id": "ui.Image.1", "component": "Image", "children": [],
            "source_location": {"path": "/tmp/Page.kt", "line": 8},
            "content_inputs": [{
                "kind": "image", "attribute": "src", "expression": "ICON_PAY", "line": 9,
            }],
        }]}
        assets, _ = module.build_visual_content_inventories(
            view_tree, [source], [{"reference": "pay.png", "matches": ["/tmp/pay.png"]}]
        )
        self.assertEqual(assets[0]["asset_kind"], "page_assets")
        self.assertEqual(assets[0]["resolution_chain"], ["ICON_PAY"])
        self.assertEqual(assets[0]["asset_name"], "pay.png")
        self.assertEqual(assets[0]["local_path"], "/tmp/pay.png")
        self.assertEqual(assets[0]["status"], "source-resolved")

        unresolved, _ = module.build_visual_content_inventories(view_tree, [], [])
        self.assertEqual(unresolved[0]["status"], "source-review-required")

        dynamic_source = {
            "path": Path("/tmp/ModeSelector.kt"),
            "text": (
                "fun option(imagePath: String) { ImageUri.pageAssets(imagePath) }\n"
                "fun body() { option(imagePath = \"simple.png\"); "
                "option(imagePath = \"standard.png\") }\n"
            ),
        }
        dynamic_tree = {"roots": [{
            "id": "ui.Image.dynamic", "component": "Image", "children": [],
            "source_location": {"path": "/tmp/ModeSelector.kt", "line": 1},
            "content_inputs": [{
                "kind": "image", "attribute": "src",
                "expression": "ImageUri.pageAssets(imagePath)", "line": 1,
            }],
        }]}
        dynamic_assets, _ = module.build_visual_content_inventories(
            dynamic_tree,
            [dynamic_source],
            [
                {"reference": "simple.png", "matches": ["/tmp/simple.png"]},
                {"reference": "standard.png", "matches": ["/tmp/standard.png"]},
            ],
        )
        self.assertEqual(
            {item["asset_name"] for item in dynamic_assets},
            {"simple.png", "standard.png"},
        )
        self.assertTrue(all(item["status"] == "source-resolved" for item in dynamic_assets))
        transform = module.semantic_witnesses(
            "items.filter { it.isTop != 2 }.sortBy { it.shopNameInitial }; "
            "val initial = item.shopNameInitial; initial[0]"
        )
        self.assertIn(
            {"kind": "sort-field", "field": "shopNameInitial"},
            transform["witnesses"],
        )

    def test_collector_resolves_asset_name_passed_as_constant_argument(self):
        spec = importlib.util.spec_from_file_location(
            "collector_symbolic_assets", SCRIPTS / "analyze_kuikly_page.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        path = Path("/tmp/SymbolicAsset.kt")
        text = """
private const val LOADING_ASSET = "component/loading.pag"
fun body() { PAG { attr { src(ImageUri.commonAssets(LOADING_ASSET)) } } }
"""
        aggregate, _ = module.aggregate_analysis(
            [{"path": str(path)}], {path: {"text": text}}
        )
        self.assertIn("component/loading.pag", aggregate["assets"])

        dynamic = """
fun option(imagePath: String) { Image { attr { src(ImageUri.pageAssets(imagePath)) } } }
fun body() {
  option(imagePath = "stock_mode_simple.png")
  option(imagePath = "stock_mode_standard.png")
}
"""
        dynamic_aggregate, _ = module.aggregate_analysis(
            [{"path": str(path)}], {path: {"text": dynamic}}
        )
        self.assertEqual(
            set(dynamic_aggregate["assets"]),
            {"stock_mode_simple.png", "stock_mode_standard.png"},
        )

    def test_semantic_defaults_and_generic_constructor_types_are_confirmed(self):
        spec = importlib.util.spec_from_file_location(
            "source_semantics_defaults", SCRIPTS / "analyze_source_semantics.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = {
            "path": Path("/tmp/Defaults.kt"),
            "text": (
                "class Defaults {\n"
                "  val flag = pagerData.params.optBoolean(\"flag\")\n"
                "  val item = pagerData.params.optString(\"item\")\n"
                "  val photos = pagerData.params.optJSONArray(\"photos\")\n"
                "  var ref = Ref<ScrollerView<*,*>>()\n"
                "  fun use() { println(ref) }\n"
                "}\n"
            ),
        }
        analysis = {"source_path": str(source["path"]), "class_name": "Defaults", "call_sites": []}
        params = module.extract_params([source], analysis)
        self.assertEqual(
            {item["name"]: item["default"] for item in params},
            {"flag": "false", "item": '\"\"', "photos": "null"},
        )
        functions = module.collect_functions([source])
        state = module.extract_state([source], analysis, functions)
        ref = next(item for item in state if item["name"] == "ref")
        self.assertEqual(ref["type"], "Ref<ScrollerView<*,*>>")

    def test_resolved_boundary_keeps_atomic_asset_obligation(self):
        spec = importlib.util.spec_from_file_location(
            "resolve_asset_contract", SCRIPTS / "resolve_conversion_plan.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(SCRIPTS))
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path.pop(0)
        entry = {"source_id": "asset.pay", "source": "ICON_PAY", "category": "asset"}
        resolved, blockers = module.deterministic_contract(entry, {
            "source_ref": "ICON_PAY",
            "resolved_source_ref": 'ImageUri.pageAssets("pay.png").toUrl(PAGE)',
            "asset_kind": "page_assets",
            "asset_name": "pay.png",
            "local_path": "/tmp/pay.png",
        }, "src/kuikly-page/pages/demo")
        self.assertFalse(blockers)
        self.assertEqual(resolved["target_contract"]["mapping_strategy"], "copy-local")
        self.assertTrue(resolved["target_contract"]["target_asset"].endswith("/assets/pay.png"))

    def test_target_build_rejects_forwarded_dynamic_class_trapped_in_parent(self):
        spec = importlib.util.spec_from_file_location(
            "targeted_taro_dynamic_style", SCRIPTS / "targeted_taro_build.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="target-build-forwarded-style-") as value:
            root = Path(value)
            parent = root / "components/friend/index"
            child = root / "components/wg-image/index"
            parent.parent.mkdir(parents=True)
            child.parent.mkdir(parents=True)
            Path(f"{parent}.js").write_text(
                'propsManager.set({"className":"friend-item__avatar"}, "wg-image", 0)\n',
                encoding="utf-8",
            )
            Path(f"{parent}.json").write_text(json.dumps({
                "component": True, "usingComponents": {"wg-image": "../wg-image/index"},
            }), encoding="utf-8")
            Path(f"{parent}.wxml").write_text("<wg-image />\n", encoding="utf-8")
            Path(f"{parent}.wxss").write_text(".friend-item__avatar{width:40px;height:40px}\n")
            Path(f"{child}.js").write_text("Component({})\n", encoding="utf-8")
            Path(f"{child}.json").write_text(json.dumps({"component": True}), encoding="utf-8")
            Path(f"{child}.wxml").write_text(
                '<image class="{{\'wg-image \' + className}}" />\n', encoding="utf-8"
            )
            Path(f"{child}.wxss").write_text(".wg-image{display:block}\n", encoding="utf-8")
            _, failures = module.verify_component_graph(root, parent)
            self.assertTrue(any("forwards className" in item for item in failures))
            Path(f"{child}.wxss").write_text(
                ".wg-image{display:block}.friend-item__avatar{width:40px;height:40px}\n",
                encoding="utf-8",
            )
            _, repaired = module.verify_component_graph(root, parent)
            self.assertFalse(repaired)

    def test_source_target_contracts_are_risk_adaptive_for_transforms_and_assets(self):
        with tempfile.TemporaryDirectory(prefix="source-target-contracts-") as value:
            root = Path(value)
            source = root / "Friends.kt"
            target = root / "target"
            target.mkdir()
            asset = root / "pay.png"
            asset.write_bytes(b"real-local-asset")
            source.write_text("""
fun groupFriends(list: List<Friend>) = list
  .filter { it.isTop != 0 && it.isTop != 2 }
  .sortedBy { it.shopNameInitial }
  .groupBy { item ->
    val initial = item.shopNameInitial
    initial[0]
  }
""", encoding="utf-8")
            analysis = root / "analysis.json"
            analysis.write_text(json.dumps({
                "analyzed_source_files": [str(source)],
                "asset_inventory": [{
                    "source_id": "asset.pay", "asset_kind": "page_assets",
                    "local_path": str(asset), "source_ref": "ICON_PAY",
                }],
            }), encoding="utf-8")
            output = root / "report.json"
            (target / "index.jsx").write_text(
                "const rows = list.filter(item => item.isTop !== 0);\n", encoding="utf-8"
            )
            failed = self.run_script_raw(
                "validate_source_target_contracts.py", "--source-analysis", analysis,
                "--target", target, "--output", output, "--json",
            )
            self.assertNotEqual(failed.returncode, 0)
            report = json.loads(output.read_text())
            self.assertTrue(any("witness" in item for item in report["failures"]))
            self.assertTrue(any("byte-identical" in item for item in report["failures"]))

            (target / "index.jsx").write_text("""
const visible = list.filter(item => item.isTop !== 0 && item.isTop !== 2)
  .sort((left, right) => left.shopNameInitial.localeCompare(right.shopNameInitial));
const key = item.shopNameInitial[0];
""", encoding="utf-8")
            (target / "pay.png").write_bytes(asset.read_bytes())
            passed = self.run_script_raw(
                "validate_source_target_contracts.py", "--source-analysis", analysis,
                "--target", target, "--output", output, "--json",
            )
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)


if __name__ == "__main__":
    unittest.main()
