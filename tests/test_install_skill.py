"""Tests for install_skill.py portable skill installer."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import install_skill


class InstallSkillTests(unittest.TestCase):
    def test_dry_run_and_dest_install(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest_repo = Path(tmp)
            rc_dry = install_skill.main(["--dest", str(dest_repo), "--dry-run"])
            self.assertEqual(rc_dry, 0)
            installed_dir = dest_repo / ".agents" / "skills" / "repo-xray"
            self.assertFalse(installed_dir.exists())

            rc_install = install_skill.main(["--dest", str(dest_repo)])
            self.assertEqual(rc_install, 0)
            self.assertTrue((installed_dir / "SKILL.md").is_file())
            self.assertTrue((installed_dir / "references" / "rubric.md").is_file())
            self.assertTrue((installed_dir / "scripts" / "xray.py").is_file())
            self.assertTrue((installed_dir / "scripts" / "blast_radius.py").is_file())

            rc_exists = install_skill.main(["--dest", str(dest_repo)])
            self.assertEqual(rc_exists, 1)

            rc_force = install_skill.main(["--dest", str(dest_repo), "--force"])
            self.assertEqual(rc_force, 0)


if __name__ == "__main__":
    unittest.main()
