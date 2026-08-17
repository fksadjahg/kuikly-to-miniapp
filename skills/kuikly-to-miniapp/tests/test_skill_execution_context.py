import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skill_execution_context.py"
CONFIRMATION = "I-read-every-required-entry"


class SkillExecutionContextTest(unittest.TestCase):
    def run_context(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            check=False,
            capture_output=True,
            text=True,
        )

    def test_receipt_is_required_and_invalidated_by_task_fact_change(self):
        with tempfile.TemporaryDirectory(prefix="kuikly-skill-context-") as directory:
            work = Path(directory)
            (work / "capability-reading-plan.json").write_text(json.dumps({
                "reading_plan": {
                    "always": ["mapping/mapping-rules.md §1、§15"],
                    "capability_sections": {
                        "state": ["mapping/mapping-rules.md §2–4"],
                    },
                },
            }), encoding="utf-8")
            source_analysis = work / "source-analysis.json"
            source_analysis.write_text('{"version": 1}\n', encoding="utf-8")

            first = self.run_context(
                "check", "--work-dir", str(work), "--phase", "gate-ab",
            )
            self.assertEqual(first.returncode, 2, first.stderr)
            request = json.loads(
                (work / "skill-context" / "gate-ab-request.json").read_text(encoding="utf-8")
            )
            mapping = next(
                item for item in request["required_reads"]
                if item["path"].endswith("references/mapping/mapping-rules.md")
            )
            self.assertIn("§2–4", mapping["scope"])

            acknowledged = self.run_context(
                "acknowledge", "--work-dir", str(work), "--phase", "gate-ab",
                "--confirm-read", CONFIRMATION,
            )
            self.assertEqual(acknowledged.returncode, 0, acknowledged.stderr)
            ready = self.run_context(
                "check", "--work-dir", str(work), "--phase", "gate-ab",
            )
            self.assertEqual(ready.returncode, 0, ready.stderr)

            source_analysis.write_text('{"version": 2}\n', encoding="utf-8")
            stale = self.run_context(
                "check", "--work-dir", str(work), "--phase", "gate-ab",
            )
            self.assertEqual(stale.returncode, 2, stale.stderr)
            self.assertIn("waiting-skill-context", stale.stdout)


if __name__ == "__main__":
    unittest.main()
