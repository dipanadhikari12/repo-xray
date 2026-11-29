"""Tests for repo-xray cartography, complexity, and hygiene scanner."""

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

import xray


class XRayTests(unittest.TestCase):
    def test_scan_complexity_hygiene_and_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
            (repo / "node_modules" / "ignored.js").parent.mkdir(parents=True)
            (repo / "node_modules" / "ignored.js").write_text("debugger;\n", encoding="utf-8")

            src_dir = repo / "src"
            src_dir.mkdir()
            (src_dir / "complex.py").write_text(
                "\n".join(
                    [
                        "# TODO: simplify dispatch later",
                        "API_TOKEN = 'ghp_1234567890abcdefghij1234'",
                        "SAFE_DUMMY = 'your_placeholder_token_here'",
                        "",
                        "def gnarly(a, b, c, d, e, f):",
                        "    if a and b:",
                        "        for item in c:",
                        "            if item > 0:",
                        "                try:",
                        "                    if d or e:",
                        "                        return f",
                        "                except ValueError:",
                        "                    return None",
                        "    breakpoint()",
                        "    return 0",
                    ]
                ),
                encoding="utf-8",
            )

            report = xray.scan_repository(repo, max_file_lines=10, top_n=5)

            self.assertEqual(report["manifests"], ["pyproject.toml"])
            self.assertEqual(report["summary"]["total_files"], 2)
            self.assertEqual(report["summary"]["secret_findings"], 1)
            self.assertEqual(report["summary"]["debug_findings"], 1)
            self.assertEqual(report["summary"]["debt_markers"], 1)
            self.assertEqual(report["summary"]["large_files_count"], 1)

            hotspot = report["function_hotspots"][0]
            self.assertEqual(hotspot["name"], "gnarly")
            self.assertEqual(hotspot["params"], 6)
            self.assertGreaterEqual(hotspot["complexity"], 7)
            self.assertGreaterEqual(hotspot["max_nesting"], 4)

            secret = next(h for h in report["hygiene_findings"] if h["kind"] == "secret")
            self.assertNotIn("abcdefghij", secret["preview"])
            self.assertIn("...", secret["preview"])

    def test_cli_json_and_markdown_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

            json_buf = io.StringIO()
            with redirect_stdout(json_buf):
                rc = xray.main([str(repo), "--format", "json"])
            self.assertEqual(rc, 0)
            payload = json.loads(json_buf.getvalue())
            self.assertEqual(payload["summary"]["total_files"], 1)

            md_buf = io.StringIO()
            with redirect_stdout(md_buf):
                rc_md = xray.main([str(repo), "--format", "markdown"])
            self.assertEqual(rc_md, 0)
            self.assertIn("# Repo X-Ray Report:", md_buf.getvalue())
            self.assertIn("Python", md_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
