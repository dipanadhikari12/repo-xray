"""Tests for repo-xray dependency graph, cycle detection, and blast radius."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT_DIR / ".agents" / "skills" / "repo-xray" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import blast_radius


class BlastRadiusTests(unittest.TestCase):
    def test_python_src_layout_blast_radius_and_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            pkg = repo / "src" / "myapp"
            tests_dir = repo / "tests"
            pkg.mkdir(parents=True)
            tests_dir.mkdir()

            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "tokens.py").write_text("def issue():\n    return 'tok'\n", encoding="utf-8")
            (pkg / "auth.py").write_text("from .tokens import issue\n", encoding="utf-8")
            (pkg / "api.py").write_text("from myapp import auth\n", encoding="utf-8")
            (pkg / "unused_helper.py").write_text("X = 1\n", encoding="utf-8")
            (tests_dir / "test_api.py").write_text("import myapp.api\n", encoding="utf-8")

            report = blast_radius.analyze_graph(repo, target="myapp.tokens")
            ta = report["target_analysis"]

            self.assertEqual(ta["target"], "src/myapp/tokens.py")
            self.assertEqual(ta["direct_dependents"], ["src/myapp/auth.py"])
            self.assertEqual(ta["transitive_dependents_count"], 3)
            self.assertEqual(ta["affected_tests"], ["tests/test_api.py"])
            self.assertIn("src/myapp/unused_helper.py", report["orphan_candidates"])

    def test_cycle_detection_and_jsts_imports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            web = repo / "web"
            (web / "utils").mkdir(parents=True)

            (web / "utils" / "index.ts").write_text(
                "export { a } from '../a';\n", encoding="utf-8"
            )
            (web / "a.ts").write_text(
                "import { b } from './b';\nexport const a = b;\n", encoding="utf-8"
            )
            (web / "b.ts").write_text(
                "import { helper } from './utils';\nexport const b = helper;\n", encoding="utf-8"
            )

            report = blast_radius.analyze_graph(repo)
            self.assertEqual(report["summary"]["circular_groups"], 1)
            cycle_members = report["cycles"][0]["members"]
            self.assertEqual(
                cycle_members,
                ["web/a.ts", "web/b.ts", "web/utils/index.ts"],
            )

    def test_cli_missing_target_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "mod.py").write_text("x = 1\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = blast_radius.main([str(repo), "--target", "does_not_exist.py", "--format", "json"])
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertIn("target_error", payload)

    def test_dot_prefixed_directory_target_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            scripts = repo / ".agents" / "skills" / "demo" / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "_common.py").write_text("VALUE = 1\n", encoding="utf-8")
            (scripts / "runner.py").write_text("from _common import VALUE\n", encoding="utf-8")

            report = blast_radius.analyze_graph(
                repo, target=".agents/skills/demo/scripts/_common.py"
            )
            self.assertNotIn("target_error", report)
            ta = report["target_analysis"]
            self.assertEqual(ta["target"], ".agents/skills/demo/scripts/_common.py")
            self.assertEqual(ta["direct_dependents"], [".agents/skills/demo/scripts/runner.py"])


if __name__ == "__main__":
    unittest.main()
