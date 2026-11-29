#!/usr/bin/env python3
"""repo-xray: Fast codebase cartography, complexity hotspot, and hygiene auditor."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import detect_language, iter_source_files, read_text_safe, rel_posix

MANIFEST_NAMES: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "requirements.txt",
        "Pipfile",
        "package.json",
        "tsconfig.json",
        "Cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "Gemfile",
        "composer.json",
        "Dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        ".env.example",
        "Makefile",
        "SKILL.md",
    }
)

CODE_LANGUAGES: frozenset[str] = frozenset(
    {
        "Python",
        "JavaScript",
        "TypeScript",
        "Go",
        "Rust",
        "Java",
        "Kotlin",
        "Ruby",
        "PHP",
        "C#",
        "C++",
        "C",
        "Shell",
        "PowerShell",
    }
)

DEBT_PATTERN = re.compile(r"(?:#|//|/\*|--|<!--)\s*\b(TODO|FIXME|HACK|XXX|BUG)\b[:\s-]*(.*)$")

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS Access Key", re.compile(r"\b(AKIA[0-9A-Z]{16})\b")),
    ("GitHub Token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{20,})\b")),
    (
        "Private Key Header",
        re.compile(r"(-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----)"),
    ),
    (
        "Hardcoded Credential",
        re.compile(
            r"(?i)\b(?:api_?key|secret_?key|access_?token|auth_?token|private_?key|client_?secret|password|passwd)\b"
            r"\s*[:=]\s*[\"']([^\"'\r\n]{8,})[\"']"
        ),
    ),
]

PLACEHOLDER_TOKENS: tuple[str, ...] = (
    "example",
    "sample",
    "dummy",
    "placeholder",
    "changeme",
    "replace_me",
    "your_",
    "your-",
    "<your",
    "xxx",
    "test_",
    "fake_",
    "mock_",
    "${",
    "{{",
)

DEBUG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("JS/TS debugger statement", re.compile(r"^\s*debugger\s*;?\s*$")),
]

CONTROL_NODES: tuple[type[ast.AST], ...] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.ExceptHandler,
)


@dataclass(frozen=True)
class FunctionHotspot:
    file: str
    name: str
    line: int
    lines: int
    complexity: int
    max_nesting: int
    params: int
    risk_score: int


@dataclass(frozen=True)
class FileHotspot:
    file: str
    language: str
    total_lines: int
    code_lines: int
    max_indent_depth: int


@dataclass(frozen=True)
class DebtItem:
    file: str
    line: int
    tag: str
    text: str


@dataclass(frozen=True)
class HygieneFinding:
    file: str
    line: int
    kind: str
    category: str
    preview: str


def _mask_secret(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _looks_like_placeholder(value: str) -> bool:
    lower = value.lower().strip()
    if any(token in lower for token in PLACEHOLDER_TOKENS):
        return True
    if len(set(lower)) <= 2:
        return True
    return False


def _find_python_debug_calls(rel_path: str, tree: ast.AST, lines: list[str]) -> list[HygieneFinding]:
    """Detect actual Python breakpoint()/pdb.set_trace() calls via AST."""
    findings: list[HygieneFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        label: str | None = None
        if isinstance(func, ast.Name) and func.id == "breakpoint":
            label = "Python breakpoint()"
        elif (
            isinstance(func, ast.Attribute)
            and func.attr == "set_trace"
            and isinstance(func.value, ast.Name)
            and func.value.id in {"pdb", "ipdb"}
        ):
            label = f"Python {func.value.id}.set_trace()"

        if label:
            lineno = getattr(node, "lineno", 1)
            preview = lines[lineno - 1].strip()[:80] if 1 <= lineno <= len(lines) else label
            findings.append(
                HygieneFinding(
                    file=rel_path,
                    line=lineno,
                    kind="debug",
                    category=label,
                    preview=preview,
                )
            )
    return findings


def _count_params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    args = node.args
    total = len(args.posonlyargs) + len(args.args) + len(args.kwonlyargs)
    if args.vararg:
        total += 1
    if args.kwarg:
        total += 1
    return total


def _analyze_python_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[int, int]:
    """Return (cyclomatic_complexity, max_nesting_depth) for a Python function AST."""
    complexity = 1
    max_nesting = 0

    def walk(stmt: ast.AST, depth: int) -> None:
        nonlocal complexity, max_nesting
        next_depth = depth
        if isinstance(stmt, CONTROL_NODES):
            next_depth = depth + 1
            if next_depth > max_nesting:
                max_nesting = next_depth

        if isinstance(
            stmt,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
                ast.With,
                ast.AsyncWith,
                ast.IfExp,
                ast.Assert,
            ),
        ):
            complexity += 1
        elif hasattr(ast, "match_case") and isinstance(stmt, ast.match_case):
            complexity += 1
        elif isinstance(stmt, ast.BoolOp):
            complexity += max(0, len(stmt.values) - 1)
        elif isinstance(stmt, ast.comprehension):
            complexity += 1 + len(stmt.ifs)

        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            walk(child, next_depth)

    for body_node in node.body:
        walk(body_node, 0)

    return complexity, max_nesting


def _analyze_python_tree(rel_path: str, tree: ast.AST) -> list[FunctionHotspot]:
    """Extract function complexity/size hotspots from a parsed Python AST."""
    hotspots: list[FunctionHotspot] = []

    def visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                cls_prefix = f"{prefix}{child.name}."
                visit(child, cls_prefix)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = f"{prefix}{child.name}"
                complexity, max_nesting = _analyze_python_function(child)
                end_line = getattr(child, "end_lineno", child.lineno) or child.lineno
                length = max(1, end_line - child.lineno + 1)
                params = _count_params(child)
                risk_score = (complexity * 3) + (max_nesting * 4) + (length // 15) + max(0, params - 4) * 2
                hotspots.append(
                    FunctionHotspot(
                        file=rel_path,
                        name=qualname,
                        line=child.lineno,
                        lines=length,
                        complexity=complexity,
                        max_nesting=max_nesting,
                        params=params,
                        risk_score=risk_score,
                    )
                )
                visit(child, f"{qualname}.")

    visit(tree)
    return hotspots


def _estimate_indent_depth(lines: list[str]) -> int:
    max_depth = 0
    for line in lines:
        stripped = line.lstrip(" \t")
        if not stripped:
            continue
        indent = len(line) - len(stripped)
        tabs_equiv = indent // 4 if "\t" not in line[:indent] else line[:indent].count("\t") + (indent // 4)
        if tabs_equiv > max_depth:
            max_depth = tabs_equiv
    return max_depth


def _scan_lines_for_hygiene(
    rel_path: str,
    language: str,
    lines: list[str],
) -> tuple[list[DebtItem], list[HygieneFinding]]:
    debt_items: list[DebtItem] = []
    findings: list[HygieneFinding] = []
    is_test_file = "/tests/" in f"/{rel_path}" or rel_path.startswith("tests/") or "test_" in Path(rel_path).name

    for idx, line in enumerate(lines, start=1):
        debt_match = DEBT_PATTERN.search(line)
        if debt_match:
            tag = debt_match.group(1)
            msg = debt_match.group(2).strip()[:100]
            debt_items.append(DebtItem(file=rel_path, line=idx, tag=tag, text=msg))

        for label, pattern in DEBUG_PATTERNS:
            if label.startswith("JS/TS") and language not in {"JavaScript", "TypeScript"}:
                continue
            if pattern.search(line):
                findings.append(
                    HygieneFinding(
                        file=rel_path,
                        line=idx,
                        kind="debug",
                        category=label,
                        preview=line.strip()[:80],
                    )
                )

        for label, pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            captured = match.group(1)
            if label == "Hardcoded Credential" and _looks_like_placeholder(captured):
                continue
            if is_test_file and label == "Hardcoded Credential":
                continue
            findings.append(
                HygieneFinding(
                    file=rel_path,
                    line=idx,
                    kind="secret",
                    category=label,
                    preview=_mask_secret(captured),
                )
            )

    return debt_items, findings


def scan_repository(
    root: Path,
    extra_excludes: list[str] | None = None,
    max_file_lines: int = 400,
    top_n: int = 10,
) -> dict[str, Any]:
    """Scan `root` and return structured cartography, complexity, and hygiene metrics."""
    root = root.resolve()
    files = iter_source_files(root, extra_excludes=extra_excludes)

    lang_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"files": 0, "total_lines": 0, "code_lines": 0, "blank_lines": 0}
    )
    manifests: list[str] = []
    function_hotspots: list[FunctionHotspot] = []
    large_files: list[FileHotspot] = []
    debt_items: list[DebtItem] = []
    hygiene_findings: list[HygieneFinding] = []
    parse_errors: list[str] = []

    total_files = 0
    total_lines = 0
    total_code_lines = 0

    for path in files:
        text = read_text_safe(path)
        if text is None:
            continue

        rel = rel_posix(path, root)
        if path.name in MANIFEST_NAMES or rel.startswith(".github/workflows/"):
            manifests.append(rel)

        language = detect_language(path)
        lines = text.splitlines()
        file_total = len(lines)
        file_blank = sum(1 for ln in lines if not ln.strip())
        file_code = file_total - file_blank

        total_files += 1
        total_lines += file_total
        total_code_lines += file_code

        stats = lang_stats[language]
        stats["files"] += 1
        stats["total_lines"] += file_total
        stats["code_lines"] += file_code
        stats["blank_lines"] += file_blank

        if language in CODE_LANGUAGES and file_total >= max_file_lines:
            large_files.append(
                FileHotspot(
                    file=rel,
                    language=language,
                    total_lines=file_total,
                    code_lines=file_code,
                    max_indent_depth=_estimate_indent_depth(lines),
                )
            )

        if language == "Python":
            try:
                tree = ast.parse(text)
            except SyntaxError as exc:
                parse_errors.append(f"{rel}:{exc.lineno or 0} ({exc.msg})")
            else:
                function_hotspots.extend(_analyze_python_tree(rel, tree))
                hygiene_findings.extend(_find_python_debug_calls(rel, tree, lines))

        file_debt, file_hygiene = _scan_lines_for_hygiene(rel, language, lines)
        debt_items.extend(file_debt)
        hygiene_findings.extend(file_hygiene)

    function_hotspots.sort(key=lambda item: (-item.risk_score, -item.complexity, -item.lines))
    large_files.sort(key=lambda item: (-item.total_lines, -item.max_indent_depth))

    sorted_langs = sorted(
        ({"language": lang, **counts} for lang, counts in lang_stats.items()),
        key=lambda item: (-item["code_lines"], -item["files"]),
    )

    secret_count = sum(1 for f in hygiene_findings if f.kind == "secret")
    debug_count = sum(1 for f in hygiene_findings if f.kind == "debug")

    return {
        "root": root.as_posix(),
        "summary": {
            "total_files": total_files,
            "total_lines": total_lines,
            "code_lines": total_code_lines,
            "languages_count": len(sorted_langs),
            "secret_findings": secret_count,
            "debug_findings": debug_count,
            "debt_markers": len(debt_items),
            "large_files_count": len(large_files),
            "parse_errors_count": len(parse_errors),
        },
        "manifests": sorted(manifests),
        "languages": sorted_langs,
        "function_hotspots": [asdict(h) for h in function_hotspots[:top_n]],
        "large_files": [asdict(f) for f in large_files[:top_n]],
        "hygiene_findings": [asdict(h) for h in hygiene_findings],
        "debt_items": [asdict(d) for d in debt_items[: max(top_n * 2, 20)]],
        "parse_errors": parse_errors,
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Format a scan report as concise, agent-friendly Markdown."""
    s = report["summary"]
    lines: list[str] = [
        f"# Repo X-Ray Report: `{report['root']}`",
        "",
        "## Summary",
        (
            f"- **Files**: {s['total_files']} | **Total Lines**: {s['total_lines']} "
            f"| **Non-blank Lines**: {s['code_lines']}"
        ),
        (
            f"- **Hygiene Alerts**: {s['secret_findings']} potential secret(s), "
            f"{s['debug_findings']} debug trap(s), {s['debt_markers']} debt marker(s)"
        ),
        f"- **Large Files**: {s['large_files_count']} | **Python Parse Errors**: {s['parse_errors_count']}",
    ]

    if report["manifests"]:
        lines.extend(["", "## Key Manifests & Entrypoints"])
        for m in report["manifests"][:20]:
            lines.append(f"- `{m}`")

    if report["languages"]:
        lines.extend(
            [
                "",
                "## Language Breakdown",
                "| Language | Files | Non-blank Lines | Total Lines |",
                "| :--- | ---: | ---: | ---: |",
            ]
        )
        for row in report["languages"]:
            lines.append(
                f"| {row['language']} | {row['files']} | {row['code_lines']} | {row['total_lines']} |"
            )

    if report["function_hotspots"]:
        lines.extend(
            [
                "",
                "## Top Python Function Hotspots",
                "| Function | Location | Complexity | Max Nesting | Lines | Params | Risk |",
                "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for h in report["function_hotspots"]:
            lines.append(
                f"| `{h['name']}` | `{h['file']}:{h['line']}` | {h['complexity']} | "
                f"{h['max_nesting']} | {h['lines']} | {h['params']} | {h['risk_score']} |"
            )

    if report["large_files"]:
        lines.extend(
            [
                "",
                "## Oversized Code Files",
                "| File | Language | Total Lines | Non-blank | Max Indent Depth |",
                "| :--- | :--- | ---: | ---: | ---: |",
            ]
        )
        for f in report["large_files"]:
            lines.append(
                f"| `{f['file']}` | {f['language']} | {f['total_lines']} | "
                f"{f['code_lines']} | {f['max_indent_depth']} |"
            )

    if report["hygiene_findings"]:
        lines.extend(["", "## Hygiene & Security Findings"])
        for h in report["hygiene_findings"]:
            lines.append(
                f"- **[{h['kind'].upper()}]** `{h['file']}:{h['line']}` — {h['category']} (`{h['preview']}`)"
            )

    if report["debt_items"]:
        lines.extend(["", "## Tech-Debt Markers"])
        for d in report["debt_items"]:
            detail = f": {d['text']}" if d["text"] else ""
            lines.append(f"- `{d['file']}:{d['line']}` **{d['tag']}**{detail}")

    if report["parse_errors"]:
        lines.extend(["", "## Python Syntax Errors"])
        for err in report["parse_errors"]:
            lines.append(f"- `{err}`")

    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze repository structure, complexity hotspots, and code hygiene."
    )
    parser.add_argument("path", nargs="?", default=".", help="Repository root path (default: .)")
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Maximum hotspot rows to show (default: 10)",
    )
    parser.add_argument(
        "--max-file-lines",
        type=int,
        default=400,
        help="Line threshold for oversized code files (default: 400)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Additional directory or filename to ignore (repeatable or comma-separated)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target = Path(args.path)
    if not target.exists() or not target.is_dir():
        print(f"Error: directory not found: {target}", file=sys.stderr)
        return 2

    report = scan_repository(
        root=target,
        extra_excludes=args.exclude,
        max_file_lines=max(1, args.max_file_lines),
        top_n=max(1, args.top),
    )

    if args.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
