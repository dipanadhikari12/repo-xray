"""Shared file-discovery, ignore-matching, and formatting helpers for repo-xray."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

DEFAULT_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "node_modules",
        "dist",
        "build",
        "out",
        "target",
        ".next",
        ".nuxt",
        "coverage",
        ".idea",
        ".vscode",
    }
)

LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".cpp": "C++",
    ".cc": "C++",
    ".c": "C",
    ".h": "C/C++ Header",
    ".hpp": "C/C++ Header",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
    ".md": "Markdown",
}

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".svgz",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".pyc",
        ".pyo",
        ".whl",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".sqlite",
        ".db",
    }
)


def parse_extra_excludes(raw: Iterable[str] | None) -> set[str]:
    """Normalize comma-separated or repeated exclude directory/file names."""
    excludes: set[str] = set()
    if not raw:
        return excludes
    for item in raw:
        for part in item.split(","):
            cleaned = part.strip().strip("/\\")
            if cleaned:
                excludes.add(cleaned)
    return excludes


def iter_source_files(
    root: Path,
    extra_excludes: Iterable[str] | None = None,
    max_file_bytes: int = 1_500_000,
) -> list[Path]:
    """Walk `root` and return sorted non-binary files, skipping ignored directories."""
    ignored = set(DEFAULT_IGNORE_DIRS) | parse_extra_excludes(extra_excludes)
    files: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in ignored and not d.endswith(".egg-info")
        )
        current_dir = Path(dirpath)
        for filename in sorted(filenames):
            if filename in ignored:
                continue
            path = current_dir / filename
            if path.suffix.lower() in BINARY_EXTENSIONS:
                continue
            try:
                if path.stat().st_size > max_file_bytes:
                    continue
            except OSError:
                continue
            files.append(path)

    return files


def read_text_safe(path: Path) -> str | None:
    """Read UTF-8 text safely, returning None for binary or unreadable files."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def rel_posix(path: Path, root: Path) -> str:
    """Return a forward-slash path relative to `root`."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def detect_language(path: Path) -> str:
    """Map a file extension to a human-readable language name."""
    return LANGUAGE_BY_EXT.get(path.suffix.lower(), "Other")
