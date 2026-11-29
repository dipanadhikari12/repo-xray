---
name: repo-xray
description: >-
  Rapidly maps an unfamiliar codebase, detects Python AST complexity and file-size hotspots,
  scans for leaked secrets, debug traps, and tech-debt markers, and computes internal import
  cycles and change blast-radius graphs. Use this skill when onboarding to a repository,
  auditing code health before a PR, investigating circular imports, or assessing which modules
  and tests could break before refactoring a file.
---

# Repo X-Ray

Use this skill to gain high-signal architectural and risk visibility over a repository in seconds without burning context reading dozens of files blindly.

All helper scripts use only the Python 3 standard library and accept `--format markdown` (default) or `--format json`.

## Workflow

### 1. Run Codebase Cartography & Hygiene Scan

Run [xray.py](./scripts/xray.py) against the repository root (or a target subdirectory) to inspect manifests, language SLOC, function complexity hotspots, oversized files, debug traps, and secret alerts:

```bash
python .agents/skills/repo-xray/scripts/xray.py . --top 10
```

Useful flags:
- `--format json` when filtering or aggregating results programmatically.
- `--max-file-lines 300` to tighten the oversized file threshold.
- `--exclude vendor,generated` to skip additional noisy directories.

### 2. Inspect Import Graph & Change Blast Radius

Run [blast_radius.py](./scripts/blast_radius.py) before refactoring a module or when diagnosing circular dependencies:

- **Global architecture & cycle check**:
  ```bash
  python .agents/skills/repo-xray/scripts/blast_radius.py .
  ```
- **Targeted change-impact check** (accepts a relative file path, unique suffix, or dotted Python module):
  ```bash
  python .agents/skills/repo-xray/scripts/blast_radius.py . --target src/auth/tokens.py
  ```

Pay special attention to `Affected Tests` and `Transitive Dependents` in the output so you know exactly which downstream callers and test suites to inspect and run after editing.

### 3. Interpret Findings Using the Rubric

Before proposing refactors or flagging issues to the user, consult [rubric.md](./references/rubric.md) for:
- Complexity, nesting, and file-size severity thresholds
- Distinguishing true credential leaks from safe config placeholders
- Prioritizing circular-dependency breaks and orphan-file checks (e.g., dynamic imports or CLI plugins)

### 4. Targeted Verification

1. Read **only** the specific line ranges of flagged hotspot functions or impacted callers rather than whole files.
2. Confirm any reported secret or orphan candidate in context before deleting code or rotating keys.
3. After making edits, re-run `xray.py` and `blast_radius.py --target <edited_file>` (plus any `Affected Tests`) to verify complexity decreased and no new cycles or hygiene issues were introduced.
