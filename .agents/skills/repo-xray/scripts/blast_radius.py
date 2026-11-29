#!/usr/bin/env python3
"""repo-xray: Local import graph, cycle detector, and change blast-radius analyzer."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import iter_source_files, read_text_safe, rel_posix

PYTHON_EXTS: frozenset[str] = frozenset({".py", ".pyi"})
JSTS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts"})
SOURCE_ROOT_PREFIXES: tuple[str, ...] = ("src/", "lib/", "app/", "packages/")

JS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]"""
    r"""|(?:require|import)\s*\(\s*['"]([^'"]+)['"]\s*\)""",
    re.MULTILINE,
)

ENTRYPOINT_STEMS: frozenset[str] = frozenset(
    {"__init__", "__main__", "main", "app", "server", "cli", "index", "manage", "wsgi", "asgi", "setup"}
)


def _strip_known_source_prefix(rel_path: str) -> str:
    for prefix in SOURCE_ROOT_PREFIXES:
        if rel_path.startswith(prefix):
            return rel_path[len(prefix) :]
    return rel_path


def _python_module_names(rel_path: str) -> list[str]:
    """Generate candidate dotted Python module names for a relative file path."""
    candidates: list[str] = []
    for variant in (rel_path, _strip_known_source_prefix(rel_path)):
        p = Path(variant)
        if p.suffix not in PYTHON_EXTS:
            continue
        parts = list(p.with_suffix("").parts)
        if not parts:
            continue
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            mod = ".".join(parts)
            if mod not in candidates:
                candidates.append(mod)
    return candidates


def _resolve_module_name(name: str | None, module_index: dict[str, str]) -> str | None:
    if not name:
        return None
    if name in module_index:
        return module_index[name]
    parts = name.split(".")
    while len(parts) > 1:
        parts.pop()
        parent = ".".join(parts)
        if parent in module_index:
            return module_index[parent]
    return None


def _candidate_from_bases(rel_path: str, node: ast.ImportFrom) -> list[str]:
    level = node.level or 0
    if level == 0:
        return [node.module] if node.module else []

    pkg_parts = list(Path(rel_path).parent.parts)
    up = level - 1
    if up > len(pkg_parts):
        return []
    base_parts = pkg_parts[: len(pkg_parts) - up] if up > 0 else list(pkg_parts)
    if node.module:
        base_parts.extend(node.module.split("."))

    bases = [".".join(base_parts)]
    stripped_base = _strip_known_source_prefix("/".join(base_parts) + ".py")
    stripped_mod = stripped_base[:-3].replace("/", ".")
    if stripped_mod and stripped_mod not in bases:
        bases.append(stripped_mod)
    return bases


def _resolve_python_imports(
    rel_path: str,
    source: str,
    module_index: dict[str, str],
) -> set[str]:
    """Extract internal file dependencies for a Python file."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()

    deps: set[str] = set()
    sibling_prefix = ".".join(Path(rel_path).parent.parts)

    def resolve_with_sibling(mod_name: str) -> str | None:
        hit = _resolve_module_name(mod_name, module_index)
        if hit:
            return hit
        if sibling_prefix:
            return _resolve_module_name(f"{sibling_prefix}.{mod_name}", module_index)
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                resolved = resolve_with_sibling(alias.name)
                if resolved and resolved != rel_path:
                    deps.add(resolved)
        elif isinstance(node, ast.ImportFrom):
            for base in _candidate_from_bases(rel_path, node):
                if not base:
                    continue
                matched_alias = False
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    target = resolve_with_sibling(f"{base}.{alias.name}")
                    if target and target != rel_path:
                        deps.add(target)
                        matched_alias = True
                if not matched_alias:
                    resolved = resolve_with_sibling(base)
                    if resolved and resolved != rel_path:
                        deps.add(resolved)

    return deps


def _resolve_jsts_imports(
    rel_path: str,
    source: str,
    file_set: set[str],
) -> set[str]:
    """Extract relative internal file dependencies for a JS/TS file."""
    deps: set[str] = set()
    base_dir = Path(rel_path).parent

    for match in JS_IMPORT_RE.finditer(source):
        spec = match.group(1) or match.group(2)
        if not spec or not spec.startswith("."):
            continue

        # Normalize relative target cleanly
        joined = Path(base_dir, spec)
        norm_parts: list[str] = []
        for part in joined.parts:
            if part in ("", "."):
                continue
            if part == "..":
                if norm_parts:
                    norm_parts.pop()
            else:
                norm_parts.append(part)
        stem = "/".join(norm_parts)
        if not stem:
            continue

        candidates = [stem]
        for ext in (".ts", ".tsx", ".mts", ".js", ".jsx", ".mjs", ".cjs"):
            candidates.append(f"{stem}{ext}")
        for ext in (".ts", ".tsx", ".js", ".jsx"):
            candidates.append(f"{stem}/index{ext}")

        for cand in candidates:
            if cand in file_set and cand != rel_path:
                deps.add(cand)
                break

    return deps


def _find_sccs(nodes: list[str], graph: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's strongly connected components algorithm."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    sys.setrecursionlimit(max(sys.getrecursionlimit(), len(nodes) + 500))

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)

        for w in sorted(graph.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or (len(comp) == 1 and comp[0] in graph.get(comp[0], ())):
                sccs.append(sorted(comp))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)

    return sccs


def _extract_sample_cycle(scc: list[str], graph: dict[str, set[str]]) -> list[str]:
    """Find a shortest cycle inside a strongly connected component."""
    scc_set = set(scc)
    start = scc[0]
    queue: deque[list[str]] = deque([[start]])
    visited: set[str] = set()

    while queue:
        path = queue.popleft()
        tail = path[-1]
        for nxt in sorted(graph.get(tail, ())):
            if nxt not in scc_set:
                continue
            if nxt == start:
                return [*path, start]
            if nxt not in visited:
                visited.add(nxt)
                queue.append([*path, nxt])
    return scc


def _is_test_or_entrypoint(rel_path: str) -> bool:
    p = Path(rel_path)
    if p.stem in ENTRYPOINT_STEMS:
        return True
    parts = set(p.parts)
    if "tests" in parts or "test" in parts or "__tests__" in parts:
        return True
    name = p.name
    return name.startswith("test_") or name.endswith("_test.py") or ".test." in name or ".spec." in name


def build_dependency_graph(
    root: Path,
    extra_excludes: list[str] | None = None,
) -> dict[str, Any]:
    """Build internal dependency graph for Python and JS/TS files under `root`."""
    root = root.resolve()
    files = iter_source_files(root, extra_excludes=extra_excludes)

    code_files: list[Path] = []
    file_set: set[str] = set()
    module_index: dict[str, str] = {}

    for path in files:
        if path.suffix.lower() not in (PYTHON_EXTS | JSTS_EXTS):
            continue
        rel = rel_posix(path, root)
        code_files.append(path)
        file_set.add(rel)
        if path.suffix.lower() in PYTHON_EXTS:
            for mod in _python_module_names(rel):
                module_index.setdefault(mod, rel)

    outgoing: dict[str, set[str]] = {rel: set() for rel in file_set}
    incoming: dict[str, set[str]] = {rel: set() for rel in file_set}

    for path in code_files:
        rel = rel_posix(path, root)
        text = read_text_safe(path)
        if text is None:
            continue

        suffix = path.suffix.lower()
        if suffix in PYTHON_EXTS:
            deps = _resolve_python_imports(rel, text, module_index)
        else:
            deps = _resolve_jsts_imports(rel, text, file_set)

        outgoing[rel] = deps
        for dep in deps:
            incoming[dep].add(rel)

    return {
        "root": root.as_posix(),
        "files": sorted(file_set),
        "module_index": module_index,
        "outgoing": outgoing,
        "incoming": incoming,
    }


def _resolve_target(target_arg: str, graph_data: dict[str, Any]) -> str | None:
    """Resolve a relative path, partial suffix, or Python dotted module name to a graph node."""
    normalized = target_arg.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    normalized = normalized.lstrip("/")
    files: list[str] = graph_data["files"]
    if normalized in graph_data["outgoing"]:
        return normalized
    if target_arg in graph_data["module_index"]:
        return graph_data["module_index"][target_arg]

    suffix_matches = [f for f in files if f.endswith(f"/{normalized}") or f == normalized]
    if len(suffix_matches) == 1:
        return suffix_matches[0]
    return None


def analyze_graph(
    root: Path,
    target: str | None = None,
    extra_excludes: list[str] | None = None,
    top_n: int = 10,
) -> dict[str, Any]:
    """Run global graph diagnostics or targeted change blast-radius analysis."""
    graph_data = build_dependency_graph(root, extra_excludes=extra_excludes)
    files: list[str] = graph_data["files"]
    outgoing: dict[str, set[str]] = graph_data["outgoing"]
    incoming: dict[str, set[str]] = graph_data["incoming"]

    total_edges = sum(len(v) for v in outgoing.values())
    sccs = _find_sccs(files, outgoing)
    cycles = [{"members": scc, "sample_cycle": _extract_sample_cycle(scc, outgoing)} for scc in sccs]

    hubs = sorted(
        (
            {
                "file": f,
                "fan_in": len(incoming[f]),
                "fan_out": len(outgoing[f]),
            }
            for f in files
            if incoming[f] or outgoing[f]
        ),
        key=lambda item: (-item["fan_in"], -item["fan_out"], item["file"]),
    )[:top_n]

    orphans = [
        f
        for f in files
        if not incoming[f] and not _is_test_or_entrypoint(f)
    ]

    result: dict[str, Any] = {
        "root": graph_data["root"],
        "summary": {
            "analyzed_files": len(files),
            "internal_edges": total_edges,
            "circular_groups": len(cycles),
            "orphan_candidates": len(orphans),
        },
        "cycles": cycles[:top_n],
        "hubs": hubs,
        "orphan_candidates": orphans[: max(top_n * 2, 20)],
    }

    if target:
        resolved = _resolve_target(target, graph_data)
        if not resolved:
            result["target_error"] = f"Could not uniquely resolve target '{target}' in analyzed files."
            return result

        # BFS over incoming edges to find full transitive blast radius + shortest impact path
        queue: deque[tuple[str, list[str]]] = deque([(resolved, [resolved])])
        visited: dict[str, list[str]] = {resolved: [resolved]}

        while queue:
            current, path = queue.popleft()
            for caller in sorted(incoming[current]):
                if caller not in visited:
                    new_path = [caller, *path]
                    visited[caller] = new_path
                    queue.append((caller, new_path))

        transitive = [
            {
                "file": f,
                "hops": len(path) - 1,
                "is_test": _is_test_or_entrypoint(f) and ("test" in f.lower()),
                "impact_path": path,
            }
            for f, path in sorted(visited.items(), key=lambda kv: (len(kv[1]), kv[0]))
            if f != resolved
        ]

        result["target_analysis"] = {
            "target": resolved,
            "direct_dependencies": sorted(outgoing[resolved]),
            "direct_dependents": sorted(incoming[resolved]),
            "transitive_dependents_count": len(transitive),
            "affected_tests": [item["file"] for item in transitive if item["is_test"]],
            "transitive_dependents": transitive,
        }

    return result


def render_markdown(report: dict[str, Any]) -> str:
    """Render graph or blast-radius report as concise Markdown."""
    s = report["summary"]
    lines: list[str] = [
        f"# Dependency & Blast-Radius Report: `{report['root']}`",
        "",
        "## Graph Summary",
        (
            f"- **Analyzed Code Files**: {s['analyzed_files']} | **Internal Import Edges**: {s['internal_edges']} "
            f"| **Circular Groups**: {s['circular_groups']} | **Orphan Candidates**: {s['orphan_candidates']}"
        ),
    ]

    if "target_error" in report:
        lines.extend(["", f"> **Error**: {report['target_error']}"])
        return "\n".join(lines) + "\n"

    if "target_analysis" in report:
        ta = report["target_analysis"]
        lines.extend(
            [
                "",
                f"## Blast Radius for `{ta['target']}`",
                f"- **Direct Dependencies** ({len(ta['direct_dependencies'])}): "
                + (", ".join(f"`{d}`" for d in ta["direct_dependencies"]) or "_none_"),
                f"- **Direct Dependents** ({len(ta['direct_dependents'])}): "
                + (", ".join(f"`{d}`" for d in ta["direct_dependents"]) or "_none_"),
                f"- **Total Transitive Dependents**: {ta['transitive_dependents_count']}",
                f"- **Affected Tests** ({len(ta['affected_tests'])}): "
                + (", ".join(f"`{t}`" for t in ta["affected_tests"]) or "_none detected_"),
            ]
        )
        if ta["transitive_dependents"]:
            lines.extend(
                [
                    "",
                    "| Affected File | Hops | Impact Chain |",
                    "| :--- | ---: | :--- |",
                ]
            )
            for item in ta["transitive_dependents"]:
                chain = " -> ".join(f"`{p}`" for p in item["impact_path"])
                lines.append(f"| `{item['file']}` | {item['hops']} | {chain} |")

    if report["cycles"]:
        lines.extend(["", "## Circular Dependency Cycles"])
        for idx, cycle in enumerate(report["cycles"], start=1):
            chain = " -> ".join(f"`{node}`" for node in cycle["sample_cycle"])
            lines.append(f"{idx}. ({len(cycle['members'])} files): {chain}")

    if report["hubs"]:
        lines.extend(
            [
                "",
                "## Architectural Hubs (Highest Fan-In)",
                "| Module | Direct Dependents (Fan-In) | Direct Imports (Fan-Out) |",
                "| :--- | ---: | ---: |",
            ]
        )
        for hub in report["hubs"]:
            lines.append(f"| `{hub['file']}` | {hub['fan_in']} | {hub['fan_out']} |")

    if report["orphan_candidates"]:
        lines.extend(["", "## Orphan Candidates (Zero Incoming Imports)"])
        for orphan in report["orphan_candidates"]:
            lines.append(f"- `{orphan}`")

    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze internal import graph, circular dependencies, and change blast radius."
    )
    parser.add_argument("path", nargs="?", default=".", help="Repository root path (default: .)")
    parser.add_argument(
        "--target",
        help="File path or Python module name to compute downstream blast radius for",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown)",
    )
    parser.add_argument("--top", type=int, default=10, help="Max hubs/cycles to display (default: 10)")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Additional directory or filename to ignore",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target_dir = Path(args.path)
    if not target_dir.exists() or not target_dir.is_dir():
        print(f"Error: directory not found: {target_dir}", file=sys.stderr)
        return 2

    report = analyze_graph(
        root=target_dir,
        target=args.target,
        extra_excludes=args.exclude,
        top_n=max(1, args.top),
    )

    if args.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report), end="")

    return 1 if "target_error" in report else 0


if __name__ == "__main__":
    raise SystemExit(main())
