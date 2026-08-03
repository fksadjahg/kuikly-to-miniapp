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

    def test_gate_b_accepts_planned_targets_without_implementation_evidence(self):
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
            self.assertTrue(target.joinpath("conversion-report.json").is_file())
            self.assertTrue(target.joinpath("conversion-report.md").is_file())
            self.assertIn("尚未解析的 Kuikly 组件", index_jsx)
            self.assertNotIn("Unresolved Kuikly components", index_jsx)
            self.assertIn("'pages/sample/index'", app_file.read_text(encoding="utf-8"))

    def test_documented_gate_b_command_includes_component_inventory(self):
        staged_reading = (
            ROOT / "references" / "workflow" / "staged-reading.md"
        ).read_text(encoding="utf-8")
        gate_command = staged_reading.split(
            "python3 scripts/enforce_generation_gates.py", 1
        )[1].split("```", 1)[0]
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
                ".row { height: 112px; padding: 16px 24px; }\n",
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
                        "target_value": "112px",
                        "conversion": "scaled",
                    },
                    {
                        "source_id": "visual.ui.Sample.1.padding.3",
                        "target_file": "index.scss",
                        "target_locator": ".row",
                        "target_property": "padding",
                        "target_value": "16px 24px",
                        "conversion": "scaled",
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
            matrix["rows"][1]["target_value"] = "56px"
            (target / "index.scss").write_text(
                ".row { height: 56px; padding: 16px 24px; }\n", encoding="utf-8"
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
            self.assertIn("expected=112", result.stdout)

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
            (temp / "index.jsx").write_text(
                """// Kuikly 来源：测试页面
import Taro from '@tarojs/taro'
import { View } from '@tarojs/components'

export default function SamplePage() {
  return <View className='row'>好友</View>
}
""",
                encoding="utf-8",
            )
            (temp / "index.scss").write_text(
                ".row { height: 112px; }\n", encoding="utf-8"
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
                    "target_evidence": ["index.scss:.row height=112px"],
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
                        "target_value": "112px",
                        "conversion": "scaled",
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
            (temp / "index.wxml").write_text("<view>好友</view>\n", encoding="utf-8")
            self.write_build_evidence(
                temp / "build-evidence.json",
                temp,
                [temp / "index.jsx", temp / "index.scss"],
                [temp / "index.wxml"],
            )
            result = self.run_script_raw(
                "enforce_delivery_gates.py",
                "--source-analysis", temp / "analysis.json",
                "--mapping", temp / "mapping.json",
                "--component-inventory", temp / "inventory.json",
                "--component-coverage", temp / "coverage.json",
                "--ui-matrix", temp / "matrix.json",
                "--interaction-contracts", temp / "interactions.json",
                "--miniapp-root", MINIAPP_ROOT,
                "--build-evidence", temp / "build-evidence.json",
                "--target", temp,
                "--compiled-target", temp,
                "--report-out", temp / "gate-c.json",
                "--runtime-unavailable",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            gate = json.loads((temp / "gate-c.json").read_text(encoding="utf-8"))
            self.assertTrue(gate["passed"])
            self.assertEqual(gate["validation_scope"], "static-only")
            self.assertTrue(gate["runtime_pending"])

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
            self.assertTrue(any(item.endswith("kotlin-ast.json") for item in ui_task["inputs"]))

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
            self.assertIn("112px", (target / "index.scss").read_text(encoding="utf-8"))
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


if __name__ == "__main__":
    unittest.main()
