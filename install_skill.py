#!/usr/bin/env python3
"""Install the portable repo-xray AI skill into a workspace or global Antigravity config."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SKILL_NAME = "repo-xray"
SOURCE_SKILL_DIR = Path(__file__).resolve().parent / ".agents" / "skills" / SKILL_NAME


def resolve_target_dir(dest: str | None, use_global: bool) -> Path:
    if use_global:
        return Path.home() / ".gemini" / "config" / "skills" / SKILL_NAME
    assert dest is not None
    return Path(dest).resolve() / ".agents" / "skills" / SKILL_NAME


def install_skill(target_dir: Path, force: bool = False, dry_run: bool = False) -> int:
    if not SOURCE_SKILL_DIR.is_dir():
        print(f"Error: source skill directory missing: {SOURCE_SKILL_DIR}", file=sys.stderr)
        return 2

    if target_dir.exists() and not force:
        print(
            f"Error: destination already exists: {target_dir} (pass --force to overwrite)",
            file=sys.stderr,
        )
        return 1

    if dry_run:
        print(f"[DRY RUN] Would copy '{SOURCE_SKILL_DIR}' -> '{target_dir}'")
        return 0

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if target_dir.exists():
        shutil.rmtree(target_dir)
    shutil.copytree(
        SOURCE_SKILL_DIR,
        target_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    print(f"Installed '{SKILL_NAME}' skill to: {target_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install the repo-xray AI skill into a workspace or global ~/.gemini/config/skills."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--global",
        dest="use_global",
        action="store_true",
        help="Install into ~/.gemini/config/skills/repo-xray",
    )
    group.add_argument(
        "--dest",
        help="Target project root directory (installs into <dest>/.agents/skills/repo-xray)",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing skill directory")
    parser.add_argument("--dry-run", action="store_true", help="Print planned action without modifying disk")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target = resolve_target_dir(args.dest, args.use_global)
    return install_skill(target, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
